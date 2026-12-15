#!/usr/bin/env python3
"""Cenário PosicGeo (fluxo 31, lote da folha 2530): a base offline como um supervisor e a equipe viveriam a folha.

O lote vem da homologação com a aquisição da revisão 2 concluída e um controle de qualidade da revisão 2 em andamento,
com amostras de outras pessoas. O cenário confere esse estado de partida e segue dali, como na vida real:

1. Aquisição pela grade (atividade 8, etapa 123): o supervisor encerra o CQ em andamento (a folha volta à aquisição)
   e abre uma nova passagem; o Feixe gera as cargas da grade. A Pessoa 1 recebe as células de quatro localidades (e
   uma quinta, já concluída, que não pode entrar na área); a Pessoa 2, outra célula (também fora da área da Pessoa 1).
   A Pessoa 1 leva, edita (alterar, mover, criar, copiar e colar, apagar) e devolve: id_usuario dela, sync_log do
   workspace e estilo de volta. A Pessoa 3 (avaliadora; V inclui O) recebe uma célula, altera uma localidade e devolve.
2. Controle de qualidade (etapa 124, atividades 19, 20, 17 e 18 juntas): o supervisor encerra a aquisição e abre o
   CQ; `cargas.preparar` sorteia as amostras das quatro, todas para a Pessoa 3. Ainda no mesmo QGIS, ela sincroniza e
   leva o pacote do CQ: dois pacotes em sequência, e o segundo não herda nada do primeiro (arquivo, alterações,
   retrato, valores, registro). Com cada atividade ativa, a área é a união das amostras dela nas quatro (o CQ do tema
   se faz junto); o cenário registra também a área que só a atividade ativa daria. Ela avalia uma amostra e registra
   duas ocorrências.
3. Correção de inspeção (atividade 24, etapa 125): com as ocorrências não tratadas, o Feixe gera a carga da folha
   inteira; a Pessoa 1 leva (área = a folha) e devolve com duas recusas reais do gatilho do SGBC
   (`f_prd_processaedicao_callback`: "Se o nome foi adquirido em insumo, é preciso informar o insumo", situacaonome = 2
   sem insumonome): uma alteração que apagou o insumo, corrigida ("Corrigir"), e uma localidade nova sem insumo,
   desfeita ("Desfazer a minha alteração"). Depois de corrigir, o Enviar edições grava.
4. Envio à GCQ (atividade 25, nenhuma): quem não tem cargas clica em Levar trabalho; nada é levado e a mensagem
   diz que não há folhas na fila e fala do supervisor.

Uso: /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 scripts/dev/base_offline/cenario_posicgeo.py
"""

from __future__ import annotations

import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

from scripts.dev.base_offline import comum as c  # noqa: E402

CENARIO = "posicgeo"
LOTE = 1601  # folha 2530, tema Posição geográfica
FLUXO = 31
ETAPA_AQ, ETAPA_CQ, ETAPA_CI, ETAPA_GCQ = 123, 124, 125, 126
ATV_AQ, ATV_CI, ATV_GCQ = 8, 24, 25
ATVS_CQ = (19, 20, 17, 18)
ESQUEMA, TABELA = "bc100ggcdf_base", "lml_posic_geo_localidade_p"
FOLHA_2530 = (-46.5, -20.0, -46.0, -19.5)
# As localidades da folha 2530 que o cenário usa (ids da base de dev, cópia da homologação).
AQ_ALTERAR, AQ_MOVER, AQ_COPIAR, AQ_APAGAR = 3343, 3378, 3366, 3345  # células da Pessoa 1
AQ_CONCLUIDA = 3380  # célula da Pessoa 1 já concluída: não entra
AQ_DA_PESSOA2 = 3376  # célula de outra pessoa: não entra
AQ_DA_PESSOA3 = 7409  # a célula da avaliadora na aquisição (o primeiro dos dois pacotes dela)
CI_RECUSA, CI_ALTERAR = 3374, 3370  # correção: a recusa a corrigir e uma alteração que grava
INSUMO_NOVO = "BASEGEOESPACIAL: CNEFE (2022);"

AZUL, CINZA, VERDE, LARANJA, ROXO = "#1F5FA8", "#9AA0A6", "#2E7D32", "#E08A1E", "#7B1FA2"
COR_ATV = {19: AZUL, 20: LARANJA, 17: VERDE, 18: ROXO}
SQL_ABERTAS = "('pendente', 'em_andamento')"


# --- utilidades ------------------------------------------------------------------------------------------------------
def _rect(geoms):
    from qgis.core import QgsRectangle

    r = QgsRectangle()
    r.setMinimal()
    for g in geoms:
        r.combineExtentWith(c._geom(g).boundingBox())
    return r


def _km2(g):
    """Área em km² (Albers, como o Feixe calcula a margem)."""
    if g is None:
        return 0.0
    from feixe.base_offline import projeto as prj
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsProject

    q = QgsGeometry(c._geom(g))
    q.transform(
        QgsCoordinateTransform(
            QgsCoordinateReferenceSystem(prj.SIRGAS),
            QgsCoordinateReferenceSystem.fromProj(prj.ALBERS),
            QgsProject.instance(),
        )
    )
    return q.area() / 1e6


def _ponto(fid_banco):
    from qgis.core import QgsGeometry, QgsPointXY

    r = c.linhas_base(ESQUEMA, TABELA, "id = %s", (fid_banco,))[0]
    return QgsGeometry.fromPointXY(QgsPointXY(r["_x"], r["_y"]))


def _mapa(bat, nome, titulo, linhas, area, cargas, base=None):
    """Mapa da captura: a área do pacote, as cargas por grupo e a camada da base."""
    camadas, legenda = [], []
    if base is not None:
        camadas.append(base)
        legenda.append(("#D81B60", "Localidades (camada da base)"))
    for rotulo, geoms, cor in cargas:
        if geoms:
            camadas.append(c.camada_memoria(rotulo, geoms, cor + "66", cor))
            legenda.append((cor, rotulo))
    if area is not None:
        camadas.append(c.camada_memoria("Área do pacote", [area], "#00000000", "#C45F06"))
        legenda.append(("#C45F06", "Área do pacote (cargas + 4 km)"))
    ext = _rect(([area] if area is not None else []) + [g for _r, gs, _c in cargas for g in gs])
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
    """Encerrar sem edições."""
    if p.base is None or not p.base.gpkg_ativo():
        return
    with bat.res.passo(A, M, f"{p.rotulo}: Encerrar sem edições") as r:
        s = p.devolver(prefixo, [c.DEVOLVER])
        assert not s.gpkg and p.camada(TABELA).providerType() == "postgres", s
        r["detalhe"] = f"mensagem: {s.mensagens[-1] if s.mensagens else '-'}"


def _no_pacote(camada, chave):
    """A feição da chave do banco na camada (no pacote), ou None."""
    fid = c.fid_por_chave(camada, chave)
    return camada.getFeature(fid) if fid is not None else None


# --- cenário ---------------------------------------------------------------------------------------------------------
def rodar():
    bat = c.Bateria(CENARIO)
    res = bat.res
    sup = bat.supervisor()
    if len(bat.operadores) < 2 or not bat.avaliadores:
        res.add(
            "-",
            "-",
            "contas de teste",
            c.FALHA,
            f"precisa de 2 contas O e 1 V; tem {len(bat.operadores)} e {len(bat.avaliadores)}",
        )
        res.salvar()
        return res.linhas
    p1, p2 = bat.pessoa(bat.operadores[0]), bat.pessoa(bat.operadores[1])
    p3 = bat.pessoa(bat.avaliadores[0])  # a avaliadora das quatro atividades (V inclui O: também adquire)
    bat.limpeza([LOTE], tabelas_base=[(ESQUEMA, TABELA, "")])
    pend = c.migracoes_pendentes()
    res.add(
        "-",
        "-",
        "migrações do Feixe no dev",
        c.OK if not pend else c.BLOQUEADO,
        "o dev tem todas as migrações de feixe/db/ccar"
        if not pend
        else f"bloqueado: o dev não tem {pend}; o pull do plugin deste branch falha sem elas",
    )
    res.add(
        "-",
        "-",
        "kit ccar no dev",
        c.OK if c.ccar_aplicado() else c.BLOQUEADO,
        "a view mapcartctrl.v_edgv_categoria_classe existe"
        if c.ccar_aplicado()
        else "bloqueado: ccar (a view não existe; as edições na base vão falhar)",
    )
    if len(bat.supervisores) == 0:
        res.add(
            "-",
            "-",
            "avaliador que também é supervisor (S)",
            c.NA,
            "não há conta S para este cenário (as três contas S ficaram com os outros cenários); coberto no ADE",
        )
    try:
        _partida(bat, sup)
        st = _aquisicao(bat, sup, p1, p2, p3)
        st = _cq(bat, sup, p3, st)
        _correcao(bat, sup, p1)
        _envio_gcq(bat, sup, [p2, p1, p3])
    except Exception as e:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        res.add("-", "-", "cenário interrompido", c.FALHA, f"{type(e).__name__}: {e}")
    finally:
        bat.encerrar()
    return res.linhas


# --- 0. estado de partida --------------------------------------------------------------------------------------------
def _partida(bat, sup):
    with bat.res.passo("-", "-", "estado de partida do lote 1601 (o que veio da homologação)") as r:
        les = c.consultar_admin(
            "SELECT le.id, le.id_fluxo_etapa AS etapa, le.situacao, le.revisao, (SELECT count(*) FROM "
            "mapcartacomp.carga_trabalho ct WHERE ct.id_lote_etapa = le.id) AS cargas, (SELECT count(DISTINCT "
            "ct.responsavel) FROM mapcartacomp.carga_trabalho ct WHERE ct.id_lote_etapa = le.id) AS pessoas, "
            "(SELECT count(*) FROM mapcartacomp.carga_trabalho ct WHERE ct.id_lote_etapa = le.id AND ct.concluido) "
            "AS concluidas FROM mapcartacomp.lote_etapa le WHERE le.id_lote = %s ORDER BY le.id",
            (LOTE,),
        )
        ocorr = c.consultar_admin("SELECT count(*) AS n FROM mapcartacomp.cq_inspecao WHERE id_lote = %s", (LOTE,))
        n_loc = len(c.linhas_base(ESQUEMA, TABELA))
        aberta = sup.passagem_aberta(LOTE)
        r["detalhe"] = (
            "; ".join(
                f"le {x['id']} etapa {x['etapa']} rev. {x['revisao']} {x['situacao']} ({x['cargas']} cargas, "
                f"{x['concluidas']} concluídas, {x['pessoas']} pessoas)"
                for x in les
            )
            + f"; aberta: {aberta['id'] if aberta else 'nenhuma'}; {ocorr[0]['n']} ocorrências no lote; {n_loc} "
            "localidades na base. A 5462 (aquisição rev. 2) já está concluída: o lote está no CQ da rev. 2."
        )


# --- 1. aquisição pela grade (8) -------------------------------------------------------------------------------------
def _aquisicao(bat, sup, p1, p2, p3):
    res = bat.res
    A, M = ATV_AQ, "grade"
    st = {}
    with res.passo(A, M, "supervisor: encerra o CQ em andamento, nova passagem de aquisição, grade, atribuir") as r:
        aberta = sup.passagem_aberta(LOTE)
        antes = (
            f"{aberta['etapa']} rev. {aberta['revisao']} ({aberta['situacao']}, le {aberta['id']})" if aberta else "-"
        )
        sup.concluir_aberta(LOTE, "bateria: CQ encerrado, a folha volta à aquisição")
        le = sup.nova_passagem(LOTE, ETAPA_AQ, "bateria: nova passagem da aquisição")
        prep = sup.preparar(le)
        cargas = sup.cargas(le)
        dono = sup.cargas_com_feicoes(
            le,
            ESQUEMA,
            TABELA,
            [AQ_ALTERAR, AQ_MOVER, AQ_COPIAR, AQ_APAGAR, AQ_CONCLUIDA, AQ_DA_PESSOA2, AQ_DA_PESSOA3],
        )
        ids1 = sorted({dono[i] for i in (AQ_ALTERAR, AQ_MOVER, AQ_COPIAR, AQ_APAGAR, AQ_CONCLUIDA)})
        r1 = sup.atribuir(p1.conta, ids=ids1)
        r2 = sup.atribuir(p2.conta, ids=[dono[AQ_DA_PESSOA2]])
        r3 = sup.atribuir(p3.conta, ids=[dono[AQ_DA_PESSOA3]])
        sup.concluir_cargas([dono[AQ_CONCLUIDA]])
        assert len(cargas) > 50 and r1["atribuidas"] == len(ids1) == 5, (len(cargas), r1)
        assert r2["atribuidas"] == 1 and r3["atribuidas"] == 1, (r2, r3)
        st.update(le=le, dono=dono)
        r["detalhe"] = (
            f"passagem aberta antes: {antes}, encerrada pelo supervisor; nova passagem {le}; "
            f"{len(cargas)} cargas da grade ({prep['geradas']}); Pessoa 1: 5 células (1 concluída), "
            "Pessoa 2: 1, Pessoa 3: 1"
        )
    if r["ok"] is not True:
        return st

    with res.passo(
        A, M, "Pessoa 1: Levar trabalho: área = as células pendentes dela, sem a concluída nem a da Pessoa 2"
    ) as r:
        _abrir(p1, ATV_AQ)
        st["estilo"] = c.assinatura_estilo(p1.camada(TABELA))
        s = p1.trabalhar_offline("10-pessoa1-aquisicao-levar")
        assert s.gpkg, (s.mensagens, s.erro)
        cargas = sup.cargas(st["le"])
        minhas = [x["wkb"] for x in cargas if x["responsavel"] == p1.conta and not x["concluido"]]
        concl = [x["wkb"] for x in cargas if x["concluido"]]
        outras = [x["wkb"] for x in cargas if x["responsavel"] in (p2.conta, p3.conta)]
        esperada = c.area_esperada(_pendentes_execucao(p1.conta, [ATV_AQ]))
        ok_area, txt = c.mesma_area(s.area, esperada)
        ok_so_lote, txt_lote = c.mesma_area(s.area, c.area_esperada(minhas))
        chaves = c.chaves_na_camada(p1.camada(TABELA))
        dentro = [k for k in (AQ_CONCLUIDA, AQ_DA_PESSOA2) if esperada.contains(_ponto(k))]
        mapa = _mapa(
            bat,
            "11-pessoa1-aquisicao-area.png",
            "PosicGeo · aquisição pela grade (8) · Levar trabalho",
            [
                f"Pessoa 1: área = as {len(minhas)} células pendentes dela + 4 km ({txt}); folhas {s.folhas}",
                "Fora: a célula concluída (verde) e as de outras pessoas (cinza).",
            ],
            s.area,
            [
                ("Cargas da Pessoa 1", minhas, AZUL),
                ("Concluída (Pessoa 1)", concl, VERDE),
                ("Cargas de outras pessoas", outras, CINZA),
            ],
            base=p1.camada(TABELA),
        )
        r["captura"] = s.vistos[0]["captura"] if s.vistos else mapa
        assert ok_area, f"{txt} (só as deste lote: {txt_lote})"
        assert {AQ_ALTERAR, AQ_MOVER, AQ_COPIAR, AQ_APAGAR} <= set(chaves), chaves
        fora = [k for k in (AQ_CONCLUIDA, AQ_DA_PESSOA2) if k not in dentro]
        assert not any(k in chaves for k in fora), (chaves, fora)
        assert [x.nome for x in s.camadas] == [TABELA], s.camadas
        r["detalhe"] = (
            f"área {txt} (só as células deste lote: {txt_lote}); localidades no pacote {chaves}; "
            f"a concluída ({AQ_CONCLUIDA}) e a da Pessoa 2 ({AQ_DA_PESSOA2}) fora"
            + (f" (exceto {dentro}, a menos de 4 km de uma célula dela)" if dentro else "")
            + f"; folhas {s.folhas}; mapa {os.path.basename(mapa)}"
        )
    if p1.base is None or not p1.base.gpkg_ativo():
        return st

    antes_base = {x["id"]: x for x in c.linhas_base(ESQUEMA, TABELA)}
    with res.passo(A, M, "edições no pacote: alterar, mover, criar, copiar e colar, apagar") as r:
        from qgis.core import QgsGeometry, QgsPointXY

        x0, y0 = antes_base[AQ_ALTERAR]["_x"], antes_base[AQ_ALTERAR]["_y"]
        nova = QgsGeometry.fromPointXY(QgsPointXY(x0 + 0.003, y0 - 0.003))
        feito = c.editar(
            p1.camada(TABELA),
            alterar={AQ_ALTERAR: {"tx_comentario_producao": "bateria: aquisição"}},
            mover={AQ_MOVER: (0.001, 0.001)},
            criar=[
                (
                    {
                        "tipolocalidade": 6,
                        "identificador": "Bateria localidade nova",
                        "situacaonome": 2,
                        "insumonome": INSUMO_NOVO,
                        "cd_situacao_do_objeto": "MI",
                    },
                    nova,
                )
            ],
            copiar=[(AQ_COPIAR, -0.004, 0.0)],
            apagar=[AQ_APAGAR],
        )
        n = p1.alteracoes()
        assert n == 5, n
        r["detalhe"] = f"{feito}; o Feixe conta {n} alterações"

    st["max_sync"] = c.max_sync_log()
    with res.passo(
        A, M, "Pessoa 1: Enviar edições: grava com o id_usuario dela, sync_log do workspace, estilo de volta"
    ) as r:
        p1.verificar_fundo()
        s = p1.devolver("12-pessoa1-aquisicao-devolver", [c.DEVOLVER])
        r["captura"] = s.vistos[0]["captura"] if s.vistos else None
        if s.gpkg:
            raise AssertionError(f"não devolveu ({s.perguntas}); recusas: {p1.recusas('12c-pessoa1-recusas')}")
        lyr = p1.camada(TABELA)
        assert lyr.providerType() == "postgres", lyr.providerType()
        assert c.assinatura_estilo(lyr) == st["estilo"], "o estilo da camada mudou"
        depois = {x["id"]: x for x in c.linhas_base(ESQUEMA, TABELA)}
        novas = [x for k, x in depois.items() if k not in antes_base]
        assert AQ_APAGAR not in depois, "a apagada continua no banco"
        assert depois[AQ_ALTERAR]["tx_comentario_producao"] == "bateria: aquisição", depois[AQ_ALTERAR]
        assert abs(depois[AQ_MOVER]["_x"] - antes_base[AQ_MOVER]["_x"] - 0.001) < 1e-6
        assert len(novas) == 2, novas
        quem = {k: depois[k]["id_usuario"] for k in [AQ_ALTERAR, AQ_MOVER] + [x["id"] for x in novas]}
        assert set(quem.values()) == {p1.cod_usuario}, quem
        logs = c.sync_log_local(p1)
        assert logs and logs[-1]["tabela"] == f"base:{ESQUEMA}.{TABELA}", logs
        mapa = _mapa(
            bat,
            "13-pessoa1-aquisicao-devolvido.png",
            "PosicGeo · aquisição (8) · depois do Enviar edições",
            [
                "A camada voltou a ler o banco, com o estilo de antes; id_usuario = o da Pessoa 1.",
                f"No banco: {AQ_ALTERAR} alterada, {AQ_MOVER} movida, {AQ_APAGAR} apagada, {len(novas)} novas "
                "(uma criada, uma colada).",
            ],
            None,
            [("Cargas da Pessoa 1", [x["wkb"] for x in sup.cargas(st["le"]) if x["responsavel"] == p1.conta], AZUL)],
            base=lyr,
        )
        r["detalhe"] = (
            f"mensagem: {s.mensagens[-1] if s.mensagens else '-'}; id_usuario = o da Pessoa 1 nas "
            f"{len(quem)} gravadas; novas {[x['identificador'] for x in novas]}; sync_log do workspace: "
            f"{logs[-1]['detalhe']}; mapa {os.path.basename(mapa)}"
        )

    # O primeiro dos dois pacotes da Pessoa 3: a célula dela na aquisição.
    with res.passo(A, M, "Pessoa 3 (avaliadora, V inclui O): leva a célula dela, altera uma localidade e devolve") as r:
        _abrir(p3, ATV_AQ)
        s = p3.trabalhar_offline("14-pessoa3-aquisicao-levar")
        assert s.gpkg, (s.mensagens, s.erro)
        st["gpkg1"] = s.gpkg
        st["area1"] = s.area
        esperada = c.area_esperada(_pendentes_execucao(p3.conta, [ATV_AQ]))
        ok_area, txt = c.mesma_area(s.area, esperada)
        assert ok_area, txt
        c.editar(p3.camada(TABELA), alterar={AQ_DA_PESSOA3: {"tx_comentario_producao": "bateria: Pessoa 3"}})
        p3.verificar_fundo()
        s2 = p3.devolver("15-pessoa3-aquisicao-devolver", [c.DEVOLVER])
        r["captura"] = s2.vistos[0]["captura"] if s2.vistos else None
        if s2.gpkg:
            raise AssertionError(f"não devolveu ({s2.perguntas}); recusas: {p3.recusas('15c-pessoa3-recusas')}")
        # o fim do envio levou a pasta para a Lixeira: o primeiro pacote é lido de lá
        assert s2.enviada and s2.lixeira, (s2.enviada, s2.perguntas)
        st["gpkg1"] = os.path.join(s2.enviada, "feixe", "base_offline.gpkg")
        st["pasta1"] = s2.enviada
        linha = c.linhas_base(ESQUEMA, TABELA, "id = %s", (AQ_DA_PESSOA3,))[0]
        assert linha["tx_comentario_producao"] == "bateria: Pessoa 3" and linha["id_usuario"] == p3.cod_usuario
        r["detalhe"] = (
            f"área {txt}; folhas {s.folhas}; devolvido com o id_usuario da Pessoa 3; mensagem: "
            f"{s2.mensagens[-1] if s2.mensagens else '-'}"
        )
    return st


# --- 2. CQ (19, 20, 17 e 18 juntas) ----------------------------------------------------------------------------------
def _cq(bat, sup, p3, st):
    from feixe.base_offline import pacote as pac
    from feixe.base_offline import registro

    res = bat.res
    M = "amostra de CQ"
    T = ",".join(str(a) for a in ATVS_CQ)
    with res.passo(T, M, "supervisor: encerra a aquisição, abre o CQ, amostras das quatro, todas à avaliadora") as r:
        sup.concluir_aberta(LOTE, "bateria: aquisição feita")
        le = sup.nova_passagem(LOTE, ETAPA_CQ, "bateria: CQ da folha")
        prep = sup.preparar(le)
        amostras = sup.amostras(le)
        por = {a: [x for x in amostras if x["id_atividade"] == a] for a in ATVS_CQ}
        assert all(por[a] for a in ATVS_CQ), {a: len(v) for a, v in por.items()}
        d = sup.atribuir(p3.conta, ids=[x["id"] for x in amostras])
        assert d["atribuidas"] == len(amostras), d
        st["cq"] = le
        r["detalhe"] = (
            f"passagem de CQ {le}; amostras sorteadas por cargas.preparar ({prep['geradas']}): "
            f"{{{', '.join(f'{a}: {len(por[a])}' for a in ATVS_CQ)}}}; todas da Pessoa 3"
        )
    if r["ok"] is not True:
        return st

    # Dois pacotes em sequência, no mesmo QGIS: o segundo não herda nada do primeiro.
    gpkg2 = None
    with res.passo(
        T, M, "Pessoa 3, no mesmo QGIS: sincroniza, Avaliar com 19, leva o pacote do CQ (segundo pacote)"
    ) as r:
        assert p3.base is not None and not p3.base.gpkg_ativo(), "a Pessoa 3 ainda está com o primeiro pacote"
        sinc = p3.sincronizar()
        assert sinc.get("estado") == "ok", sinc
        p3.montar()
        ativa = p3.modo_avaliar(ATVS_CQ[0])
        assert ativa and ativa.get("id_atividade") == ATVS_CQ[0], ativa
        s = p3.trabalhar_offline("20-pessoa3-cq-levar")
        assert s.gpkg, (s.mensagens, s.erro)
        gpkg2 = s.gpkg
        st["area_cq"] = s.area
        r["captura"] = s.vistos[0]["captura"] if s.vistos else None
        r["detalhe"] = f"folhas {s.folhas}; atividade no pacote: {pac.info(gpkg2).get('atividade')}"
    if gpkg2:
        with res.passo(
            T, M, "o segundo pacote não herda nada do primeiro (arquivo, alterações, retrato, valores, registro, área)"
        ) as r:
            from feixe.base_offline import portatil

            g1 = st.get("gpkg1")
            i1, i2 = pac.info(g1) if g1 and os.path.isfile(g1) else {}, pac.info(gpkg2)
            # a pasta do primeiro foi para a Lixeira no fim do envio; o segundo pode nascer no mesmo lugar
            assert g1 and os.path.isfile(g1) and i1.get("pacote") != i2.get("pacote"), (g1, gpkg2, i1, i2)
            assert portatil.ler(st["pasta1"])["estado"] == "devolvido", "o primeiro pacote não ficou devolvido"
            pasta2 = os.path.dirname(os.path.dirname(gpkg2))
            assert portatil.ler(pasta2)["estado"] == "offline", "o segundo pacote nasceu enviado"
            assert not i2.get("devolvido_em"), "o segundo pacote nasceu marcado como devolvido"
            assert i2.get("atividade") != i1.get("atividade"), (i1.get("atividade"), i2.get("atividade"))
            assert p3.alteracoes() == 0, p3.alteracoes()
            camada_pkg = pac.camadas(gpkg2)[0]
            lyr = p3.camada(TABELA)
            chaves = c.chaves_na_camada(lyr)
            novas_sem_chave = [f.id() for f in lyr.getFeatures() if c._nulo(f["id"])]
            retrato = sorted(int(v.chave) for v in pac.retrato(gpkg2, camada_pkg.tabela).values())
            assert not novas_sem_chave and retrato == chaves, (novas_sem_chave, retrato, chaves)
            banco = {x["id"]: x for x in c.linhas_base(ESQUEMA, TABELA)}
            assert set(chaves) <= set(banco), sorted(set(chaves) - set(banco))
            diferentes = []
            for k in chaves:
                f = _no_pacote(lyr, k)
                if str(f["tx_comentario_producao"] or "") != str(banco[k]["tx_comentario_producao"] or ""):
                    diferentes.append(k)
            assert not diferentes, f"no pacote com valor diferente do banco: {diferentes}"
            # o registro tem uma entrada por pasta do trabalho (o pacote fica em <pasta>/feixe/)
            itens = registro.ler(bat.amb.nome, p3.conta)
            pastas = sorted(os.path.realpath(v.get("pasta") or "") for v in itens.values())
            assert pastas == [os.path.realpath(os.path.dirname(os.path.dirname(gpkg2)))], pastas
            esperada = c.area_esperada(_amostras_abertas(p3.conta, ATVS_CQ))
            ok_area, txt = c.mesma_area(st["area_cq"], esperada)
            herdou = st["area1"].difference(esperada).area() / max(st["area1"].area(), 1e-12)
            assert ok_area, f"área do CQ: {txt}"
            onde_7409 = (
                "a localidade que ela devolveu está no pacote com o valor gravado"
                if AQ_DA_PESSOA3 in chaves
                else "a localidade que ela devolveu fica fora da área do CQ"
            )
            r["detalhe"] = (
                f"arquivo novo ({os.path.basename(gpkg2)} ≠ {os.path.basename(g1)}); o primeiro marcado "
                f"devolvido, o segundo não; atividade {i1.get('atividade')!r} → {i2.get('atividade')!r}; 0 "
                f"alterações; retrato = as {len(chaves)} chaves do pacote, sem feição nova; valores iguais "
                f"aos do banco ({onde_7409}); "
                f"registro só com a pasta nova; área = as amostras das quatro ({txt}); "
                f"{100 * herdou:.0f}% da área do primeiro pacote fica fora da do segundo"
            )
    _voltar(bat, p3, T, M, "21-pessoa3-cq-voltar")

    with res.passo(T, M, "Pessoa 3: avalia uma amostra (19) e registra duas ocorrências") as r:
        from feixe.core.dados.local import cq as lcq

        dela = [x for x in sup.amostras(st["cq"]) if x["responsavel"] == p3.conta]
        a19 = next(x for x in dela if x["id_atividade"] == 19)
        a17 = next(x for x in dela if x["id_atividade"] == 17)
        with p3.ws.transacao() as ex:
            local = {x["id_carga_trabalho"]: x for x in lcq.amostras(ex, st["cq"])}
            assert a19["id"] in local and a17["id"] in local, sorted(local)
            lcq.avaliar(ex, local[a19["id"]]["id"], 0, "bateria: não conforme")
            o1 = lcq.registrar(ex, a19["x"], a19["y"], a19["id"], "bateria: ocorrência na amostra de 19")
            o2 = lcq.registrar(ex, a17["x"], a17["y"], a17["id"], "bateria: ocorrência na amostra de 17")
        sinc = p3.sincronizar()
        assert sinc.get("estado") == "ok", sinc
        no_banco = c.consultar_admin(
            "SELECT uuid::text AS uuid, elemento, responsavel FROM mapcartacomp.cq_inspecao WHERE id_lote_etapa = %s",
            (st["cq"],),
        )
        assert {o1["ocorrencia"]["uuid"], o2["ocorrencia"]["uuid"]} <= {x["uuid"] for x in no_banco}, no_banco
        assert all(x["responsavel"] == p3.conta for x in no_banco), "ocorrência com outro responsável"
        r["detalhe"] = (
            f"push ok; {len(no_banco)} ocorrências da passagem no banco, com o login dela "
            f"({sorted({x['elemento'] for x in no_banco})}); amostra de 19 avaliada não conforme"
        )

    amostras = sup.amostras(st["cq"])
    todas = c.area_esperada(_amostras_abertas(p3.conta, ATVS_CQ))
    km_todas = _km2(todas)
    for i, atv in enumerate(ATVS_CQ):
        with res.passo(
            atv, M, f"Pessoa 3: Avaliar com {atv} ativa: área = as amostras dela nas quatro atividades"
        ) as r:
            ativa = p3.modo_avaliar(atv)
            assert ativa and ativa.get("id_atividade") == atv, ativa
            s = p3.trabalhar_offline(f"{30 + i:02d}-pessoa3-avaliar-{atv}")
            assert s.gpkg, (s.mensagens, s.erro)
            minhas = [x["wkb"] for x in amostras if x["id_atividade"] == atv]
            outras_atv = [x["wkb"] for x in amostras if x["id_atividade"] != atv]
            so_esta = c.area_esperada(_amostras_abertas(p3.conta, [atv]))
            ok_area, txt = c.mesma_area(s.area, todas)
            _ok, txt_so = c.mesma_area(s.area, so_esta)
            assert [x.nome for x in s.camadas] == [TABELA], s.camadas
            mapa = _mapa(
                bat,
                f"{30 + i:02d}-pessoa3-avaliar-{atv}-area.png",
                f"PosicGeo · CQ ({atv} ativa) · modo Avaliar · Levar trabalho",
                [
                    f"Pessoa 3: área = as amostras dela nas quatro atividades + 4 km ({txt}); {_km2(s.area):.0f} km²",
                    f"Só a atividade {atv} daria {_km2(so_esta):.0f} km²; as quatro juntas, {km_todas:.0f} km².",
                ],
                s.area,
                [(f"Amostras de {atv}", minhas, COR_ATV[atv]), ("Amostras das outras três", outras_atv, CINZA)],
                base=p3.camada(TABELA),
            )
            r["captura"] = mapa
            assert ok_area, f"{txt} (comparada com só a atividade {atv}: {txt_so})"
            r["detalhe"] = (
                f"rótulo {pac.info(s.gpkg).get('atividade')!r}; {len(minhas)} amostras de {atv}; área "
                f"{_km2(s.area):.0f} km² = a das quatro juntas ({km_todas:.0f} km², {txt}); só a atividade "
                f"{atv} daria {_km2(so_esta):.0f} km² ({txt_so}); folhas {len(s.folhas or [])}; diálogo "
                f"{os.path.basename(s.vistos[0]['captura']) if s.vistos else '-'}; mapa "
                f"{os.path.basename(mapa)}"
            )
        _voltar(bat, p3, atv, M, f"{30 + i:02d}b-pessoa3-voltar-{atv}")
    return st


# --- 3. correção de inspeção (24, folha inteira), com recusas do SGBC ------------------------------------------------
def _correcao(bat, sup, p1):
    from qgis.core import QgsGeometry, QgsPointXY, QgsRectangle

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
        r["detalhe"] = (
            f"CQ {cq_le} concluído; {a_tratar} ocorrências não tratadas na folha; preparar gerou "
            f"{prep['geradas']}; carga da folha atribuída à Pessoa 1"
        )
    if r["ok"] is not True:
        return

    with res.passo(A, M, "Pessoa 1: Levar trabalho na correção: área = a folha inteira") as r:
        _abrir(p1, ATV_CI)
        estilo = c.assinatura_estilo(p1.camada(TABELA))
        s = p1.trabalhar_offline("40-pessoa1-correcao-levar")
        assert s.gpkg, (s.mensagens, s.erro)
        assert s.area.contains(QgsGeometry.fromRect(QgsRectangle(*FOLHA_2530))), "a área não cobre a folha"
        esperada = c.area_esperada(_pendentes_execucao(p1.conta, [ATV_CI]))
        ok_area, txt = c.mesma_area(s.area, esperada)
        chaves = c.chaves_na_camada(p1.camada(TABELA))
        no_banco = [x["id"] for x in c.linhas_base(ESQUEMA, TABELA)]
        assert chaves == sorted(no_banco), (chaves, no_banco)
        mapa = _mapa(
            bat,
            "41-pessoa1-correcao-area.png",
            "PosicGeo · correção de inspeção (24) · Levar trabalho",
            [f"Pessoa 1: área = a folha 2530 inteira + 4 km ({txt}); {len(chaves)} localidades no pacote"],
            s.area,
            [("Carga da folha (Pessoa 1)", [x["wkb"] for x in sup.cargas(le)], AZUL)],
            base=p1.camada(TABELA),
        )
        r["captura"] = mapa
        assert ok_area, txt
        r["detalhe"] = (
            f"folhas {s.folhas}; área {txt}; {len(chaves)} localidades (todas as da folha); diálogo "
            f"{os.path.basename(s.vistos[0]['captura']) if s.vistos else '-'}; {os.path.basename(mapa)}"
        )
    if p1.base is None or not p1.base.gpkg_ativo():
        return

    insumo_antes = c.linhas_base(ESQUEMA, TABELA, "id = %s", (CI_RECUSA,))[0]["insumonome"]
    with res.passo(A, M, "edições: apaga o insumo de uma localidade, cria outra sem insumo, altera uma terceira") as r:
        x0, y0 = [(x["_x"], x["_y"]) for x in c.linhas_base(ESQUEMA, TABELA, "id = %s", (CI_ALTERAR,))][0]
        feito = c.editar(
            p1.camada(TABELA),
            alterar={CI_RECUSA: {"insumonome": None}, CI_ALTERAR: {"tx_comentario_producao": "bateria: corrigida"}},
            criar=[
                (
                    {
                        "tipolocalidade": 6,
                        "identificador": "Bateria sem insumo",
                        "situacaonome": 2,
                        "cd_situacao_do_objeto": "MI",
                    },
                    QgsGeometry.fromPointXY(QgsPointXY(x0 - 0.004, y0)),
                )
            ],
        )
        r["detalhe"] = f"{feito}; {p1.alteracoes()} alterações"

    with res.passo(A, M, 'recusa real do gatilho (situacaonome = 2 sem insumonome): "Corrigir" leva à localidade') as r:
        p1.verificar_fundo()
        etiqueta = p1.estado_barra()["etiqueta"]
        frases = p1.recusas("42-pessoa1-recusas")
        assert len(frases) == 2 and all("insumo" in f for f in frases), frases
        k = next(i for i, f in enumerate(frases) if "alterar" in f)
        s = p1.devolver("43-pessoa1-recusas-corrigir", [c.RECUSAS], recusas=[("corrigir", k)])
        vistos = [v["dialogo"] for v in s.vistos]
        assert vistos == ["devolver", "recusas"], vistos
        lyr = p1.camada(TABELA)
        sel = [f["id"] for f in lyr.getSelectedFeatures()]
        r["captura"] = s.vistos[1]["captura"]
        assert p1.p.iface.activeLayer() is lyr and sel == [CI_RECUSA], sel
        assert s.gpkg, "o pacote saiu sem gravar"
        r["detalhe"] = f"barra: {etiqueta}; recusas: {frases}; Corrigir selecionou {sel} na camada ativa"

    with res.passo(
        A,
        M,
        'corrigida no pacote (insumo de volta); a nova sem insumo com "Desfazer a minha alteração"; o envio grava',
    ) as r:
        lyr = p1.camada(TABELA)
        c.editar(lyr, alterar={CI_RECUSA: {"insumonome": insumo_antes}})
        frases = p1.recusas("44-pessoa1-recusas")
        assert len(frases) == 1 and "criar" in frases[0] and "insumo" in frases[0], frases
        s = p1.devolver("45-pessoa1-recusas-desfazer", [c.RECUSAS, c.DEVOLVER], recusas=[("desfazer", [0])])
        vistos = [v["dialogo"] for v in s.vistos]
        r["captura"] = s.vistos[1]["captura"] if len(s.vistos) > 1 else None
        if s.gpkg:
            raise AssertionError(f"não devolveu (diálogos {vistos}); recusas: {p1.recusas('45c-pessoa1-recusas')}")
        q = {x["id"]: x for x in c.linhas_base(ESQUEMA, TABELA)}
        assert q[CI_RECUSA]["insumonome"] == insumo_antes, q[CI_RECUSA]["insumonome"]
        assert q[CI_ALTERAR]["tx_comentario_producao"] == "bateria: corrigida", q[CI_ALTERAR]
        assert q[CI_ALTERAR]["id_usuario"] == p1.cod_usuario, q[CI_ALTERAR]["id_usuario"]
        assert not any(x["identificador"] == "Bateria sem insumo" for x in q.values()), "a desfeita entrou"
        lyr = p1.camada(TABELA)  # o resumo abriu o projeto original: a camada é outra
        assert lyr.providerType() == "postgres" and c.assinatura_estilo(lyr) == estilo
        logs = c.sync_log_local(p1)
        assert logs and logs[-1]["tabela"] == f"base:{ESQUEMA}.{TABELA}", logs
        r["detalhe"] = (
            f"diálogos {vistos}; {CI_ALTERAR} gravada com o id_usuario da Pessoa 1; {CI_RECUSA} com o "
            f"insumo de volta (sem mudança efetiva); a nova sem insumo não entrou; estilo de volta; "
            f"sync_log do workspace: {logs[-1]['detalhe']}; {s.mensagens[-1] if s.mensagens else '-'}"
        )


# --- 4. envio à GCQ (25, nenhuma) ------------------------------------------------------------------------------------
def _envio_gcq(bat, sup, candidatas):
    res = bat.res
    A, M = ATV_GCQ, "nenhuma (envio à GCQ)"
    with res.passo(A, M, "supervisor: abre o envio à GCQ (começa já, sem cargas)") as r:
        sup.concluir_aberta(LOTE, "bateria: correção feita")
        le = sup.nova_passagem(LOTE, ETAPA_GCQ, "bateria: envio à GCQ")
        prep = sup.preparar(le)
        assert not sup.cargas(le), "o envio à GCQ gerou cargas"
        r["detalhe"] = f"preparar: iniciadas {prep.get('iniciadas')}, avisos {prep.get('avisos')}"
    livre = next((p for p in candidatas if not sup.pendentes(p.conta)), None)
    if livre is None:
        res.add(
            A,
            M,
            "Levar trabalho: nada é levado",
            c.NA,
            "todas as pessoas do cenário têm cargas reais pendentes em outras folhas (cópia da homologação)",
        )
        return
    s = None
    with res.passo(A, M, f"{livre.rotulo} (sem cargas): Levar trabalho: nada é levado") as r:
        _abrir(livre, None)
        s = livre.trabalhar_offline(f"50-{livre.slug}-envio-gcq")
        assert not s.gpkg and not s.vistos, (s.gpkg, s.vistos)
        assert livre.camada(TABELA).providerType() == "postgres"
        r["captura"] = c.capturar_mensagem(
            s.mensagens[-1] if s.mensagens else "(sem mensagem)", bat.captura("50-envio-gcq-mensagem.png"), 1, bat.anon
        )
        r["detalhe"] = f"mensagem: {s.mensagens[-1] if s.mensagens else '(nenhuma)'}"
    if r["ok"] is not True:
        return
    msg = (s.mensagens[-1] if s and s.mensagens else "").lower()
    clara = "sua fila está vazia" in msg and "supervisor" in msg
    res.add(
        A,
        M,
        "a mensagem diz que não há folhas na fila e o que esperar",
        c.OK if clara else c.FALHA,
        f"mensagem: {s.mensagens[-1] if s and s.mensagens else '(nenhuma)'}",
    )


if __name__ == "__main__":
    linhas = rodar()
    falhas = [x for x in linhas if x["ok"] is False]
    print(f"\n{len(linhas)} passos; {falhas and len(falhas) or 0} falhas")
    c.encerrar_qgis(1 if falhas else 0)
