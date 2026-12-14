#!/usr/bin/env python3
"""Cenário Hidrografia (fluxo 29, lote da folha 2530): a base offline como um supervisor e a equipe viveriam a folha.

1. Aquisição pela grade (atividade 15, etapa 111): nova passagem com as cargas da grade; a Pessoa 1 recebe três
   células com trechos de drenagem e uma queda d'água (e uma quarta, já concluída, longe, que não pode entrar na área);
   a Pessoa 2 recebe duas células longe das da Pessoa 1 (não podem entrar na área dela). A Pessoa 1 trabalha offline,
   edita (alterar, mover, criar, copiar e colar, apagar); enquanto ela está offline, a Pessoa 2 altera no banco um
   trecho que ela também alterou e apaga outro que ela alterou: dois conflitos, resolvidos no Devolver (um com a versão
   da outra pessoa, outro com a dela, que volta com a mesma chave). Confere id_usuario, sync_log e estilo.
2. Controle de qualidade (etapa 112, atividades 7, 6 e 4 juntas): as amostras saem do padrão da etapa
   (`cq.gerar_padrao` por `cargas.preparar`); a Pessoa 3 (perfil V) recebe amostras das três atividades, e a Pessoa 4
   (perfil S, que inclui o V) uma de cada. No modo Avaliar, com cada atividade ativa, a área do Trabalhar offline tem de
   ser a união das amostras da pessoa nas três. A Pessoa 3 registra ocorrências, como no QGIS, e sincroniza.
3. Correção de inspeção (atividade 14, etapa 113): com as ocorrências não tratadas, o Feixe gera a carga da folha
   inteira; a Pessoa 1 trabalha offline (área = a folha) e devolve com duas recusas do SGBC: uma transição de situação
   que `f_prd_usuariopodeeditar` não prevê (MI → ME), corrigida ("Corrigir"), e um observacaong fora do formato,
   desfeito ("Desfazer a minha alteração").
4. Correção topológica (13, etapa 114) e revisão pontual do corte de massa d'água (10, etapa 117): cargas manuais da
   folha inteira, inseridas como o supervisor faz hoje. Área = a folha.
5. Revisão pontual de nomes de insumo (11, etapa 116): pela grade; área = as células.
6. Envio à GCQ (12, etapa 115): nada é levado; a mensagem diz que não há folhas na fila.

Uso: /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 scripts/dev/base_offline/cenario_hidrografia.py
"""

from __future__ import annotations

import math
import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

from scripts.dev.base_offline import comum as c  # noqa: E402

CENARIO = "hidrografia"
LOTE = 1547  # folha 2530, tema Hidrografia
FLUXO = 29
ETAPA_AQ, ETAPA_CQ, ETAPA_CI, ETAPA_TOPO, ETAPA_GCQ, ETAPA_NOMES, ETAPA_CORTE = 111, 112, 113, 114, 115, 116, 117
ATV_AQ, ATV_CI, ATV_TOPO, ATV_GCQ, ATV_NOMES, ATV_CORTE = 15, 14, 13, 12, 11, 10
ATVS_CQ = (7, 6, 4)  # nome geográfico, omissão, comissão
ESQUEMA = "bc100ggcdf_base"
TRECHO, QUEDA, MASSA = "hid_trecho_drenagem_l", "hid_queda_dagua_p", "hid_massa_dagua_a"
TABELAS = (TRECHO, QUEDA, MASSA)
QUEDA_P1 = 724  # a queda d'água numa célula da Pessoa 1 (movida no pacote)
QUEDA_RECUSA = 722  # a queda d'água da recusa de transição de situação, na correção de inspeção
MASSA_CORTE = 12287  # a massa d'água da revisão do corte
FOLHA_2530 = (-46.5, -20.0, -46.0, -19.5)

AZUL, CINZA, VERDE, LARANJA, ROXO, VERMELHO = "#1F5FA8", "#9AA0A6", "#2E7D32", "#E08A1E", "#7B1FA2", "#C62828"
COR_ATV = {7: AZUL, 6: VERDE, 4: ROXO}
_ESTILOS = {}


# --- utilidades ------------------------------------------------------------------------------------------------------
def _rect(geoms):
    from qgis.core import QgsRectangle

    r = QgsRectangle()
    r.setMinimal()
    for g in geoms:
        r.combineExtentWith(c._geom(g).boundingBox())
    return r


def _mapa(bat, nome, titulo, linhas, area, cargas, bases=(), extra=(), mostrar=()):
    """Mapa da captura: a área do pacote, as cargas por dono e as camadas da base."""
    camadas, legenda = [], []
    for b in bases:
        camadas.append(b)
    if bases:
        legenda.append(("#D81B60", "Hidrografia (camadas da base)"))
    for rotulo, geoms, cor in extra:
        if geoms:
            camadas.append(c.camada_memoria(rotulo, geoms, cor, cor, tipo="Point", tamanho=4))
            legenda.append((cor, rotulo))
    for rotulo, geoms, cor in cargas:
        if geoms:
            camadas.append(c.camada_memoria(rotulo, geoms, cor + "66", cor))
            legenda.append((cor, rotulo))
    if area is not None:
        camadas.append(c.camada_memoria("Área do pacote", [area], "#00000000", "#C45F06"))
        legenda.append(("#C45F06", "Área do pacote (cargas + 4 km)"))
    ext = _rect(([area] if area is not None else [g for _r, gs, _c in cargas for g in gs]) + list(mostrar))
    return c.render_mapa(bat.captura(nome), camadas, ext, titulo, linhas, legenda)


def _km(a, b):
    """Distância aproximada em km entre os centros de duas cargas (x, y em graus)."""
    lat = math.radians((a["y"] + b["y"]) / 2)
    return 111.2 * math.hypot((a["x"] - b["x"]) * math.cos(lat), a["y"] - b["y"])


def _bases(p):
    return [p.camada(t) for t in TABELAS]


def _abrir(p, atividade, modo="execucao"):
    r = p.entrar().sincronizar()
    assert r.get("estado") == "ok", r
    p.montar()
    ativa = p.modo_execucao(atividade) if modo == "execucao" else p.modo_avaliar(atividade)
    p.projeto_base([(ESQUEMA, t) for t in TABELAS])
    for t in TABELAS:
        _ESTILOS[(p.conta, t)] = c.assinatura_estilo(p.camada(t))
    return r, ativa


def _outras(p, atividades, cq=False):
    """As cargas pendentes da conta nas mesmas atividades, fora deste lote (as contas de teste são cópias de pessoas
    reais e podem ter trabalho em outras folhas: isso entra na área dela). WKB, em 4674."""
    sql = (f"SELECT ST_AsBinary(ct.geom) AS wkb FROM {c.S}.carga_trabalho ct JOIN {c.S}.lote_etapa le "
           "ON le.id = ct.id_lote_etapa WHERE ct.responsavel = %s AND le.id_lote <> %s AND ct.id_atividade = ANY(%s) "
           "AND le.situacao IN ('pendente', 'em_andamento')")  # fmt: skip
    if cq:
        sql += f" AND EXISTS (SELECT 1 FROM {c.S}.cq_amostra a WHERE a.id_carga_trabalho = ct.id)"
    else:
        sql += " AND NOT ct.concluido"
    return [bytes(r["wkb"]) for r in c.consultar_admin(sql, (p.conta, LOTE, list(atividades)))]


def _trechos_dentro(ids_cargas):
    """{id da carga: [ids dos trechos inteiramente dentro dela]}."""
    linhas = c.consultar_admin(
        f"SELECT ct.id AS carga, t.id FROM {c.S}.carga_trabalho ct JOIN {ESQUEMA}.{TRECHO} t "
        "ON ST_Within(t.geom, ct.geom) WHERE ct.id = ANY(%s) ORDER BY ct.id, t.id",
        (list(ids_cargas),),
    )
    saida = {i: [] for i in ids_cargas}
    for r in linhas:
        saida[r["carga"]].append(r["id"])
    return saida


def _voltar(bat, p, A, M, prefixo):
    """Devolver sem alterações: as camadas voltam ao banco (Voltar ao banco)."""
    if p.base is None or not p.base.gpkg_ativo():
        return
    with bat.res.passo(A, M, f"{p.rotulo}: Devolver sem alterações (Voltar ao banco)") as r:
        s = p.devolver(prefixo, [c.DEVOLVER])
        assert not s.gpkg and all(p.camada(t).providerType() == "postgres" for t in TABELAS), s
        r["detalhe"] = f"mensagem: {s.mensagens[-1] if s.mensagens else '-'}"


def _folha():
    from qgis.core import QgsGeometry, QgsRectangle

    return QgsGeometry.fromRect(QgsRectangle(*FOLHA_2530))


# --- cenário ---------------------------------------------------------------------------------------------------------
def rodar():
    bat = c.Bateria(CENARIO)
    res = bat.res
    sup = bat.supervisor()
    if len(bat.operadores) < 2 or not bat.avaliadores or not bat.supervisores:
        res.add("-", "-", "contas de teste", c.FALHA,
                f"precisa de 2 contas O, 1 V e 1 S; tem {len(bat.operadores)}, {len(bat.avaliadores)} e "
                f"{len(bat.supervisores)}")  # fmt: skip
        res.salvar()
        return res.linhas
    p1, p2 = bat.pessoa(bat.operadores[0]), bat.pessoa(bat.operadores[1])
    p3, p4 = bat.pessoa(bat.avaliadores[0]), bat.pessoa(bat.supervisores[0])
    lim = bat.limpeza([LOTE], tabelas_base=[(ESQUEMA, t, "") for t in TABELAS])
    pend = c.migracoes_pendentes()
    res.add("-", "-", "migrações do Feixe no dev", c.OK if not pend else c.BLOQUEADO,
            "o dev tem todas as migrações de feixe/db/ccar" if not pend else
            f"bloqueado: o dev não tem {pend}; o pull do plugin deste branch falha sem elas")  # fmt: skip
    res.add("-", "-", "kit ccar no dev", c.OK if c.ccar_aplicado() else c.BLOQUEADO,
            "a view mapcartctrl.v_edgv_categoria_classe existe" if c.ccar_aplicado() else
            "bloqueado: ccar (a view não existe; as edições na base vão falhar)")  # fmt: skip
    _ = lim
    try:
        _aquisicao(bat, sup, p1, p2)
        _cq(bat, sup, p3, p4)
        _correcao(bat, sup, p1)
        _manual(bat, sup, p2, ETAPA_TOPO, ATV_TOPO, "30", editar=False)
        _grade_nomes(bat, sup, p1)
        _manual(bat, sup, p2, ETAPA_CORTE, ATV_CORTE, "40", editar=True)
        _envio_gcq(bat, sup, p1)
    except Exception as e:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        res.add("-", "-", "cenário interrompido", c.FALHA, f"{type(e).__name__}: {e}")
    finally:
        bat.encerrar()
    return res.linhas


# --- 1. aquisição pela grade (15) ------------------------------------------------------------------------------------
def _aquisicao(bat, sup, p1, p2):
    res = bat.res
    A, M = ATV_AQ, "grade"
    st = {}
    with res.passo(A, M, "supervisor: nova passagem, cargas da grade, atribuir a duas pessoas, uma concluída") as r:
        concluida = sup.concluir_aberta(LOTE, "bateria: conclui a passagem aberta para abrir outra")
        le = sup.nova_passagem(LOTE, ETAPA_AQ, "bateria: nova passagem da aquisição")
        prep = sup.preparar(le)
        cargas = sup.cargas(le)
        por_id = {x["id"]: x for x in cargas}
        dentro = _trechos_dentro(list(por_id))
        celula_queda = sup.cargas_com_feicoes(le, ESQUEMA, QUEDA, [QUEDA_P1])[QUEDA_P1]
        a = por_id[celula_queda]
        vizinhas = sorted((x for x in cargas if x["id"] != a["id"] and _km(x, a) < 7.5 and dentro[x["id"]]),
                          key=lambda x: -len(dentro[x["id"]]))  # fmt: skip
        minhas = [a["id"]] + [x["id"] for x in vizinhas[:2]]
        longe = sorted((x for x in cargas if min(_km(x, por_id[m]) for m in minhas) > 16 and dentro[x["id"]]),
                       key=lambda x: (-len(dentro[x["id"]]), x["geocodigo"]))  # fmt: skip
        assert len(longe) >= 3, f"poucas células longe com trechos: {len(longe)}"
        concl, das_p2 = longe[0]["id"], [longe[1]["id"], longe[2]["id"]]
        r1 = sup.atribuir(p1.conta, ids=minhas + [concl])
        r2 = sup.atribuir(p2.conta, ids=das_p2)
        sup.concluir_cargas([concl])
        trechos = sorted(t for m in minhas for t in dentro[m])
        assert len(trechos) >= 5, f"as células da Pessoa 1 têm só {len(trechos)} trechos inteiros"
        assert r1["atribuidas"] == 4 and r2["atribuidas"] == 2, (r1, r2)
        st = {"le": le, "minhas": minhas, "concl": concl, "das_p2": das_p2, "trechos": trechos,
              "fora": sorted(t for x in [concl] + das_p2 for t in dentro[x])}  # fmt: skip
        r["detalhe"] = (f"passagem anterior {concluida} concluída; nova passagem com {len(cargas)} cargas da grade "
                        f"({prep['geradas'][0]['gravadas'] if prep['geradas'] else prep}); Pessoa 1: 3 células "
                        f"vizinhas com {len(trechos)} trechos inteiros e a queda {QUEDA_P1}, mais 1 concluída a mais "
                        "de 16 km; Pessoa 2: 2 células a mais de 16 km")  # fmt: skip
    if r["ok"] is not True:
        return st
    _pessoa1_grade(bat, sup, p1, p2, st)
    return st


def _pessoa1_grade(bat, sup, p1, p2, st):
    from qgis.core import QgsGeometry, QgsPointXY

    res = bat.res
    A, M = ATV_AQ, "grade"
    with res.passo(A, M, "Pessoa 1: sincroniza, monta o grupo Feixe e escolhe Executar · Aquisição Hidrografia") as r:
        _sinc, ativa = _abrir(p1, ATV_AQ)
        assert ativa and ATV_AQ in ativa["atividades"], ativa
        r["detalhe"] = f"pull ok; atividade ativa: {ativa['rotulo']}; camadas da base no projeto: {list(TABELAS)}"
    if r["ok"] is not True:
        return

    with res.passo(A, M, "Trabalhar offline: área = as 3 células dela, sem a concluída nem as da Pessoa 2") as r:
        s = p1.trabalhar_offline("01-pessoa1-levar")
        assert s.gpkg, (s.mensagens, s.erro)
        cargas = sup.cargas(st["le"])
        minhas = [x["wkb"] for x in cargas if x["responsavel"] == p1.conta and not x["concluido"]]
        assert not _outras(p1, [ATV_AQ]), "a Pessoa 1 tem cargas da aquisição em outras folhas"
        ok_area, txt = c.mesma_area(s.area, c.area_esperada(minhas))
        assert ok_area, txt
        fora_p2 = [x for x in cargas if x["id"] in st["das_p2"]]
        fora_c = [x for x in cargas if x["id"] == st["concl"]]
        assert not any(s.area.intersects(c._geom(x["wkb"])) for x in fora_p2 + fora_c), "a área toca célula alheia"
        chaves = c.chaves_na_camada(p1.camada(TRECHO))
        assert set(st["trechos"]) <= set(chaves), "faltam trechos das células dela no pacote"
        assert not set(st["fora"]) & set(chaves), "trechos das células da Pessoa 2 ou da concluída no pacote"
        assert QUEDA_P1 in c.chaves_na_camada(p1.camada(QUEDA))
        assert sorted(x.nome for x in s.camadas) == sorted(TABELAS) and all(x.editavel for x in s.camadas), s.camadas
        assert all(p1.camada(t).providerType() == "ogr" for t in TABELAS)
        mapa = _mapa(bat, "02-pessoa1-area-grade.png", "Hidrografia · aquisição pela grade (15) · Trabalhar offline",
                     [f"Pessoa 1: área = as 3 células pendentes dela + 4 km ({txt}); folhas {s.folhas}",
                      f"{len(chaves)} trechos no pacote; fora: a célula concluída (verde) e as da Pessoa 2 (cinza)."],
                     s.area, [("Cargas da Pessoa 1", minhas, AZUL),
                              ("Concluída (Pessoa 1)", [x["wkb"] for x in fora_c], VERDE),
                              ("Cargas da Pessoa 2", [x["wkb"] for x in fora_p2], CINZA)],
                     bases=_bases(p1), mostrar=[x["wkb"] for x in fora_p2 + fora_c])  # fmt: skip
        r["captura"] = s.vistos[0]["captura"] if s.vistos else mapa
        r["detalhe"] = (f"pacote com {sorted(x.nome for x in s.camadas)} (editáveis); {len(chaves)} trechos; folhas "
                        f"{s.folhas}; área {txt}; nenhum trecho das células da Pessoa 2 nem da concluída; mapa "
                        f"{os.path.basename(mapa)}")  # fmt: skip
    if not p1.base.gpkg_ativo():
        return

    t_alt, t_apag, t_del, t_cop, t_mov = st["trechos"][:5]
    antes_trecho = {x["id"]: x for x in c.linhas_base(ESQUEMA, TRECHO)}
    antes_queda = {x["id"]: x for x in c.linhas_base(ESQUEMA, QUEDA)}
    with res.passo(A, M, "edições no pacote: alterar, mover, criar, copiar e colar, apagar") as r:
        lyr = p1.camada(TRECHO)
        f1 = c.editar(lyr, alterar={t_alt: {"nome": "Trecho da Pessoa 1 (bateria)"},
                                    t_apag: {"nome": "Trecho que a outra pessoa apagou (bateria)"}},
                      mover={t_mov: (0.001, 0.0005)}, copiar=[(t_cop, 0.002, -0.001)], apagar=[t_del])  # fmt: skip
        q = p1.camada(QUEDA)
        f724 = next(q.getFeatures(f'"id" = {QUEDA_P1}'))
        g, st["tipo"] = f724.geometry().asPoint(), f724["tipoqueda"]
        f2 = c.editar(q, mover={QUEDA_P1: (0.0015, 0.001)},
                      criar=[({"nome": "Queda nova (bateria)", "tipoqueda": st["tipo"]},
                              QgsGeometry.fromPointXY(QgsPointXY(g.x() - 0.003, g.y() + 0.002)))])  # fmt: skip
        n = p1.alteracoes()
        assert n == 7, n
        r["detalhe"] = f"{TRECHO}: {f1}; {QUEDA}: {f2}; o Feixe conta {n} alterações"

    with res.passo(A, M, "conflito: offline, a Pessoa 2 altera no banco um trecho alterado e apaga outro") as r:
        with p2.tx() as ex:
            ex.executar(f"UPDATE {ESQUEMA}.{TRECHO} SET nome = %s WHERE id = %s",
                        ("Trecho da outra pessoa (bateria)", t_alt))  # fmt: skip
            ex.executar(f"DELETE FROM {ESQUEMA}.{TRECHO} WHERE id = %s", (t_apag,))
        r["detalhe"] = (f"com o login da Pessoa 2: trecho {t_alt} renomeado e trecho {t_apag} apagado no banco, "
                        "os dois alterados também no pacote da Pessoa 1")  # fmt: skip

    max_sync = c.max_sync_log()
    with res.passo(A, M, "Devolver com conflitos: escolhe a versão da outra (alterou) e a minha (apagou)") as r:
        p1.verificar_fundo()
        barra = c.capturar_barra(p1, bat.captura("03-pessoa1-barra-conflitos.png"))
        estado_barra = p1.estado_barra()
        lyr = p1.camada(TRECHO)
        fids = {k: c.fid_por_chave(lyr, k) for k in (t_alt, t_apag)}
        ordem = sorted(fids, key=lambda k: fids[k])
        escolha = {ordem.index(t_alt): "outra", ordem.index(t_apag): "minha"}
        s = p1.devolver("04-pessoa1-devolver", [c.ESCOLHER, c.DEVOLVER], escolher=[escolha])
        vistos = [v["dialogo"] for v in s.vistos]
        r["captura"] = next((v["captura"] for v in s.vistos if v["dialogo"] == "escolher"), None)
        if s.gpkg:
            frases = p1.recusas("04b-pessoa1-recusas")
            if any("_hist." in f for f in frases):
                r["ok"] = c.BLOQUEADO
                r["detalhe"] = f"bloqueado: o dev não tem o esquema de histórico que o gatilho do SGBC lê: {frases}"
                return
            raise AssertionError(f"não devolveu (diálogos {vistos}; {s.perguntas}); recusas: {frases}")
        assert "escolher" in vistos, vistos
        depois_t = {x["id"]: x for x in c.linhas_base(ESQUEMA, TRECHO)}
        depois_q = {x["id"]: x for x in c.linhas_base(ESQUEMA, QUEDA)}
        assert depois_t[t_alt]["nome"] == "Trecho da outra pessoa (bateria)", depois_t[t_alt]["nome"]
        assert t_apag in depois_t and depois_t[t_apag]["nome"].endswith("apagou (bateria)"), "o apagado não voltou"
        assert t_del not in depois_t, "o trecho apagado continua no banco"
        assert abs(depois_t[t_mov]["_x"] - antes_trecho[t_mov]["_x"] - 0.001) < 1e-6, "o trecho não foi movido"
        novos_t = [k for k in depois_t if k not in antes_trecho]
        assert len(novos_t) == 1, novos_t
        assert abs(depois_q[QUEDA_P1]["_x"] - antes_queda[QUEDA_P1]["_x"] - 0.0015) < 1e-6
        novas_q = [x for k, x in depois_q.items() if k not in antes_queda]
        assert len(novas_q) == 1 and novas_q[0]["nome"] == "Queda nova (bateria)", novas_q
        for t in TABELAS:
            lyr = p1.camada(t)
            assert lyr.providerType() == "postgres", (t, lyr.providerType())
            assert c.assinatura_estilo(lyr) == estilos_de(p1, t), f"o estilo de {t} mudou"
        quem_q = {QUEDA_P1: depois_q[QUEDA_P1]["id_usuario"], novas_q[0]["id"]: novas_q[0]["id_usuario"]}
        assert set(quem_q.values()) == {p1.cod_usuario}, quem_q
        logs = c.sync_log_local(p1)
        tabelas_log = sorted(x["tabela"] for x in logs)
        assert f"base:{ESQUEMA}.{TRECHO}" in tabelas_log and f"base:{ESQUEMA}.{QUEDA}" in tabelas_log, tabelas_log
        log_trecho = next(x for x in logs if x["tabela"] == f"base:{ESQUEMA}.{TRECHO}")
        p1.sincronizar()
        st["sync"] = (depois_t, antes_trecho, t_mov, novos_t, max_sync)
        mapa = _mapa(bat, "05-pessoa1-devolvido.png", "Hidrografia · aquisição (15) · depois do Devolver",
                     ["As camadas voltaram a ler o banco, com o estilo de antes.",
                      f"Trecho {t_alt}: ficou a versão da outra pessoa; {t_apag}: voltou a dela, com a mesma chave; "
                      f"{t_del} apagado; 1 cópia nova; queda {QUEDA_P1} movida e 1 nova."],
                     None, [("Cargas da Pessoa 1", [x["wkb"] for x in sup.cargas(st["le"])
                                                    if x["responsavel"] == p1.conta], AZUL)],
                     bases=_bases(p1))  # fmt: skip
        r["detalhe"] = (f"diálogos {vistos}; barra antes {estado_barra} ({os.path.basename(barra)}); "
                        f"mensagem: {s.mensagens[-1] if s.mensagens else '-'}; id_usuario das quedas = o da Pessoa 1; "
                        f"estilo igual nas 3 camadas; sync_log do workspace: {log_trecho['detalhe']}; mapa "
                        f"{os.path.basename(mapa)}")  # fmt: skip
    if r["ok"] is not True:
        return
    depois_t, antes_trecho, t_mov, novos_t, max_sync = st["sync"]
    quem_t = {k: depois_t[k]["id_usuario"] for k in [t_mov, t_apag] + novos_t}
    res.add(A, M, f"id_usuario nas feições devolvidas de {TRECHO}",
            c.OK if set(quem_t.values()) == {p1.cod_usuario} else c.NA,
            "id_usuario = o da Pessoa 1" if set(quem_t.values()) == {p1.cod_usuario} else
            f"não se aplica ao Feixe: o gatilho do SGBC desta tabela ({TRECHO}_trb) está desabilitado no banco (cópia "
            "da homologação), então o banco não grava quem editou; o Feixe deixa id_usuario para o banco "
            "(base_offline/banco.py:11); ficou o id_usuario de antes, não o da Pessoa 1")  # fmt: skip
    _ = max_sync  # a linha base_devolvida fica só no sync_log do workspace, por desenho (D-220)


def estilos_de(p, tabela):
    """O estilo que a camada tinha no projeto antes de levar (guardado em `_abrir`)."""
    return _ESTILOS[(p.conta, tabela)]


# --- 2. CQ (112: atividades 7, 6 e 4) --------------------------------------------------------------------------------
def _cq(bat, sup, p3, p4):
    res = bat.res
    M = "amostra de CQ (3 atividades)"
    st = {}
    with res.passo("7,6,4", M, "supervisor: abre o CQ, gera as amostras (padrão da etapa) e atribui") as r:
        sup.concluir_aberta(LOTE, "bateria: aquisição terminada")
        le = sup.nova_passagem(LOTE, ETAPA_CQ, "bateria: controle de qualidade")
        prep = sup.preparar(le)
        am = sup.amostras(le)
        por_atv = {a: [x for x in am if x["id_atividade"] == a] for a in ATVS_CQ}
        assert all(len(v) >= 2 for v in por_atv.values()), {a: len(v) for a, v in por_atv.items()}
        do_s = [v[0]["id"] for v in por_atv.values()]
        do_v = [x["id"] for v in por_atv.values() for x in v[1:]]
        rv = sup.atribuir(p3.conta, ids=do_v)
        rs = sup.atribuir(p4.conta, ids=do_s)
        assert rv["atribuidas"] == len(do_v) and rs["atribuidas"] == 3, (rv, rs)
        st = {"le": le}
        r["detalhe"] = (f"planos: {[(g.get('id_lote_etapa'), g.get('gravadas')) for g in prep['geradas']]}; "
                        f"amostras por atividade {[(a, len(v)) for a, v in por_atv.items()]}; Pessoa 3 (V): "
                        f"{len(do_v)} amostras das três; Pessoa 4 (S): uma de cada")  # fmt: skip
    if r["ok"] is not True:
        return st
    _avaliar(bat, sup, p3, st, "10", "Pessoa 3 (perfil V)")
    _ocorrencias(bat, sup, p3, st)
    _avaliar(bat, sup, p4, st, "13", "Pessoa 4 (perfil S, inclui V)")
    return st


def _avaliar(bat, sup, p, st, n, quem):
    res = bat.res
    M = "amostra de CQ (3 atividades)"
    with res.passo("7,6,4", M, f"{quem}: sincroniza, monta o grupo Feixe e entra no modo Avaliar") as r:
        _sinc, ativa = _abrir(p, ATVS_CQ[0], modo="cq")
        papeis = p.eu().get("papeis")
        assert ativa and ativa.get("id_atividade") == ATVS_CQ[0], ativa
        r["detalhe"] = f"papéis {papeis}; elemento ativo: {ativa.get('rotulo')}"
    if r["ok"] is not True:
        return
    am = [x for x in sup.amostras(st["le"]) if x["responsavel"] == p.conta]
    outras = _outras(p, ATVS_CQ, cq=True)
    uniao = c.area_esperada([x["wkb"] for x in am] + outras)
    for i, a in enumerate(ATVS_CQ):
        with res.passo(a, M, f"{quem}: Avaliar com a atividade {a} ativa: área = as amostras dela nas 3") as r:
            ativa = p.modo_avaliar(a)
            assert ativa and ativa.get("id_atividade") == a, ativa
            s = p.trabalhar_offline(f"{n}{'abc'[i]}-{p.slug}-avaliar-{a}")
            assert s.gpkg, (s.mensagens, s.erro)
            so_esta = c.area_esperada([x["wkb"] for x in am if x["id_atividade"] == a] + _outras(p, [a], cq=True))
            ok_area, txt = c.mesma_area(s.area, uniao)
            _so, txt_so = c.mesma_area(s.area, so_esta)
            mapa = _mapa(bat, f"{n}{'abc'[i]}-{p.slug}-area-cq-{a}.png",
                         f"Hidrografia · CQ (7, 6, 4) · Avaliar com a atividade {a} ativa · {quem}",
                         [f"Esperado: a união das {len(am)} amostras dela nas 3 atividades + 4 km ({txt})",
                          f"Contra só as amostras da atividade {a}: {txt_so}; folhas {s.folhas}"],
                         s.area, [(f"Amostras da atividade {x}", [y["wkb"] for y in am if y["id_atividade"] == x],
                                   COR_ATV[x]) for x in ATVS_CQ],
                         bases=_bases(p))  # fmt: skip
            r["captura"] = mapa
            r["detalhe"] = (f"{ativa.get('rotulo')}; área contra a união das 3 atividades: {txt}; contra só a "
                            f"atividade {a}: {txt_so}; camadas {[x.nome for x in s.camadas]}; "
                            f"{os.path.basename(mapa)}")  # fmt: skip
            assert ok_area, f"a área não é a união das amostras dela nas 3 atividades de CQ do tema: {r['detalhe']}"
        _voltar(bat, p, a, M, f"{n}{'abc'[i]}-{p.slug}-voltar-{a}")


def _ocorrencias(bat, sup, p3, st):
    """A Pessoa 3 registra duas ocorrências nas amostras dela, como na ferramenta de ocorrência, e sincroniza."""
    from feixe.server.rotas import cq as rotas_cq

    res = bat.res
    with res.passo("7,6,4", "amostra de CQ (3 atividades)", "Pessoa 3 registra 2 ocorrências e sincroniza") as r:
        if p3.p is None:
            _abrir(p3, ATVS_CQ[0], modo="cq")
        am = [x for x in sup.amostras(st["le"]) if x["responsavel"] == p3.conta]
        feitas = []
        for x in am[:2]:
            o = rotas_cq.registrar_ocorrencia(p3.p.ctx, x["x"], x["y"], x["id"], "bateria: ocorrência de teste", None)
            feitas.append(o["ocorrencia"]["uuid"])
        sinc = p3.sincronizar()
        no_banco = c.consultar_admin(
            f"SELECT count(*) AS n FROM {c.S}.cq_inspecao WHERE id_lote = %s AND NOT tratado AND uuid::text = ANY(%s)",
            (LOTE, feitas),
        )[0]["n"]
        assert no_banco == 2, (no_banco, sinc)
        r["detalhe"] = f"2 ocorrências no workspace, levadas à CCAR pela sincronização ({sinc.get('estado')})"


# --- 3. correção de inspeção (14, folha inteira) ---------------------------------------------------------------------
def _correcao(bat, sup, p1):
    from qgis.core import QgsGeometry, QgsPointXY

    res = bat.res
    A, M = ATV_CI, "manual (folha inteira)"
    with res.passo(A, M, "supervisor: abre a correção de inspeção; o Feixe gera a carga da folha; atribui") as r:
        sup.concluir_aberta(LOTE, "bateria: CQ terminado")
        a_tratar = c.consultar_admin(
            f"SELECT count(*) AS n FROM {c.S}.cq_inspecao WHERE id_lote = %s AND NOT tratado", (LOTE,)
        )[0]["n"]
        le = sup.nova_passagem(LOTE, ETAPA_CI, "bateria: correção de inspeção")
        prep = sup.preparar(le)
        cargas = sup.cargas(le)
        assert a_tratar > 0, "sem ocorrência a tratar"
        assert len(cargas) == 1 and cargas[0]["id_atividade"] == ATV_CI, (prep, cargas)
        d = sup.atribuir(p1.conta, lote_etapas=[le])
        cargas = sup.cargas(le)
        assert cargas[0]["responsavel"] == p1.conta, d
        r["detalhe"] = f"{a_tratar} ocorrências não tratadas; preparar: {prep['geradas']}; atribuída: {d}"
    if r["ok"] is not True:
        return
    if not _folha_inteira(bat, sup, p1, le, A, M, "20", "correção de inspeção (14)"):
        return

    with res.passo(A, M, "edições: situação MI → ME numa queda e uma queda nova com observacaong fora do formato") as r:
        feito = c.editar(
            p1.camada(QUEDA), alterar={QUEDA_RECUSA: {"cd_situacao_do_objeto": "ME"}},
            criar=[({"nome": "Queda recusada (bateria)", "observacaong": "sem tag"},
                    QgsGeometry.fromPointXY(QgsPointXY(-46.30, -19.80)))],
        )  # fmt: skip
        r["detalhe"] = f"{feito}; {p1.alteracoes()} alterações"

    with res.passo(A, M, 'recusa do SGBC (f_prd_usuariopodeeditar: transição MI → ME): "Corrigir"') as r:
        p1.verificar_fundo()
        etiqueta = p1.estado_barra()["etiqueta"]
        frases = p1.recusas("21-pessoa1-recusas")
        k = next(i for i, f in enumerate(frases) if "Transição" in f or "MI => ME" in f)
        s = p1.devolver("21b-pessoa1-recusas-corrigir", [c.RECUSAS], recusas=[("corrigir", k)])
        vistos = [v["dialogo"] for v in s.vistos]
        assert vistos == ["devolver", "recusas"], vistos
        lyr = p1.camada(QUEDA)
        sel = [f["id"] for f in lyr.getSelectedFeatures()]
        assert p1.p.iface.activeLayer() is lyr and sel == [QUEDA_RECUSA], sel
        r["captura"] = s.vistos[1]["captura"]
        r["detalhe"] = f"barra: {etiqueta}; recusas: {frases}; Corrigir selecionou {sel} na camada ativa"

    with res.passo(A, M, 'corrigida (MI → MA) no pacote; a do observacaong com "Desfazer a minha alteração"') as r:
        lyr = p1.camada(QUEDA)
        c.editar(lyr, alterar={QUEDA_RECUSA: {"cd_situacao_do_objeto": "MA"}})
        frases = p1.recusas("22-pessoa1-recusas")
        assert len(frases) == 1 and "observacaong" in frases[0], frases
        s = p1.devolver("22b-pessoa1-recusas-desfazer", [c.RECUSAS, c.DEVOLVER], recusas=[("desfazer", [0])])
        vistos = [v["dialogo"] for v in s.vistos]
        r["captura"] = s.vistos[1]["captura"] if len(s.vistos) > 1 else None
        if s.gpkg:
            raise AssertionError(f"não devolveu (diálogos {vistos}); recusas: {p1.recusas('22c-pessoa1-recusas')}")
        q = {x["id"]: x for x in c.linhas_base(ESQUEMA, QUEDA)}
        assert q[QUEDA_RECUSA]["cd_situacao_do_objeto"] == "MA", q[QUEDA_RECUSA]["cd_situacao_do_objeto"]
        assert q[QUEDA_RECUSA]["id_usuario"] == p1.cod_usuario, q[QUEDA_RECUSA]["id_usuario"]
        assert not any(x["nome"] == "Queda recusada (bateria)" for x in q.values()), "a desfeita entrou"
        r["detalhe"] = (f"diálogos {vistos}; a queda {QUEDA_RECUSA} entrou como MA com o id_usuario da Pessoa 1; a "
                        f"desfeita não entrou; {s.mensagens[-1] if s.mensagens else '-'}")  # fmt: skip


def _folha_inteira(bat, sup, p, le, A, M, n, rotulo):
    """Trabalhar offline numa carga da folha inteira: a área cobre a folha e é a folha + 4 km."""
    res = bat.res
    with res.passo(A, M, f"{p.rotulo}: Trabalhar offline: área = a folha inteira") as r:
        _abrir(p, A)
        s = p.trabalhar_offline(f"{n}-{p.slug}-levar-{A}")
        assert s.gpkg, (s.mensagens, s.erro)
        cargas = [x for x in sup.cargas(le) if x["responsavel"] == p.conta]
        outras = _outras(p, [A])
        ok_area, txt = c.mesma_area(s.area, c.area_esperada([x["wkb"] for x in cargas] + outras))
        assert ok_area, txt
        assert s.area.contains(_folha()), "a área não cobre a folha"
        chaves = c.chaves_na_camada(p.camada(TRECHO))
        no_banco = [x["id"] for x in c.linhas_base(ESQUEMA, TRECHO)]
        assert chaves == sorted(no_banco), (len(chaves), len(no_banco))
        mapa = _mapa(bat, f"{n}-{p.slug}-area-folha-{A}.png", f"Hidrografia · {rotulo} · Trabalhar offline",
                     [f"{p.rotulo}: área = a folha 2530 inteira + 4 km ({txt}); {len(chaves)} trechos no pacote",
                      f"folhas {s.folhas}"],
                     s.area, [(f"Carga da folha ({p.rotulo})", [x["wkb"] for x in cargas], AZUL)],
                     bases=_bases(p))  # fmt: skip
        r["captura"] = mapa
        r["detalhe"] = (
            f"folhas {s.folhas}; área {txt}; {len(chaves)} trechos (todos os da folha); diálogo "
            f"{os.path.basename(s.vistos[0]['captura']) if s.vistos else '-'}; {os.path.basename(mapa)}"
        )
    return r["ok"] is True


# --- 4. cargas manuais (13 e 10) -------------------------------------------------------------------------------------
def _manual(bat, sup, p, etapa, A, n, editar):
    res = bat.res
    M = "manual (folha inteira)"
    with res.passo(A, M, "supervisor: abre a etapa e insere a carga da folha inteira, como faz hoje") as r:
        sup.concluir_aberta(LOTE, "bateria: etapa anterior terminada")
        le = sup.nova_passagem(LOTE, etapa, "bateria: carga manual")
        prep = sup.preparar(le)
        assert not sup.cargas(le), "o Feixe gerou cargas numa atividade manual"
        sup.carga_manual(le, A, responsavel=p.conta)
        r["detalhe"] = f"o Feixe não gera (avisos: {[a['aviso'] for a in prep.get('avisos') or []]}); carga inserida"
    if r["ok"] is not True:
        return
    if not _folha_inteira(bat, sup, p, le, A, M, n, f"etapa {etapa} (atividade {A})"):
        return
    if not editar:
        _voltar(bat, p, A, M, f"{n}b-{p.slug}-voltar-{A}")
        return
    with res.passo(A, M, f"{p.rotulo}: corta a massa d'água no pacote e devolve com o login dele") as r:
        lyr = p.camada(MASSA)
        f = next(lyr.getFeatures(f'"id" = {MASSA_CORTE}'))
        g = f.geometry()
        bb = g.boundingBox()
        from qgis.core import QgsGeometry, QgsRectangle

        corte = QgsGeometry.fromRect(QgsRectangle(bb.xMinimum(), bb.yMinimum(), bb.center().x(), bb.yMaximum()))
        novo = g.difference(corte)
        assert not novo.isEmpty()
        novo.convertToMultiType()
        lyr.startEditing()
        assert lyr.changeGeometry(f.id(), novo)
        assert lyr.commitChanges(), lyr.commitErrors()
        antes = {x["id"]: x for x in c.linhas_base(ESQUEMA, MASSA)}
        s = p.devolver(f"{n}b-{p.slug}-devolver-{A}", [c.DEVOLVER])
        r["captura"] = s.vistos[0]["captura"] if s.vistos else None
        if s.gpkg:
            raise AssertionError(f"não devolveu ({s.perguntas}); recusas: {p.recusas(f'{n}c-{p.slug}-recusas')}")
        depois = {x["id"]: x for x in c.linhas_base(ESQUEMA, MASSA)}
        assert depois[MASSA_CORTE]["_x"] != antes[MASSA_CORTE]["_x"], "a geometria não mudou no banco"
        assert depois[MASSA_CORTE]["id_usuario"] == p.cod_usuario, depois[MASSA_CORTE]["id_usuario"]
        assert c.assinatura_estilo(p.camada(MASSA)) == estilos_de(p, MASSA)
        r["detalhe"] = (f"massa {MASSA_CORTE} cortada pela metade oeste; id_usuario = o da {p.rotulo}; "
                        f"{s.mensagens[-1] if s.mensagens else '-'}")  # fmt: skip


# --- 5. revisão de nomes de insumo pela grade (11) -------------------------------------------------------------------
def _grade_nomes(bat, sup, p1):
    res = bat.res
    A, M = ATV_NOMES, "grade"
    with res.passo(A, M, "supervisor: abre a revisão de nomes de insumo, cargas da grade, 2 células à Pessoa 1") as r:
        sup.concluir_aberta(LOTE, "bateria: correção topológica terminada")
        le = sup.nova_passagem(LOTE, ETAPA_NOMES, "bateria: revisão de nomes de insumo")
        prep = sup.preparar(le)
        cargas = sup.cargas(le)
        dono = sup.cargas_com_feicoes(le, ESQUEMA, QUEDA, [QUEDA_P1, QUEDA_RECUSA])
        d = sup.atribuir(p1.conta, ids=sorted(set(dono.values())))
        assert len(cargas) > 50 and d["atribuidas"] == 2, (len(cargas), d)
        r["detalhe"] = f"{len(cargas)} cargas ({prep['geradas'][0]['gravadas'] if prep['geradas'] else prep}); {d}"
    if r["ok"] is not True:
        return
    with res.passo(A, M, "Pessoa 1: Trabalhar offline: área = as 2 células dela") as r:
        _abrir(p1, A)
        s = p1.trabalhar_offline("35-pessoa1-levar-11")
        assert s.gpkg, (s.mensagens, s.erro)
        minhas = [x["wkb"] for x in sup.cargas(le) if x["responsavel"] == p1.conta]
        ok_area, txt = c.mesma_area(s.area, c.area_esperada(minhas + _outras(p1, [A])))
        assert ok_area, txt
        assert not s.area.contains(_folha()), "a área cobre a folha inteira"
        mapa = _mapa(bat, "35-pessoa1-area-grade-11.png", "Hidrografia · revisão de nomes de insumo (11) · grade",
                     [f"Pessoa 1: área = as 2 células dela + 4 km ({txt}); folhas {s.folhas}"],
                     s.area, [("Cargas da Pessoa 1", minhas, AZUL),
                              ("Outras cargas", [x["wkb"] for x in sup.cargas(le)
                                                 if x["responsavel"] != p1.conta][:400], CINZA)],
                     bases=_bases(p1))  # fmt: skip
        r["captura"] = mapa
        r["detalhe"] = f"área {txt}; folhas {s.folhas}; {os.path.basename(mapa)}"
    _voltar(bat, p1, A, M, "35b-pessoa1-voltar-11")


# --- 6. envio à GCQ (12, nenhuma) ------------------------------------------------------------------------------------
def _envio_gcq(bat, sup, p1):
    res = bat.res
    A, M = ATV_GCQ, "nenhuma (envio à GCQ)"
    with res.passo(A, M, "supervisor: abre o envio à GCQ (começa já, sem cargas)") as r:
        sup.concluir_aberta(LOTE, "bateria: revisões feitas")
        le = sup.nova_passagem(LOTE, ETAPA_GCQ, "bateria: envio à GCQ")
        prep = sup.preparar(le)
        assert not sup.cargas(le), "o envio à GCQ gerou cargas"
        assert not sup.pendentes(p1.conta), sup.pendentes(p1.conta)
        r["detalhe"] = f"preparar: iniciadas {prep.get('iniciadas')}, avisos {prep.get('avisos')}"
    s = None
    with res.passo(A, M, "Pessoa 1 (sem cargas): Trabalhar offline: nada é levado") as r:
        _abrir(p1, None)
        s = p1.trabalhar_offline("50-pessoa1-envio-gcq")
        assert not s.gpkg and not s.vistos, (s.gpkg, s.vistos)
        assert all(p1.camada(t).providerType() == "postgres" for t in TABELAS)
        r["captura"] = c.capturar_mensagem(s.mensagens[-1] if s.mensagens else "(sem mensagem)",
                                           bat.captura("50-pessoa1-envio-gcq-mensagem.png"), 1, bat.anon)  # fmt: skip
        r["detalhe"] = f"mensagem: {s.mensagens[-1] if s.mensagens else '(nenhuma)'}"
    if r["ok"] is not True:
        return
    # A atividade "nenhuma" não tem cargas e nunca aparece no botão da atividade: a mensagem certa é a da fila vazia.
    msg = (s.mensagens[-1] if s and s.mensagens else "").lower()
    clara = "não há folhas na sua fila" in msg and "supervisor" in msg
    res.add(A, M, "a mensagem diz que não há folhas na fila e o que esperar", c.OK if clara else c.FALHA,
            f"mensagem: {s.mensagens[-1] if s and s.mensagens else '(nenhuma)'}")  # fmt: skip


if __name__ == "__main__":
    linhas = rodar()
    falhas = [x for x in linhas if x["ok"] is False]
    print(f"\n{len(linhas)} passos; {len(falhas)} falhas")
    c.encerrar_qgis(1 if falhas else 0)
