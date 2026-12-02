"""B7: pré-seed do catálogo e regras de cadastro de temas e atividades. Transações desfeitas, nos dois bancos."""

from __future__ import annotations

import psycopg2.extras
import pytest
from feixe.core.dados import ErroDados, ExecutorPg
from feixe.core.dados import referencias as dr

from tests.db.migracoes import aplicar
from tests.db.test_regras import Cenario

pytestmark = pytest.mark.db


@pytest.fixture
def amb(banco):
    aplicar(banco)
    with banco.cursor() as cur, banco.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as dcur:
        yield Cenario(cur), ExecutorPg(dcur)


def _recusa(ex, fn, *args):
    ex.cur.execute("SAVEPOINT s")
    with pytest.raises(ErroDados) as e:
        fn(ex, *args)
    ex.cur.execute("ROLLBACK TO SAVEPOINT s")
    return e.value


def test_pre_seed_das_atividades_do_bc100(amb):
    _, ex = amb
    por_nome = {a["nome"]: a for a in dr.atividades(ex) if a["projeto"] == "BC100"}
    assert por_nome["Aquisição BC100 - Hidrografia"]["grade_nivel"] == 5000
    assert por_nome["Aquisição BC100 - Área Densamente Edificada"]["grade_nivel"] == 2500
    assert por_nome["Aquisição BC100 - Posição Geográfica de Localidade"]["grade_nivel"] == 2500
    assert por_nome["Aquisição BC100 - Nome Local"]["grade_nivel"] == 2500
    cq = [a for n, a in por_nome.items() if n.startswith("CQ BC100")]
    # Hidrografia em 5 km; ADE e localidade em 2,5 km (009).
    assert len(cq) == 11 and all(a["medida"] for a in cq)
    assert all(a["grade_nivel"] == (5000 if "Hidrografia" in a["nome"] else 2500) for a in cq)
    assert "CQ BC100 - Área Densamente Edificada - Acurácia Temporal" in por_nome
    acuracia = next(e for e in dr.elementos_cq(ex) if e["nome"] == "Acurácia Temporal")
    assert acuracia["nucleo"] is False
    assert {t["nome"] for t in dr.temas(ex)} >= {
        "Hidrografia",
        "Área Densamente Edificada",
        "Posição Geográfica de Localidade",
        "Nome Local",
    }


def test_camadas_das_atividades_do_bc100(amb):
    _, ex = amb
    linhas = ex.todos(
        "SELECT a.nome, array_agg(c.camada ORDER BY c.camada) AS camadas FROM mapcartacomp.atividade a "
        "JOIN mapcartacomp.atividade_camada c ON c.id_atividade = a.id "
        "JOIN mapcartctrl.t_projeto p ON p.cod_projeto = a.cod_projeto AND p.nom_projeto = 'BC100' GROUP BY 1"
    )
    camadas = {r["nome"]: list(r["camadas"]) for r in linhas}
    assert camadas["Aquisição BC100 - Nome Local"] == ["lml_nome_local_p"]
    assert camadas["Aquisição BC100 - Posição Geográfica de Localidade"] == ["lml_posic_geo_localidade_p"]
    assert camadas["CQ BC100 - Área Densamente Edificada - Omissão"] == ["lml_area_densamente_edificada_a"]
    hid = camadas["Aquisição BC100 - Hidrografia"]
    assert len(hid) == 33 and all(c.startswith("hid_") for c in hid) and "hid_trecho_drenagem_l" in hid


def _nova(cen, **kw):
    base = {"cod_projeto": 5, "id_tema": cen.tema, "fase": "aquisicao", "nome": "teste nova", "geracao": "grade",
            "grade_nivel": 2500}  # fmt: skip
    return {**base, **kw}


def test_criar_atividade_e_validacoes(amb):
    cen, ex = amb
    a = dr.criar_atividade(ex, _nova(cen))
    assert (a["grade_nivel"], a["ativo"], a["em_uso"]) == (2500, True, False)
    assert "já existe" in _recusa(ex, dr.criar_atividade, _nova(cen)).mensagem
    assert _recusa(ex, dr.criar_atividade, _nova(cen, nome="x", grade_nivel=4000)).status == 400
    assert _recusa(ex, dr.criar_atividade, _nova(cen, nome="x", grade_nivel=None)).status == 400
    assert "medida" in _recusa(ex, dr.criar_atividade, _nova(cen, nome="x", fase="cq")).mensagem
    medida = next(e["id"] for e in dr.elementos_cq(ex) if e["nome"] == "Omissão")
    cq = dr.criar_atividade(ex, _nova(cen, nome="teste CQ", fase="cq", geracao="amostra_area", grade_nivel=5000,
                                      id_medidadequalidade=medida))  # fmt: skip
    assert cq["medida"] == "Omissão"


def test_alterar_atividade_em_uso(amb):
    cen, ex = amb
    usada = cen.ativ["aquisicao"]  # está numa etapa do fluxo ativo do cenário
    a = dr.alterar_atividade(ex, usada, {"nome": "teste renomeada", "geracao": "grade", "grade_nivel": 5000})
    assert (a["nome"], a["grade_nivel"]) == ("teste renomeada", 5000)
    assert "fluxo ativo" in _recusa(ex, dr.alterar_atividade, usada, {"ativo": False}).mensagem
    assert "não mudam" in _recusa(ex, dr.alterar_atividade, usada, {"fase": "revisao"}).mensagem
    livre = dr.criar_atividade(ex, _nova(cen, nome="teste livre"))
    assert dr.alterar_atividade(ex, livre["id"], {"fase": "revisao", "ativo": False})["ativo"] is False


def test_temas(amb):
    cen, ex = amb
    t = dr.criar_tema(ex, " Vegetação ")
    assert t["nome"] == "Vegetação"
    assert "já existe" in _recusa(ex, dr.criar_tema, "vegetação").mensagem
    assert "atividades ativas" in _recusa(ex, dr.alterar_tema, cen.tema, None, False).mensagem
    assert dr.alterar_tema(ex, t["id"], "Vegetação nativa", False) == {
        "id": t["id"],
        "nome": "Vegetação nativa",
        "ativo": False,
    }


def test_cq_de_localidade_e_grade_filtrada(amb):
    """009 (D-187): CQ de localidade com as 4 medidas da proposta do DF, na grade de 2,5 km; CQ de ADE na de 2,5 km."""
    _, ex = amb
    linhas = ex.todos(
        "SELECT a.nome, a.grade_nivel, a.universo, array_agg(c.camada) AS camadas FROM mapcartacomp.atividade a "
        "LEFT JOIN mapcartacomp.atividade_camada c ON c.id_atividade = a.id "
        "WHERE a.nome LIKE 'CQ BC100 - Posição Geográfica de Localidade - %%' "
        "OR a.nome LIKE 'CQ BC100 - Área Densamente Edificada - %%' GROUP BY 1, 2, 3"
    )
    por = {r["nome"].split(" - ", 1)[1]: r for r in linhas}
    loc = "Posição Geográfica de Localidade - "
    assert {k for k in por if k.startswith(loc)} == {
        loc + m for m in ("Comissão", "Omissão", "Acurácia Posicional", "Acurácia Temática")
    }
    assert por[loc + "Omissão"]["universo"] == "grade_completa"
    assert por[loc + "Comissão"]["universo"] == por[loc + "Acurácia Temática"]["universo"] == "grade_filtrada"
    assert all(r["grade_nivel"] == 2500 for r in linhas)
    assert list(por[loc + "Comissão"]["camadas"]) == ["lml_posic_geo_localidade_p"]
    ade = "Área Densamente Edificada - "
    assert por[ade + "Comissão"]["universo"] == "grade_filtrada"
    assert por[ade + "Omissão"]["universo"] == "grade_completa"


def test_fluxo_completo_de_ade_localidade_e_nome_local(amb):
    """011 (D-189): correção de inspeção e envio à GCQ nos três temas; correção topológica só na ADE."""
    _, ex = amb
    linhas = ex.todos(
        "SELECT t.nome AS tema, a.fase, count(c.camada) AS camadas FROM mapcartacomp.atividade a "
        "JOIN mapcartacomp.tema t ON t.id = a.id_tema "
        "LEFT JOIN mapcartacomp.atividade_camada c ON c.id_atividade = a.id "
        "WHERE a.fase IN ('correcao_inspecao', 'correcao_topologica', 'envio_gcq') "
        "AND t.nome IN ('Área Densamente Edificada', 'Posição Geográfica de Localidade', 'Nome Local') GROUP BY 1, 2"
    )
    fases = {(r["tema"], r["fase"]) for r in linhas}
    assert fases == {
        ("Área Densamente Edificada", "correcao_inspecao"), ("Área Densamente Edificada", "correcao_topologica"),
        ("Área Densamente Edificada", "envio_gcq"),
        ("Posição Geográfica de Localidade", "correcao_inspecao"), ("Posição Geográfica de Localidade", "envio_gcq"),
        ("Nome Local", "correcao_inspecao"), ("Nome Local", "envio_gcq"),
    }  # fmt: skip
    assert all(r["camadas"] == 1 for r in linhas)
