"""Pasta portátil de ponta a ponta com o QGIS, com dublês no lugar do banco e do plugin: levar na "máquina A" (raiz
~/.feixe própria, conta configurada), fechar o projeto, copiar a pasta para outro lugar e abrir a cópia na "máquina B"
(outra raiz, sem conta configurada). Sem camadas de banco: o pacote da base sai vazio (o levar real, com PostGIS, é da
bateria).

Só roda com o Python do QGIS (pula sem ele)::

    /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 -m pytest -p no:cacheprovider \\
        tests/test_base_offline_portatil_qgis.py
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import zipfile

import pytest

qcore = pytest.importorskip("qgis.core")

from feixe.base_offline import pastas, portatil, registro  # noqa: E402
from feixe.base_offline.controle import BaseOffline  # noqa: E402
from feixe.core.ambiente import Ambiente  # noqa: E402
from feixe.core.conta import ContaEfetiva  # noqa: E402
from feixe.sync.efetivo import WorkspaceEfetivo  # noqa: E402
from feixe.sync.workspace import Workspace  # noqa: E402

QgsFeature = qcore.QgsFeature
QgsGeometry = qcore.QgsGeometry
QgsPointXY = qcore.QgsPointXY
QgsProject = qcore.QgsProject
QgsVectorFileWriter = qcore.QgsVectorFileWriter
QgsVectorLayer = qcore.QgsVectorLayer

AMB = Ambiente("dev", "Desenvolvimento", "#000000", "127.0.0.1", 1, "nada")
CONTA = "u_teste"


# --- dublês ---------------------------------------------------------------------------------------------------------
class _Barra:
    def __init__(self):
        self.mensagens = []

    def pushMessage(self, titulo, texto, nivel=None, segundos=0):  # noqa: N802
        self.mensagens.append(texto)


class _Iface:
    def __init__(self):
        self.barra = _Barra()
        self.abertos = []  # os projetos que o Feixe abriu ("" = projeto em branco)

    def mainWindow(self):  # noqa: N802
        return None

    def messageBar(self):  # noqa: N802
        return self.barra

    def layerTreeView(self):  # noqa: N802
        return None

    def addProject(self, caminho):  # noqa: N802
        self.abertos.append(caminho)
        return QgsProject.instance().read(caminho)

    def newProject(self, perguntar=False):  # noqa: N802
        self.abertos.append("")
        QgsProject.instance().clear()


class _Plugin:
    """O que a base offline usa do plugin, com a conta e o workspace efetivos de verdade numa raiz ~/.feixe própria."""

    def __init__(self, raiz, maquina):
        self.amb = AMB
        self.iface = _Iface()
        self.barra = None
        self.conta = ContaEfetiva(maquina=lambda _amb: maquina)
        self._wse = WorkspaceEfetivo(AMB, self.conta, raiz=raiz)

    def workspace(self):
        return self._wse.obter()

    def usar_pacote(self, caminho, conta):
        return self._wse.usar_pacote(caminho, conta)

    def largar_pacote(self):
        return self._wse.largar_pacote()

    def pacote_ativo(self):
        return self.conta.pacote

    def conta_efetiva(self):
        return self.conta.conta(self.amb)

    def credenciais_efetivas(self, pedir=False):
        return self.conta.credenciais(self.amb)

    def motivo_bloqueio(self):
        return None


class _Progresso:
    def __init__(self, cancelar_em=None):
        self.fases = []
        self.cancelar_em = cancelar_em

    def fase(self, texto, total):
        self.fases.append(texto)
        return not (self.cancelar_em and self.cancelar_em in texto)

    def valor(self, feito):
        return True


def _icone():
    from qgis.PyQt.QtGui import QIcon

    return QIcon()


# --- montagem -------------------------------------------------------------------------------------------------------
def _escrever(caminho, nome, novo=True):
    mem = QgsVectorLayer("Point?crs=EPSG:4674&field=nome:string(20)", nome, "memory")
    f = QgsFeature(mem.fields())
    f.setAttribute("nome", "p0")
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(-47.9, -15.8)))
    mem.dataProvider().addFeatures([f])
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName = "GPKG"
    o.layerName = nome
    o.actionOnExistingFile = (
        QgsVectorFileWriter.CreateOrOverwriteFile if novo else QgsVectorFileWriter.CreateOrOverwriteLayer
    )
    gravar = getattr(QgsVectorFileWriter, "writeAsVectorFormatV3", None) or QgsVectorFileWriter.writeAsVectorFormatV2
    assert gravar(mem, caminho, QgsProject.instance().transformContext(), o)[0] == QgsVectorFileWriter.NoError


def _maquina_a(tmp_path):
    """Raiz ~/.feixe "A" com o workspace da conta (com identidade e um item na outbox) e o projeto original, com um
    insumo dentro da pasta, um de fora e o grupo Feixe lendo o workspace de A, gravado com caminhos absolutos."""
    raiz_a = str(tmp_path / "maquinaA" / ".feixe")
    ws = Workspace.abrir("dev", CONTA, "DF", raiz=raiz_a)
    with ws.transacao() as ex:
        ex.definir_meta("eu", json.dumps({"conta": CONTA, "uf": "DF"}))
        ex.executar(
            "INSERT INTO outbox (tabela, uuid, operacao, campos, hora, chave) VALUES (?, ?, ?, ?, ?, ?)",
            ("carga_trabalho", "c-1", "update", '{"concluido": 1}', "2026-12-15T10:00:00+00:00", "k-1"),
        )
    caminho_ws = ws.caminho
    ws.fechar()

    proj = tmp_path / "maquinaA" / "trabalho" / "Meu Projeto"
    (proj / "insumos").mkdir(parents=True)
    fora = tmp_path / "maquinaA" / "apoio (geral)"
    fora.mkdir(parents=True)
    dentro = str(proj / "insumos" / "hidro.gpkg")
    externo = str(fora / "limites.gpkg")
    _escrever(dentro, "rios")
    _escrever(externo, "limites")

    pr = QgsProject.instance()
    pr.clear()
    pr.addMapLayers([QgsVectorLayer(f"{dentro}|layername=rios", "Rios", "ogr"),
                     QgsVectorLayer(f"{externo}|layername=limites", "Limites", "ogr")])  # fmt: skip
    grupo = pr.layerTreeRoot().insertGroup(0, "Feixe")
    cargas = QgsVectorLayer(f"{caminho_ws}|layername=carga_trabalho", "Minhas cargas", "ogr")
    assert cargas.isValid()
    pr.addMapLayer(cargas, False)
    grupo.addLayer(cargas)
    pr.writeEntry("Paths", "/Absolute", True)
    if hasattr(pr, "setFilePathStorage"):
        pr.setFilePathStorage(qcore.Qgis.FilePathType.Absolute)
    arquivo = str(proj / "Meu Projeto.qgz")
    assert pr.write(arquivo)
    return raiz_a, caminho_ws, arquivo


def _qgs(arquivo):
    with zipfile.ZipFile(arquivo) as z:
        return z.read(next(n for n in z.namelist() if n.endswith(".qgs"))).decode("utf-8")


def _md5(arquivo):
    with open(arquivo, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def _levar(base, arquivo, destino, prog=None):
    pr = QgsProject.instance()
    pr.clear()
    assert pr.read(arquivo)
    base.projeto_aberto()
    inv = pastas.inventariar(pr, pr.absolutePath())
    return base.levar_para(destino, inv, [], None, {}, "Hidrografia", [{"folha": "2534-3"}], prog or _Progresso())


# --- testes ---------------------------------------------------------------------------------------------------------
def test_levar_e_abrir_em_outra_maquina(app, tmp_path, monkeypatch):
    raiz_a, ws_a, arquivo = _maquina_a(tmp_path)
    monkeypatch.setattr(registro, "raiz_padrao", lambda: raiz_a)  # o registro da máquina A, não o ~/.feixe real
    md5 = _md5(arquivo)
    pa = _Plugin(raiz_a, (CONTA, "senha"))
    base_a = BaseOffline(pa, _icone())
    destino = str(tmp_path / "pendrive")
    os.makedirs(destino)
    open(os.path.join(destino, "outra coisa.txt"), "w").close()  # pendrive com algo: pasta nova dentro dele
    try:
        pasta = _levar(base_a, arquivo, destino)
        c = portatil.caminhos(pasta)
        pr = QgsProject.instance()
        assert os.path.dirname(pasta) == os.path.abspath(destino)
        assert os.path.basename(pasta).startswith("Hidrografia - Offline - ")
        copia = os.path.join(pasta, "Meu Projeto.qgz")
        assert pr.fileName() == copia  # a sessão segue na cópia
        assert _md5(arquivo) == md5  # o original fica intacto
        for f in (c.json, c.workspace, c.base, os.path.join(pasta, "insumos", "hidro.gpkg")):
            assert os.path.isfile(f), f
        assert os.path.isfile(os.path.join(pasta, "externos", "apoio (geral)", "limites.gpkg"))
        dados = portatil.ler(pasta)
        assert dados["conta"] == CONTA and dados["estado"] == "offline" and dados["ambiente"] == "dev"
        assert dados["projeto_origem"] == arquivo and dados["arquivo"] == "Meu Projeto.qgz"
        meta = portatil.meta_workspace(c.workspace)
        assert meta["pacote.uuid"] == dados["uuid"] and meta.get("pacote.maquina_origem")
        assert pa.conta.pacote is not None and os.path.realpath(pa.conta.pacote.workspace) == os.path.realpath(
            c.workspace
        )
        # a outbox veio junto (o modo do diário não é conferido aqui: o provedor OGR do QGIS liga o WAL no GeoPackage
        # ao abrir as camadas do grupo Feixe; ver o teste depois de fechar o projeto)
        con = sqlite3.connect(c.workspace)
        assert con.execute("SELECT chave FROM outbox").fetchall() == [("k-1",)]
        con.close()
        assert any("1 ação sua ainda não enviada foi junto" in m for m in pa.iface.barra.mensagens)
        # a cópia grava tudo relativo, o grupo Feixe inclusive; nada de ~/.feixe da máquina A
        texto = _qgs(copia)
        fontes = re.findall(r"<datasource>([^<]*)</datasource>", texto)
        assert "./feixe/workspace.gpkg|layername=carga_trabalho" in fontes
        assert not any(raiz_a in f or ".feixe" in f for f in fontes), fontes
        assert base_a.gpkg_ativo() == c.base
        itens = registro.pastas_do_projeto("dev", CONTA, arquivo, raiz=raiz_a)
        assert [i["uuid"] for i in itens] == [dados["uuid"]] and itens[0]["copia"] == copia
        # fechar o projeto devolve a conta e o workspace da máquina A
        pr.clear()
        assert pa.conta.pacote is None
        # fechado o projeto, nada da pasta fica num -wal: ela pode ser copiada ou o pendrive tirado
        assert not os.path.exists(c.workspace + "-wal") or os.path.getsize(c.workspace + "-wal") == 0
        assert os.path.realpath(pa._wse.atual.caminho) == os.path.realpath(ws_a)
    finally:
        base_a.encerrar()
        pa._wse.fechar()

    # a pasta vai para outro lugar (o pendrive em outra máquina)
    outra = str(tmp_path / "maquinaB" / "E")
    shutil.copytree(pasta, os.path.join(outra, os.path.basename(pasta)))
    pasta_b = os.path.join(outra, os.path.basename(pasta))
    cb = portatil.caminhos(pasta_b)
    pb = _Plugin(str(tmp_path / "maquinaB" / ".feixe"), None)  # sem conta configurada
    base_b = BaseOffline(pb, _icone())
    try:
        pr = QgsProject.instance()
        assert pr.read(os.path.join(pasta_b, "Meu Projeto.qgz"))
        base_b.projeto_aberto()
        assert pb.conta_efetiva() == CONTA
        assert os.path.realpath(pb.conta.pacote.workspace) == os.path.realpath(cb.workspace)
        assert os.path.realpath(pb._wse.atual.caminho) == os.path.realpath(cb.workspace)
        assert pb.credenciais_efetivas() is None  # nada pede senha offline
        assert any("Pasta do Modo Offline do usuário u_teste" in m for m in pb.iface.barra.mensagens)
        real_b = os.path.realpath(pasta_b)
        for nome in ("Rios", "Limites", "Minhas cargas"):
            camada = pr.mapLayersByName(nome)[0]
            assert camada.isValid(), nome
            assert os.path.realpath(camada.source().split("|")[0]).startswith(real_b + os.sep), camada.source()
        assert base_b.gpkg_ativo() == cb.base
        assert not os.path.exists(os.path.join(str(tmp_path / "maquinaB" / ".feixe"), "dev", CONTA))
        pr.clear()
        assert pb.conta.pacote is None and pb._wse.atual is None
    finally:
        base_b.encerrar()
        pb._wse.fechar()


def test_cancelar_volta_ao_original_e_apaga_a_pasta(app, tmp_path, monkeypatch):
    raiz_a, ws_a, arquivo = _maquina_a(tmp_path)
    monkeypatch.setattr(registro, "raiz_padrao", lambda: raiz_a)  # o registro da máquina A, não o ~/.feixe real
    pa = _Plugin(raiz_a, (CONTA, "senha"))
    base_a = BaseOffline(pa, _icone())
    destino = str(tmp_path / "destino")
    os.makedirs(destino)
    try:
        with pytest.raises(InterruptedError):
            _levar(base_a, arquivo, destino, _Progresso(cancelar_em="feições"))
        assert os.path.isdir(destino) and os.listdir(destino) == []  # a pasta vazia escolhida fica, vazia
        assert QgsProject.instance().fileName() == arquivo
        assert pa.conta.pacote is None
        cargas = QgsProject.instance().mapLayersByName("Minhas cargas")[0]
        assert os.path.realpath(cargas.source().split("|")[0]) == os.path.realpath(ws_a)
        assert registro.pastas_do_projeto("dev", CONTA, arquivo, raiz=raiz_a) == []
    finally:
        QgsProject.instance().clear()
        base_a.encerrar()
        pa._wse.fechar()


def test_pasta_devolvida_ou_de_outro_ambiente_nao_troca_o_workspace(app, tmp_path, monkeypatch):
    raiz_a, _ws, arquivo = _maquina_a(tmp_path)
    monkeypatch.setattr(registro, "raiz_padrao", lambda: raiz_a)
    pa = _Plugin(raiz_a, (CONTA, "senha"))
    base_a = BaseOffline(pa, _icone())
    destino = str(tmp_path / "d")
    os.makedirs(destino)
    try:
        pasta = _levar(base_a, arquivo, destino)
        assert os.path.dirname(pasta) == os.path.abspath(destino)  # vazio ou não: sempre uma pasta nova dentro
        QgsProject.instance().clear()
    finally:
        base_a.encerrar()
        pa._wse.fechar()
    pb = _Plugin(str(tmp_path / "B"), None)
    base_b = BaseOffline(pb, _icone())
    try:
        copia = os.path.join(pasta, "Meu Projeto.qgz")
        # cópia velha (o envio foi de outra cópia): fica como está, só com o aviso
        portatil.marcar(pasta, estado=portatil.DEVOLVIDO, devolvido_em="2026-12-15T15:00:00+00:00", copia_antiga=True)
        assert QgsProject.instance().read(copia)
        base_b.projeto_aberto()
        assert pb.conta.pacote is None and base_b._fim is None
        assert any("já foi enviado" in m for m in pb.iface.barra.mensagens)
        portatil.marcar(pasta, estado=portatil.OFFLINE, ambiente="producao")
        QgsProject.instance().clear()
        assert QgsProject.instance().read(copia)
        base_b.projeto_aberto()
        assert pb.conta.pacote is None
        assert any("outra versão do Feixe (produção)" in m for m in pb.iface.barra.mensagens)
    finally:
        QgsProject.instance().clear()
        base_b.encerrar()
        pb._wse.fechar()


def test_dialogo_levar_mostra_a_pasta_escolhida_e_onde_vai_ficar(app, tmp_path, monkeypatch):
    from feixe.base_offline import dialogos
    from qgis.PyQt.QtWidgets import QFileDialog

    mesa = tmp_path / "Mesa"
    escolhida = mesa / "projeto offline do feixe"
    os.makedirs(escolhida)
    open(mesa / "Projeto de ADE.qgz", "w").close()
    aberta_em = []

    def escolher(_parent, _titulo, inicio, *a, **k):
        aberta_em.append(inicio)
        return str(escolhida)

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(escolher))
    hoje = dt.date.today().strftime("%Y-%m-%d")
    d = dialogos.DialogoLevar(None, "ADE", ["2530-1"], [], [], "", destino=str(mesa),
                              final=lambda e: portatil.pasta_final(e, "/x/Projeto de ADE.qgz",
                                                                   atividades=["ADE"]))  # fmt: skip
    # Sempre uma pasta nova dentro do local, dita antes de confirmar (o caminho inteiro na dica).
    assert d._onde.text() == f'Vai ser criada a pasta "ADE - Offline - {hoje}" neste local.'
    assert d._onde.toolTip() == os.path.join(str(mesa), f"ADE - Offline - {hoje}")
    d._escolher()
    assert aberta_em == [str(mesa)]  # o "Escolher…" abre na pasta do campo
    assert d._campo.text() == d.destino == str(escolhida)  # o campo mostra exatamente a pasta escolhida
    assert d.pasta() == os.path.join(str(escolhida), f"ADE - Offline - {hoje}")  # vazia: também uma pasta dentro
    # Digitar no campo vale como escolher; uma pasta que ainda não existe abre o "Escolher…" na mais próxima.
    digitada = str(tmp_path / "nova" / "pasta")
    d._campo.setText(f'  "{digitada}" ')
    d._campo.textEdited.emit(d._campo.text())
    assert d.destino == digitada and d._onde.toolTip() == os.path.join(digitada, f"ADE - Offline - {hoje}")
    d._escolher()
    assert aberta_em[-1] == str(tmp_path)
    d._campo.textEdited.emit("relativa/pasta")
    d._levar()
    assert d.result() != 1 and "caminho completo" in d._erro.text()
