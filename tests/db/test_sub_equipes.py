"""D-194: sub-equipes da unidade (pessoas + etapas) e a sugestão de quem recebe pela sub-equipe da etapa."""

from __future__ import annotations

import pytest
from feixe.core.dados import filas as dfi
from feixe.core.dados import fluxos as df
from feixe.core.dados import sub_equipes as dse

from tests.db.test_atribuir import _recusa, amb  # noqa: F401  (fixture)

pytestmark = pytest.mark.db


def _sub_da_etapa(ex, id_etapa):
    return ex.um("SELECT id_sub_equipe FROM mapcartacomp.fluxo_etapa WHERE id = %s", (id_etapa,))["id_sub_equipe"]


def test_salvar_listar_e_excluir(amb):  # noqa: F811
    cen, ex = amb
    s = dse.salvar(ex, "DF", None, " Teste hidro ", ["t_apm_b"], [cen.etapa["aquisicao"]])
    assert _sub_da_etapa(ex, cen.etapa["aquisicao"]) == s["id"]
    item = next(x for x in dse.listar(ex, "DF")["itens"] if x["id"] == s["id"])
    assert item["nome"] == "Teste hidro" and [p["conta"] for p in item["pessoas"]] == ["t_apm_b"]
    assert [e["id"] for e in item["etapas"]] == [cen.etapa["aquisicao"]]
    # Nome repetido, pessoa de outra UF e etapa de fluxo de outra UF são recusados.
    assert "já existe" in _recusa(ex, dse.salvar, "DF", None, "teste HIDRO", [], []).mensagem
    assert "não é da equipe" in _recusa(ex, dse.salvar, "DF", s["id"], "Teste hidro", ["t_go"], []).mensagem
    assert "outra unidade" in _recusa(ex, dse.salvar, "GO", None, "x", [], [cen.etapa["cq"]]).mensagem
    # Uma sub-equipe por etapa: marcar a etapa noutra sub-equipe passa a etapa para ela.
    outra = dse.salvar(ex, "DF", None, "Teste outra", ["t_apm_a"], [cen.etapa["aquisicao"], cen.etapa["cq"]])
    assert outra["etapas_movidas"] == 1 and _sub_da_etapa(ex, cen.etapa["aquisicao"]) == outra["id"]
    # Desmarcar volta a etapa para toda a equipe; excluir também.
    dse.salvar(ex, "DF", outra["id"], "Teste outra", ["t_apm_a"], [cen.etapa["cq"]])
    assert _sub_da_etapa(ex, cen.etapa["aquisicao"]) is None
    dse.excluir(ex, "DF", outra["id"])
    assert _sub_da_etapa(ex, cen.etapa["cq"]) is None


def test_quem_esta_fora_da_equipe_fica_na_sub_equipe(amb):  # noqa: F811
    from feixe.core.dados import cargas as dc

    cen, ex = amb
    s = dse.salvar(ex, "DF", None, "Teste fora", ["t_apm_a", "t_apm_b"], [])
    dc.marcar_fora(ex, "DF", "t_apm_b", True)
    dse.salvar(ex, "DF", s["id"], "Teste fora", ["t_apm_a"], [])  # o editor não mostra quem está fora
    item = next(x for x in dse.listar(ex, "DF")["itens"] if x["id"] == s["id"])
    assert {(p["conta"], p["fora_da_equipe"]) for p in item["pessoas"]} == {("t_apm_a", False), ("t_apm_b", True)}


def test_editor_de_fluxo_escolhe_a_sub_equipe(amb):  # noqa: F811
    cen, ex = amb
    s = dse.salvar(ex, "DF", None, "Teste fluxo", ["t_apm_a"], [])
    f = next(x for x in df.listar(ex, "DF") if x["id"] == cen.fluxo)
    etapas = [{**e, "atividades": [a["id"] for a in e["atividades"]]} for e in f["etapas"]]
    for e in etapas:
        e.pop("id_sub_equipe")
    etapas[0]["id_sub_equipe"] = s["id"]
    novo = df.alterar(ex, "DF", cen.fluxo, None, None, etapas)
    pares = [(e["id_sub_equipe"], e["sub_equipe"]) for e in novo["etapas"]]
    assert pares[:2] == [(s["id"], "Teste fluxo"), (None, None)]
    # Sem a chave, a etapa mantém a sub-equipe; sub-equipe de outra UF é recusada.
    etapas[0].pop("id_sub_equipe")
    assert df.alterar(ex, "DF", cen.fluxo, None, None, etapas)["etapas"][0]["id_sub_equipe"] == s["id"]
    etapas[0]["id_sub_equipe"] = -1
    assert "sub-equipe" in _recusa(ex, df.alterar, "DF", cen.fluxo, None, None, etapas).mensagem


def test_sugestao_sai_da_sub_equipe_e_repete_nela(amb):  # noqa: F811
    cen, ex = amb
    le = cen.passagem("aquisicao", "em_andamento")
    cen.carga(le, x=-44.5)
    s = dse.salvar(ex, "DF", None, "Teste sugestão", ["t_apm_b"], [cen.etapa["aquisicao"]])
    (f,) = dfi.sugestao(ex, "DF", [cen.lote])["folhas"]
    assert f["sugerida"] == "t_apm_b"
    assert f["sub_equipe"] == {"id": s["id"], "nome": "Teste sugestão", "contas": ["t_apm_b"]}
    # Revisão às cegas vale mais: quem fez a passagem anterior da folha só recebe se ninguém mais puder.
    ex.executar("UPDATE mapcartacomp.lote_etapa SET situacao = 'concluida' WHERE id = %s", (le,))
    ex.executar("UPDATE mapcartacomp.carga_trabalho SET responsavel = 't_apm_b' WHERE id_lote_etapa = %s", (le,))
    le2 = cen.passagem("aquisicao", "em_andamento", instancia=2)
    cen.carga(le2, x=-44.45)
    (f,) = dfi.sugestao(ex, "DF", [cen.lote])["folhas"]
    assert f["sugerida"] not in (None, "t_apm_b")


def test_sub_equipe_escolhida_no_dialogo(amb):  # noqa: F811
    """D-198: o supervisor troca, no diálogo de distribuir, a sub-equipe de onde a sugestão sai."""
    cen, ex = amb
    le = cen.passagem("aquisicao", "em_andamento")
    cen.carga(le, x=-44.5)
    da_etapa = dse.salvar(ex, "DF", None, "Da etapa", ["t_apm_a"], [cen.etapa["aquisicao"]])
    outra = dse.salvar(ex, "DF", None, "Outra", ["t_apm_b"], [])
    (f,) = dfi.sugestao(ex, "DF", [cen.lote])["folhas"]
    assert (f["sugerida"], f["sub_equipe"]["id"]) == ("t_apm_a", da_etapa["id"])
    (f,) = dfi.sugestao(ex, "DF", [cen.lote], sub_equipe=outra["id"])["folhas"]
    assert (f["sugerida"], f["sub_equipe"]["nome"]) == ("t_apm_b", "Outra")
    (f,) = dfi.sugestao(ex, "DF", [cen.lote], sub_equipe=0)["folhas"]
    assert f["sub_equipe"] is None and f["sugerida"]
    assert _recusa(ex, dfi.sugestao, "DF", [cen.lote], sub_equipe=999999).status == 400


def test_tirar_da_sub_equipe_e_redistribuir_nela(amb):  # noqa: F811
    """D-204: quem sai da sub-equipe deixa os lotes das etapas dela para redistribuir entre quem ficou."""
    cen, ex = amb
    le = cen.passagem("aquisicao", "em_andamento")
    cen.carga(le, x=-44.5)
    cen.carga(le, x=-44.45)
    ex.executar("UPDATE mapcartacomp.carga_trabalho SET responsavel = 't_apm_a' WHERE id_lote_etapa = %s", (le,))
    s = dse.salvar(ex, "DF", None, "Teste saída", ["t_apm_a", "t_apm_b"], [cen.etapa["aquisicao"]])
    assert s["lotes_de_quem_saiu"] == []
    # Sem a sub-equipe escolhida no diálogo, o lote fica com quem está (pode ter sido dado de propósito).
    s = dse.salvar(ex, "DF", s["id"], "Teste saída", ["t_apm_b"], [cen.etapa["aquisicao"]])
    assert s["lotes_de_quem_saiu"] == [cen.lote]
    (f,) = dfi.sugestao(ex, "DF", [cen.lote])["folhas"]
    assert f["sugerida"] is None and [p["conta"] for p in f["com"]] == ["t_apm_a"]
    # Com ela escolhida, o lote vem sugerido para quem ficou, e distribuir tira as pendentes de quem saiu.
    (f,) = dfi.sugestao(ex, "DF", [cen.lote], sub_equipe=s["id"])["folhas"]
    assert f["sugerida"] == "t_apm_b"
    dfi.distribuir_uma(ex, "DF", le, "t_apm_b")
    resp = ex.todos("SELECT DISTINCT responsavel FROM mapcartacomp.carga_trabalho WHERE id_lote_etapa = %s", (le,))
    assert {r["responsavel"] for r in resp} <= {"t_apm_b", None}
    # Lote com alguém da sub-equipe não é mexido, mesmo com ela escolhida.
    (f,) = dfi.sugestao(ex, "DF", [cen.lote], sub_equipe=s["id"])["folhas"]
    assert f["sugerida"] in (None, "t_apm_b")
