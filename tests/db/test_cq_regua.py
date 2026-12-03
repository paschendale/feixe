"""Régua do CQ (D-193): trocar o LQA ou a fração crítica da etapa de CQ no fluxo recalcula o Ac dos planos das passagens
abertas, sem novo sorteio, com prévia e uma linha no histórico. Transações desfeitas, nos dois bancos.

Cenário de `test_cq_resultado`: etapa de CQ com nível II e LQA 4% (N em torno de 112, letra F, n=20, Ac=2).
"""

from __future__ import annotations

import pytest
from feixe.core.dados import ErroDados
from feixe.core.dados import cq as dq

from tests.db.test_cq_resultado import _folha_avaliada, _hist, amb  # noqa: F401

pytestmark = pytest.mark.db


def _plano(ex, le, medida):
    return ex.um(
        "SELECT p.id, p.lqa::float8 AS lqa, p.numero_aceitacao_ac AS ac, p.fracao_critica::float8 AS fc, "
        "p.tamanho_amostra_n AS n, p.letra_codigo AS letra, p.resultado, p.semente FROM mapcartacomp.cq_plano p "
        "JOIN mapcartacomp.atividade a ON a.id = p.id_atividade "
        "JOIN mapcartctrl.t_qua_medidadequalidade m ON m.id = a.id_medidadequalidade "
        "WHERE p.id_lote_etapa = %s AND m.nome = %s",
        (le, medida),
    )


def test_previa_e_aplicacao_pela_etapa_do_fluxo(amb):  # noqa: F811
    cen, ex = amb
    _, le_cq = _folha_avaliada(cen, ex, nao_conformes={"Comissão": 2})
    antes = _plano(ex, le_cq, "Comissão")
    assert (antes["letra"], antes["n"], antes["ac"], antes["resultado"]) == ("F", 20, 2, "aprovado")

    # O fluxo passa a usar 2,5%: a prévia mostra a folha reprovada pelo Ac novo (1), sem gravar nada.
    pre = dq.regua(ex, "DF", id_fluxo_etapa=cen.etapa["cq"], padrao={"lqa": "2,5", "fracao_critica": "2,5"})
    (it,) = pre["itens"]
    assert it["id_lote_etapa"] == le_cq and it["muda"] and it["erro"] is None
    assert (it["resultado_antes"], it["resultado_depois"]) == ("aprovado", "reprovado")
    com = next(p for p in it["planos"] if p["elemento"] == "Comissão")
    assert (com["ac_antes"], com["ac_depois"], com["lqa_depois"], com["fracao_depois"]) == (2, 1, 2.5, 2.5)
    assert "Comissão: aceita até 2 → 1 (2 não conformes)" in it["frase"]
    assert pre["mudam"] == 1 and pre["mudam_resultado"] == 1
    assert _plano(ex, le_cq, "Comissão")["ac"] == 2

    # Aplicar: só Ac, LQA e fração mudam; a letra, o n e a semente ficam, e o banco recalcula o resultado.
    dq.regua(ex, "DF", id_fluxo_etapa=cen.etapa["cq"], padrao={"lqa": 2.5, "fracao_critica": 2.5}, previa=False)
    depois = _plano(ex, le_cq, "Comissão")
    assert (depois["ac"], depois["lqa"], depois["fc"], depois["resultado"]) == (1, 2.5, 2.5, "reprovado")
    assert (depois["letra"], depois["n"], depois["semente"]) == ("F", 20, antes["semente"])
    assert dq.resultados(ex, [le_cq])[le_cq]["resultado"] == "reprovado"
    (h,) = [h for h in _hist(ex, le_cq) if h["acao"] == "cq_regua"]
    assert h["observacao"].startswith("Régua do CQ trocada (LQA 4% → 2,5%, fração crítica 4% → 2,5%).")
    assert h["observacao"].endswith("Resultado: aprovada → reprovada.")

    # Aplicar de novo não muda nada nem repete o histórico.
    r = dq.regua(ex, "DF", id_fluxo_etapa=cen.etapa["cq"], padrao={"lqa": 2.5, "fracao_critica": 2.5}, previa=False)
    assert r["mudam"] == 0 and len([h for h in _hist(ex, le_cq) if h["acao"] == "cq_regua"]) == 1


def test_gaveta_oferece_a_regua_do_fluxo_e_aplica_so_na_passagem(amb):  # noqa: F811
    cen, ex = amb
    _, le_cq = _folha_avaliada(cen, ex, nao_conformes={"Comissão": 2})
    assert dq.planos(ex, "DF", le_cq)["regua_nova"] is None
    # A GGC troca o padrão da etapa depois que os planos foram criados: a gaveta oferece a régua nova.
    ex.executar("UPDATE mapcartacomp.fluxo_etapa SET lqa = 2.5 WHERE id = %s", (cen.etapa["cq"],))
    nova = dq.planos(ex, "DF", le_cq)["regua_nova"]
    assert nova["lqa"] == 2.5 and nova["resultado_depois"] == "reprovado"
    # Sem padrão no corpo, vale o padrão atual da etapa; a fração vazia na etapa é a de cada elemento (4%).
    dq.regua(ex, "DF", ids_le=[le_cq], previa=False)
    assert _plano(ex, le_cq, "Comissão")["ac"] == 1 and _plano(ex, le_cq, "Comissão")["fc"] == 4.0
    assert dq.planos(ex, "DF", le_cq)["regua_nova"] is None


def test_passagem_decidida_nao_muda_e_outra_unidade_recusa(amb):  # noqa: F811
    cen, ex = amb
    _, le_cq = _folha_avaliada(cen, ex, nao_conformes={"Comissão": 2})
    with pytest.raises(ErroDados):
        dq.regua(ex, "GO", ids_le=[le_cq])
    with pytest.raises(ErroDados):
        dq.regua(ex, "DF", ids_le=[le_cq], padrao={"lqa": 3})  # LQA fora do Quadro 6
    cen.mudar(le_cq, "concluida")
    (it,) = dq.regua(ex, "DF", ids_le=[le_cq], padrao={"lqa": 2.5, "fracao_critica": None})["itens"]
    assert not it["muda"] and "já foi decidido" in it["erro"]
    # Pela etapa do fluxo, a passagem encerrada nem entra.
    assert dq.regua(ex, "DF", id_fluxo_etapa=cen.etapa["cq"], padrao={"lqa": 2.5})["itens"] == []
