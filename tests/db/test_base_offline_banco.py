"""Base offline contra o PostGIS 9.6 de dev: ensaio e gravação do Devolver, com um gatilho que recusa como os do SGBC.

Cria um esquema de rascunho com uma tabela parecida com as da base (chave serial, `id_usuario` e `dt_atualizacao`
preenchidos pelo banco, `char`, `real`, booleano e geometria) e o apaga no fim.
"""

from __future__ import annotations

import struct
import uuid

import pytest
from feixe.base_offline import banco as b
from feixe.base_offline import diferencas as d
from feixe.base_offline.diferencas import Retratada
from feixe.base_offline.pacote import CamadaPacote

from .conftest import url

pytestmark = pytest.mark.db


def _ponto(x, y) -> bytes:
    return struct.pack("<BIdd", 1, 1, x, y)


@pytest.fixture
def base(psycopg2):
    esquema = "feixe_teste_base_" + uuid.uuid4().hex[:8]
    conn = psycopg2.connect(url("FEIXE_GGC"))
    cur = conn.cursor()
    cur.execute(f"CREATE SCHEMA {esquema}")
    cur.execute(
        f"CREATE TABLE {esquema}.loc (id serial PRIMARY KEY, nome text NOT NULL, situacao char(2) NOT NULL DEFAULT "
        "'MI', validado boolean NOT NULL DEFAULT false, latitude real, id_usuario text NOT NULL DEFAULT current_user, "
        "dt_atualizacao timestamp DEFAULT now(), geom geometry(Point, 4674))"
    )
    cur.execute(
        f"CREATE FUNCTION {esquema}.guarda() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF TG_OP = 'DELETE' AND OLD.validado THEN "
        "RAISE EXCEPTION 'Usuario conectado [%] não pode excluir esse dado.', current_user "
        "USING HINT = 'Para excluir uma localidade validada no BNGB, é preciso usar função específica.'; "
        "END IF; IF TG_OP <> 'DELETE' THEN NEW.dt_atualizacao := now(); RETURN NEW; END IF; RETURN OLD; END $$"
    )
    cur.execute(
        f"CREATE TRIGGER guarda BEFORE INSERT OR UPDATE OR DELETE ON {esquema}.loc FOR EACH ROW "
        f"EXECUTE PROCEDURE {esquema}.guarda()"
    )
    cur.execute(
        f"INSERT INTO {esquema}.loc (id, nome, validado, latitude, geom) VALUES "
        "(1, 'Vila A', false, -15.78, ST_SetSRID(ST_MakePoint(-47.9, -15.78), 4674)), "
        "(2, 'Vila B', true, -15.70, ST_SetSRID(ST_MakePoint(-47.8, -15.70), 4674)), "
        "(3, 'Vila C', false, -15.60, ST_SetSRID(ST_MakePoint(-47.7, -15.60), 4674))"
    )
    cur.execute(f"SELECT setval('{esquema}.loc_id_seq', 3)")
    conn.commit()
    camada = CamadaPacote(
        layer_id="loc", nome="loc", tabela="loc", provider="postgres", fonte="", editavel=True, esquema=esquema,
        tabela_banco="loc", chave="id", coluna_geom="geom",
        colunas=["id", "nome", "situacao", "validado", "latitude", "id_usuario", "dt_atualizacao"],
    )  # fmt: skip
    try:
        yield conn, camada
    finally:
        conn.rollback()
        cur = conn.cursor()
        cur.execute(f"DROP SCHEMA {esquema} CASCADE")
        conn.commit()
        conn.close()


def _retrato(conn, camada):
    """O retrato da saída: fid = id, hash do banco de agora (o do pacote não importa ao banco)."""
    cur = conn.cursor()
    linhas = b.ler(cur, camada, ["1", "2", "3"])
    conn.rollback()
    return {int(k): Retratada(k, "p", b.hash_banco(camada, v)) for k, v in linhas.items()}, linhas


def _como_no_pacote(linha):
    """A linha como o sqlite3 a lê do GeoPackage: data em texto, booleano em inteiro."""
    vals, wkb = linha
    v = dict(vals)
    v["validado"] = 1 if v["validado"] else 0
    v["dt_atualizacao"] = v["dt_atualizacao"].isoformat(timespec="milliseconds") + "Z"
    v["situacao"] = v["situacao"].strip()
    return v, wkb


def test_ensaio_anota_recusa_e_nao_grava(base):
    conn, camada = base
    retrato, linhas = _retrato(conn, camada)
    alterada = _como_no_pacote(linhas["1"])
    alterada[0]["nome"] = "Vila A (revisada)"
    nova = ({"id": None, "nome": "Povoado novo", "situacao": None, "validado": None, "latitude": -15.5,
             "id_usuario": None, "dt_atualizacao": None}, _ponto(-47.6, -15.5))  # fmt: skip
    plano = b.Plano(
        camada,
        [d.Operacao(d.APAGAR, 2, "2"), d.Operacao(d.ATUALIZAR, 1, "1"), d.Operacao(d.INSERIR, 9, None)],
        retrato,
        {1: alterada, 9: nova},
    )
    r = b.devolver(conn, [plano], gravar=False)
    assert not r.gravado
    assert len(r.recusas) == 1
    rec = r.recusas[0]
    assert (rec.fid, rec.chave, rec.operacao) == (2, "2", d.APAGAR)
    assert "não pode excluir" in rec.mensagem and "BNGB" in rec.dica
    assert r.aplicadas["loc"] == {d.ATUALIZAR: 1, d.INSERIR: 1}
    cur = conn.cursor()
    cur.execute(f"SELECT count(*), max(nome) FILTER (WHERE id = 1) FROM {camada.esquema}.loc")
    assert cur.fetchone() == (3, "Vila A")  # nada ficou


def test_gravacao_so_sem_recusa(base):
    conn, camada = base
    retrato, linhas = _retrato(conn, camada)
    plano = b.Plano(camada, [d.Operacao(d.APAGAR, 2, "2")], retrato, {})
    r = b.devolver(conn, [plano], gravar=True)
    assert not r.gravado and r.recusas
    cur = conn.cursor()
    cur.execute(f"SELECT count(*) FROM {camada.esquema}.loc")
    assert cur.fetchone()[0] == 3


def test_gravacao_atualiza_so_o_que_mudou_e_insere_sem_chave(base):
    conn, camada = base
    retrato, linhas = _retrato(conn, camada)
    alterada = _como_no_pacote(linhas["3"])
    alterada[0]["nome"] = "Vila C (revisada)"
    alterada = (alterada[0], _ponto(-47.71, -15.61))
    sem_mudanca = _como_no_pacote(linhas["1"])  # o hash mudou no pacote, mas os valores voltaram ao do banco
    nova = ({"id": 999, "nome": "Colada", "situacao": None, "validado": 0, "latitude": None, "id_usuario": None,
             "dt_atualizacao": None}, _ponto(-47.6, -15.5))  # fmt: skip
    plano = b.Plano(
        camada,
        [d.Operacao(d.ATUALIZAR, 3, "3"), d.Operacao(d.ATUALIZAR, 1, "1"), d.Operacao(d.INSERIR, 10, None)],
        retrato,
        {3: alterada, 1: sem_mudanca, 10: nova},
    )
    r = b.devolver(conn, [plano], gravar=True)
    assert r.gravado and not r.recusas
    assert r.aplicadas["loc"] == {d.ATUALIZAR: 1, d.INSERIR: 1}
    nova_chave = r.novas_chaves[("loc", 10)]
    assert nova_chave == "4"  # a chave colada (999) não vai: o banco dá a dele
    cur = conn.cursor()
    cur.execute(
        f"SELECT id, nome, situacao, id_usuario IS NOT NULL, ST_X(geom) FROM {camada.esquema}.loc "
        "WHERE id IN (3, 4) ORDER BY id"
    )
    assert cur.fetchall() == [(3, "Vila C (revisada)", "MI", True, -47.71), (4, "Colada", "MI", True, -47.6)]


def test_gravacao_para_se_o_banco_mudou_depois_do_ensaio(base, psycopg2):
    conn, camada = base
    retrato, linhas = _retrato(conn, camada)
    outra = psycopg2.connect(url("FEIXE_GGC"))
    outra.cursor().execute(f"UPDATE {camada.esquema}.loc SET nome = 'Vila A (outra pessoa)' WHERE id = 1")
    outra.commit()
    outra.close()
    alterada = _como_no_pacote(linhas["1"])
    alterada[0]["nome"] = "Vila A (minha)"
    plano = b.Plano(camada, [d.Operacao(d.ATUALIZAR, 1, "1")], retrato, {1: alterada})
    r = b.devolver(conn, [plano], gravar=True)
    assert not r.gravado and r.mudaram == [("loc", 1)]
    # escolhida "a minha" num conflito: grava sem conferir
    plano.conflitos = [1]
    r = b.devolver(conn, [plano], gravar=True)
    assert r.gravado
    cur = conn.cursor()
    cur.execute(f"SELECT nome FROM {camada.esquema}.loc WHERE id = 1")
    assert cur.fetchone()[0] == "Vila A (minha)"


def test_reinserir_volta_com_a_mesma_chave(base, psycopg2):
    conn, camada = base
    retrato, linhas = _retrato(conn, camada)
    cur = conn.cursor()
    cur.execute(f"DELETE FROM {camada.esquema}.loc WHERE id = 3")
    conn.commit()
    minha = _como_no_pacote(linhas["3"])
    minha[0]["nome"] = "Vila C (minha)"
    plano = b.Plano(camada, [d.Operacao(d.REINSERIR, 3, "3")], retrato, {3: minha}, conflitos=[3])
    r = b.devolver(conn, [plano], gravar=True)
    assert r.gravado and r.novas_chaves[("loc", 3)] == "3"


@pytest.mark.parametrize(
    "tipo, chaves",
    [
        ("bigint", ["10", "20", "30"]),
        ("uuid", ["0b0e8f8e-1d1a-4c55-9a0b-000000000001", "0b0e8f8e-1d1a-4c55-9a0b-000000000002",
                  "0b0e8f8e-1d1a-4c55-9a0b-000000000003"]),
        ("character varying(40)", ["a-1", "b-2", "c-3"]),
    ],
)  # fmt: skip
def test_chave_comparada_no_tipo_dela_usa_o_indice(psycopg2, tipo, chaves):
    """A chave do retrato (texto) vai convertida para o tipo da coluna: o índice da chave primária vale e ler,
    atualizar e apagar acham a linha, em qualquer tipo de chave."""
    esquema = "feixe_teste_chave_" + uuid.uuid4().hex[:8]
    conn = psycopg2.connect(url("FEIXE_GGC"))
    cur = conn.cursor()
    try:
        cur.execute(f"CREATE SCHEMA {esquema}")
        cur.execute(f"CREATE TABLE {esquema}.t (id {tipo} PRIMARY KEY, nome text, geom geometry(Point, 4674))")
        for i, k in enumerate(chaves):
            cur.execute(f"INSERT INTO {esquema}.t VALUES (%s, %s, ST_SetSRID(ST_MakePoint(%s, -15), 4674))",
                        (k, f"n{i}", -47.0 - i))  # fmt: skip
        conn.commit()
        camada = CamadaPacote(layer_id="t", nome="t", tabela="t", provider="postgres", fonte="", editavel=True,
                              esquema=esquema, tabela_banco="t", chave="id", coluna_geom="geom",
                              colunas=["id", "nome"])  # fmt: skip
        assert b.tipo_chave(cur, camada) == tipo
        t = b.tipos(cur, camada)
        assert t.srid == 4674
        cur.execute("SET LOCAL enable_seqscan = off")
        cur.execute(f"EXPLAIN SELECT 1 FROM {esquema}.t WHERE " + b._onde_chave(camada, tipo, True), (chaves,))
        assert "Index" in " ".join(r[0] for r in cur.fetchall())
        conn.rollback()
        linhas = b.ler(cur, camada, chaves[:2])
        assert set(linhas) == set(chaves[:2]) and linhas[chaves[0]][0]["nome"] == "n0"
        retrato = {i + 1: Retratada(k, "p", b.hash_banco(camada, linhas[k])) for i, k in enumerate(chaves[:2])}
        conn.rollback()
        alterada = ({"id": chaves[0], "nome": "n0 (revisado)"}, linhas[chaves[0]][1])
        plano = b.Plano(camada, [d.Operacao(d.ATUALIZAR, 1, chaves[0]), d.Operacao(d.APAGAR, 2, chaves[1])],
                        retrato, {1: alterada})  # fmt: skip
        r = b.devolver(conn, [plano], gravar=True)
        assert r.gravado and r.aplicadas["t"] == {d.ATUALIZAR: 1, d.APAGAR: 1}
        cur.execute(f"SELECT id::text, nome FROM {esquema}.t ORDER BY nome")
        assert cur.fetchall() == [(chaves[0], "n0 (revisado)"), (chaves[2], "n2")]
        conn.rollback()
    finally:
        conn.rollback()
        cur.execute(f"DROP SCHEMA IF EXISTS {esquema} CASCADE")
        conn.commit()
        conn.close()
