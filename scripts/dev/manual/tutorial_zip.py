import os
import sys

sys.path.insert(0, os.environ["REC_DIR"])
import comum as c
from qgis.PyQt.QtWidgets import QApplication, QListView, QMessageBox, QPushButton, QToolButton, QWidget

c.init()
st = {}
ZIP = os.environ["FEIXE_ZIP"]  # ZIP do plugin a instalar (baixado da página de testes)


def abrir():
    import pyplugin_installer

    pyplugin_installer.instance().showPluginManagerWhenReady(0)


def gerenciador():
    d = c.topo("QgsPluginManagerBase")
    st["d"] = d
    d.resize(1000, 640)


def aba_zip():
    d = st["d"]
    lw = d.findChild(QListView, "mOptionsListWidget")
    c.salvar(d, "04z-aba-1", c.rect_em(d, lw.viewport(), lw.visualItemRect(lw.item(6))))
    lw.setCurrentRow(6)


def arquivo():
    d = st["d"]
    fw = d.findChild(QWidget, "mZipFileWidget")
    tb = fw.findChild(QToolButton)
    c.log("tb", tb.text() if tb else None)
    c.salvar(d, "04z-arquivo-1", c.rect_em(d, tb))
    fw.setFilePath(ZIP)
    b = d.findChild(QPushButton, "buttonInstallFromZip")
    c.salvar(d, "04z-instalar-1", c.rect_em(d, b))
    b.click()  # modal: aviso de segurança


def aviso():
    c.log("topos", c.lista_topos())
    m = [w for w in QApplication.topLevelWidgets() if w.isVisible() and isinstance(w, QMessageBox)]
    if not m:
        return
    m = m[0]
    st["m"] = m
    c.log("aviso", m.windowTitle(), m.text()[:200], [b.text() for b in m.buttons()])
    sim = [b for b in m.buttons() if m.buttonRole(b) in (QMessageBox.YesRole, QMessageBox.AcceptRole)]
    c.salvar(m, "04z-aviso-1", c.rect_em(m, sim[0]) if sim else None)
    st["sim"] = sim


def aviso_sim():
    if st.get("sim"):
        st["sim"][0].click()


def depois():
    c.log("topos", c.lista_topos())
    c.salvar(st["d"], "04z-instalado-1")
    for w in QApplication.topLevelWidgets():
        if w.isVisible() and isinstance(w, QMessageBox):
            c.log("msg", w.text()[:200])
            c.salvar(w, "04z-msg")


ROTEIRO = c.Roteiro(
    [
        (6000, abrir),
        (1500, gerenciador),
        (1500, aba_zip),
        (1500, arquivo),
        (1200, aviso),
        (8000, aviso_sim),
        (2000, depois),
    ]
)
ROTEIRO.iniciar(5000)
