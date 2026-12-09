import os
import sys

sys.path.insert(0, os.environ["REC_DIR"])
import comum as c
from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QPoint
from qgis.PyQt.QtWidgets import (
    QApplication,
    QDialogButtonBox,
    QLineEdit,
    QListView,
    QMenu,
    QPushButton,
    QToolBar,
)
from qgis.PyQt.QtWidgets import QWidget as QWidget_
from qgis.utils import iface

c.init()
st = {}
URL = "https://paschendale.github.io/feixe/plugins-hml.xml"


def menu_grab(menu, texto, nome):
    alvo = [a for a in menu.actions() if a.text().replace("&", "").startswith(texto)][0]
    m = QMenu()
    m.addActions(menu.actions())
    m.setActiveAction(alvo)
    m.popup(QPoint(200, 200))
    st["menu"] = (m, alvo, nome)


def menu_salvar():
    m, alvo, nome = st["menu"]
    c.salvar(m, nome + "-1")
    c.salvar(m, nome + "-2", m.actionGeometry(alvo))
    m.close()


def camada():
    camada_ = QgsVectorLayer("Polygon?crs=EPSG:4674", "vw_carga_trabalho", "memory")
    QgsProject.instance().addMapLayer(camada_)
    for n in ("hidrografia", "imagem"):
        QgsProject.instance().addMapLayer(QgsVectorLayer("Polygon?crs=EPSG:4674", n, "memory"))
    iface.setActiveLayer(camada_)


def camada_menu():
    from qgis.PyQt.QtWidgets import QDockWidget

    v = iface.layerTreeView()
    dock = iface.mainWindow().findChild(QDockWidget, "Layers")
    st["dock"] = dock
    camada_ = QgsProject.instance().mapLayersByName("vw_carga_trabalho")[0]
    idx = v.layerTreeModel().node2index(v.layerTreeModel().rootGroup().findLayer(camada_))
    r = v.visualRect(v.proxyModel().mapFromSource(idx)) if hasattr(v, "proxyModel") else v.visualRect(idx)
    c.salvar(dock, "02-remover-1", c.rect_em(dock, v.viewport(), r))
    menu = v.menuProvider().createContextMenu()
    alvo = [a for a in menu.actions() if "Remover" in a.text()][0]
    c.log("acao remover:", alvo.text())
    menu.setActiveAction(alvo)
    menu.popup(QPoint(300, 300))
    st["cm"] = (menu, alvo)


def camada_menu_salvar():
    menu, alvo = st["cm"]
    c.salvar(menu, "02-remover-2", menu.actionGeometry(alvo))
    menu.close()


def complementos():
    menu_grab(iface.pluginMenu(), "Gerenciar", "03-menu")


def abrir_gerenciador():
    import pyplugin_installer

    pyplugin_installer.instance().showPluginManagerWhenReady(0)


def gerenciador():
    d = c.topo("QgsPluginManagerBase")
    st["d"] = d
    d.resize(1000, 640)
    c.log("topos", c.lista_topos())


def opcoes():
    d = st["d"]
    lw = d.findChild(QListView, "mOptionsListWidget")
    it = lw.item(7)
    c.salvar(d, "03-opcoes-1", c.rect_em(d, lw.viewport(), lw.visualItemRect(it)))
    lw.setCurrentRow(7)


def experimentais():
    d = st["d"]
    g = d.findChild(QWidget_, "ckbExperimental")
    c.salvar(d, "03-opcoes-2", c.rect_em(d, g, g.rect().adjusted(0, 0, 0, -g.height() + 26)))
    g.setChecked(True)
    c.salvar(d, "03-opcoes-3", c.rect_em(d, g, g.rect().adjusted(0, 0, 0, -g.height() + 26)))


def adicionar():
    d = st["d"]
    b = d.findChild(QPushButton, "buttonAddRep")
    c.salvar(d, "03-adicionar-1", c.rect_em(d, b))
    b.click()  # modal: os próximos passos rodam dentro dele


def repositorio():
    r = [
        w
        for w in QApplication.topLevelWidgets()
        if w.isVisible() and w is not st["d"] and type(w).__name__ == "QgsPluginInstallerRepositoryDialog"
    ]
    c.log("topos", c.lista_topos())
    r = r[0]
    st["r"] = r
    eds = r.findChildren(QLineEdit)
    c.log("edits", [(e.objectName(), e.text()) for e in eds])
    nome = r.findChild(QLineEdit, "editName")
    url = r.findChild(QLineEdit, "editURL")
    c.salvar(r, "03-repo-1", c.rect_em(r, nome))
    nome.setText("Feixe - Homologação")
    c.salvar(r, "03-repo-2", c.rect_em(r, url))
    url.setText(URL)
    ok = r.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
    c.salvar(r, "03-repo-3", c.rect_em(r, ok))


def repositorio_ok():
    st["r"].findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()


def depois_repo():
    d = st["d"]
    t = d.findChild(QWidget_, "treeRepositories")
    c.salvar(d, "03-repo-4", c.rect_em(d, t))


def tudo():
    d = st["d"]
    lw = d.findChild(QListView, "mOptionsListWidget")
    c.salvar(d, "04-tudo-1", c.rect_em(d, lw.viewport(), lw.visualItemRect(lw.item(0))))
    lw.setCurrentRow(0)


def buscar():
    d = st["d"]
    f = d.findChild(QLineEdit, "leFilter")
    c.salvar(d, "04-buscar-1", c.rect_em(d, f))
    f.setText("Feixe")


def escolher():
    d = st["d"]
    v = d.findChild(QListView, "vwPlugins")
    m = v.model()
    linhas = [(i, m.index(i, 0).data()) for i in range(m.rowCount())]
    c.log("linhas", linhas[:20])
    i = [i for i, t in linhas if t and "Feixe" in t][0]
    idx = m.index(i, 0)
    c.salvar(d, "04-buscar-2", c.rect_em(d, v.viewport(), v.visualRect(idx)))
    v.setCurrentIndex(idx)
    v.clicked.emit(idx)


def detalhes():
    d = st["d"]
    b = d.findChild(QPushButton, "buttonInstallExperimental")
    b2 = d.findChild(QPushButton, "buttonInstall")
    c.log("botoes", b.text(), b.isEnabled(), b.isVisible(), b2.text(), b2.isEnabled())
    c.salvar(d, "04-instalar-1")
    c.salvar(d, "04-instalar-2", c.rect_em(d, b))
    b.click()


def instalado():
    d = st["d"]
    c.salvar(d, "04-instalar-3")
    c.log("topos", c.lista_topos())


def fechar():
    for w in QApplication.topLevelWidgets():
        if w.isVisible() and w is not iface.mainWindow() and type(w).__name__ == "QMessageBox":
            c.salvar(w, "04-msg")
            w.close()
    st["d"].close()


def barra():
    tb = iface.mainWindow().findChild(QToolBar, "FeixeBarra")
    st["tb"] = tb
    acoes = [(a.objectName(), a.text()) for a in tb.actions()]
    c.log("barra", acoes)
    con = [a for a in tb.actions() if a.objectName() == "feixe_conectar"][0]
    cam = [a for a in tb.actions() if a.objectName() == "feixe_camadas"][0]
    c.salvar(tb, "05-barra-1")
    c.salvar(tb, "05-conectar-1", c.rect_em(tb, tb.widgetForAction(con)))
    c.salvar(tb, "06-camadas-1", c.rect_em(tb, tb.widgetForAction(cam)))
    con.trigger()


def credenciais():
    c.log("topos", c.lista_topos())
    d = [w for w in QApplication.topLevelWidgets() if w.isVisible() and type(w).__name__ == "DialogoCredenciais"][0]
    eds = d.findChildren(QLineEdit)
    c.salvar(d, "05-conectar-2", c.rect_em(d, eds[0]))
    eds[0].setText("seu.usuario")
    eds[1].setText("********")
    ok = [b for b in d.findChildren(QPushButton) if "Testar" in b.text()][0]
    c.salvar(d, "05-conectar-3", c.rect_em(d, ok))
    d.reject()


def projeto():
    menu_grab(iface.projectMenu(), "Salvar", "07-salvar")


ROTEIRO = c.Roteiro(
    [
        (800, camada),
        (1200, camada_menu),
        (800, camada_menu_salvar),
        (800, complementos),
        (800, menu_salvar),
        (6000, abrir_gerenciador),
        (1500, gerenciador),
        (1200, opcoes),
        (1200, experimentais),
        (1500, adicionar),
        (1200, repositorio),
        (12000, repositorio_ok),
        (1500, depois_repo),
        (1500, tudo),
        (2500, buscar),
        (2500, escolher),
        (25000, detalhes),
        (2000, instalado),
        (5000, fechar),
        (2500, barra),
        (1500, credenciais),
        (800, projeto),
        (800, menu_salvar),
    ]
)
ROTEIRO.iniciar(5000)
