"""Pasta portátil: destinos dos insumos (dentro e fora da pasta do projeto, regras do Windows), acompanhantes do
formato, caminho de rede e a cópia (sqlite pelo backup, cancelar, não sobrescrever). Sem QGIS."""

from __future__ import annotations

import ntpath
import os
import posixpath
import sqlite3

import pytest
from feixe.base_offline import pastas as p


# --- destinos -------------------------------------------------------------------------------------------------------
def test_dentro_da_pasta_mantem_a_estrutura():
    d = p.Destinos("/home/u/Proj", posixpath)
    assert d.de("/home/u/Proj/insumos/a/X.shp") == "insumos/a/X.shp"
    assert d.de("/home/u/Proj/dominios.gpkg") == "dominios.gpkg"


def test_fora_da_pasta_vai_para_externos_por_pasta_de_origem():
    d = p.Destinos("/home/u/Proj", posixpath)
    a = d.de("/home/Outro_Projeto (1)/Outro/insumos/CAMADAS/X_HID.gpkg")
    b = d.de("/home/Outro_Projeto (1)/Outro/insumos/CAMADAS/Y.gpkg")
    c = d.de("/dados/CAMADAS/Z.gpkg")  # outra pasta com o mesmo nome
    assert a == "externos/CAMADAS/X_HID.gpkg"
    assert b == "externos/CAMADAS/Y.gpkg"
    assert c == "externos/CAMADAS_2/Z.gpkg"
    assert d.de("/home/u/Projeto2/x.csv") == "externos/Projeto2/x.csv"  # prefixo igual não é "dentro"


def test_windows_unidades_barras_e_caixa():
    d = p.Destinos(r"C:\Users\u\Documents\Proj X", ntpath)
    assert d.de(r"c:\users\U\Documents\Proj X\insumos\a (1)\X.shp") == "insumos/a (1)/X.shp"
    # outra unidade: relativo não cruza unidade
    assert d.de(r"D:\Bases\CAMADAS\X_HID.gpkg") == "externos/CAMADAS/X_HID.gpkg"
    assert d.de(r"E:\raiz.gpkg") == "externos/unidade_E/raiz.gpkg"
    # compartilhamento de rede
    assert d.de(r"\\servidor\dados\HID\h.gpkg") == "externos/HID/h.gpkg"
    assert d.de(r"\\servidor\dados\s.gpkg") == "externos/dados/s.gpkg"
    # mesma pasta de origem com outra caixa: mesma subpasta
    assert d.de(r"d:\bases\camadas\Y.gpkg") == "externos/CAMADAS/Y.gpkg"


def test_relativo_dentro():
    assert p.relativo_dentro("/a/b/c.shp", "/a", posixpath) == "b/c.shp"
    assert p.relativo_dentro("/x/c.shp", "/a", posixpath) is None
    assert p.relativo_dentro(r"D:\x.shp", r"C:\a", ntpath) is None
    assert p.relativo_dentro(r"C:\a\..\b\x.shp", r"C:\a", ntpath) is None
    assert p.relativo_dentro(r"C:\A\B\x.shp", r"c:\a", ntpath) == "B/x.shp"


def test_colisao_entre_dentro_e_externos():
    d = p.Destinos("/p", posixpath)
    assert d.de("/p/externos/CAMADAS/X.gpkg") == "externos/CAMADAS/X.gpkg"
    assert d.de("/fora/CAMADAS/X.gpkg") == "externos/CAMADAS/X_2.gpkg"


def test_nome_seguro():
    assert p.nome_seguro('a:b*c?"d<e>f|g. ') == "a_b_c__d_e_f_g"
    assert p.nome_seguro("Outro Projeto (1)") == "Outro Projeto (1)"


# --- acompanhantes --------------------------------------------------------------------------------------------------
def test_acompanhantes_do_shapefile_com_caixa_diferente():
    nomes = ["X.SHP", "x.dbf", "X.shx", "X.prj", "X.cpg", "X.qix", "X.sbn", "X.sbx", "X.qmd", "X.shp.xml",
             "Xis.dbf", "X.gpkg", "Y.shp"]  # fmt: skip
    achados = {posixpath.basename(a) for a in p.acompanhantes("/d/X.SHP", nomes, posixpath)}
    assert achados == {"x.dbf", "X.shx", "X.prj", "X.cpg", "X.qix", "X.sbn", "X.sbx", "X.qmd", "X.shp.xml"}


def test_acompanhantes_do_csv_e_do_raster():
    assert [posixpath.basename(a) for a in p.acompanhantes("/d/a.csv", ["a.csv", "a.csvt", "b.csvt"], posixpath)] == [
        "a.csvt"
    ]
    achados = {posixpath.basename(a) for a in p.acompanhantes("/d/m.tif", ["m.tif", "m.tfw", "m.tif.aux.xml",
                                                                             "m.tif.ovr"], posixpath)}  # fmt: skip
    assert achados == {"m.tfw", "m.tif.aux.xml", "m.tif.ovr"}


def test_gpkg_nao_leva_wal_nem_shm():
    assert p.acompanhantes("/d/a.gpkg", ["a.gpkg", "a.gpkg-wal", "a.gpkg-shm"], posixpath) == []


# --- rede ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "caminho, rede",
    [
        (r"\\servidor\compart\pasta", True),
        ("//servidor/compart", True),
        (r"\\?\UNC\servidor\compart", True),
        (r"\\?\C:\pasta", False),
        ("/Volumes/PENDRIVE/x", False),
        (r"E:\offline", False),
    ],
)
def test_caminho_de_rede(caminho, rede):
    assert p.caminho_de_rede(caminho) is rede


def test_verificar_destino_espaco(tmp_path, monkeypatch):
    inv = p.Inventario(str(tmp_path))
    inv.arquivos["a"] = p.Arquivo("/x", "x", 10)
    assert p.verificar_destino(str(tmp_path / "nova" / "pasta"), inv) is None  # pasta que ainda não existe
    monkeypatch.setattr(p, "espaco_livre", lambda d: 1000)
    assert p.verificar_destino(str(tmp_path), inv).endswith("Escolha outro lugar ou libere espaço.")
    assert p.verificar_destino(r"\\srv\x", inv) == (
        "Escolha uma pasta deste computador ou um pendrive (não uma pasta de rede)."
    )

    def sem_ler(d):
        raise OSError("negado")

    monkeypatch.setattr(p, "espaco_livre", sem_ler)
    assert p.verificar_destino(str(tmp_path), inv) == "Não deu para ver o espaço livre nesta pasta. Escolha outra."


def test_pendrive_unix(tmp_path, monkeypatch):
    vol = tmp_path / "Volumes"
    for n in ("Macintosh HD", "PENDRIVE", "Rede", ".oculto", "pasta comum"):
        os.makedirs(vol / n)
    montados = {str(vol / n) for n in ("Macintosh HD", "PENDRIVE", "Rede", ".oculto")}
    monkeypatch.setattr(p.os.path, "ismount", lambda c: c in montados)
    monkeypatch.setattr(p, "_montagens_de_rede", lambda: {str(vol / "Rede")})
    stat = os.stat
    raiz = stat("/").st_dev

    class _St:
        def __init__(self, dev):
            self.st_dev = dev

    def falso(c, *a, **k):
        if str(c).startswith(str(vol)):  # o disco de inicialização é o mesmo dispositivo da raiz
            return _St(raiz if c.endswith("Macintosh HD") else raiz + 1)
        return stat(c, *a, **k)

    monkeypatch.setattr(p.os, "stat", falso)
    assert p._removiveis_unix([str(vol)]) == [str(vol / "PENDRIVE")]
    monkeypatch.setattr(p, "_removiveis_unix", lambda: [str(vol / "PENDRIVE")])
    monkeypatch.setattr(p.os, "name", "posix")
    assert p.pendrive() == str(vol / "PENDRIVE")
    monkeypatch.setattr(p, "_removiveis_unix", lambda: [])
    assert p.pendrive() is None


# --- cópia ----------------------------------------------------------------------------------------------------------
def _inventario(tmp_path):
    origem = tmp_path / "origem"
    (origem / "sub").mkdir(parents=True)
    (origem / "sub" / "a.txt").write_bytes(b"x" * 3000)
    db = origem / "d.gpkg"
    con = sqlite3.connect(str(db))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE t (v TEXT)")
    con.executemany("INSERT INTO t VALUES (?)", [("y" * 500,)] * 500)
    con.commit()
    inv = p.Inventario(str(origem))
    for arq in (origem / "sub" / "a.txt", db):
        inv.arquivos[p.chave(str(arq))] = p.Arquivo(
            str(arq), p.relativo_dentro(str(arq), str(origem)), p._tamanho(str(arq)), sqlite=p.e_sqlite(str(arq))
        )
    return inv, con, db


def test_copiar_sqlite_em_wal_com_conexao_aberta(tmp_path, monkeypatch):
    monkeypatch.setattr(p, "novas_fontes", lambda inv, d: {})
    inv, con, db = _inventario(tmp_path)
    con.execute("INSERT INTO t VALUES ('so_no_wal')")
    con.commit()  # fica no -wal, a conexão continua aberta
    assert os.path.getsize(str(db) + "-wal") > 0
    vistos = []
    p.copiar(inv, str(tmp_path / "dest"), lambda f, t, d: vistos.append((f, t)) or True)
    copia = tmp_path / "dest" / "d.gpkg"
    c2 = sqlite3.connect(str(copia))
    assert c2.execute("SELECT count(*) FROM t WHERE v = 'so_no_wal'").fetchone()[0] == 1
    assert c2.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    c2.close()
    assert not (tmp_path / "dest" / "d.gpkg-wal").exists()
    assert (tmp_path / "dest" / "sub" / "a.txt").read_bytes() == b"x" * 3000
    assert vistos[-1][0] == vistos[-1][1] == inv.tamanho
    assert not list((tmp_path / "dest").rglob("*.parcial"))
    con.close()


def test_copiar_nao_sobrescreve(tmp_path, monkeypatch):
    monkeypatch.setattr(p, "novas_fontes", lambda inv, d: {})
    inv, con, _ = _inventario(tmp_path)
    (tmp_path / "dest" / "sub").mkdir(parents=True)
    (tmp_path / "dest" / "sub" / "a.txt").write_text("meu")
    with pytest.raises(FileExistsError):
        p.copiar(inv, str(tmp_path / "dest"))
    assert (tmp_path / "dest" / "sub" / "a.txt").read_text() == "meu"
    p.copiar(inv, str(tmp_path / "dest"), sobrescrever=True)
    assert (tmp_path / "dest" / "sub" / "a.txt").read_bytes() == b"x" * 3000
    con.close()


def test_copiar_cancelado_nao_deixa_parcial(tmp_path, monkeypatch):
    monkeypatch.setattr(p, "novas_fontes", lambda inv, d: {})
    inv, con, _ = _inventario(tmp_path)
    with pytest.raises(InterruptedError):
        p.copiar(inv, str(tmp_path / "dest"), lambda f, t, d: f < 3000)
    assert not list((tmp_path / "dest").rglob("*.parcial*"))
    con.close()


def test_caminho_da_fonte():
    assert p.caminho_da_fonte("ogr", "/a/x.gpkg|layername=b", {"path": "/a/x.gpkg"}) == "/a/x.gpkg"
    assert p.caminho_da_fonte("gdal", "https://x/y.tif", {"path": "https://x/y.tif"}) == ""
    assert p.caminho_da_fonte("delimitedtext", "./ins/a.csv?type=csv", {"path": None}) == "./ins/a.csv"
