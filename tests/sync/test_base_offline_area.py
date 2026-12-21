"""Base offline: as folhas da fila na atividade ativa, que formam a área do Modo Offline, para cada modelo de carga
(grade, folha inteira, amostra do CQ), com e sem a forma do lote no workspace; e as cargas concluídas desde a entrada
no Modo Offline."""

from __future__ import annotations

import datetime as dt

from feixe.core.dados.local import base
from feixe.sync import geometria
from feixe.sync.geometria import wkb_do_blob

from .conftest import VERSAO, _aud, _u, carga, celula

LIVRE = geometria.retangulo(-47.0, -16.0, -46.5, -15.5)
FOLHA_INTEIRA = geometria.retangulo(-48.5, -16.5, -48.0, -16.0)


def _cenario(ws):
    """Além do cenário do conftest (lotes de folha sem forma, cargas da grade): um lote livre com forma, a folha
    inteira de uma correção (carga manual), as amostras do CQ e uma atividade sem cargas (envio à GCQ)."""
    with ws.transacao() as ex:
        for id_, fase, nome, geracao in ((101, "correcao_inspecao", "Correção de inspeção", "manual"),
                                         (102, "cq", "CQ - Omissão", "amostra_area"),
                                         (103, "envio_gcq", "Envio à GCQ", "nenhuma")):  # fmt: skip
            ex.gravar_remoto("atividade", {"id": id_, "cod_projeto": 5, "id_tema": 1, "fase": fase, "nome": nome,
                                           "geracao": geracao, "ativo": True, "atualizado_em": VERSAO})  # fmt: skip
        ex.gravar_remoto("lote", {"id": 4, "uuid": _u(), "cod_projeto": 5, "id_tema": 1, "id_fluxo": 1, "uf": "DF",
                                  "tipo": "livre", "nome": "Entorno", "geom": LIVRE, **_aud()})  # fmt: skip
        ex.gravar_remoto("lote", {"id": 5, "uuid": _u(), "cod_projeto": 5, "id_tema": 1, "id_fluxo": 1, "uf": "DF",
                                  "tipo": "folha", "id_articulacao_scn": 905, "nome": "2537", "geom": None,
                                  **_aud()})  # fmt: skip
        for id_le, id_lote in ((41, 4), (51, 5), (61, 3)):
            ex.gravar_remoto("lote_etapa", {"id": id_le, "uuid": _u(), "id_lote": id_lote, "id_fluxo_etapa": 10,
                                            "uf": "DF", "instancia": 2, "revisao": 1, "situacao": "em_andamento",
                                            "expor_ocorrencias": False, **_aud()})  # fmt: skip
        ex.gravar_remoto("carga_trabalho", carga(4001, 41, "u_apm", -46.9, -15.9))
        manual = dict(carga(5001, 51, "u_apm", 0, 0), id_atividade=101, geom=FOLHA_INTEIRA)
        ex.gravar_remoto("carga_trabalho", manual)
        for id_carga, x, resp, status in ((6001, -46.80, "u_apm", None), (6002, -46.70, "u_apm", 1),
                                          (6003, -46.60, "u_outro", None)):  # fmt: skip
            ex.gravar_remoto("carga_trabalho", dict(carga(id_carga, 61, resp, x, -15.9), id_atividade=102))
            ex.gravar_remoto("cq_amostra", {"id": id_carga, "uuid": _u(), "id_cq_plano": 1,
                                            "id_carga_trabalho": id_carga, "uf": "DF", "status": status,
                                            **_aud()})  # fmt: skip


def _por_folha(folhas):
    """folha -> WKBs da forma (o workspace guarda blobs do GeoPackage)."""
    return {f["folha"]: sorted(wkb_do_blob(bytes(g)) for g in f["geoms"]) for f in folhas}


def test_grade_em_folha_sem_forma_usa_as_minhas_cargas_pendentes(ws):
    """O caso da homologação: o lote de folha chega sem geometria; a área vem das células da grade."""
    with ws.leitura() as ex:
        folhas = _por_folha(base.folhas_da_fila(ex, [100]))
    # 2534-1: as três cargas minhas pendentes (a de outra pessoa fica de fora); 2535-0: na minha fila, ainda não
    # puxada, com as cargas sem responsável da passagem; 2536: etapa já concluída, fora.
    assert sorted(folhas) == ["2534-1", "2535-0"]
    assert sorted(folhas["2534-1"]) == sorted([celula(-47.90, -15.80), celula(-47.80, -15.80), celula(-47.60, -15.80)])
    assert sorted(folhas["2535-0"]) == sorted([celula(-47.70, -15.70), celula(-47.65, -15.70)])


def test_carga_concluida_nao_entra(ws):
    with ws.transacao() as ex:
        ex.executar("UPDATE carga_trabalho SET concluido = 1 WHERE id IN (1001, 1002, 1003)")
    with ws.leitura() as ex:
        assert sorted(_por_folha(base.folhas_da_fila(ex, [100]))) == ["2535-0"]


def test_lote_livre_usa_a_forma_do_lote(ws):
    _cenario(ws)
    with ws.leitura() as ex:
        folhas = _por_folha(base.folhas_da_fila(ex, [100]))
    assert folhas["Entorno"] == [LIVRE]


def test_folha_inteira_da_carga_manual(ws):
    _cenario(ws)
    with ws.leitura() as ex:
        assert _por_folha(base.folhas_da_fila(ex, [101])) == {"2537-1": [FOLHA_INTEIRA]}


def test_cq_usa_as_minhas_amostras(ws):
    _cenario(ws)
    with ws.leitura() as ex:
        folhas = _por_folha(base.folhas_da_fila(ex, [102], cq=True))
    # As duas amostras minhas, avaliada ou não; a de outro avaliador fica de fora.
    assert sorted(folhas["2536-1"]) == sorted([celula(-46.80, -15.9), celula(-46.70, -15.9)])


def test_atividade_sem_cargas_ou_sem_atividade(ws):
    _cenario(ws)
    with ws.leitura() as ex:
        assert base.folhas_da_fila(ex, []) == []
        assert base.folhas_da_fila(ex, [103]) == []
        assert base.folhas_da_fila(ex, [999]) == []


def test_cargas_concluidas_desde_a_entrada_no_modo_offline(ws):
    """O contador da etiqueta do Modo Offline: as cargas que a pessoa concluiu depois de entrar nele. As de antes, as de
    outra pessoa e a conclusão desfeita não contam."""
    from feixe.core.dados.local import cargas as lc

    with ws.transacao() as ex:
        ex.executar("UPDATE carga_trabalho SET concluido = 1, concluido_em = '2020-01-01T10:00:00.000Z' "
                    "WHERE id = 1001")  # fmt: skip
        entrada = (ex.agora - dt.timedelta(minutes=5)).isoformat()  # o `levado_em` do pacote da base
    with ws.leitura() as ex:
        assert base.concluidas_desde(ex, entrada) == 0
        assert base.concluidas_desde(ex, None) == 0 and base.concluidas_desde(ex, "não é data") == 0
    with ws.transacao() as ex:
        lc.concluir(ex, 1002)
        lc.concluir(ex, 1003)
    with ws.leitura() as ex:
        assert base.concluidas_desde(ex, entrada) == 2
        assert base.concluidas_desde(ex, "2019-12-31T23:00:00-03:00") == 3  # a de antes conta com uma entrada anterior
    with ws.transacao() as ex:
        lc.desfazer(ex, 1003)
    with ws.leitura() as ex:
        assert base.concluidas_desde(ex, entrada) == 1
