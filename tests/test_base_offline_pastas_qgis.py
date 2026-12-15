"""Pasta portátil de ponta a ponta com o QGIS: um projeto como o do usuário real (GeoPackage com várias camadas,
shapefile com acompanhantes, CSV, GeoPackage fora da pasta do projeto com espaço e parênteses no nome, uma camada de
banco indisponível, um XYZ, uma de memória e o grupo Feixe), gravado com caminhos absolutos; inventariar, copiar,
repontar, gravar a cópia em outra pasta e reabrir.

Só roda com o Python do QGIS (pula sem ele)::

    /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 -m pytest -p no:cacheprovider \\
        tests/test_base_offline_pastas_qgis.py
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import sys
import tempfile
import zipfile

import pytest

_MACOS = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))
_PROJ = os.path.join(os.path.dirname(_MACOS), "Resources", "proj")
if os.path.isdir(_PROJ):
    os.environ.setdefault("PROJ_LIB", _PROJ)
    os.environ.setdefault("PROJ_DATA", _PROJ)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_PERFIL = tempfile.mkdtemp(prefix="feixe-pastas-")
os.environ.setdefault("QGIS_CUSTOM_CONFIG_PATH", _PERFIL)

qcore = pytest.importorskip("qgis.core")

from feixe.base_offline import pastas  # noqa: E402

QgsApplication = qcore.QgsApplication
QgsFeature = qcore.QgsFeature
QgsGeometry = qcore.QgsGeometry
QgsPointXY = qcore.QgsPointXY
QgsProject = qcore.QgsProject
QgsRasterLayer = qcore.QgsRasterLayer
QgsVectorFileWriter = qcore.QgsVectorFileWriter
QgsVectorLayer = qcore.QgsVectorLayer


@pytest.fixture(scope="module")
def app():
    if QgsApplication.instance() is None:
        QgsApplication.setPrefixPath(_MACOS, True)
        a = QgsApplication([], False)
        a.initQgis()
        yield a
        a.exitQgis()
    else:
        yield QgsApplication.instance()


def _escrever(caminho, camada_nome, pontos, novo_arquivo, driver="GPKG"):
    mem = QgsVectorLayer("Point?crs=EPSG:4674&field=nome:string(20)", camada_nome, "memory")
    feats = []
    for i, (x, y) in enumerate(pontos):
        f = QgsFeature(mem.fields())
        f.setAttribute("nome", f"p{i}")
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        feats.append(f)
    mem.dataProvider().addFeatures(feats)
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName = driver
    o.layerName = camada_nome
    o.fileEncoding = "UTF-8"
    o.actionOnExistingFile = (
        QgsVectorFileWriter.CreateOrOverwriteFile if novo_arquivo else QgsVectorFileWriter.CreateOrOverwriteLayer
    )
    gravar = getattr(QgsVectorFileWriter, "writeAsVectorFormatV3", None) or QgsVectorFileWriter.writeAsVectorFormatV2
    erro = gravar(mem, caminho, QgsProject.instance().transformContext(), o)
    assert erro[0] == QgsVectorFileWriter.NoError, erro


def _montar(base):
    """O projeto em `base/Meu Projeto/projeto.qgz` e um insumo em `base/Outro_Projeto (1)/...`."""
    proj = os.path.join(base, "Meu Projeto")
    os.makedirs(os.path.join(proj, "insumos", "hidro (a)"))
    os.makedirs(os.path.join(proj, "insumos", "tabelas"))
    os.makedirs(os.path.join(proj, "feixe_ws"))
    externo = os.path.join(base, "Outro_Projeto (1)", "Outro", "insumos", "CAMADAS")
    os.makedirs(externo)

    dom = os.path.join(proj, "dominios.gpkg")
    for i, nome in enumerate(("dom_a", "dom_b", "dom_c")):
        _escrever(dom, nome, [(-47.9 + i * 0.01, -15.8)], novo_arquivo=(i == 0))
    shp = os.path.join(proj, "insumos", "hidro (a)", "rios.shp")
    _escrever(shp, "rios", [(-47.8, -15.7), (-47.7, -15.7)], True, driver="ESRI Shapefile")
    for ext in (".qix", ".sbn", ".sbx", ".qmd", ".shp.xml"):
        alvo = shp[:-4] + ext if ext != ".shp.xml" else shp + ".xml"
        with open(alvo, "wb") as f:
            f.write(b"acompanhante")
    csv = os.path.join(proj, "insumos", "tabelas", "pontos de apoio.csv")
    with open(csv, "w", encoding="utf-8") as f:
        f.write("id;x;y\n1;-47.9;-15.8\n2;-47.8;-15.7\n")
    ext_gpkg = os.path.join(externo, "X_HID.gpkg")
    _escrever(ext_gpkg, "trecho", [(-47.6, -15.6)], True)
    _escrever(ext_gpkg, "massa", [(-47.5, -15.6), (-47.4, -15.6)], False)
    ws = os.path.join(proj, "feixe_ws", "workspace.gpkg")
    _escrever(ws, "carga_trabalho", [(-47.9, -15.9)], True)

    pr = QgsProject.instance()
    pr.clear()
    camadas = [
        QgsVectorLayer(f"{dom}|layername=dom_a", "Domínio A", "ogr"),
        QgsVectorLayer(f"{dom}|layername=dom_b", "Domínio B", "ogr"),
        QgsVectorLayer(f"{dom}|layername=dom_c", "Domínio C", "ogr"),
        QgsVectorLayer(shp, "Rios", "ogr"),
        QgsVectorLayer(
            "file://" + csv.replace(" ", "%20") + "?type=csv&delimiter=;&xField=x&yField=y&crs=EPSG:4674",
            "Pontos de apoio",
            "delimitedtext",
        ),
        QgsVectorLayer(f"{ext_gpkg}|layername=trecho", "Trecho", "ogr"),
        QgsVectorLayer(f"{ext_gpkg}|layername=massa|subset=\"nome\" = 'p1'", "Massa filtrada", "ogr"),
        QgsVectorLayer(f"{ext_gpkg}|layername=massa", "Massa", "ogr"),
        QgsVectorLayer("Point?crs=EPSG:4674", "Rascunho", "memory"),
        QgsRasterLayer(
            "type=xyz&url=https://tile.openstreetmap.org/%7Bz%7D/%7Bx%7D/%7By%7D.png&zmax=19&zmin=0", "OSM", "wms"
        ),  # fmt: skip
    ]
    for c in camadas:
        assert c.isValid(), c.name()
    pr.addMapLayers(camadas)
    pg = QgsVectorLayer(
        "dbname='nada' host=127.0.0.1 port=1 sslmode=disable key='id' table=\"bc\".\"rio\" (geom)", "Rio PG", "postgres"
    )
    pr.addMapLayer(pg)
    raiz = pr.layerTreeRoot()
    grupo = raiz.insertGroup(0, "Feixe")
    wsl = QgsVectorLayer(f"{ws}|layername=carga_trabalho", "Cargas", "ogr")
    pr.addMapLayer(wsl, False)
    grupo.addLayer(wsl)
    # estilo e formulário que precisam sobreviver ao repontar
    rios = pr.mapLayersByName("Rios")[0]
    rios.renderer().symbol().setColor(_cor("#123456"))
    rios.setEditorWidgetSetup(rios.fields().indexOf("nome"), qcore.QgsEditorWidgetSetup("Hidden", {}))
    rios.setCustomProperty("teste/marca", "fica")

    pr.writeEntry("Paths", "/Absolute", True)  # o original com caminhos absolutos
    if hasattr(pr, "setFilePathStorage"):
        pr.setFilePathStorage(qcore.Qgis.FilePathType.Absolute)
    arquivo = os.path.join(proj, "projeto.qgz")
    assert pr.write(arquivo)
    return proj, arquivo, externo, pg.id()


def _cor(hexa):
    from qgis.PyQt.QtGui import QColor

    return QColor(hexa)


def _qgs(arquivo):
    with zipfile.ZipFile(arquivo) as z:
        nome = next(n for n in z.namelist() if n.endswith(".qgs"))
        return z.read(nome).decode("utf-8")


def _md5(arquivo):
    return hashlib.md5(open(arquivo, "rb").read()).hexdigest()


def test_pasta_portatil_de_ponta_a_ponta(app, tmp_path):
    base = str(tmp_path / "C (dados)")
    proj, arquivo, externo, pg_id = _montar(base)
    assert re.search(r"<datasource>/", _qgs(arquivo))  # o original grava absoluto
    pr = QgsProject.instance()
    pr.clear()
    assert pr.read(arquivo)
    md5_original = _md5(arquivo)

    # uma escrita no GeoPackage de domínios que fica só no WAL, com a conexão aberta (como o QGIS editando)
    dom = os.path.join(proj, "dominios.gpkg")
    con = sqlite3.connect(dom)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE marca (v TEXT)")
    con.execute("INSERT INTO marca VALUES ('no_wal')")
    con.commit()
    assert os.path.getsize(dom + "-wal") > 0

    inv = pastas.inventariar(pr, os.path.dirname(arquivo))
    nomes = lambda lista: sorted(f.nome for f in lista)  # noqa: E731
    assert nomes(inv.banco) == ["Rio PG"]
    assert nomes(inv.servicos) == ["OSM"]
    assert nomes(inv.memoria) == ["Rascunho"]
    assert nomes(inv.feixe) == ["Cargas"]
    assert not inv.faltando
    assert len(inv.camadas) == 8
    destinos = inv.destinos()
    assert destinos.count("dominios.gpkg") == 1  # 3 camadas, um arquivo
    assert "externos/CAMADAS/X_HID.gpkg" in destinos
    for ext in (".shp", ".shx", ".dbf", ".prj", ".cpg", ".qix", ".sbn", ".sbx", ".qmd", ".shp.xml"):
        assert f"insumos/hidro (a)/rios{ext}" in destinos, ext
    assert "insumos/tabelas/pontos de apoio.csv" in destinos
    assert not any("workspace" in d for d in destinos)
    assert inv.tamanho == sum(a.tamanho for a in inv.arquivos.values())
    assert pastas.verificar_destino(str(tmp_path / "dest"), inv) is None

    pasta = str(tmp_path / "dest" / "Meu Projeto-offline-20261215")
    progresso = []
    novas = pastas.copiar(inv, pasta, lambda f, t, d: progresso.append(f) or True)
    con.close()
    assert progresso[-1] == inv.tamanho
    assert set(novas) == {c.layer_id for c in inv.camadas}
    filtrada = pr.mapLayersByName("Massa filtrada")[0]
    assert "layername=massa" in novas[filtrada.id()] and "subset=" in novas[filtrada.id()]

    estilo_antes = pr.mapLayersByName("Rios")[0].renderer().symbol().color().name()
    assert pastas.repontar(pr, novas) == []
    rios = pr.mapLayersByName("Rios")[0]
    assert rios.renderer().symbol().color().name() == estilo_antes == "#123456"
    assert rios.editorWidgetSetup(rios.fields().indexOf("nome")).type() == "Hidden"
    assert rios.customProperty("teste/marca") == "fica"
    assert filtrada.subsetString() == "\"nome\" = 'p1'" and filtrada.featureCount() == 1

    copia = os.path.join(pasta, "Meu Projeto.qgz")
    assert pastas.gravar_copia(pr, copia)
    assert _md5(arquivo) == md5_original  # o original fica intacto

    texto = _qgs(copia)
    fontes = re.findall(r"<datasource>([^<]*)</datasource>", texto)
    for fonte in fontes:
        if any(k in fonte for k in ("dominios", "rios", "pontos", "X_HID")):
            assert fonte.startswith(("./", "file:./")), fonte  # o CSV grava "file:./" na 3.40, "./" na 3.22
            assert str(tmp_path) not in fonte
    assert any(f.startswith("./externos/CAMADAS/X_HID.gpkg|layername=massa|subset=") for f in fontes)
    csv = ("./insumos/tabelas/pontos%20de%20apoio.csv?", "./insumos/tabelas/pontos de apoio.csv?")
    assert any(f.replace("file:./", "./", 1).startswith(csv) for f in fontes)

    # reabre a cópia (como na outra máquina): todas as camadas de arquivo válidas e dentro da pasta nova
    pr.clear()
    assert pr.read(copia)
    pasta_real = os.path.realpath(pasta)
    for c in inv.camadas:
        camada = pr.mapLayer(c.layer_id)
        assert camada is not None and camada.isValid(), c.nome
        partes = dict(qcore.QgsProviderRegistry.instance().decodeUri(camada.providerType(), camada.source()))
        caminho = pastas.caminho_da_fonte(camada.providerType(), camada.source(), partes)
        assert os.path.realpath(caminho).startswith(pasta_real + os.sep), (c.nome, caminho)
    c2 = sqlite3.connect(os.path.join(pasta, "dominios.gpkg"))
    assert c2.execute("SELECT v FROM marca").fetchall() == [("no_wal",)]  # o WAL veio na cópia
    c2.close()
    assert pr.mapLayersByName("Domínio A")[0].featureCount() == 1
    assert pr.mapLayersByName("Massa filtrada")[0].featureCount() == 1
    assert pr.mapLayer(pg_id) is not None  # a de banco continua no projeto, como estava
    assert "type=xyz&url=https://tile.openstreetmap.org" in pr.mapLayersByName("OSM")[0].source()
    pr.clear()


def test_insumo_faltando_e_externo_em_outra_pasta_com_mesmo_nome(app, tmp_path):
    pr = QgsProject.instance()
    pr.clear()
    a = tmp_path / "um" / "CAMADAS"
    b = tmp_path / "dois" / "CAMADAS"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    _escrever(str(a / "x.gpkg"), "x", [(-47.0, -15.0)], True)
    _escrever(str(b / "x.gpkg"), "x", [(-47.0, -15.0)], True)
    la = QgsVectorLayer(f"{a / 'x.gpkg'}|layername=x", "A", "ogr")
    lb = QgsVectorLayer(f"{b / 'x.gpkg'}|layername=x", "B", "ogr")
    pr.addMapLayers([la, lb])
    os.remove(str(b / "x.gpkg"))
    proj = tmp_path / "proj"
    proj.mkdir()
    inv = pastas.inventariar(pr, str(proj))
    assert [f.nome for f in inv.faltando] == ["B"]
    assert inv.destinos() == ["externos/CAMADAS/x.gpkg"]
    pr.clear()
