"""Feedback do CQ (D-208), nos dois bancos, em transações desfeitas: a carga avaliada da ocorrência pela atividade
inspecionada (013) e as camadas base das ocorrências pelas camadas vinculadas ao fluxo do CQ (`dados.feedback`)."""

from __future__ import annotations

import uuid

import psycopg2.extras
import pytest
from feixe.core import grade
from feixe.core.dados import ExecutorPg
from feixe.core.dados import feedback as fb

from tests.db.migracoes import aplicar
from tests.db.test_cq_schema import _ocorrencia
from tests.db.test_regras import Cenario, _um

pytestmark = pytest.mark.db

CAMADA_CQ, CAMADA_OUTRA = "lml_teste_fb_p", "lml_outra_fb_p"
BASE = "teste_feixe_fb_base"


@pytest.fixture
def cen(banco):
    aplicar(banco)
    with banco.cursor() as cur:
        c = Cenario(cur)
        c.conn = banco
        yield c


def _camada(cur, atividade, camada):
    cur.execute("INSERT INTO mapcartacomp.atividade_camada (id_atividade, camada) VALUES (%s, %s)", (atividade, camada))


def _segunda_atividade(cen):
    """Uma segunda atividade na etapa de aquisição (como a revisão de hidrografia, com uma pela grade e uma manual),
    que trabalha outra camada."""
    outra = _um(
        cen.cur,
        "INSERT INTO mapcartacomp.atividade (cod_projeto, id_tema, fase, nome) "
        "VALUES (5, %s, 'aquisicao', 'teste aquisição manual') RETURNING id",
        (cen.tema,),
    )
    cen.cur.execute(
        "INSERT INTO mapcartacomp.fluxo_etapa_atividade (id_fluxo_etapa, id_atividade) VALUES (%s, %s)",
        (cen.etapa["aquisicao"], outra),
    )
    return outra


def test_ocorrencia_vai_para_a_carga_da_atividade_inspecionada(cen):
    """Antes (006), a carga de menor id que contém o ponto, de qualquer atividade: aqui, a da outra atividade (e de
    outra pessoa). Agora, a da atividade que trabalha a camada que o CQ inspeciona."""
    cur = cen.cur
    outra = _segunda_atividade(cen)
    _camada(cur, cen.ativ["aquisicao"], CAMADA_CQ)
    _camada(cur, outra, CAMADA_OUTRA)
    _camada(cur, cen.ativ_cq["Omissão"], CAMADA_CQ)
    aq = cen.passagem("aquisicao", "concluida")
    errada = cen.carga(aq, responsavel="op_outra", concluido=True, atividade=outra)  # menor id
    certa = cen.carga(aq, responsavel="op_certa", concluido=True)
    cq = cen.passagem("cq", "em_andamento")
    amostra = cen.carga(cq, plano=cen.plano(cq, "Omissão", 0))
    # Sem a amostra, nada diz a atividade: o desempate de antes (a de dois argumentos, da conversão do DF).
    ponto = "ST_SetSRID(ST_MakePoint(-44.475, -19.975), 4674)"
    assert _um(cur, f"SELECT mapcartacomp.f_carga_avaliada(%s, {ponto})", (cq,)) == errada
    assert _ocorrencia(cur, cen.lote, -44.475, -19.975, carga=amostra)[2] == certa
    assert errada < certa


def test_prefere_a_carga_com_responsavel_e_pela_grade(cen):
    """Sem camada que decida: a carga com dono antes da sem dono, e a da grade (com geocódigo) antes da carga do
    lote inteiro."""
    cur = cen.cur
    aq = cen.passagem("aquisicao", "concluida")
    sem_dono = cen.carga(aq)
    com_dono = cen.carga(aq, responsavel="op_1", concluido=True)
    cq = cen.passagem("cq", "em_andamento")
    amostra = cen.carga(cq, plano=cen.plano(cq, "Omissão", 0))
    assert sem_dono < com_dono
    assert _ocorrencia(cur, cen.lote, -44.475, -19.975, carga=amostra)[2] == com_dono

    aq2 = cen.passagem("aquisicao", "concluida", instancia=2)
    lote_inteiro = cen.carga(aq2, responsavel="op_lote")
    celula = grade.celula_do_ponto(5000, -44.475, -19.975)
    pela_grade = cen.carga(aq2, responsavel="op_grade", geocodigo=celula)
    cq2 = cen.passagem("cq", "em_andamento", instancia=2)
    amostra2 = cen.carga(cq2, plano=cen.plano(cq2, "Omissão", 0))
    assert lote_inteiro < pela_grade
    assert _ocorrencia(cur, cen.lote, -44.475, -19.975, carga=amostra2)[2] == pela_grade


def _base(cen):
    """Uma base cartográfica de teste: a camada do CQ com uma feição no lote e uma vinculada sem feição ali."""
    cur = cen.cur
    cur.execute(f"CREATE SCHEMA {BASE}")
    for nome in (CAMADA_CQ, CAMADA_OUTRA):
        cur.execute(f"CREATE TABLE {BASE}.{nome} (id serial PRIMARY KEY, nome text, geom geometry(Point, 4674))")
    ponto = "INSERT INTO {}.{} (nome, geom) VALUES (%s, ST_SetSRID(ST_MakePoint(%s, %s), 4674))"
    cur.execute(ponto.format(BASE, CAMADA_CQ), ("Vila", -44.47, -19.97))
    cur.execute(ponto.format(BASE, CAMADA_OUTRA), ("Longe", -60.0, -5.0))
    cur.execute(
        "INSERT INTO mapcartacomp.base_cartografica (cod_projeto, uf, esquema) VALUES (5, 'DF', %s) "
        "ON CONFLICT (cod_projeto, uf) DO UPDATE SET esquema = EXCLUDED.esquema",
        (BASE,),
    )


def test_camadas_base_pelas_camadas_vinculadas_ao_fluxo_do_cq(cen):
    """A base de uma ocorrência: as camadas da atividade de CQ da amostra que existem na base e têm feição na
    extensão do lote. A vinculada que a base não tem vai em `faltam`; a de outra medida do mesmo CQ não entra."""
    cur = cen.cur
    _base(cen)
    _camada(cur, cen.ativ_cq["Omissão"], CAMADA_CQ)
    _camada(cur, cen.ativ_cq["Omissão"], CAMADA_OUTRA)
    _camada(cur, cen.ativ_cq["Omissão"], "lml_nao_existe_p")
    _camada(cur, cen.ativ_cq["Comissão"], "lml_de_outra_medida_p")
    aq = cen.passagem("aquisicao", "concluida")
    cen.carga(aq, responsavel="op_1", concluido=True)
    cq = cen.passagem("cq", "em_andamento")
    amostra = cen.carga(cq, plano=cen.plano(cq, "Omissão", 0))
    oc = _uuid_ocorrencia(cur, cen, amostra)
    with cen.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as dc:
        r = fb.camadas_base(ExecutorPg(dc), [oc])
    assert [c["camada"] for c in r["camadas"]] == [CAMADA_CQ]
    c = r["camadas"][0]
    assert (c["esquema"], c["geom"], c["srid"], c["chave"]) == (BASE, "geom", 4674, "id")
    assert c["tipo"] == "POINT" and c["filtro"].startswith('"geom" && ST_MakeEnvelope(')
    assert r["faltam"] == [f"{BASE}.lml_nao_existe_p"]
    xmin, ymin, xmax, ymax = r["extensao"]
    assert xmin < -44.475 < xmax and ymin < -19.975 < ymax
    # O filtro da camada no QGIS é o mesmo SQL: pega a feição do lote.
    assert _um(cur, f"SELECT count(*) FROM {BASE}.{CAMADA_CQ} WHERE {c['filtro']}") == 1
    # Sem ocorrência, nada (e nenhuma consulta pesada).
    with cen.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as dc:
        assert fb.camadas_base(ExecutorPg(dc), []) == {"camadas": [], "extensao": None, "faltam": []}


def _uuid_ocorrencia(cur, cen, amostra):
    u = str(uuid.uuid4())
    cur.execute(
        "INSERT INTO mapcartacomp.cq_inspecao (uuid, id_lote, id_carga_trabalho, geom) "
        "VALUES (%s, %s, %s, ST_SetSRID(ST_MakePoint(-44.475, -19.975), 4674))",
        (u, cen.lote, amostra),
    )
    return u


def test_ciencia_por_atividade_desligada_em_hidrografia_e_mantida_ao_reaplicar(banco):
    """013 (D-212): a coluna nasce ligada, com Hidrografia desligada; reaplicar a migração não desfaz o que o gerente
    mudou depois no Catálogo."""
    aplicar(banco, ate=12)
    with banco.cursor() as cur:
        cur.execute("ALTER TABLE mapcartacomp.atividade DROP COLUMN IF EXISTS ciencia")
        cur.execute("SELECT id FROM mapcartacomp.tema WHERE nome = 'Hidrografia'")
        linha = cur.fetchone()
        novo_tema = "INSERT INTO mapcartacomp.tema (nome) VALUES (%s) RETURNING id"
        hidro = linha[0] if linha else _um(cur, novo_tema, ("Hidrografia",))
        outro = _um(cur, novo_tema, ("teste_ciencia",))
        sql = (
            "INSERT INTO mapcartacomp.atividade (cod_projeto, id_tema, fase, nome) "
            "VALUES (5, %s, 'aquisicao', %s) RETURNING id"
        )
        a_hidro, a_outro = _um(cur, sql, (hidro, "teste ciência h")), _um(cur, sql, (outro, "teste ciência o"))

        def ciencia():
            cur.execute("SELECT id, ciencia FROM mapcartacomp.atividade WHERE id IN (%s, %s)", (a_hidro, a_outro))
            return dict(cur.fetchall())

        aplicar(banco, ate=13)
        assert ciencia() == {a_hidro: False, a_outro: True}
        cur.execute("UPDATE mapcartacomp.atividade SET ciencia = NOT ciencia WHERE id IN (%s, %s)", (a_hidro, a_outro))
        aplicar(banco, ate=13)
        assert ciencia() == {a_hidro: True, a_outro: False}
        novo = _um(cur, sql, (outro, "teste ciência n"))
        cur.execute("SELECT ciencia FROM mapcartacomp.atividade WHERE id = %s", (novo,))
        assert cur.fetchone()[0] is True
