"""Leitura do buffer de edição das camadas do Feixe (`core/edicao.py`): roda só com o QGIS (no Python dele)."""

import pytest

qgis_core = pytest.importorskip("qgis.core")

from feixe.core import edicao  # noqa: E402

QgsApplication = qgis_core.QgsApplication
QgsFeature = qgis_core.QgsFeature
QgsGeometry = qgis_core.QgsGeometry
QgsPointXY = qgis_core.QgsPointXY
QgsVectorLayer = qgis_core.QgsVectorLayer


@pytest.fixture(scope="module", autouse=True)
def app():
    a = QgsApplication.instance()
    if a is None:
        a = QgsApplication([], False)
        a.initQgis()
    yield a


def _ocorrencias(*uuids):
    camada = QgsVectorLayer("Point?crs=EPSG:4674&field=uuid:string&field=anotacao:string", "ocorrencias", "memory")
    feicoes = []
    for i, u in enumerate(uuids):
        f = QgsFeature(camada.fields())
        f.setAttributes([u, f"anotação {i}"])
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(-47.9 + i / 100, -15.8)))
        feicoes.append(f)
    camada.dataProvider().addFeatures(feicoes)
    return camada


def _fid(camada, uuid):
    return next(f.id() for f in camada.getFeatures() if f["uuid"] == uuid)


def test_apagadas_le_o_uuid_da_feicao_apagada_no_buffer():
    camada = _ocorrencias("a", "b", "c")
    camada.startEditing()
    camada.deleteFeatures([_fid(camada, "a"), _fid(camada, "c")])
    assert edicao.apagadas(camada) == ["a", "c"]
    # com `apagar`, a apagada não conta como outra mudança; sem ele, conta (Minhas cargas continua recusando)
    assert edicao.ler(camada, "anotacao", "uuid", edicao.texto, apagar=True) == ({}, False)
    assert edicao.ler(camada, "anotacao", "uuid", edicao.texto)[1] is True
    assert edicao.esvaziar(camada)
    assert edicao.apagadas(camada) == []
    camada.rollBack()


def test_feicao_nova_apagada_no_mesmo_buffer_fica_de_fora_e_conta_como_outra():
    camada = _ocorrencias("a")
    camada.startEditing()
    nova = QgsFeature(camada.fields())
    nova.setAttributes(["nova", None])
    nova.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(-47.0, -15.0)))
    camada.addFeature(nova)
    camada.deleteFeature(_fid(camada, "a"))
    assert edicao.apagadas(camada) == ["a"]
    _, outras = edicao.ler(camada, "anotacao", "uuid", edicao.texto, apagar=True)
    assert outras is True  # a feição nova continua sendo desfeita com aviso
    camada.rollBack()


def test_anotacao_e_apagada_juntas():
    camada = _ocorrencias("a", "b")
    camada.startEditing()
    camada.changeAttributeValue(_fid(camada, "b"), camada.fields().indexOf("anotacao"), "nova anotação")
    camada.deleteFeature(_fid(camada, "a"))
    desejadas, outras = edicao.ler(camada, "anotacao", "uuid", edicao.texto, apagar=True)
    assert desejadas == {"b": "nova anotação"}
    assert outras is False
    assert edicao.apagadas(camada) == ["a"]
    camada.rollBack()
