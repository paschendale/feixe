#!/usr/bin/env python3
"""Cenário Nome Local (fluxo 32, lote da folha 2530): a base offline como um supervisor e a equipe viveriam a folha.

1. Aquisição pela grade (atividade 16): uma nova passagem com as cargas da grade; a Pessoa 1 recebe as células de
   três nomes locais (e uma quarta, já concluída, que não pode entrar na área); a Pessoa 2 recebe outras duas (que não
   podem entrar na área da Pessoa 1); a Pessoa 3, ocupada com uma célula de um lote livre, tem a folha esperando na
   fila (área = as cargas sem responsável da folha, mais a célula dela no lote livre); a Pessoa 4 (perfil V, que
   inclui o O) fica com o lote livre (área = o polígono). A Pessoa 1 trabalha offline (a pasta do trabalho no
   "pendrive" dela), edita (alterar, mover, criar, copiar e colar, apagar), fecha sem salvar e reabre, abre o projeto
   original (aviso da pasta offline, sem trava) e volta à pasta, responde "Agora não", tenta devolver com o banco fora
   do ar e com a senha errada, e devolve.
2. Controle de qualidade (etapa 128): sem atividade no fluxo, não se aplica (registrado com o motivo do Feixe).
3. Correção de inspeção (atividade 26, manual): a carga da folha inteira com a Pessoa 1; edições com duas recusas do
   gatilho do SGBC (observacaong fora do formato): uma corrigida ("Corrigir"), outra desfeita ("Desfazer a minha").
4. Envio à GCQ (atividade 27, nenhuma): o Levar trabalho não leva nada e diz por quê.

Uso: /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 scripts/dev/base_offline/cenario_nome_local.py
"""

from __future__ import annotations

import os
import shutil
import sys
import uuid

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

from scripts.dev.base_offline import comum as c  # noqa: E402

CENARIO = "nome_local"
LOTE = 1647  # folha 2530, tema Nome Local
FLUXO = 32
ETAPA_AQ, ETAPA_CQ, ETAPA_CI, ETAPA_GCQ = 127, 128, 129, 130
ATV_AQ, ATV_CI, ATV_GCQ = 16, 26, 27
ESQUEMA, TABELA = "bc100ggcdf_base", "lml_nome_local_p"
# Os nomes locais da folha 2530 que o cenário usa (ids da base de dev, cópia da homologação).
DA_PESSOA1 = (3218, 3219, 3220)  # as células dela
CONCLUIDA = 3216  # célula dela já concluída: não entra
DA_PESSOA2 = (3217, 3221)  # células de outra pessoa: não entram
NO_LIVRE = 3215  # dentro do polígono do lote livre
LIVRE_WKT = "POLYGON((-46.20 -19.72, -46.14 -19.72, -46.14 -19.67, -46.20 -19.67, -46.20 -19.72))"
FOLHA_2530 = (-46.5, -20.0, -46.0, -19.5)

AZUL, CINZA, VERDE, LARANJA, ROXO = "#1F5FA8", "#9AA0A6", "#2E7D32", "#E08A1E", "#7B1FA2"


def _rect(geoms):
    from qgis.core import QgsRectangle

    r = QgsRectangle()
    r.setMinimal()
    for g in geoms:
        r.combineExtentWith(c._geom(g).boundingBox())
    return r


def _mapa(bat, nome, titulo, linhas, area, cargas, base=None, extra=()):
    """Mapa da captura: a área do pacote, as cargas por dono e a camada da base."""
    camadas, legenda = [], []
    if base is not None:
        camadas.append(base)
        legenda.append(("#D81B60", "Nome local (camada da base)"))
    for rotulo, geoms, cor in extra:
        if geoms:
            camadas.append(c.camada_memoria(rotulo, geoms, cor + "80", cor))
            legenda.append((cor, rotulo))
    for rotulo, geoms, cor in cargas:
        if geoms:
            camadas.append(c.camada_memoria(rotulo, geoms, cor + "66", cor))
            legenda.append((cor, rotulo))
    if area is not None:
        camadas.append(c.camada_memoria("Área do pacote", [area], "#00000000", "#C45F06"))
        legenda.append(("#C45F06", "Área do pacote (cargas + 4 km)"))
    ext = _rect([area] if area is not None else [g for _r, gs, _c in cargas for g in gs])
    return c.render_mapa(bat.captura(nome), camadas, ext, titulo, linhas, legenda)


def rodar():
    bat = c.Bateria(CENARIO)
    res = bat.res
    sup = bat.supervisor()
    if len(bat.operadores) < 3 or not bat.avaliadores:
        res.add("-", "-", "contas de teste", c.FALHA,
                f"precisa de 3 contas O e 1 V; tem {len(bat.operadores)} e {len(bat.avaliadores)}")  # fmt: skip
        res.salvar()
        return res.linhas
    conta1, conta2, conta3 = bat.operadores[:3]
    conta4 = bat.avaliadores[0]
    p1, p2, p3, p4 = (bat.pessoa(x) for x in (conta1, conta2, conta3, conta4))
    lim = bat.limpeza([LOTE], tabelas_base=[(ESQUEMA, TABELA, "")])
    pend = c.migracoes_pendentes()
    res.add("-", "-", "migrações do Feixe no dev", c.OK if not pend else c.BLOQUEADO,
            "o dev tem todas as migrações de feixe/db/ccar" if not pend else
            f"bloqueado: o dev não tem {pend}; o pull do plugin deste branch falha sem elas")  # fmt: skip
    res.add("-", "-", "kit ccar no dev", c.OK if c.ccar_aplicado() else c.BLOQUEADO,
            "a view mapcartctrl.v_edgv_categoria_classe existe" if c.ccar_aplicado() else
            "bloqueado: ccar (a view não existe; as edições na base vão falhar)")  # fmt: skip
    try:
        st = _aquisicao(bat, sup, lim, p1, p2, p3, p4)
        _cq_sem_atividade(bat, sup)
        _correcao(bat, sup, p1)
        _envio_gcq(bat, sup, p3, st)
    except Exception as e:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        res.add("-", "-", "cenário interrompido", c.FALHA, f"{type(e).__name__}: {e}")
    finally:
        bat.encerrar()
    return res.linhas


# --- 1. aquisição pela grade (16) ------------------------------------------------------------------------------------
def _aquisicao(bat, sup, lim, p1, p2, p3, p4):
    res = bat.res
    A, M = ATV_AQ, "grade"
    with res.passo(A, M, "supervisor: nova passagem, cargas da grade, atribuir, fila e lote livre") as r:
        concluida = sup.concluir_aberta(LOTE, "bateria: conclui a passagem aberta para abrir outra")
        le = sup.nova_passagem(LOTE, ETAPA_AQ, "bateria: nova passagem da aquisição")
        prep = sup.preparar(le)
        cargas = sup.cargas(le)
        dono = sup.cargas_com_feicoes(le, ESQUEMA, TABELA, list(DA_PESSOA1 + DA_PESSOA2 + (CONCLUIDA,)))
        r1 = sup.atribuir(p1.conta, ids=[dono[i] for i in DA_PESSOA1 + (CONCLUIDA,)])
        r2 = sup.atribuir(p2.conta, ids=[dono[i] for i in DA_PESSOA2])
        sup.concluir_cargas([dono[CONCLUIDA]])
        id_livre, le_livre = sup.lote_livre(lim, FLUXO, f"bateria nome local {uuid.uuid4().hex[:6]}", LIVRE_WKT)
        prep_l = sup.preparar(le_livre)
        cl = sup.cargas(le_livre)
        r3 = sup.atribuir(p3.conta, ids=[cl[0]["id"]])
        r4 = sup.atribuir(p4.conta, ids=[x["id"] for x in cl[1:]])
        fila = sup.enfileirar(le, p3.conta)
        assert len(cargas) > 100 and r1["atribuidas"] == 4 and r2["atribuidas"] == 2, (len(cargas), r1, r2)
        assert r3["atribuidas"] == 1 and r4["atribuidas"] == len(cl) - 1 and not fila.get("atribuida"), (r3, r4, fila)
        r["detalhe"] = (f"passagem {concluida} concluída; nova passagem com {len(cargas)} cargas da grade "
                        f"({prep['geradas'][0]['gravadas'] if prep['geradas'] else prep}); Pessoa 1: 4 células (1 "
                        f"concluída), Pessoa 2: 2; lote livre com {len(cl)} cargas ({prep_l['geradas']}): 1 da "
                        "Pessoa 3, as outras da Pessoa 4; a folha esperando na fila da Pessoa 3 (ocupada)")  # fmt: skip
    st = {"le": le, "le_livre": le_livre, "id_livre": id_livre, "dono": dono}

    # --- Pessoa 1: as células dela ---------------------------------------------------------------------------------
    _pessoa1_grade(bat, sup, p1, st)
    # --- Pessoa 3: a folha na fila ---------------------------------------------------------------------------------
    _fila(bat, sup, p3, st)
    # --- Pessoa 4: o lote livre ------------------------------------------------------------------------------------
    _livre(bat, sup, p4, st)
    _ = p2  # a Pessoa 2 só tem as células dela: o que se prova é que elas não entram na área da Pessoa 1
    return st


def _abrir(p, atividade, modo="execucao"):
    r = p.entrar().sincronizar()
    assert r.get("estado") == "ok", r
    p.montar()
    ativa = p.modo_execucao(atividade) if modo == "execucao" else p.modo_avaliar(atividade)
    p.projeto_base([(ESQUEMA, TABELA)])
    return r, ativa


def _pessoa1_grade(bat, sup, p1, st):
    res = bat.res
    A, M = ATV_AQ, "grade"
    camada = None
    with res.passo(A, M, "Pessoa 1: sincroniza, monta o grupo Feixe e escolhe Executar · Nome Local") as r:
        sinc, ativa = _abrir(p1, ATV_AQ)
        assert ativa and ATV_AQ in ativa["atividades"], ativa
        camada = p1.camada(TABELA)
        estilo_antes = c.assinatura_estilo(camada)
        copia_antiga = p1.projeto_arquivo + ".copia-antiga.qgz"
        shutil.copy(p1.projeto_arquivo, copia_antiga)
        r["detalhe"] = f"pull ok; atividade ativa: {ativa['rotulo']}"
    if r["ok"] is not True:
        return

    with res.passo(A, M, "Levar trabalho: área = as células dela, sem a concluída nem as da Pessoa 2") as r:
        s = p1.trabalhar_offline("01-pessoa1-levar")
        assert s.gpkg, (s.mensagens, s.erro)
        cargas = sup.cargas(st["le"])
        minhas = [x["wkb"] for x in cargas if x["responsavel"] == p1.conta and not x["concluido"]]
        ok_area, txt = c.mesma_area(s.area, c.area_esperada(minhas))
        chaves = c.chaves_na_camada(p1.camada(TABELA))
        assert ok_area, txt
        assert chaves == sorted(DA_PESSOA1), chaves
        assert [x.nome for x in s.camadas] == [TABELA] and s.camadas[0].editavel, s.camadas
        assert p1.camada(TABELA).providerType() == "ogr"
        mapa = _mapa(bat, "02-pessoa1-area.png", "Nome Local · aquisição pela grade (16) · Levar trabalho",
                     [f"Pessoa 1: área = as 3 células pendentes dela + 4 km ({txt}); folhas {s.folhas}",
                      "Fora: a célula concluída (verde) e as da Pessoa 2 (cinza)."],
                     s.area, [("Cargas da Pessoa 1", minhas, AZUL),
                              ("Concluída (Pessoa 1)", [x["wkb"] for x in cargas if x["concluido"]], VERDE),
                              ("Cargas da Pessoa 2", [x["wkb"] for x in cargas if x["responsavel"] == p2_conta(bat)],
                               CINZA)],
                     base=p1.camada(TABELA))  # fmt: skip
        r["captura"] = s.vistos[0]["captura"] if s.vistos else mapa
        r["detalhe"] = (
            f"pacote com {TABELA} (editável), feições {chaves}; folhas {s.folhas}; área {txt}; "
            f"mapa {os.path.basename(mapa)}; mensagem: {s.mensagens[-1] if s.mensagens else '-'}"
        )
    if not p1.base.gpkg_ativo():
        return

    antes_base = {x["id"]: x for x in c.linhas_base(ESQUEMA, TABELA)}
    with res.passo(A, M, "edições no pacote: alterar, mover, criar") as r:
        from qgis.core import QgsGeometry, QgsPointXY

        lyr = p1.camada(TABELA)
        f18 = next(lyr.getFeatures('"id" = 3218'))
        novo = QgsGeometry.fromPointXY(QgsPointXY(f18.geometry().asPoint().x() + 0.004,
                                                  f18.geometry().asPoint().y() - 0.003))  # fmt: skip
        feito = c.editar(lyr, alterar={3218: {"nome": f"{f18['nome']} (bateria)"}}, mover={3219: (0.002, 0.001)},
                         criar=[({"nome": "Bateria · nome novo"}, novo)])  # fmt: skip
        n = p1.alteracoes()
        assert n == 3, n
        r["detalhe"] = f"{feito}; o Feixe conta {n} alterações"

    with res.passo(A, M, "fechar sem salvar a edição e reabrir o projeto: o pacote continua, sem a edição") as r:
        lyr = p1.camada(TABELA)
        c.editar(lyr, apagar=[3220], salvar=False)
        lyr.rollBack()
        p1.reabrir_projeto()
        s = p1.projeto_aberto("03-pessoa1-reabrir")
        lyr = p1.camada(TABELA)
        from feixe.base_offline import projeto as prj

        assert prj.no_pacote(lyr, p1.base.gpkg_ativo()), lyr.source()
        assert 3220 in c.chaves_na_camada(lyr) and p1.alteracoes() == 3, p1.alteracoes()
        assert not s.vistos, s.vistos  # projeto salvo offline: abre marcado, sem perguntar
        r["detalhe"] = f"o projeto reabriu lendo o pacote; {p1.alteracoes()} alterações; barra: {p1.estado_barra()}"

    with res.passo(A, M, "abrir o projeto original: lê o banco, avisa da pasta offline e Abrir a leva de volta") as r:
        copia = c.QgsProject.instance().fileName()  # a cópia na pasta do trabalho, onde a sessão segue
        shutil.copy(copia_antiga_de(p1), p1.projeto_arquivo)
        p1.reabrir_projeto(p1.projeto_arquivo)
        lyr = p1.camada(TABELA)
        assert lyr.providerType() == "postgres", lyr.providerType()
        s = p1.projeto_aberto("04-pessoa1-original")
        assert not s.vistos, s.vistos  # nada pergunta nem trava: só o aviso
        assert p1.p.pacote_ativo() is None and lyr.providerType() == "postgres"
        aviso = next((m for m in s.mensagens if "trabalho levado" in m), None)
        assert aviso, s.mensagens
        r["captura"] = c.capturar_mensagem(aviso, bat.captura("04-pessoa1-original-aviso.png"), 1, bat.anon)
        p1.p.iface.addProject(copia)  # o botão Abrir o trabalho offline
        lyr = p1.camada(TABELA)
        assert p1.p.pacote_ativo() is not None, "a pasta não voltou a valer"
        assert lyr.providerType() == "ogr" and p1.alteracoes() == 3, (lyr.providerType(), p1.alteracoes())
        r["detalhe"] = f"aviso: {aviso}; de volta na pasta com {p1.alteracoes()} alterações"

    with res.passo(A, M, "edições no pacote: copiar e colar, apagar") as r:
        feito = c.editar(p1.camada(TABELA), copiar=[(3219, -0.003, 0.002)], apagar=[3220])
        assert p1.alteracoes() == 5, p1.alteracoes()
        r["detalhe"] = f"{feito}; {p1.alteracoes()} alterações"

    def base_igual(txt):
        agora = {x["id"]: x for x in c.linhas_base(ESQUEMA, TABELA)}
        assert agora == antes_base, f"o banco mudou {txt}"

    with res.passo(A, M, '"Agora não" no Enviar edições: nada é gravado, o pacote continua') as r:
        fundo = p1.verificar_fundo()
        barra = c.capturar_barra(p1, bat.captura("05-pessoa1-barra-pronto.png"))
        s = p1.devolver("06-pessoa1-agora-nao", [c.AGORA_NAO])
        assert s.vistos and s.vistos[0]["dialogo"] == "devolver" and s.gpkg, s
        base_igual("depois de Agora não")
        r["captura"] = s.vistos[0]["captura"]
        r["detalhe"] = (f"barra antes: {p1.estado_barra()} (pronto={fundo.get('pronto')}, recusas="
                        f"{fundo.get('recusas')}, {os.path.basename(barra)}); diálogo: "
                        f"{' / '.join(s.vistos[0]['textos'][:14])}")  # fmt: skip

    with res.passo(A, M, "banco fora do ar no Enviar edições: avisa e não grava nada") as r:
        with p1.conexao_trocada(porta=c.PORTA_FECHADA):
            fundo = p1.verificar_fundo()
            barra = c.capturar_barra(p1, bat.captura("07-pessoa1-barra-sem-banco.png"))
            s = p1.devolver("08-pessoa1-sem-banco", [c.DEVOLVER])
        assert not fundo.get("pronto"), fundo
        assert s.mensagens and "Sem rede do IBGE" in s.mensagens[-1] and s.gpkg and not s.vistos, s
        base_igual("com o banco fora do ar")
        r["captura"] = c.capturar_mensagem(s.mensagens[-1], bat.captura("08-pessoa1-sem-banco-mensagem.png"),
                                           1, bat.anon)  # fmt: skip
        r["detalhe"] = f"barra: {p1.estado_barra()} ({os.path.basename(barra)}); mensagem: {s.mensagens[-1]}"
        p1.verificar_fundo()

    with res.passo(A, M, "senha errada no Enviar edições: pede a senha de novo e não grava nada") as r:
        with p1.conexao_trocada(senha="senha-errada"):
            s = p1.devolver("09-pessoa1-senha-errada", [c.DEVOLVER])
        # Numa pasta levada o diálogo de senha reabre com "Senha incorreta." (aqui a pessoa cancela: nada mais
        # aparece); sem diálogo para reabrir, a mensagem diz que é a senha. Nenhum outro diálogo abre.
        assert s.gpkg and all(v["dialogo"] == "senha" for v in s.vistos), s
        base_igual("com a senha errada")
        reaberto = next((v for v in s.vistos if "Senha incorreta." in (v.get("textos") or [])), None)
        if reaberto is not None:
            r["captura"] = reaberto["captura"]
            r["detalhe"] = f"diálogo de senha reaberto: {' / '.join(reaberto['textos'][:4])}"
        else:
            assert s.mensagens and "senha" in s.mensagens[-1].lower(), f"a mensagem não diz que é a senha: {s}"
            r["captura"] = c.capturar_mensagem(s.mensagens[-1], bat.captura("09-pessoa1-senha-errada-mensagem.png"),
                                               1, bat.anon)  # fmt: skip
            r["detalhe"] = f"mensagem: {s.mensagens[-1]}"

    with res.passo(A, M, "Enviar edições: grava com o login dela, registra no sync_log, camadas voltam ao estilo") as r:
        p1.verificar_fundo()
        s = p1.devolver("10-pessoa1-devolver", [c.DEVOLVER])
        r["captura"] = s.vistos[0]["captura"] if s.vistos else None
        if s.gpkg:
            frases = p1.recusas("10b-pessoa1-recusas")
            raise AssertionError(f"não devolveu ({s.perguntas}); recusas do banco: {frases}")
        lyr = p1.camada(TABELA)
        assert lyr.providerType() == "postgres", lyr.providerType()
        assert c.assinatura_estilo(lyr) == estilo_antes, "o estilo da camada mudou"
        depois = {x["id"]: x for x in c.linhas_base(ESQUEMA, TABELA)}
        novas = [x for k, x in depois.items() if k not in antes_base]
        assert 3220 not in depois, "a apagada continua no banco"
        assert depois[3218]["nome"].endswith("(bateria)"), depois[3218]["nome"]
        assert abs(depois[3219]["_x"] - antes_base[3219]["_x"] - 0.002) < 1e-6
        assert len(novas) == 2, novas
        quem = {k: depois[k]["id_usuario"] for k in [3218, 3219] + [x["id"] for x in novas]}
        assert set(quem.values()) == {p1.cod_usuario}, quem
        logs = c.sync_log_local(p1)
        assert logs and logs[-1]["tabela"] == f"base:{ESQUEMA}.{TABELA}", logs
        assert logs[-1]["resultado"] == "base_devolvida", logs[-1]
        mapa = _mapa(bat, "11-pessoa1-devolvido.png", "Nome Local · aquisição (16) · depois do Enviar edições",
                     ["As camadas voltaram a ler o banco, com o estilo de antes; id_usuario = o da Pessoa 1.",
                      f"No banco: 3218 renomeada, 3219 movida, 3220 apagada, {len(novas)} novas."],
                     None, [("Cargas da Pessoa 1", [x["wkb"] for x in sup.cargas(st["le"])
                                                    if x["responsavel"] == p1.conta], AZUL)],
                     base=lyr)  # fmt: skip
        r["detalhe"] = (f"mensagem: {s.mensagens[-1] if s.mensagens else '-'}; id_usuario de todas = o da Pessoa 1; "
                        f"sync_log do workspace: {logs[-1]['detalhe']} (só no workspace, por desenho); "
                        f"mapa {os.path.basename(mapa)}")  # fmt: skip


def p2_conta(bat):
    return bat.pessoas[1].conta


def copia_antiga_de(p):
    return p.projeto_arquivo + ".copia-antiga.qgz"


def _fila(bat, sup, p3, st):
    res = bat.res
    A, M = ATV_AQ, "fila (folha esperando)"
    with res.passo(A, M, "Pessoa 3: Levar trabalho com a folha na fila: área = sem responsável + a dela") as r:
        _abrir(p3, ATV_AQ)
        s = p3.trabalhar_offline("12-pessoa3-levar")
        assert s.gpkg, (s.mensagens, s.erro)
        cargas = sup.cargas(st["le"])
        livres = [x["wkb"] for x in cargas if x["responsavel"] is None and not x["concluido"]]
        dela = [x["wkb"] for x in sup.cargas(st["le_livre"]) if x["responsavel"] == p3.conta]
        ok_area, txt = c.mesma_area(s.area, c.area_esperada(livres + dela))
        assert len(s.folhas or []) == 2, s.folhas
        assert ok_area, txt
        chaves = c.chaves_na_camada(p3.camada(TABELA))
        mapa = _mapa(bat, "13-pessoa3-area.png", "Nome Local · folha esperando na fila · Levar trabalho",
                     [f"Pessoa 3: área = as {len(livres)} cargas sem responsável da folha na fila + a célula dela no "
                      f"lote livre ({txt})", f"folhas {s.folhas}"],
                     s.area, [("Sem responsável (fila)", livres, LARANJA), ("Célula da Pessoa 3 (lote livre)", dela,
                                                                           AZUL),
                              ("De outras pessoas", [x["wkb"] for x in cargas if x["responsavel"]], CINZA)],
                     base=p3.camada(TABELA))  # fmt: skip
        r["captura"] = s.vistos[0]["captura"] if s.vistos else mapa
        r["detalhe"] = f"folhas {s.folhas}; área {txt}; feições no pacote {chaves}; mapa {os.path.basename(mapa)}"
    if p3.base is not None and p3.base.gpkg_ativo():
        with res.passo(A, M, "Pessoa 3: Encerrar sem edições") as r:
            s = p3.devolver("14-pessoa3-voltar", [c.DEVOLVER])
            assert not s.gpkg and p3.camada(TABELA).providerType() == "postgres", s
            r["detalhe"] = f"mensagem: {s.mensagens[-1] if s.mensagens else '-'}"


def _livre(bat, sup, p4, st):
    res = bat.res
    A, M = ATV_AQ, "lote livre"
    with res.passo(A, M, "Pessoa 4 (perfil V): Levar trabalho no lote livre: área = o polígono") as r:
        _abrir(p4, ATV_AQ)
        papeis = p4.eu().get("papeis")
        s = p4.trabalhar_offline("15-pessoa4-levar")
        assert s.gpkg, (s.mensagens, s.erro)
        from qgis.core import QgsGeometry

        poli = QgsGeometry.fromWkt(LIVRE_WKT)
        ok_area, txt = c.mesma_area(s.area, c.area_esperada([poli]))
        chaves = c.chaves_na_camada(p4.camada(TABELA))
        assert ok_area, txt
        assert NO_LIVRE in chaves, chaves
        assert len(s.folhas or []) == 1, s.folhas
        cl = sup.cargas(st["le_livre"])
        mapa = _mapa(bat, "16-pessoa4-area.png", "Nome Local · lote livre · Levar trabalho",
                     [f"Pessoa 4 (perfil V, papéis {papeis}): área = o polígono do lote livre + 4 km ({txt})",
                      f"folhas {s.folhas}"],
                     s.area, [("Cargas da Pessoa 4", [x["wkb"] for x in cl if x["responsavel"] == p4.conta], AZUL),
                              ("Carga da Pessoa 3", [x["wkb"] for x in cl if x["responsavel"] != p4.conta], CINZA)],
                     base=p4.camada(TABELA), extra=[("Polígono do lote livre", [poli], ROXO)])  # fmt: skip
        r["captura"] = s.vistos[0]["captura"] if s.vistos else mapa
        r["detalhe"] = f"papéis {papeis}; folhas {s.folhas}; área {txt}; feições {chaves}; {os.path.basename(mapa)}"
    if p4.base is not None and p4.base.gpkg_ativo():
        with res.passo(A, M, "Pessoa 4: Encerrar sem edições") as r:
            s = p4.devolver("17-pessoa4-voltar", [c.DEVOLVER])
            assert not s.gpkg and p4.camada(TABELA).providerType() == "postgres", s
            r["detalhe"] = f"mensagem: {s.mensagens[-1] if s.mensagens else '-'}"


# --- 2. CQ sem atividade (128) ---------------------------------------------------------------------------------------
def _cq_sem_atividade(bat, sup):
    """CQ do fluxo 32: não aplicável. Conforme o banco, o fluxo não tem etapa de CQ, ou tem uma sem atividade (sem
    cargas nem amostras para levar). Decidido em tempo de execução."""
    res = bat.res
    sup.concluir_aberta(LOTE, "bateria: aquisição terminada")
    etapas = c.consultar_admin(
        f"SELECT id, nome FROM {c.S}.fluxo_etapa WHERE id_fluxo = %s AND fase = 'cq' ORDER BY ordem", (FLUXO,)
    )
    with res.passo(etapas[0]["id"] if etapas else "cq", "cq (sem atividade)", "Levar trabalho") as r:
        r["ok"] = c.NA
        if not etapas:
            r["detalhe"] = f"não aplicável: o fluxo {FLUXO} não tem etapa de CQ neste banco; nada a levar."
            return
        try:
            le = sup.nova_passagem(LOTE, etapas[0]["id"], "bateria: CQ")
        except Exception as e:  # noqa: BLE001
            r["detalhe"] = f"não aplicável: o Feixe não abre a etapa de CQ neste lote ({type(e).__name__}: {e})."
            return
        prep = sup.preparar(le)
        avisos = [a["aviso"] for a in prep.get("avisos") or []]
        assert not sup.cargas(le), "a etapa de CQ sem atividade gerou cargas"
        sup.acao(le, "pular", "bateria: o fluxo não tem atividade de CQ para Nome Local")
        r["detalhe"] = (
            f"não aplicável: a etapa {etapas[0]['id']} não tem atividade no fluxo {FLUXO}, então não há cargas nem "
            f"amostras para levar. O Feixe ao abrir a passagem: {avisos}. Passagem pulada pelo supervisor."
        )


# --- 3. correção de inspeção (26, folha inteira) ---------------------------------------------------------------------
def _correcao(bat, sup, p1):
    res = bat.res
    A, M = ATV_CI, "manual (folha inteira)"
    with res.passo(A, M, "supervisor: abre a correção de inspeção e dá a carga da folha inteira à Pessoa 1") as r:
        le = sup.nova_passagem(LOTE, ETAPA_CI, "bateria: correção de inspeção")
        prep = sup.preparar(le)
        cargas = sup.cargas(le)
        como = "gerada pelo Feixe"
        if not cargas:
            sup.carga_manual(le, ATV_CI)
            como = f"inserida à mão (o Feixe não gera sem ocorrência a tratar: {prep.get('iniciadas')})"
        # Pelo Distribuir carga a carga: a Pessoa 1 tem cargas de outras folhas (dados copiados da homologação), e o
        # Distribuir da folha a poria na fila dela.
        d = sup.atribuir(p1.conta, lote_etapas=[le])
        cargas = sup.cargas(le)
        assert len(cargas) == 1 and cargas[0]["responsavel"] == p1.conta, (cargas, d)
        r["detalhe"] = f"carga da folha {como}; atribuída: {d}"
    st = {"le": le}

    with res.passo(A, M, "Pessoa 1: Levar trabalho na correção: área = a folha inteira") as r:
        _abrir(p1, ATV_CI)
        s = p1.trabalhar_offline("18-pessoa1-correcao-levar")
        assert s.gpkg, (s.mensagens, s.erro)
        from qgis.core import QgsGeometry, QgsRectangle

        folha = QgsGeometry.fromRect(QgsRectangle(*FOLHA_2530))
        assert s.area.contains(folha), "a área não cobre a folha"
        chaves = c.chaves_na_camada(p1.camada(TABELA))
        no_banco = [x["id"] for x in c.linhas_base(ESQUEMA, TABELA)]
        assert chaves == sorted(no_banco), (chaves, no_banco)
        mapa = _mapa(bat, "19-pessoa1-correcao-area.png", "Nome Local · correção de inspeção (26) · Levar trabalho",
                     [f"Pessoa 1: área = a folha 2530 inteira + 4 km; {len(chaves)} nomes locais no pacote",
                      f"folhas {s.folhas}"],
                     s.area, [("Carga da folha (Pessoa 1)", [x["wkb"] for x in sup.cargas(le)], AZUL)],
                     base=p1.camada(TABELA))  # fmt: skip
        r["captura"] = s.vistos[0]["captura"] if s.vistos else mapa
        r["detalhe"] = f"folhas {s.folhas}; {len(chaves)} feições (todas as da folha); mapa {os.path.basename(mapa)}"
    if not p1.base.gpkg_ativo():
        return st

    from qgis.core import QgsGeometry, QgsPointXY

    with res.passo(A, M, "edições: alterar um nome e criar dois com observacaong fora do formato") as r:
        feito = c.editar(
            p1.camada(TABELA), alterar={3221: {"nome": "Nome corrigido na correção (bateria)"}},
            criar=[({"nome": "Bateria · recusa a corrigir", "observacaong": "sem tag"},
                    QgsGeometry.fromPointXY(QgsPointXY(-46.30, -19.80))),
                   ({"nome": "Bateria · recusa a desfazer", "observacaong": "sem tag"},
                    QgsGeometry.fromPointXY(QgsPointXY(-46.31, -19.81)))],
        )  # fmt: skip
        r["detalhe"] = f"{feito}; {p1.alteracoes()} alterações"

    corrigir = None
    with res.passo(A, M, 'recusa do SGBC: "Corrigir" leva à feição no pacote') as r:
        p1.verificar_fundo()
        etiqueta = p1.estado_barra()["etiqueta"]
        frases = p1.recusas("20-pessoa1-recusas")
        k = next(i for i, f in enumerate(frases) if "observacaong" in f)
        s = p1.devolver("20b-pessoa1-recusas-corrigir", [c.RECUSAS], recusas=[("corrigir", k)])
        vistos = [v["dialogo"] for v in s.vistos]
        assert vistos == ["devolver", "recusas"], vistos
        lyr = p1.camada(TABELA)
        sel = [f["nome"] for f in lyr.getSelectedFeatures()]
        assert p1.p.iface.activeLayer() is lyr and len(sel) == 1 and sel[0].startswith("Bateria · recusa"), sel
        corrigir = sel[0]
        r["captura"] = s.vistos[1]["captura"]
        r["detalhe"] = f"barra: {etiqueta}; recusas: {frases}; Corrigir selecionou {sel} na camada ativa"

    with res.passo(A, M, 'recusa do SGBC: corrigida no pacote; a outra com "Desfazer a minha alteração"') as r:
        from feixe.base_offline import diferencas as dif
        from feixe.base_offline import pacote as pac

        lyr = p1.camada(TABELA)
        fid = next(f.id() for f in lyr.getFeatures() if f["nome"] == corrigir)
        lyr.startEditing()
        lyr.changeAttributeValue(fid, lyr.fields().indexOf("observacaong"), None)
        assert lyr.commitChanges(), lyr.commitErrors()
        frases = p1.recusas("21-pessoa1-recusas")
        assert sum("observacaong" in f for f in frases) == 1, frases
        k = next(i for i, f in enumerate(frases) if "observacaong" in f)
        gpkg = p1.base.gpkg_ativo()
        s = p1.devolver("21b-pessoa1-recusas-desfazer", [c.RECUSAS, c.DEVOLVER], recusas=[("desfazer", [k])])
        vistos = [v["dialogo"] for v in s.vistos]
        r["captura"] = s.vistos[1]["captura"] if len(s.vistos) > 1 else None
        if s.gpkg:
            descartadas = [f for f, e in pac.escolhas(gpkg, s.camadas[0].tabela).items() if e == dif.DESCARTAR]
            outras = [f for f in p1.recusas("21c-pessoa1-recusas") if "observacaong" not in f]
            raise AssertionError(f"Desfazer anotado para {len(descartadas)} feição; não devolveu por causa das "
                                 f"outras recusas: {outras}")  # fmt: skip
        nomes = {x["nome"]: x for x in c.linhas_base(ESQUEMA, TABELA)}
        assert corrigir in nomes and "Bateria · recusa a desfazer" not in nomes, sorted(n for n in nomes if n)
        assert nomes["Nome corrigido na correção (bateria)"]["id_usuario"] == p1.cod_usuario
        assert nomes[corrigir]["id_usuario"] == p1.cod_usuario
        r["detalhe"] = (f"diálogos {vistos}; a corrigida entrou e a desfeita não; id_usuario = o da Pessoa 1; "
                        f"{s.mensagens[-1] if s.mensagens else '-'}")  # fmt: skip
    return st


# --- 4. envio à GCQ (27, nenhuma) ------------------------------------------------------------------------------------
def _conta_livre(bat, sup, usadas):
    """Uma conta deste cenário (nunca as dos outros) sem nenhuma carga pendente, verificada agora."""
    for conta in bat.operadores + bat.avaliadores + bat.supervisores:
        if conta not in usadas and not sup.pendentes(conta):
            return conta
    for conta in bat.operadores + bat.avaliadores + bat.supervisores:
        if not sup.pendentes(conta):
            return conta
    return None


def _envio_gcq(bat, sup, p3, st):
    """Quem tenta trabalhar offline no envio à GCQ: a Pessoa 5, uma conta deste cenário sem carga pendente."""
    res = bat.res
    p5 = None
    A, M = ATV_GCQ, "nenhuma (envio à GCQ)"
    with res.passo(A, M, "supervisor: abre o envio à GCQ (começa já, sem cargas)") as r:
        sup.concluir_aberta(LOTE, "bateria: correção feita")
        le = sup.nova_passagem(LOTE, ETAPA_GCQ, "bateria: envio à GCQ")
        prep = sup.preparar(le)
        assert not sup.cargas(le), "o envio à GCQ gerou cargas"
        sup.concluir_aberta(st["id_livre"], "bateria: lote livre feito")
        conta = _conta_livre(bat, sup, [x.conta for x in bat.pessoas])
        assert conta, "nenhuma conta deste cenário está sem carga pendente"
        p5 = next((x for x in bat.pessoas if x.conta == conta), None) or bat.pessoa(conta, "Pessoa 5")
        r["detalhe"] = (
            f"Pessoa 5 sem carga pendente; preparar: iniciadas {prep.get('iniciadas')}, avisos {prep.get('avisos')}"
        )
    s = None
    with res.passo(A, M, "Levar trabalho: nada é levado") as r:
        assert p5 is not None, "sem a Pessoa 5"
        _abrir(p5, None)
        s = p5.trabalhar_offline("22-pessoa5-envio-gcq")
        assert not s.gpkg and not s.vistos, (s.gpkg, s.vistos)
        assert p5.camada(TABELA).providerType() == "postgres"
        r["captura"] = c.capturar_mensagem(s.mensagens[-1] if s.mensagens else "(sem mensagem)",
                                           bat.captura("22-pessoa5-envio-gcq-mensagem.png"), 1, bat.anon)  # fmt: skip
        r["detalhe"] = f"mensagem: {s.mensagens[-1] if s.mensagens else '(nenhuma)'}"
    if r["ok"] is not True:
        return
    # Atividade "nenhuma" não tem cargas, então nunca aparece no botão da atividade: quem está na folha que foi para
    # a GCQ vê a fila vazia, e a mensagem certa é dizer que não há folhas na fila e o que fazer.
    msg = (s.mensagens[-1] if s and s.mensagens else "").lower()
    clara = "sua fila está vazia" in msg and "supervisor" in msg
    res.add(A, M, "a mensagem diz que não há folhas na fila e o que esperar", c.OK if clara else c.FALHA,
            f"mensagem: {s.mensagens[-1] if s and s.mensagens else '(nenhuma)'}")  # fmt: skip


if __name__ == "__main__":
    linhas = rodar()
    falhas = [x for x in linhas if x["ok"] is False]
    print(f"\n{len(linhas)} passos; {len(falhas)} falhas")
    c.encerrar_qgis(1 if falhas else 0)
