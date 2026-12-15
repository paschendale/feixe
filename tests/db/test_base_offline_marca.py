"""Marca de devolvido no `mapcartacomp.sync_log` contra o PostGIS 9.6 de dev (`feixe-ggc`, onde o banco da base e o do
Feixe são o mesmo, como na homologação): consulta, trava e gravação na mesma transação da base, a cópia velha
recusada, duas devoluções ao mesmo tempo e a feição nova igual que não vai de novo.

Escreve no `feixe-ggc` (linhas no `sync_log` com uuids aleatórios, apagadas no fim, e um esquema de rascunho): depois
da bateria `db`, restaurar como de costume.
"""

from __future__ import annotations

import struct
import threading
import uuid

import pytest
from feixe.base_offline import banco as b
from feixe.base_offline import diferencas as d
from feixe.base_offline import marca
from feixe.base_offline.pacote import CamadaPacote

from .conftest import url

pytestmark = pytest.mark.db


def _ponto(x, y) -> bytes:
    return struct.pack("<BIdd", 1, 1, x, y)


@pytest.fixture
def ggc(psycopg2):
    uids = []
    conn = psycopg2.connect(url("FEIXE_GGC"))
    try:
        yield conn, uids
    finally:
        conn.rollback()
        cur = conn.cursor()
        if uids:
            cur.execute("DELETE FROM mapcartacomp.sync_log WHERE tabela = 'pacote_offline' AND uuid = ANY(%s::uuid[])",
                        (uids,))  # fmt: skip
        conn.commit()
        conn.close()


@pytest.fixture
def tabela(ggc):
    conn, _ = ggc
    esquema = "feixe_teste_marca_" + uuid.uuid4().hex[:8]
    cur = conn.cursor()
    cur.execute(f"CREATE SCHEMA {esquema}")
    cur.execute(f"CREATE TABLE {esquema}.loc (id serial PRIMARY KEY, nome text NOT NULL, geom geometry(Point, 4674))")
    conn.commit()
    camada = CamadaPacote(layer_id="loc", nome="loc", tabela="loc", provider="postgres", fonte="", editavel=True,
                          esquema=esquema, tabela_banco="loc", chave="id", coluna_geom="geom",
                          colunas=["id", "nome"])  # fmt: skip
    try:
        yield camada
    finally:
        conn.rollback()
        cur = conn.cursor()
        cur.execute(f"DROP SCHEMA {esquema} CASCADE")
        conn.commit()


def test_marca_na_mesma_transacao_e_copia_velha(ggc, tabela, psycopg2):
    conn, uids = ggc
    uid = str(uuid.uuid4())
    uids.append(uid)
    cur = conn.cursor()
    assert marca.consultar(cur, uid) is None
    conn.rollback()
    nova = ({"id": None, "nome": "Povoado"}, _ponto(-47.6, -15.5))
    plano = b.Plano(tabela, [d.Operacao(d.INSERIR, 1, None)], {}, {1: nova})

    def antes(c, res):
        marca.travar_e_conferir(c, uid, "dev-1")
        marca.gravar(c, uid, "DF", {"devolucao": "dev-1", "maquina": "est-07", "novas": len(res.novas_chaves)})

    r = b.devolver(conn, [plano], gravar=True, antes_do_commit=antes)
    assert r.gravado and r.aplicadas["loc"] == {d.INSERIR: 1}
    cur = conn.cursor()
    m = marca.consultar(cur, uid)
    assert m is not None and m.devolucao == "dev-1" and m.maquina == "est-07" and m.em
    cur.execute("SELECT usuario = current_user, uf, resultado FROM mapcartacomp.sync_log WHERE uuid = %s::uuid",
                (uid,))  # fmt: skip
    assert cur.fetchone() == (True, "DF", "aplicado")
    conn.rollback()

    # o mesmo pacote de novo (a queda depois do commit): a feição nova já está lá, igual, e não vai de novo
    r = b.devolver(conn, [plano], gravar=True, antes_do_commit=antes)
    assert r.gravado and r.ja_no_banco == {"loc": 1} and r.aplicadas["loc"] == {}
    cur = conn.cursor()
    cur.execute(f"SELECT count(*) FROM {tabela.esquema}.loc")
    assert cur.fetchone()[0] == 1
    conn.rollback()

    # a cópia velha (outra devolução): recusada na gravação, nada fica
    def antes_velha(c, res):
        marca.travar_e_conferir(c, uid, "dev-velha")

    outra = ({"id": None, "nome": "Outro povoado"}, _ponto(-47.7, -15.6))
    plano2 = b.Plano(tabela, [d.Operacao(d.INSERIR, 2, None)], {}, {2: outra})
    with pytest.raises(marca.JaDevolvido):
        b.devolver(conn, [plano2], gravar=True, antes_do_commit=antes_velha)
    cur = conn.cursor()
    cur.execute(f"SELECT count(*) FROM {tabela.esquema}.loc")
    assert cur.fetchone()[0] == 1
    conn.rollback()


def test_duas_devolucoes_ao_mesmo_tempo(ggc, psycopg2):
    _conn, uids = ggc
    uid = str(uuid.uuid4())
    uids.append(uid)
    c1 = psycopg2.connect(url("FEIXE_GGC"))
    c2 = psycopg2.connect(url("FEIXE_GGC"))
    try:
        cur1 = c1.cursor()
        assert marca.travar_e_conferir(cur1, uid, "a") is None  # a primeira pega a trava
        erro = []

        def segunda():
            try:
                marca.travar_e_conferir(c2.cursor(), uid, "b")  # espera a primeira terminar
            except marca.JaDevolvido as e:
                erro.append(e)
            finally:
                c2.rollback()

        t = threading.Thread(target=segunda)
        t.start()
        t.join(1)
        assert t.is_alive()  # parada na trava
        marca.gravar(cur1, uid, None, {"devolucao": "a"})
        c1.commit()
        t.join(10)
        assert not t.is_alive() and erro and erro[0].marca.devolucao == "a"
    finally:
        c1.close()
        c2.close()
