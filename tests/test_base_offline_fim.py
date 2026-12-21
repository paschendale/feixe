"""O fim do envio da pasta do trabalho sem QGIS: o nome `-sincronizado-`, os arquivos alterados na pasta (com e sem o
retrato do levar), a decisão entre a Lixeira e só renomear e os textos do desfecho."""

from __future__ import annotations

import datetime as dt
import os
import time

from feixe.base_offline import portatil, textos

DIA = dt.date(2026, 12, 15)


def _mkdir(caminho):
    os.makedirs(caminho, exist_ok=True)
    return str(caminho)


def _arquivo(caminho, conteudo=b"x", mtime=None):
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "wb") as f:
        f.write(conteudo)
    if mtime is not None:
        os.utime(caminho, (mtime, mtime))
    return caminho


# --- o nome ---------------------------------------------------------------------------------------------------------
def test_nome_sincronizado_troca_offline_pela_data_do_envio(tmp_path):
    pasta = _mkdir(tmp_path / "Hidrografia - Offline - 2026-12-10")
    assert portatil.nome_sincronizado(pasta, DIA) == str(tmp_path / "Hidrografia - Sincronizado - 2026-12-15")
    pasta2 = _mkdir(tmp_path / "Hidrografia - Offline - 2026-12-10 (3)")
    _mkdir(tmp_path / "Hidrografia - Sincronizado - 2026-12-15")
    assert portatil.nome_sincronizado(pasta2, DIA) == str(tmp_path / "Hidrografia - Sincronizado - 2026-12-15 (2)")
    ja = _mkdir(tmp_path / "Hidrografia - Sincronizado - 2026-12-14 (2)")
    assert portatil.nome_sincronizado(ja, DIA) == ja


def test_nome_sincronizado_do_padrao_antigo_continua(tmp_path):
    pasta = _mkdir(tmp_path / "Meu Projeto-levado-2026-12-10")
    assert portatil.nome_sincronizado(pasta, DIA) == str(tmp_path / "Meu Projeto-sincronizado-2026-12-15")
    pasta2 = _mkdir(tmp_path / "Meu Projeto-levado-2026-12-10-3")
    assert portatil.nome_sincronizado(pasta2, DIA) == str(tmp_path / "Meu Projeto-sincronizado-2026-12-15")


def test_nome_sincronizado_fora_do_padrao_ganha_o_sufixo(tmp_path):
    pasta = _mkdir(tmp_path / "projeto offline do feixe")
    assert portatil.nome_sincronizado(pasta, DIA) == str(
        tmp_path / "projeto offline do feixe - Sincronizado - 2026-12-15"
    )


def test_nome_sincronizado_que_ja_existe_ganha_numero(tmp_path):
    pasta = _mkdir(tmp_path / "P-levado-2026-12-10")
    _mkdir(tmp_path / "P-sincronizado-2026-12-15")
    _arquivo(str(tmp_path / "P-sincronizado-2026-12-15-2"))
    assert portatil.nome_sincronizado(pasta, DIA) == str(tmp_path / "P-sincronizado-2026-12-15-3")


def test_pasta_ja_sincronizada_ou_raiz_fica_com_o_nome(tmp_path):
    pasta = _mkdir(tmp_path / "P-sincronizado-2026-12-14-2")
    assert portatil.nome_sincronizado(pasta, DIA) == pasta
    raiz = os.path.abspath(os.sep)
    assert portatil.nome_sincronizado(raiz, DIA) == raiz
    assert portatil.raiz(raiz) and not portatil.raiz(pasta)


def test_data_local_do_envio():
    assert portatil.data_local("2026-12-15T13:00:00") == DIA
    utc = dt.datetime(2026, 12, 15, 12, 0, tzinfo=dt.timezone.utc)
    assert portatil.data_local(utc.isoformat()) == utc.astimezone().date()
    assert portatil.data_local(None) == dt.date.today() == portatil.data_local("lixo")


# --- arquivos alterados ---------------------------------------------------------------------------------------------
def _pasta_levada(tmp_path, retrato=True):
    """Uma pasta como o Levar deixa: a cópia do projeto, feixe/, um insumo de dentro e um de fora (com a hora do
    original, como a cópia preserva) e um GeoPackage (com a hora da cópia, antes do `criado_em`)."""
    pasta = _mkdir(tmp_path / "P-levado-2026-12-10")
    antigo = time.time() - 30 * 86400
    _arquivo(os.path.join(pasta, "P.qgz"))
    _arquivo(os.path.join(pasta, "insumos", "rios.shp"), b"shp", antigo)
    _arquivo(os.path.join(pasta, "insumos", "rios.dbf"), b"dbf", antigo)
    _arquivo(os.path.join(pasta, "externos", "apoio", "limites.gpkg"), b"gpkg", time.time() - 120)
    destinos = ["insumos/rios.shp", "insumos/rios.dbf", "externos/apoio/limites.gpkg"]
    extra = {"arquivos": portatil.retrato_arquivos(pasta, destinos)} if retrato else {}
    dados = portatil.novo("u_1", "dev", "0.1", 8, "/o/P.qgz", "P.qgz", "m", extra=extra)
    portatil.gravar(pasta, dados)
    _arquivo(os.path.join(pasta, "feixe", "workspace.gpkg"), b"ws")
    _arquivo(os.path.join(pasta, "feixe", "base_offline.gpkg"), b"base")
    return pasta, dados


def test_retrato_do_levar(tmp_path):
    pasta, dados = _pasta_levada(tmp_path)
    r = dados["arquivos"]
    assert sorted(r) == ["externos/apoio/limites.gpkg", "insumos/rios.dbf", "insumos/rios.shp"]
    assert r["insumos/rios.shp"][0] == 3
    gdb = _mkdir(os.path.join(pasta, "externos", "apoio", "dados.gdb"))
    _arquivo(os.path.join(gdb, "a0001.gdbtable"))
    assert list(portatil.retrato_arquivos(pasta, ["externos/apoio/dados.gdb"])) == [
        "externos/apoio/dados.gdb/a0001.gdbtable"
    ]


def test_nada_alterado_com_retrato(tmp_path):
    pasta, dados = _pasta_levada(tmp_path)
    # o que o QGIS e o sistema criam sozinhos, a cópia do projeto regravada e a pasta feixe/ não contam
    _arquivo(os.path.join(pasta, "P.qgz"), b"outro")
    _arquivo(os.path.join(pasta, "P.qgz~"))
    _arquivo(os.path.join(pasta, "insumos", "rios.shp.aux.xml"))
    _arquivo(os.path.join(pasta, "externos", "apoio", "limites.gpkg-shm"))
    _arquivo(os.path.join(pasta, "externos", "apoio", "limites.gpkg-wal"), b"")
    _arquivo(os.path.join(pasta, "Thumbs.db"))
    _arquivo(os.path.join(pasta, "feixe", "workspace.gpkg"), b"mudou")
    assert portatil.arquivos_alterados(pasta, dados) == []
    assert portatil.vai_para_lixeira(pasta, [])


def test_alterados_com_retrato(tmp_path):
    pasta, dados = _pasta_levada(tmp_path)
    _arquivo(os.path.join(pasta, "insumos", "rios.dbf"), b"dbf+")  # tamanho mudou
    shp = os.path.join(pasta, "insumos", "rios.shp")
    os.utime(shp, (time.time(), time.time()))  # só a hora mudou
    _arquivo(os.path.join(pasta, "insumos", "novo.csv"))  # arquivo que não foi levado
    _arquivo(os.path.join(pasta, "externos", "apoio", "limites.gpkg-wal"), b"pagina")  # edição ainda no WAL
    assert portatil.arquivos_alterados(pasta, dados) == [
        "externos/apoio/limites.gpkg", "insumos/novo.csv", "insumos/rios.dbf", "insumos/rios.shp",
    ]  # fmt: skip
    assert not portatil.vai_para_lixeira(pasta, ["insumos/rios.dbf"])


def test_apagado_na_pasta_nao_conta(tmp_path):
    pasta, dados = _pasta_levada(tmp_path)
    os.remove(os.path.join(pasta, "insumos", "rios.dbf"))  # nada que só exista na pasta
    assert portatil.arquivos_alterados(pasta, dados) == []


def test_pasta_antiga_sem_retrato_usa_a_hora_do_levar(tmp_path):
    pasta, dados = _pasta_levada(tmp_path, retrato=False)
    assert "arquivos" not in dados
    assert portatil.arquivos_alterados(pasta, dados) == []  # cópias com a hora do original ou de antes do levar
    depois = dt.datetime.fromisoformat(dados["criado_em"]).timestamp() + 60
    _arquivo(os.path.join(pasta, "insumos", "rios.dbf"), b"dbf+", depois)
    _arquivo(os.path.join(pasta, "insumos", "novo.csv"), b"n", depois)
    assert portatil.arquivos_alterados(pasta, dados) == ["insumos/novo.csv", "insumos/rios.dbf"]
    # sem hora do levar que se leia: na dúvida, tudo conta (a pasta não vai para a Lixeira)
    assert "insumos/rios.shp" in portatil.arquivos_alterados(pasta, dict(dados, criado_em=None))


# --- textos ---------------------------------------------------------------------------------------------------------
def test_textos_do_fim():
    onde = "/m/P-sincronizado-2026-12-15"
    assert textos.fim_do_envio("/o/P.qgz", True, onde, True, []) == (
        "Edições enviadas. O projeto original foi aberto e a pasta do trabalho foi para a Lixeira."
    )
    assert textos.fim_do_envio("/o/P.qgz", True, onde, False, []) == (
        f"Edições enviadas. O projeto original foi aberto. A pasta do trabalho ficou em {onde}. Pode apagá-la."
    )
    assert textos.fim_do_envio("/o/P.qgz", textos.NAO_ESTA, onde, True, []) == (
        "Edições enviadas. O projeto original não está neste computador (estava em /o/P.qgz). A pasta do trabalho foi "
        "para a Lixeira."
    )
    assert textos.fim_do_envio("/o/P.qgz", True, onde, False, ["insumos/rios.dbf"]) == (
        "Edições enviadas. O projeto original foi aberto. Estes arquivos foram alterados só na pasta do trabalho: "
        f"insumos/rios.dbf. A pasta ficou em {onde}."
    )
    muitos = [f"a{i}.shp" for i in range(7)]
    assert "a4.shp e mais 2." in textos.fim_do_envio("/o/P.qgz", False, onde, False, muitos)
    assert textos.fim_do_envio("/o/P.qgz", False, onde, False, []).startswith(
        "Edições enviadas. O projeto original não abriu (está em /o/P.qgz)."
    )


def _gpkg_real(caminho, linhas=2):
    import sqlite3

    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    conn = sqlite3.connect(caminho)
    conn.execute("CREATE TABLE gpkg_contents (table_name TEXT PRIMARY KEY, last_change TEXT)")
    conn.execute("CREATE TABLE rios (fid INTEGER PRIMARY KEY, nome TEXT)")
    conn.execute("INSERT INTO gpkg_contents VALUES ('rios', '2026-12-01T10:00:00Z')")
    conn.executemany("INSERT INTO rios (nome) VALUES (?)", [(f"r{i}",) for i in range(linhas)])
    conn.commit()
    conn.close()


def test_geopackage_aberto_sem_mudar_dado_nao_conta(tmp_path):
    # Abrir no QGIS muda a hora do GeoPackage e cria o -wal sem mudar dado: vale o conteúdo, não a hora.
    pasta = _mkdir(tmp_path / "P - Offline - 2026-12-15")
    gpkg = os.path.join(pasta, "externos", "apoio", "rios.gpkg")
    _gpkg_real(gpkg)
    retrato = portatil.retrato_arquivos(pasta, ["externos/apoio/rios.gpkg"])
    dados = portatil.novo("u_1", "dev", "0.1", 8, "/o/P.qgz", "P.qgz", "m", extra={"arquivos": retrato})
    assert len(dados["arquivos"]["externos/apoio/rios.gpkg"]) == 3
    os.utime(gpkg, (time.time() + 60, time.time() + 60))
    _arquivo(gpkg + "-wal", b"paginas")
    assert portatil.arquivos_alterados(pasta, dados) == []


def test_geopackage_editado_na_pasta_conta(tmp_path):
    import sqlite3

    pasta = _mkdir(tmp_path / "P - Offline - 2026-12-15")
    gpkg = os.path.join(pasta, "externos", "apoio", "rios.gpkg")
    _gpkg_real(gpkg)
    retrato = portatil.retrato_arquivos(pasta, ["externos/apoio/rios.gpkg"])
    dados = portatil.novo("u_1", "dev", "0.1", 8, "/o/P.qgz", "P.qgz", "m", extra={"arquivos": retrato})
    conn = sqlite3.connect(gpkg)
    conn.execute("UPDATE gpkg_contents SET last_change = '2026-12-15T12:00:00Z'")
    conn.commit()
    conn.close()
    assert portatil.arquivos_alterados(pasta, dados) == ["externos/apoio/rios.gpkg"]
