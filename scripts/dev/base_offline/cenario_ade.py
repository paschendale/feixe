#!/usr/bin/env python3
"""Cenário ADE (fluxo 30, lote da folha 2530): a base offline como um supervisor e a equipe viveriam a folha.

O lote vem da homologação com a passagem de CQ da revisão 2 concluída (reprovada, com ocorrências não tratadas) e uma
aquisição da revisão 3 aberta, ainda a iniciar. O cenário parte daí:

1. Controle de qualidade (etapa 119, atividades 5, 2, 3 e 1 juntas): se não houver passagem de CQ aberta, o
   supervisor pula a aquisição a iniciar e abre uma nova passagem de CQ; `cargas.preparar` sorteia as amostras das
   quatro atividades. O mesmo avaliador (Pessoa 3) recebe as amostras das quatro, menos uma de cada atividade, que vai
   para outro avaliador (Pessoa 4, perfil S). A Pessoa 3 avalia uma amostra e registra duas ocorrências; no modo
   Avaliar, com cada uma das quatro atividades ativa, a área do Trabalhar offline são as amostras dela. A Pessoa 4
   (supervisora, S inclui V) também trabalha offline no Avaliar.
2. Correção de inspeção (atividade 21, etapa 120): a carga da folha inteira, gerada porque há ocorrências não
   tratadas, vai à Pessoa 1, que leva, edita (alterar, mover, criar, copiar e colar, apagar) e devolve. Enquanto ela
   está offline, a Pessoa 2 altera no banco a feição que ela apagou: conflito apagou-vs-alterou, resolvido com a versão
   dela.
3. Correção topológica / revisão (atividade 22, etapa 121): carga manual da folha inteira, inserida como o supervisor
   faz hoje, com a Pessoa 2. Área = a folha inteira.
4. Nova passagem de aquisição pela grade (atividade 9, etapa 118): a Pessoa 1 recebe três células (uma concluída) e a
   Pessoa 2 outras duas; a área da Pessoa 1 são as duas células pendentes dela. Altera e devolve.
5. Envio à GCQ (atividade 23, nenhuma): quem não tem cargas clica em Trabalhar offline; nada é levado e a mensagem
   diz que não há folhas na fila e fala do supervisor.

Uso: /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 scripts/dev/base_offline/cenario_ade.py
"""

from __future__ import annotations

import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

from scripts.dev.base_offline import comum as c  # noqa: E402

CENARIO = "ade"
LOTE = 1488  # folha 2530, tema ADE
FLUXO = 30
ETAPA_AQ, ETAPA_CQ, ETAPA_CI, ETAPA_REV, ETAPA_GCQ = 118, 119, 120, 121, 122
ATV_AQ, ATV_CI, ATV_REV, ATV_GCQ = 9, 21, 22, 23
ATVS_CQ = (5, 2, 3, 1)
ESQUEMA, TABELA = "bc100ggcdf_base", "lml_area_densamente_edificada_a"
FOLHA_2530 = (-46.5, -20.0, -46.0, -19.5)
# As ADE da folha 2530 que o cenário usa (ids da base de dev, cópia da homologação).
CI_ALTERAR, CI_MOVER, CI_COPIAR, CI_APAGAR = 1004, 1024, 1040, 1186  # correção: CI_APAGAR é o conflito
AQ_DA_PESSOA1 = (1034, 1004)  # células dela na aquisição
AQ_CONCLUIDA = 994  # célula dela já concluída: não entra
AQ_DA_PESSOA2 = (1545, 1202)  # células de outra pessoa: não entram

AZUL, CINZA, VERDE, LARANJA, ROXO = "#1F5FA8", "#9AA0A6", "#2E7D32", "#E08A1E", "#7B1FA2"
SQL_ABERTAS = "('pendente', 'em_andamento')"


def _rect(geoms):
    from qgis.core import QgsRectangle

    r = QgsRectangle()
    r.setMinimal()
    for g in geoms:
        r.combineExtentWith(c._geom(g).boundingBox())
    return r


def _mapa(bat, nome, titulo, linhas, area, cargas, base=None):
    """Mapa da captura: a área do pacote, as cargas por grupo e a camada da base."""
    camadas, legenda = [], []
    if base is not None:
        camadas.append(base)
        legenda.append(("#D81B60", "ADE (camada da base)"))
    for rotulo, geoms, cor in cargas:
        if geoms:
            camadas.append(c.camada_memoria(rotulo, geoms, cor + "66", cor))
            legenda.append((cor, rotulo))
    if area is not None:
        camadas.append(c.camada_memoria("Área do pacote", [area], "#00000000", "#C45F06"))
        legenda.append(("#C45F06", "Área do pacote (cargas + 4 km)"))
    ext = _rect([area] if area is not None else [g for _r, gs, _c in cargas for g in gs])
    return c.render_mapa(bat.captura(nome), camadas, ext, titulo, linhas, legenda)


def _amostras_abertas(conta, atividades):
    """O que a regra do modo Avaliar diz que é a área (no banco): as cargas de CQ da pessoa com amostra, em passagens
    abertas, nas atividades; a forma do lote quando ele tem, senão a da carga."""
    return [
        r["wkb"]
        for r in c.consultar_admin(
            "SELECT DISTINCT ST_AsBinary(CASE WHEN l.geom IS NOT NULL THEN l.geom ELSE ct.geom END) AS wkb, "
            "le.id_lote FROM mapcartacomp.carga_trabalho ct JOIN mapcartacomp.cq_amostra a "
            "ON a.id_carga_trabalho = ct.id JOIN mapcartacomp.lote_etapa le ON le.id = ct.id_lote_etapa "
            "JOIN mapcartacomp.lote l ON l.id = le.id_lote "
            f"WHERE ct.responsavel = %s AND le.situacao IN {SQL_ABERTAS} AND ct.id_atividade = ANY(%s)",
            (conta, list(atividades)),
        )
    ]


def _pendentes_execucao(conta, atividades):
    """A regra do modo Executar no banco: as cargas pendentes da pessoa nas atividades, em passagens abertas, e as da
    folha que espera na fila dela (sem responsável ou dela)."""
    return [
        r["wkb"]
        for r in c.consultar_admin(
            "SELECT ST_AsBinary(ct.geom) AS wkb FROM mapcartacomp.carga_trabalho ct JOIN mapcartacomp.lote_etapa le "
            f"ON le.id = ct.id_lote_etapa WHERE ct.responsavel = %s AND NOT ct.concluido AND le.situacao IN "
            f"{SQL_ABERTAS} AND ct.id_atividade = ANY(%s) UNION ALL SELECT ST_AsBinary(ct.geom) "
            "FROM mapcartacomp.fila_folha f JOIN mapcartacomp.lote_etapa le ON le.id = f.id_lote_etapa "
            "JOIN mapcartacomp.carga_trabalho ct ON ct.id_lote_etapa = le.id WHERE f.responsavel = %s "
            f"AND f.atribuida_em IS NULL AND le.situacao IN {SQL_ABERTAS} AND ct.id_atividade = ANY(%s) "
            "AND NOT ct.concluido AND (ct.responsavel IS NULL OR ct.responsavel = %s)",
            (conta, list(atividades), conta, list(atividades), conta),
        )
    ]


def _abrir(p, atividade, modo="execucao"):
    r = p.entrar().sincronizar()
    assert r.get("estado") == "ok", r
    p.montar()
    ativa = p.modo_execucao(atividade) if modo == "execucao" else p.modo_avaliar(atividade)
    p.projeto_base([(ESQUEMA, TABELA)])
    return r, ativa


def _voltar(bat, p, A, M, prefixo):
    """Devolver sem alterações (Voltar ao banco)."""
    if p.base is None or not p.base.gpkg_ativo():
        return
    with bat.res.passo(A, M, f"{p.rotulo}: Devolver sem alterações (Voltar ao banco)") as r:
        s = p.devolver(prefixo, [c.DEVOLVER])
        assert not s.gpkg and p.camada(TABELA).providerType() == "postgres", s
        r["detalhe"] = f"mensagem: {s.mensagens[-1] if s.mensagens else '-'}"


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
    p3 = bat.pessoa(bat.avaliadores[0])  # o avaliador das quatro atividades
    p4 = bat.pessoa(bat.supervisores[0])  # outro avaliador (S inclui V); no fim, sem cargas, tenta o envio à GCQ
    lim = bat.limpeza([LOTE], tabelas_base=[(ESQUEMA, TABELA, "")])
    pend = c.migracoes_pendentes()
    res.add("-", "-", "migrações do Feixe no dev", c.OK if not pend else c.BLOQUEADO,
            "o dev tem todas as migrações de feixe/db/ccar" if not pend else
            f"bloqueado: o dev não tem {pend}; o pull do plugin deste branch falha sem elas")  # fmt: skip
    res.add("-", "-", "kit ccar no dev", c.OK if c.ccar_aplicado() else c.BLOQUEADO,
            "a view mapcartctrl.v_edgv_categoria_classe existe" if c.ccar_aplicado() else
            "bloqueado: ccar (a view não existe; as edições na base vão falhar)")  # fmt: skip
    try:
        _cq(bat, sup, p3, p4)
        _correcao(bat, sup, p1, p2)
        _revisao(bat, sup, p2)
        _aquisicao(bat, sup, lim, p1, p2)
        _envio_gcq(bat, sup, p4)
    except Exception as e:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        res.add("-", "-", "cenário interrompido", c.FALHA, f"{type(e).__name__}: {e}")
    finally:
        bat.encerrar()
    return res.linhas


# --- 1. CQ (5, 2, 3 e 1 juntas) --------------------------------------------------------------------------------------
def _cq(bat, sup, p3, p4):
    res = bat.res
    M = "amostra de CQ"
    with res.passo("5,2,3,1", M, "supervisor: passagem de CQ aberta (ou nova), amostras, atribuir ao avaliador") as r:
        aberta = sup.passagem_aberta(LOTE)
        como = ""
        if aberta and aberta["id_fluxo_etapa"] == ETAPA_CQ:
            le = aberta["id"]
            como = f"passagem de CQ {le} já aberta (da homologação)"
        else:
            antes = f"{aberta['etapa']} rev. {aberta['revisao']} ({aberta['situacao']})" if aberta else "nenhuma"
            fechada = sup.concluir_aberta(LOTE, "bateria: a aquisição da revisão seguinte espera o CQ")
            le = sup.nova_passagem(LOTE, ETAPA_CQ, "bateria: CQ da folha")
            como = (f"não havia passagem de CQ aberta (a do lote era {antes}, a {fechada}, encerrada pelo "
                    f"supervisor); nova passagem de CQ {le}")  # fmt: skip
        amostras = sup.amostras(le)
        prep = None
        if not amostras:
            prep = sup.preparar(le)
            amostras = sup.amostras(le)
        por = {a: [x for x in amostras if x["id_atividade"] == a] for a in ATVS_CQ}
        assert all(por[a] for a in ATVS_CQ), {a: len(v) for a, v in por.items()}
        da_outra = [por[a][0]["id"] for a in ATVS_CQ]
        do_avaliador = [x["id"] for a in ATVS_CQ for x in por[a][1:]]
        r3 = sup.atribuir(p3.conta, ids=do_avaliador)
        r4 = sup.atribuir(p4.conta, ids=da_outra)
        assert r3["atribuidas"] == len(do_avaliador) and r4["atribuidas"] == 4, (r3, r4)
        r["detalhe"] = (f"{como}; amostras por atividade {{{', '.join(f'{a}: {len(por[a])}' for a in ATVS_CQ)}}}"
                        f"{' (sorteadas por cargas.preparar)' if prep else ' (as que a passagem já tinha)'}; "
                        f"Pessoa 3: {len(do_avaliador)} amostras das 4 atividades; Pessoa 4 (outro avaliador): "
                        "1 de cada atividade")  # fmt: skip
    st = {"le": le}

    with res.passo("5,2,3,1", M, "Pessoa 3: sincroniza, avalia uma amostra e registra duas ocorrências") as r:
        from feixe.core.dados.local import cq as lcq

        _abrir(p3, ATVS_CQ[0], "cq")
        dela = [x for x in sup.amostras(le) if x["responsavel"] == p3.conta]
        a5 = next(x for x in dela if x["id_atividade"] == 5)
        a3 = next(x for x in dela if x["id_atividade"] == 3)
        with p3.ws.transacao() as ex:
            local = {x["id_carga_trabalho"]: x for x in lcq.amostras(ex, le)}
            assert a5["id"] in local and a3["id"] in local, sorted(local)
            lcq.avaliar(ex, local[a5["id"]]["id"], 0, "bateria: não conforme")
            o1 = lcq.registrar(ex, a5["x"], a5["y"], a5["id"], "bateria: ocorrência na amostra de 5")
            o2 = lcq.registrar(ex, a3["x"], a3["y"], a3["id"], "bateria: ocorrência na amostra de 3")
        sinc = p3.sincronizar()
        assert sinc.get("estado") == "ok", sinc
        no_banco = c.consultar_admin(
            "SELECT i.uuid::text AS uuid, i.elemento, i.responsavel FROM mapcartacomp.cq_inspecao i "
            "WHERE i.id_lote_etapa = %s",
            (le,),
        )
        uuids = {x["uuid"] for x in no_banco}
        assert {o1["ocorrencia"]["uuid"], o2["ocorrencia"]["uuid"]} <= uuids, no_banco
        assert all(x["responsavel"] == p3.conta for x in no_banco), "ocorrência com outro responsável"
        av = c.consultar_admin(
            "SELECT a.status, ct.concluido FROM mapcartacomp.cq_amostra a JOIN mapcartacomp.carga_trabalho ct "
            "ON ct.id = a.id_carga_trabalho WHERE ct.id = %s",
            (a5["id"],),
        )[0]
        assert av["status"] == 0 and av["concluido"], av
        st["avaliada"] = a5["id"]
        r["detalhe"] = (f"push ok; no banco: {len(no_banco)} ocorrências da passagem, com o login dela "
                        f"({sorted({x['elemento'] for x in no_banco})}); amostra de 5 avaliada não conforme e a "
                        "carga de CQ concluída pelo gatilho")  # fmt: skip
    if r["ok"] is not True:
        return st

    for i, atv in enumerate(ATVS_CQ):
        passo = f"Pessoa 3: Avaliar com {atv} ativa: área = a união das amostras dela nas 4 atividades de CQ do tema"
        with res.passo(atv, M, passo) as r:
            ativa = p3.modo_avaliar(atv)
            assert ativa and ativa.get("id_atividade") == atv, ativa
            s = p3.trabalhar_offline(f"{10 + i:02d}-pessoa3-avaliar-{atv}")
            assert s.gpkg, (s.mensagens, s.erro)
            amostras = sup.amostras(le)
            minhas = [x["wkb"] for x in amostras if x["responsavel"] == p3.conta]
            outra = [x["wkb"] for x in amostras if x["responsavel"] == p4.conta]
            esperada = c.area_esperada(_amostras_abertas(p3.conta, ATVS_CQ))
            ok_area, txt = c.mesma_area(s.area, esperada)
            assert [x.nome for x in s.camadas] == [TABELA], s.camadas
            rotulo = next((t for v in s.vistos for t in v["textos"] if "CQ ·" in t), "-")
            mapa = _mapa(bat, f"{10 + i:02d}-pessoa3-avaliar-{atv}-area.png",
                         f"ADE · CQ com {atv} ativa · modo Avaliar · Trabalhar offline",
                         [f"Pessoa 3: área = as amostras dela nas atividades 5, 2, 3 e 1 + 4 km ({txt}); "
                          f"folhas {s.folhas}", "Cinza: as amostras do outro avaliador (fora da área dela)."],
                         s.area, [("Amostras da Pessoa 3 (as 4 atividades)", minhas, AZUL),
                                  ("Amostras do outro avaliador", outra, CINZA)],
                         base=p3.camada(TABELA))  # fmt: skip
            r["captura"] = s.vistos[0]["captura"] if s.vistos else mapa
            assert ok_area, txt
            r["detalhe"] = (f"{len(minhas)} amostras dela nas 4 atividades (área {txt}; folhas {s.folhas}); as "
                            f"{len(outra)} do outro avaliador não entram na conta da área; diálogo: {rotulo}"
                            + ("; a amostra já avaliada (5) entra: o modo Avaliar não exclui as avaliadas"
                               if i == 0 else "") + f"; mapa {os.path.basename(mapa)}")  # fmt: skip
        _voltar(bat, p3, atv, M, f"{10 + i:02d}b-pessoa3-voltar-{atv}")

    with res.passo(5, M, "Pessoa 4 (perfil S, outro avaliador): Avaliar com 5 ativa: área = as amostras dela") as r:
        _abrir(p4, 5, "cq")
        papeis = p4.eu().get("papeis")
        s = p4.trabalhar_offline("14-pessoa4-avaliar-5")
        assert s.gpkg, (s.mensagens, s.erro)
        esperada = c.area_esperada(_amostras_abertas(p4.conta, ATVS_CQ))
        ok_area, txt = c.mesma_area(s.area, esperada)
        assert ok_area, txt
        r["captura"] = s.vistos[0]["captura"] if s.vistos else None
        r["detalhe"] = f"papéis {papeis}; folhas {s.folhas}; área {txt}"
    _voltar(bat, p4, 5, M, "14b-pessoa4-voltar")
    return st


# --- 2. correção de inspeção (21, folha inteira) ---------------------------------------------------------------------
def _correcao(bat, sup, p1, p2):
    res = bat.res
    A, M = ATV_CI, "manual (folha inteira)"
    with res.passo(A, M, "supervisor: conclui o CQ, abre a correção: carga da folha gerada pelas ocorrências") as r:
        cq_le = sup.concluir_aberta(LOTE, "bateria: CQ terminado")
        a_tratar = c.consultar_admin(
            "SELECT count(*) AS n FROM mapcartacomp.cq_inspecao WHERE id_lote = %s AND NOT tratado", (LOTE,)
        )[0]["n"]
        le = sup.nova_passagem(LOTE, ETAPA_CI, "bateria: correção de inspeção")
        prep = sup.preparar(le)
        cargas = sup.cargas(le)
        assert a_tratar and len(cargas) == 1 and cargas[0]["id_atividade"] == ATV_CI, (a_tratar, prep, cargas)
        d = sup.atribuir(p1.conta, lote_etapas=[le])
        assert d["atribuidas"] == 1, d
        r["detalhe"] = (f"CQ {cq_le} concluído; {a_tratar} ocorrências não tratadas na folha; preparar gerou "
                        f"{prep['geradas']}; carga da folha atribuída à Pessoa 1")  # fmt: skip
    st = {"le": le}

    estilo_antes = None
    with res.passo(A, M, "Pessoa 1: Trabalhar offline na correção: área = a folha inteira") as r:
        _abrir(p1, ATV_CI)
        estilo_antes = c.assinatura_estilo(p1.camada(TABELA))
        s = p1.trabalhar_offline("20-pessoa1-correcao-levar")
        assert s.gpkg, (s.mensagens, s.erro)
        from qgis.core import QgsGeometry, QgsRectangle

        folha = QgsGeometry.fromRect(QgsRectangle(*FOLHA_2530))
        assert s.area.contains(folha), "a área não cobre a folha"
        chaves = c.chaves_na_camada(p1.camada(TABELA))
        no_banco = [x["id"] for x in c.linhas_base(ESQUEMA, TABELA)]
        assert chaves == sorted(no_banco), (chaves, no_banco)
        mapa = _mapa(bat, "21-pessoa1-correcao-area.png", "ADE · correção de inspeção (21) · Trabalhar offline",
                     [f"Pessoa 1: área = a folha 2530 inteira + 4 km; {len(chaves)} ADE no pacote; folhas {s.folhas}"],
                     s.area, [("Carga da folha (Pessoa 1)", [x["wkb"] for x in sup.cargas(le)], AZUL)],
                     base=p1.camada(TABELA))  # fmt: skip
        r["captura"] = s.vistos[0]["captura"] if s.vistos else mapa
        r["detalhe"] = f"folhas {s.folhas}; {len(chaves)} feições (todas as da folha); mapa {os.path.basename(mapa)}"
    if p1.base is None or not p1.base.gpkg_ativo():
        return st

    antes_base = {x["id"]: x for x in c.linhas_base(ESQUEMA, TABELA)}
    with res.passo(A, M, "edições no pacote: alterar, mover, criar, copiar e colar (mesma camada), apagar") as r:
        from qgis.core import QgsGeometry

        nova = QgsGeometry.fromWkt(
            "POLYGON((-46.305 -19.805, -46.300 -19.805, -46.300 -19.800, -46.305 -19.800, -46.305 -19.805))"
        )
        feito = c.editar(p1.camada(TABELA), alterar={CI_ALTERAR: {"tx_comentario_producao": "bateria: corrigida"}},
                         mover={CI_MOVER: (0.001, 0.001)},
                         criar=[({"tx_comentario_producao": "bateria: nova"}, nova)],
                         copiar=[(CI_COPIAR, -0.01, 0.0)], apagar=[CI_APAGAR])  # fmt: skip
        n = p1.alteracoes()
        assert n == 5, n
        r["detalhe"] = (f"{feito}; o Feixe conta {n} alterações (a camada {TABELA} é a única das atividades de ADE: "
                        "copiar e colar dentro dela)")  # fmt: skip

    with res.passo(A, M, "conflito apagou-vs-alterou: a Pessoa 2 altera no banco a ADE que a Pessoa 1 apagou") as r:
        with p2.tx() as ex:
            ex.executar(
                f"UPDATE {ESQUEMA}.{TABELA} SET tx_comentario_producao = %s WHERE id = %s",
                ("bateria: alterada por outra pessoa", CI_APAGAR),
            )
        quem = c.linhas_base(ESQUEMA, TABELA, "id = %s", (CI_APAGAR,))[0]["id_usuario"]
        assert quem == p2.cod_usuario, quem
        r["detalhe"] = "a Pessoa 2 alterou a feição no banco com o login dela (id_usuario = o da Pessoa 2)"

    with res.passo(A, M, "Devolver: o conflito pede escolha; com a versão dela, apaga e grava o resto") as r:
        p1.verificar_fundo()
        s = p1.devolver("22-pessoa1-correcao-devolver", [c.ESCOLHER, c.DEVOLVER], escolher=[{0: "minha"}])
        vistos = [v["dialogo"] for v in s.vistos]
        r["captura"] = next((v["captura"] for v in s.vistos if v["dialogo"] == "escolher"), None)
        if s.gpkg:
            frases = p1.recusas("22c-pessoa1-recusas")
            raise AssertionError(f"não devolveu (diálogos {vistos}; {s.perguntas}); recusas: {frases}")
        assert vistos[:3] == ["devolver", "escolher", "devolver"], vistos
        conflito = " / ".join(t for t in s.vistos[0]["textos"] if "outra pessoa" in t.lower())
        lyr = p1.camada(TABELA)
        assert lyr.providerType() == "postgres", lyr.providerType()
        assert c.assinatura_estilo(lyr) == estilo_antes, "o estilo da camada mudou"
        depois = {x["id"]: x for x in c.linhas_base(ESQUEMA, TABELA)}
        novas = [x for k, x in depois.items() if k not in antes_base]
        assert CI_APAGAR not in depois, "a apagada (com conflito, versão dela) continua no banco"
        assert depois[CI_ALTERAR]["tx_comentario_producao"] == "bateria: corrigida", depois[CI_ALTERAR]
        assert abs(depois[CI_MOVER]["_x"] - antes_base[CI_MOVER]["_x"] - 0.001) < 1e-6
        assert len(novas) == 2, novas
        quem = {k: depois[k]["id_usuario"] for k in [CI_ALTERAR, CI_MOVER] + [x["id"] for x in novas]}
        assert set(quem.values()) == {p1.cod_usuario}, quem
        logs = c.sync_log_local(p1)
        assert logs and logs[-1]["tabela"] == f"base:{ESQUEMA}.{TABELA}", logs
        mapa = _mapa(bat, "23-pessoa1-correcao-devolvido.png", "ADE · correção de inspeção (21) · depois do Devolver",
                     ["As camadas voltaram a ler o banco, com o estilo de antes; id_usuario = o da Pessoa 1.",
                      f"No banco: {CI_ALTERAR} alterada, {CI_MOVER} movida, {CI_APAGAR} apagada (conflito, versão "
                      f"dela), {len(novas)} novas (uma criada, uma colada)."],
                     None, [("Carga da folha", [x["wkb"] for x in sup.cargas(st["le"])], AZUL)], base=lyr)  # fmt: skip
        r["detalhe"] = (f"diálogos {vistos}; conflito: {conflito or '-'}; mensagem: "
                        f"{s.mensagens[-1] if s.mensagens else '-'}; id_usuario = o da Pessoa 1; sync_log do "
                        f"workspace (D-220): {logs[-1]['detalhe']}; mapa {os.path.basename(mapa)}")  # fmt: skip
    return st


# --- 3. correção topológica / revisão (22, manual) -------------------------------------------------------------------
def _revisao(bat, sup, p2):
    res = bat.res
    A, M = ATV_REV, "manual (folha inteira)"
    with res.passo(A, M, "supervisor: abre a etapa 121 e insere a carga manual da folha, para a Pessoa 2") as r:
        sup.concluir_aberta(LOTE, "bateria: correção de inspeção feita")
        le = sup.nova_passagem(LOTE, ETAPA_REV, "bateria: correção topológica")
        prep = sup.preparar(le)
        assert not sup.cargas(le), "o Feixe gerou cargas da etapa manual"
        sup.carga_manual(le, ATV_REV)
        d = sup.atribuir(p2.conta, lote_etapas=[le])
        assert d["atribuidas"] == 1, d
        r["detalhe"] = f"o Feixe não gera ({[a['aviso'] for a in prep.get('avisos') or []]}); carga inserida à mão"
    with res.passo(A, M, "Pessoa 2: Trabalhar offline: área = a folha inteira") as r:
        _abrir(p2, ATV_REV)
        s = p2.trabalhar_offline("30-pessoa2-revisao-levar")
        assert s.gpkg, (s.mensagens, s.erro)
        from qgis.core import QgsGeometry, QgsRectangle

        assert s.area.contains(QgsGeometry.fromRect(QgsRectangle(*FOLHA_2530))), "a área não cobre a folha"
        chaves = c.chaves_na_camada(p2.camada(TABELA))
        no_banco = [x["id"] for x in c.linhas_base(ESQUEMA, TABELA)]
        assert chaves == sorted(no_banco), (chaves, no_banco)
        outras = [x for x in s.folhas or [] if not str(x).startswith("2530")]
        mapa = _mapa(bat, "31-pessoa2-revisao-area.png", "ADE · correção topológica (22) · Trabalhar offline",
                     [f"Pessoa 2: área = a folha 2530 inteira + 4 km; {len(chaves)} ADE no pacote; folhas {s.folhas}"],
                     s.area, [("Carga manual da folha (Pessoa 2)", [x["wkb"] for x in sup.cargas(le)], AZUL)],
                     base=p2.camada(TABELA))  # fmt: skip
        r["captura"] = s.vistos[0]["captura"] if s.vistos else mapa
        r["detalhe"] = (f"folhas {s.folhas}{' (outras folhas dela também)' if outras else ''}; {len(chaves)} "
                        f"feições; mapa {os.path.basename(mapa)}")  # fmt: skip
    _voltar(bat, p2, A, M, "32-pessoa2-voltar")


# --- 4. nova passagem de aquisição pela grade (9) --------------------------------------------------------------------
def _aquisicao(bat, sup, lim, p1, p2):
    res = bat.res
    A, M = ATV_AQ, "grade"
    with res.passo(A, M, "supervisor: nova passagem de aquisição, cargas da grade, atribuir") as r:
        sup.concluir_aberta(LOTE, "bateria: correção topológica feita")
        rep = c.consultar_admin(f"SELECT repetivel FROM {c.S}.fluxo_etapa WHERE id = %s", (ETAPA_AQ,))[0]["repetivel"]
        if not rep:
            sup.repetivel(lim, ETAPA_AQ)
        le = sup.nova_passagem(LOTE, ETAPA_AQ, "bateria: nova passagem da aquisição")
        prep = sup.preparar(le)
        cargas = sup.cargas(le)
        dono = sup.cargas_com_feicoes(le, ESQUEMA, TABELA, list(AQ_DA_PESSOA1 + AQ_DA_PESSOA2 + (AQ_CONCLUIDA,)))
        ids1 = sorted({dono[i] for i in AQ_DA_PESSOA1 + (AQ_CONCLUIDA,)})
        ids2 = sorted({dono[i] for i in AQ_DA_PESSOA2})
        r1 = sup.atribuir(p1.conta, ids=ids1)
        r2 = sup.atribuir(p2.conta, ids=ids2)
        sup.concluir_cargas([dono[AQ_CONCLUIDA]])
        assert len(cargas) > 100 and r1["atribuidas"] == 3 and r2["atribuidas"] == 2, (len(cargas), r1, r2)
        assert not r1["repetidas"] and not r2["repetidas"], (r1, r2)
        r["detalhe"] = (f"etapa 118 {'já era repetível' if rep else 'marcada repetível (a limpeza desmarca)'}; "
                        f"{len(cargas)} cargas da grade ({prep['geradas']}); Pessoa 1: 3 células (1 concluída), "
                        "Pessoa 2: 2")  # fmt: skip
    st = {"le": le}

    with res.passo(A, M, "Pessoa 1: Trabalhar offline: área = as células pendentes dela, sem a concluída nem as da "
                         "Pessoa 2") as r:  # fmt: skip
        _abrir(p1, ATV_AQ)
        estilo_antes = c.assinatura_estilo(p1.camada(TABELA))
        s = p1.trabalhar_offline("40-pessoa1-aquisicao-levar")
        assert s.gpkg, (s.mensagens, s.erro)
        cargas = sup.cargas(le)
        minhas = [x["wkb"] for x in cargas if x["responsavel"] == p1.conta and not x["concluido"]]
        concl = [x["wkb"] for x in cargas if x["concluido"]]
        dela2 = [x["wkb"] for x in cargas if x["responsavel"] == p2.conta]
        regra = _pendentes_execucao(p1.conta, [ATV_AQ])
        ok_area, txt = c.mesma_area(s.area, c.area_esperada(minhas))
        ok_regra, txt_regra = c.mesma_area(s.area, c.area_esperada(regra))
        chaves = c.chaves_na_camada(p1.camada(TABELA))
        mapa = _mapa(bat, "41-pessoa1-aquisicao-area.png", "ADE · aquisição pela grade (9) · Trabalhar offline",
                     [f"Pessoa 1: área = as {len(minhas)} células pendentes dela + 4 km ({txt}); folhas {s.folhas}",
                      "Fora: a célula concluída (verde) e as da Pessoa 2 (cinza)."],
                     s.area, [("Cargas da Pessoa 1", minhas, AZUL), ("Concluída (Pessoa 1)", concl, VERDE),
                              ("Cargas da Pessoa 2", dela2, CINZA)],
                     base=p1.camada(TABELA))  # fmt: skip
        r["captura"] = s.vistos[0]["captura"] if s.vistos else mapa
        assert ok_area or ok_regra, f"{txt}; pela regra no banco: {txt_regra}"
        assert AQ_DA_PESSOA1[0] in chaves, chaves
        r["detalhe"] = (f"área {txt} (pela regra no banco, com o que ela tem em outras folhas: {txt_regra}); "
                        f"feições {chaves}; folhas {s.folhas}; mapa {os.path.basename(mapa)}")  # fmt: skip
    if p1.base is None or not p1.base.gpkg_ativo():
        return st

    with res.passo(A, M, "Pessoa 1: altera uma ADE e devolve: id_usuario dela, estilo de volta") as r:
        c.editar(p1.camada(TABELA), alterar={AQ_DA_PESSOA1[0]: {"tx_comentario_producao": "bateria: aquisição"}})
        p1.verificar_fundo()
        s = p1.devolver("42-pessoa1-aquisicao-devolver", [c.DEVOLVER])
        r["captura"] = s.vistos[0]["captura"] if s.vistos else None
        if s.gpkg:
            raise AssertionError(f"não devolveu ({s.perguntas}); recusas: {p1.recusas('42c-pessoa1-recusas')}")
        lyr = p1.camada(TABELA)
        assert lyr.providerType() == "postgres" and c.assinatura_estilo(lyr) == estilo_antes
        linha = c.linhas_base(ESQUEMA, TABELA, "id = %s", (AQ_DA_PESSOA1[0],))[0]
        assert linha["tx_comentario_producao"] == "bateria: aquisição" and linha["id_usuario"] == p1.cod_usuario
        r["detalhe"] = f"mensagem: {s.mensagens[-1] if s.mensagens else '-'}; id_usuario = o da Pessoa 1"
    return st


# --- 5. envio à GCQ (23, nenhuma) ------------------------------------------------------------------------------------
def _envio_gcq(bat, sup, p4):
    """Quem tenta trabalhar offline no envio à GCQ: a Pessoa 4, sem carga nenhuma (as amostras dela são de um CQ já
    encerrado)."""
    res = bat.res
    A, M = ATV_GCQ, "nenhuma (envio à GCQ)"
    with res.passo(A, M, "supervisor: abre o envio à GCQ (começa já, sem cargas)") as r:
        sup.concluir_aberta(LOTE, "bateria: aquisição feita")
        le = sup.nova_passagem(LOTE, ETAPA_GCQ, "bateria: envio à GCQ")
        prep = sup.preparar(le)
        assert not sup.cargas(le), "o envio à GCQ gerou cargas"
        assert not sup.pendentes(p4.conta), sup.pendentes(p4.conta)
        r["detalhe"] = f"preparar: iniciadas {prep.get('iniciadas')}, avisos {prep.get('avisos')}"
    s = None
    with res.passo(A, M, "Trabalhar offline: nada é levado") as r:
        _abrir(p4, None)
        s = p4.trabalhar_offline("50-pessoa4-envio-gcq")
        assert not s.gpkg and not s.vistos, (s.gpkg, s.vistos)
        assert p4.camada(TABELA).providerType() == "postgres"
        r["captura"] = c.capturar_mensagem(s.mensagens[-1] if s.mensagens else "(sem mensagem)",
                                           bat.captura("50-pessoa4-envio-gcq-mensagem.png"), 1, bat.anon)  # fmt: skip
        r["detalhe"] = f"mensagem: {s.mensagens[-1] if s.mensagens else '(nenhuma)'}"
    if r["ok"] is not True:
        return
    # A atividade "nenhuma" não tem cargas e nunca aparece no botão da atividade: a mensagem certa é dizer que não há
    # folhas na fila e o que esperar do supervisor.
    msg = (s.mensagens[-1] if s and s.mensagens else "").lower()
    clara = "não há folhas na sua fila" in msg and "supervisor" in msg
    res.add(A, M, "a mensagem diz que não há folhas na fila e o que esperar", c.OK if clara else c.FALHA,
            f"mensagem: {s.mensagens[-1] if s and s.mensagens else '(nenhuma)'}")  # fmt: skip


if __name__ == "__main__":
    linhas = rodar()
    falhas = [x for x in linhas if x["ok"] is False]
    print(f"\n{len(linhas)} passos; {len(falhas)} falhas")
    c.encerrar_qgis(1 if falhas else 0)
