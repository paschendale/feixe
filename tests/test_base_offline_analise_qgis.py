"""A análise do envio e o retrato novo depois de gravar, com o QGIS: os hashes da análise são reaproveitados (do banco
só se relê o que a gravação mexeu) com o mesmo resultado do cálculo completo de antes em inclusão, alteração, exclusão,
conflito (as duas escolhas), recusa desfeita e mudança só no banco; e a contagem do segundo plano, refeita só quando o
pacote muda.

Só roda com o Python do QGIS (pula sem ele)::

    /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 -m pytest -p no:cacheprovider \\
        tests/test_base_offline_analise_qgis.py
"""

from __future__ import annotations

import os
import sqlite3

import pytest

from tests.test_base_offline_portatil_qgis import CONTA  # noqa: F401, I001 - prepara o QGIS headless antes do resto

qcore = pytest.importorskip("qgis.core")

from feixe.base_offline import banco, controle  # noqa: E402
from feixe.base_offline import diferencas as dif  # noqa: E402
from feixe.base_offline import pacote as pac  # noqa: E402
from feixe.base_offline.controle import BaseOffline  # noqa: E402

# --- análise e retrato novo: o mesmo resultado do cálculo completo --------------------------------------------------
CAMADA = pac.CamadaPacote(layer_id="l1", nome="Trechos", tabela="trecho", provider="postgres", fonte="",
                          editavel=True, esquema="bc", tabela_banco="trecho", chave="id", coluna_geom="",
                          colunas=["id", "nome"], conexao={"host": "h", "port": 5432, "dbname": "bc"})  # fmt: skip
PARAMS = {"h:5432/bc": {"host": "h"}}


class _BancoBase:
    """A tabela da base no banco: chave -> ({coluna: valor}, wkb)."""

    def __init__(self, linhas):
        self.linhas = {k: (dict(v), None) for k, v in linhas.items()}
        self.lidas = []  # as chaves pedidas em cada leitura

    def ler(self, cur, camada, chaves, travar=False, tipo=None):
        chaves = sorted(set(chaves))
        self.lidas.append(chaves)
        return {k: self.linhas[k] for k in chaves if k in self.linhas}


class _ConnBase:
    def cursor(self):
        return None

    def rollback(self):
        pass

    def close(self):
        pass


def _pacote(tmp_path, linhas):
    """Um pacote mínimo: a camada (fid, id, nome), sem geometria, e as tabelas do Feixe."""
    gpkg = str(tmp_path / "base.gpkg")
    con = sqlite3.connect(gpkg)
    con.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT)")
    con.execute("CREATE TABLE trecho (fid INTEGER PRIMARY KEY, id INTEGER, nome TEXT)")
    con.executemany("INSERT INTO trecho VALUES (?, ?, ?)", linhas)
    con.commit()
    con.close()
    pac.preparar(gpkg, {"pacote": "p-1"})
    pac.gravar_camada(gpkg, CAMADA)
    return gpkg


def _hash(vals):
    return banco.hash_banco(CAMADA, (vals, None))


def _referencia(gpkg, bb):
    """O cálculo completo de antes: todo o pacote e todo o banco."""
    retrato = pac.retrato(gpkg, "trecho")
    hb = {k: _hash(v[0]) for k, v in bb.linhas.items() if k in {r.chave for r in retrato.values()}}
    return dif.comparar(retrato, pac.hashes(gpkg, CAMADA), hb)


def test_analise_e_retrato_novo_iguais_ao_calculo_completo(app, tmp_path, monkeypatch):
    # Na saída: 7 feições, iguais no pacote e no banco.
    saida = {str(i): {"id": i, "nome": f"rio {i}"} for i in range(1, 8)}
    gpkg = _pacote(tmp_path, [(i, i, f"rio {i}") for i in range(1, 8)])
    pac.gravar_retrato(gpkg, "trecho", [(i, str(i), _hash(saida[str(i)]), _hash(saida[str(i)])) for i in range(1, 8)])
    # O que a pessoa fez no pacote: altera 1 e 2, apaga 3 e 4, altera 6 e 7, cria a 20.
    con = sqlite3.connect(gpkg)
    con.execute("UPDATE trecho SET nome = 'rio 1 (minha)' WHERE fid = 1")
    con.execute("UPDATE trecho SET nome = 'rio 2 (minha)' WHERE fid = 2")
    con.execute("DELETE FROM trecho WHERE fid IN (3, 4)")
    con.execute("UPDATE trecho SET nome = 'rio 6 (minha)' WHERE fid = 6")
    con.execute("UPDATE trecho SET nome = 'rio 7 (recusada)' WHERE fid = 7")
    con.execute("INSERT INTO trecho VALUES (20, NULL, 'rio novo')")
    con.commit()
    con.close()
    # O que outra pessoa fez no banco: altera 2 (conflito: fica a minha) e 6 (conflito: fica a outra), apaga 4 (os dois
    # apagaram: nada a fazer) e altera 5 (só no banco).
    bb = _BancoBase(saida)
    bb.linhas["2"][0]["nome"] = "rio 2 (outra)"
    bb.linhas["6"][0]["nome"] = "rio 6 (outra)"
    del bb.linhas["4"]
    bb.linhas["5"][0]["nome"] = "rio 5 (outra)"
    pac.escolher(gpkg, "trecho", 2, dif.MINHA)
    pac.escolher(gpkg, "trecho", 6, dif.OUTRA)
    pac.escolher(gpkg, "trecho", 7, dif.DESCARTAR)  # a recusa do banco, desfeita pela pessoa

    monkeypatch.setattr(banco, "ler", bb.ler)
    monkeypatch.setattr(banco, "conectar", lambda p, timeout=10: _ConnBase())
    base = BaseOffline.__new__(BaseOffline)
    analise = base._analisar(gpkg, {"h:5432/bc": _ConnBase()})
    (c, retrato, d, esc, linhas_b), = analise  # fmt: skip
    ref = _referencia(gpkg, bb)
    assert (d.novas, d.alteradas, d.apagadas, d.conflitos, d.mudaram_no_banco) == (
        ref.novas, ref.alteradas, ref.apagadas, ref.conflitos, ref.mudaram_no_banco)  # fmt: skip
    assert d.novas == [20] and [f for f, _ in d.alteradas] == [1, 7] and d.apagadas == [(3, "3")]
    assert {(cf.fid, cf.minha, cf.outra) for cf in d.conflitos} == {(2, dif.ALTERADA, dif.ALTERADA),
                                                                    (6, dif.ALTERADA, dif.ALTERADA)}  # fmt: skip
    assert d.mudaram_no_banco == 1
    assert set(analise.hashes["trecho"][1]) == set(bb.linhas)  # os hashes do banco ficam para o retrato novo

    # A gravação: o que as operações fazem no banco, e a chave nova da 20.
    ops = d.operacoes(esc)
    assert {(o.tipo, o.fid) for o in ops} == {(dif.APAGAR, 3), (dif.ATUALIZAR, 1), (dif.ATUALIZAR, 2),
                                              (dif.INSERIR, 20)}  # fmt: skip
    pacote_agora = {fid: vals for fid, vals, _w in pac.linhas(gpkg, CAMADA)}
    for o in ops:
        if o.tipo == dif.APAGAR:
            del bb.linhas[o.chave]
        elif o.tipo == dif.ATUALIZAR:
            bb.linhas[o.chave] = (dict(pacote_agora[o.fid]), None)
    bb.linhas["21"] = ({"id": 21, "nome": "rio novo"}, None)
    resultado = banco.Resultado(gravado=True, novas_chaves={("trecho", 20): "21"})

    bb.lidas.clear()
    base._atualizar_retrato(gpkg, analise, [resultado], PARAMS)
    assert bb.lidas == [["1", "2", "21"]]  # do banco, só o que esta gravação mexeu
    novo = pac.retrato(gpkg, "trecho")
    # o retrato completo de antes: o pacote de agora e o banco de agora, linha a linha
    hp = pac.hashes(gpkg, CAMADA)
    chaves = {fid: r.chave for fid, r in retrato.items() if fid in hp}
    chaves[20] = "21"
    esperado = {fid: dif.Retratada(k, hp[fid], _hash(bb.linhas[k][0]) if k in bb.linhas else "")
                for fid, k in chaves.items()}  # fmt: skip
    assert novo == esperado
    assert pac.escolhas(gpkg, "trecho") == {}
    # e um segundo envio do mesmo pacote não vê nada a mandar
    d2 = dif.comparar(novo, hp, {k: _hash(v[0]) for k, v in bb.linhas.items()})
    assert d2.alteracoes == 0 and d2.mudaram_no_banco == 0


def test_contagem_do_segundo_plano_so_refeita_quando_o_pacote_muda(app, tmp_path, monkeypatch):
    gpkg = _pacote(tmp_path, [(1, 1, "rio 1")])
    pac.gravar_retrato(gpkg, "trecho", [(1, "1", "x", "y")])
    base = BaseOffline.__new__(BaseOffline)
    base._cache_fundo = {}
    contagens = []
    orig = pac.hashes
    monkeypatch.setattr(pac, "hashes", lambda g, c: (contagens.append(1), orig(g, c))[1])
    assert base._contar(gpkg) == (1, 0)
    assert base._contar(gpkg) == (1, 0) and len(contagens) == 1  # nada mudou: não reconta
    con = sqlite3.connect(gpkg)
    con.execute("INSERT INTO trecho VALUES (2, NULL, 'rio novo')")
    con.commit()
    con.close()
    os.utime(gpkg, ns=(os.stat(gpkg).st_atime_ns, os.stat(gpkg).st_mtime_ns + 1_000_000))
    assert base._contar(gpkg) == (2, 0) and len(contagens) == 2
    monkeypatch.setattr(controle, "VALIDADE_FUNDO_S", 0)  # vencido, conta de novo mesmo sem mudar
    assert base._contar(gpkg) == (2, 0) and len(contagens) == 3
