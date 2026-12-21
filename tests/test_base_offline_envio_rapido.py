"""O envio da base mais leve no banco, sem QGIS e sem banco: o SRID do tipo da coluna (sem o `geometry_columns`), o
filtro pela chave no tipo dela (o índice da chave primária vale), a camada sem nada a enviar que não consulta o banco e
a espera pela sincronização de segundo plano."""

from __future__ import annotations

import pytest
from feixe.base_offline import banco as b
from feixe.base_offline import diferencas as d
from feixe.base_offline.pacote import CamadaPacote

CAMADA = CamadaPacote(layer_id="l", nome="Trechos", tabela="trecho", provider="postgres", fonte="", editavel=True,
                      esquema="bc", tabela_banco="trecho", chave="id", coluna_geom="geom",
                      colunas=["id", "nome"])  # fmt: skip


def test_srid_vem_do_tipo_da_coluna():
    assert b.srid_do_tipo("geometry(MultiLineString,4674)") == 4674
    assert b.srid_do_tipo("geometry(PointZ, 31983)") == 31983
    assert b.srid_do_tipo("geography(Point,4326)") == 4326
    for sem in ("geometry", "geometry(Point)", "", None, "integer"):
        assert b.srid_do_tipo(sem) == 0  # aí vale o Find_SRID


def test_filtro_da_chave_usa_o_tipo_da_coluna():
    assert b._onde_chave(CAMADA, "integer", varias=True) == '"id" = ANY(%s::integer[])'
    assert b._onde_chave(CAMADA, "uuid", varias=False) == '"id" = %s::uuid'
    assert b._onde_chave(CAMADA, "character varying(40)", varias=True) == '"id" = ANY(%s::character varying(40)[])'
    # sem o tipo (coluna que não se achou), a comparação em texto de antes
    assert b._onde_chave(CAMADA, None, varias=True) == '"id"::text = ANY(%s)'


class _Cur:
    """Cursor de mentira: guarda o SQL; o catálogo responde com os tipos da camada."""

    def __init__(self):
        self.sql = []
        self.ultimo = ""

    def execute(self, sql, params=None):
        self.sql.append(sql)
        self.ultimo = sql

    def fetchall(self):
        if "pg_attribute" in self.ultimo:
            return [("id", "integer"), ("nome", "text"), ("geom", "geometry(MultiLineString,4674)")]
        return []

    def fetchone(self):
        if "pg_attribute" in self.ultimo:
            return ("integer",)
        return None

    def close(self):
        pass


class _Conn:
    def __init__(self):
        self.cur = _Cur()

    def cursor(self):
        return self.cur

    def commit(self):
        pass

    def rollback(self):
        pass


def test_camada_sem_nada_a_enviar_nao_consulta_o_banco():
    pytest.importorskip("psycopg2")
    conn = _Conn()
    r = b.devolver(conn, [b.Plano(CAMADA, [], {}, {})], gravar=False)
    assert conn.cur.sql == ["SET LOCAL lock_timeout = '15s'"]
    assert r.aplicadas == {"trecho": {}}  # a contagem da camada existe, vazia, como antes


def test_operacoes_usam_o_tipo_da_chave_e_nao_o_geometry_columns():
    pytest.importorskip("psycopg2")
    conn = _Conn()
    ops = [d.Operacao(d.APAGAR, 1, "10")]
    b.devolver(conn, [b.Plano(CAMADA, ops, {}, {})], gravar=False)
    sql = " ".join(conn.cur.sql)
    assert "Find_SRID" not in sql
    assert '"id" = ANY(%s::integer[])' in sql and 'DELETE FROM "bc"."trecho" WHERE "id" = %s::integer' in sql
    assert "::text = " not in sql


def test_ler_pergunta_o_tipo_da_chave_quando_nao_vem():
    cur = _Cur()
    b.ler(cur, CAMADA, ["2", "1"])
    assert "pg_attribute" in cur.sql[0] and cur.sql[1].endswith('WHERE "id" = ANY(%s::integer[])')
    cur = _Cur()
    b.ler(cur, CAMADA, ["2"], tipo="bigint")
    assert len(cur.sql) == 1 and cur.sql[0].endswith('WHERE "id" = ANY(%s::bigint[])')


def test_sincronizar_esperando_espera_a_rodada_de_segundo_plano():
    progresso = pytest.importorskip("feixe.base_offline.progresso")

    class Sinc:
        def __init__(self, ocupada):
            self.ocupada = ocupada
            self.chamadas = 0

        def sincronizar(self):
            self.chamadas += 1
            if self.chamadas <= self.ocupada:
                return {"estado": "em_andamento"}
            return {"estado": "ok"}

    s = Sinc(2)
    assert progresso.sincronizar_esperando(s, limite_s=5, intervalo_s=0.01) == {"estado": "ok"}
    assert s.chamadas == 3
    s = Sinc(1000)  # nunca acaba: volta o em_andamento depois do limite
    assert progresso.sincronizar_esperando(s, limite_s=0.05, intervalo_s=0.01)["estado"] == "em_andamento"
