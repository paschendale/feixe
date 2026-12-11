"""Base offline: as folhas da fila na atividade ativa, que formam a área do Trabalhar offline."""

from __future__ import annotations

from feixe.core.dados.local import base
from feixe.sync import geometria

from .conftest import VERSAO


def _com_geometria(ws):
    with ws.transacao() as ex:
        uuids = {r["id"]: r["uuid"] for r in ex.todos("SELECT id, uuid FROM lote")}
        for id_lote, nome, x in ((1, "2534", -48.0), (2, "2535", -47.5), (3, "2536", -47.0)):
            ex.gravar_remoto("lote", {"id": id_lote, "uuid": uuids[id_lote], "cod_projeto": 5, "id_tema": 1,
                                      "id_fluxo": 1, "uf": "DF", "tipo": "folha", "id_articulacao_scn": 900 + id_lote,
                                      "nome": nome, "geom": geometria.retangulo(x, -16.0, x + 0.5, -15.5),
                                      "criado_em": VERSAO, "criado_por": "sup", "atualizado_em": VERSAO,
                                      "atualizado_por": "sup"})  # fmt: skip


def test_folhas_com_carga_pendente_e_da_fila(ws):
    _com_geometria(ws)
    with ws.leitura() as ex:
        folhas = base.folhas_da_fila(ex, [100])
    # 2534-1: cargas minhas pendentes; 2535-0: na minha fila, ainda não puxada; 2536: etapa já concluída
    assert [f["folha"] for f in folhas] == ["2534-1", "2535-0"]
    assert all(f["geom"] for f in folhas)


def test_sem_atividade_ou_de_outra_atividade(ws):
    _com_geometria(ws)
    with ws.leitura() as ex:
        assert base.folhas_da_fila(ex, []) == []
        assert base.folhas_da_fila(ex, [999]) == []


def test_lote_sem_geometria_fica_de_fora(ws):
    with ws.leitura() as ex:
        assert base.folhas_da_fila(ex, [100]) == []
