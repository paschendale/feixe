"""Supervisão › CQ: o CQ do fluxo inteiro, com as passagens de CQ de cada lote mesmo depois da decisão. Transações
desfeitas, nos dois bancos. Cenário de `test_cq_resultado` (planos com Ac 2 por elemento)."""

from __future__ import annotations

import uuid

import pytest
from feixe.core.dados import ErroDados
from feixe.core.dados import cargas as dc
from feixe.core.dados import cq_fluxo as dcf
from feixe.core.dados import fluxos as df

from tests.db.test_cq_resultado import _avaliar, _folha_avaliada, _passagem, amb  # noqa: F401

pytestmark = pytest.mark.db


def _folha(cen, ex, cd_mi):
    return ex.um(
        "INSERT INTO mapcartacomp.lote (uuid, cod_projeto, id_tema, id_fluxo, uf, tipo, id_articulacao_scn, nome) "
        "SELECT %s, 5, %s, %s, 'DF', 'folha', id_articulacao_scn, %s FROM mapcartctrl.v_articulacao_scn_100000 "
        "WHERE cd_mi = %s RETURNING id",
        (str(uuid.uuid4()), cen.tema, cen.fluxo, cd_mi, cd_mi),
    )["id"]


def test_cq_do_fluxo_mostra_as_decididas(amb):  # noqa: F811
    cen, ex = amb
    aprovada, esperando = _folha(cen, ex, "2535"), _folha(cen, ex, "2536")
    antes = ex.um(
        "INSERT INTO mapcartacomp.lote (uuid, cod_projeto, id_tema, id_fluxo, uf, tipo, nome) "
        "VALUES (%s, 5, %s, %s, 'DF', 'livre', 'lote sem CQ') RETURNING id",
        (str(uuid.uuid4()), cen.tema, cen.fluxo),
    )["id"]
    _passagem(cen, antes, "aquisicao", "em_andamento")
    # 2534: reprovada no 1º CQ, nova revisão, e o 2º CQ em avaliação (falta uma amostra por plano).
    _, le1 = _folha_avaliada(cen, ex, nao_conformes={"Comissão": 3})
    d = df.decidir_cq(ex, "DF", cen.lote, "nova_revisao", "comissão acima do aceito")
    cen.mudar(d["id_lote_etapa_nova"], "concluida")
    le2 = _passagem(cen, cen.lote, "cq", "pendente")
    dc.preparar(ex, "DF", [le2])
    cen.mudar(le2, "em_andamento")
    _avaliar(ex, le2, {"Omissão": 1}, todas=False)
    # 2535 aprovada (segue para a correção de inspeção); 2536 avaliada, esperando a decisão.
    _folha_avaliada(cen, ex, lote=aprovada, nao_conformes={"Omissão": 1})
    df.decidir_cq(ex, "DF", aprovada, "aprovar", "dentro do aceito")
    _folha_avaliada(cen, ex, lote=esperando, nao_conformes={"Omissão": 3})

    r = dcf.fluxo(ex, "DF", cen.fluxo)
    lotes = {lo["id_lote"]: lo for lo in r["lotes"]}
    assert {i: lo["estado"] for i, lo in lotes.items()} == {
        cen.lote: "em_avaliacao", aprovada: "aprovada", esperando: "esperando", antes: "antes"}  # fmt: skip

    p1, p2 = lotes[cen.lote]["passagens"]
    assert (p1["id_lote_etapa"], p1["ordem"], p1["decisao"]) == (le1, 1, "reprovada")
    assert p1["cq"]["resultado"] == "reprovado"
    assert p1["decidida_em"] is not None and p1["folha_revisao"].endswith("-1")
    assert (p2["id_lote_etapa"], p2["ordem"], p2["decisao"], p2["decidida_em"]) == (le2, 2, None, None)
    assert p2["cq"]["faltam"] == 3 and p2["folha_revisao"].endswith("-2")
    assert lotes[cen.lote]["agora"]["etapa"] == p2["etapa"]

    (pa,) = lotes[aprovada]["passagens"]
    assert pa["decisao"] == "aprovada" and pa["cq"]["resultado"] == "aprovado"
    assert lotes[aprovada]["agora"]["situacao"] in ("pendente", "em_andamento")
    assert lotes[aprovada]["agora"]["etapa"] != pa["etapa"]  # já está na etapa seguinte
    assert lotes[antes]["passagens"] == [] and lotes[antes]["agora"]["situacao"] == "em_andamento"

    # Por elemento: a passagem mais recente de cada lote (2º CQ da 2534, 1º das outras duas).
    om = next(e for e in r["elementos"] if e["elemento"] == "Omissão")
    assert om["lotes"] == 3 and om["acima"] == 1  # só a 2536 (3 > Ac 2)
    assert om["nao_conformes"] == 1 + 1 + 3 and om["avaliadas"] == 19 + 20 + 20
    co = next(e for e in r["elementos"] if e["elemento"] == "Comissão")
    assert co["acima"] == 0  # a reprovação da 2534 foi no 1º CQ, que não é mais a passagem mais recente


def test_cq_de_fluxo_de_outra_unidade_nao_abre(amb):  # noqa: F811
    cen, ex = amb
    with pytest.raises(ErroDados) as e:
        dcf.fluxo(ex, "BA", cen.fluxo)
    assert e.value.status == 404
    assert dcf.fluxo(ex, None, cen.fluxo)["id_fluxo"] == cen.fluxo  # gerente vê todas


def test_cq_convertido_sem_decisao_conta_pela_revisao_seguinte(amb):  # noqa: F811
    """Como no DF convertido: o CQ concluído sem decisão gravada seguido da aquisição reaberta na revisão seguinte é
    nova revisão; seguido da correção de inspeção ou de uma revisão pontual, na mesma revisão, é aprovada."""
    cen, ex = amb
    voltou, seguiu, pontual = cen.lote, _folha(cen, ex, "2535"), _folha(cen, ex, "2536")
    for lote in (voltou, seguiu, pontual):
        _passagem(cen, lote, "aquisicao", "concluida")
        _passagem(cen, lote, "cq", "concluida")
    _passagem(cen, voltou, "aquisicao", "em_andamento")
    _passagem(cen, seguiu, "correcao_inspecao", "em_andamento")
    cen.etapa["revisao"] = ex.um(
        "INSERT INTO mapcartacomp.fluxo_etapa (id_fluxo, ordem, fase, nome, repetivel) "
        "VALUES (%s, 99, 'revisao', 'Revisão pontual', true) RETURNING id",
        (cen.fluxo,),
    )["id"]
    _passagem(cen, pontual, "revisao", "em_andamento")

    lotes = {lo["id_lote"]: lo for lo in dcf.fluxo(ex, "DF", cen.fluxo)["lotes"]}
    (pv,) = lotes[voltou]["passagens"]
    assert pv["decisao"] == "reprovada" and pv["folha_revisao"].endswith("-1")
    assert lotes[voltou]["agora"]["folha_revisao"].endswith("-2")
    assert lotes[voltou]["estado"] == "nova_revisao"
    assert [p["decisao"] for p in lotes[seguiu]["passagens"]] == ["aprovada"]
    assert [p["decisao"] for p in lotes[pontual]["passagens"]] == ["aprovada"]
    assert lotes[pontual]["agora"]["folha_revisao"].endswith("-1")
