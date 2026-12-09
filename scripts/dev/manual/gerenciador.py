# Segunda rodada: Gerenciador de Complementos em modo claro. REC_MODE=repo grava o cadastro do
# repositório e a instalação pelo botão experimental; REC_MODE=zip grava a aba do ZIP.
import os
import sys

sys.path.insert(0, os.environ["REC_DIR"])
from qgis.PyQt.QtCore import QCoreApplication, QPoint, QRect
from qgis.PyQt.QtWidgets import QAbstractButton, QApplication, QDialog, QLabel, QLineEdit, QWidget
from qgis.utils import iface
from sequencia import builtins, grab, log

MODE = os.environ.get("REC_MODE", "repo")
ZIP_SHOWN = os.environ.get(
    "ZIP_MOSTRADO", "/Users/usuario/Downloads/feixe-0.1.0-rc.10.zip"
)  # só aparece no campo, não instala
S = builtins._rec_seq
st = {}


def pm():
    for w in QApplication.topLevelWidgets():
        if w.metaObject().className() == "QgsPluginManager":
            return w


def ch(name, cls=QWidget):
    return pm().findChild(cls, name)


def opt_row(txt):
    lw = ch("mOptionsListWidget")
    return [i for i in range(lw.count()) if lw.item(i).text() == txt][0]


def opt_item(txt):
    lw = ch("mOptionsListWidget")
    r = lw.visualItemRect(lw.item(opt_row(txt)))
    return QRect(lw.viewport().mapTo(pm(), r.topLeft()), r.size())


def texts():
    d = pm()
    lw = ch("mOptionsListWidget")
    log("LEFT", [lw.item(i).text() for i in range(lw.count())])
    for n in ["ckbExperimental", "ckbDeprecated", "ckbCheckUpdates", "groupBox"]:
        log("GROUP", n, repr(ch(n).title()))
    for b in d.findChildren(QAbstractButton):
        if b.text():
            log("BTN", b.objectName(), repr(b.text()))
    for lbl in d.findChildren(QLabel):
        if lbl.text() and len(lbl.text()) < 200:
            log("LBL", lbl.objectName(), repr(lbl.text()))
    log("TITLE", repr(d.windowTitle()))

    def walk(menu, depth=0):
        for a in menu.actions():
            if a.text():
                log("MENU", "  " * depth + repr(a.text()))

    for m in [iface.pluginMenu(), iface.projectMenu()]:
        walk(m)
    log("PLUGMENU", repr(iface.pluginMenu().title()), "PROJMENU", repr(iface.projectMenu().title()))


def open_pm():
    iface.actionManagePlugins().trigger()  # modal: o próximo passo já está agendado


def setup():
    d = pm()
    d.resize(880, 560)
    d.move(40, 60)
    sp = ch("mOptionsSplitter")
    sp.setSizes([210, 670])
    log("SPLIT", sp.sizes())
    log("T installed", QCoreApplication.translate("QgsPluginInstaller", "Plugin installed successfully"))
    texts()


# --- repositório ---
def o0():
    grab(pm(), "o0", opt_item("Opções"))


def o1():
    ch("mOptionsListWidget").setCurrentRow(opt_row("Opções"))


def o1g():
    g = ch("ckbExperimental")
    grab(pm(), "o1", QRect(g.mapTo(pm(), QPoint(0, 0)), g.size()).adjusted(0, 0, 0, -g.height() + 22))


def o2():
    ch("ckbExperimental").setChecked(True)


def o2g():
    g = ch("ckbExperimental")
    grab(pm(), "o2", QRect(g.mapTo(pm(), QPoint(0, 0)), g.size()).adjusted(0, 0, 0, -g.height() + 22))


def o3():
    grab(pm(), "o3", ch("buttonAddRep"))


def add_rep():
    ch("buttonAddRep").click()  # modal


def repdlg():
    for w in QApplication.topLevelWidgets():
        if isinstance(w, QDialog) and w.isVisible() and w.findChild(QLineEdit, "editName"):
            return w


def r0():
    d = repdlg()
    st["rd"] = d
    log("REPDLG", repr(d.windowTitle()), d.size())
    for lbl in d.findChildren(QLabel):
        log("RLBL", repr(lbl.text()))
    for b in d.findChildren(QAbstractButton):
        log("RBTN", repr(b.text()))
    d.resize(560, 326)


def r0g():
    d = st["rd"]
    grab(d, "r0", d.findChild(QLineEdit, "editName"))


def r1():
    d = st["rd"]
    d.findChild(QLineEdit, "editName").setText("Feixe - Homologação")
    grab(d, "r1", d.findChild(QLineEdit, "editURL"))


def r2():
    d = st["rd"]
    d.findChild(QLineEdit, "editURL").setText("https://paschendale.github.io/feixe/plugins-hml.xml")
    ok = [b for b in d.findChildren(QAbstractButton) if b.text() == "OK"]
    st["ok"] = ok[0]
    grab(d, "r2", ok[0])


def r3():
    st["rd"].accept()


def c0():
    t = ch("treeRepositories")
    for i in range(t.topLevelItemCount()):
        it = t.topLevelItem(i)
        log("REPO", [it.text(c) for c in range(t.columnCount())])
        if "Feixe" in it.text(1):
            r = t.visualItemRect(it)
            r.setLeft(0)
            r.setWidth(t.viewport().width())
            st["rowrect"] = QRect(t.viewport().mapTo(pm(), r.topLeft()), r.size())
    grab(pm(), "c0", st.get("rowrect"))


# --- instalar ---
def i0():
    grab(pm(), "i0", opt_item("Tudo"))


def i1():
    ch("mOptionsListWidget").setCurrentRow(opt_row("Tudo"))


def i1g():
    grab(pm(), "i1", ch("leFilter"))


def i2():
    ch("leFilter").setText("Feixe")


def i2g():
    v = ch("vwPlugins")
    m = v.model()
    idx = [m.index(r, 0) for r in range(m.rowCount()) if "Feixe" in str(m.index(r, 0).data())]
    log("FOUND", [i.data() for i in idx])
    st["idx"] = idx[0]
    r = v.visualRect(idx[0])
    r.setLeft(0)
    r.setWidth(v.viewport().width())
    grab(pm(), "i2", QRect(v.viewport().mapTo(pm(), r.topLeft()), r.size()))


def i3():
    v = ch("vwPlugins")
    from qgis.PyQt.QtGui import QPalette

    pal = v.palette()
    for r in (QPalette.Highlight, QPalette.HighlightedText):
        pal.setColor(QPalette.Inactive, r, pal.color(QPalette.Active, r))
    v.setPalette(pal)
    v.setCurrentIndex(st["idx"])
    v.clicked.emit(st["idx"])


def i3g():
    b = ch("buttonInstallExperimental")
    log("INSTBTN", repr(b.text()), b.isVisible(), repr(ch("buttonInstall").text()))
    grab(pm(), "i3", b)
    wv = ch("wvDetails")
    try:
        log("DETAILS", wv.page().mainFrame().toPlainText())
    except Exception as e:
        log("DETAILS?", e, [m for m in dir(wv) if "html" in m.lower() or "text" in m.lower()])


def i4():
    ch("buttonInstallExperimental").click()


def i4g():
    for w in QApplication.topLevelWidgets():
        if w.isVisible():
            log("TOP", w.metaObject().className(), repr(w.windowTitle()))
    for lbl in pm().findChildren(QLabel):
        if lbl.isVisible() and lbl.text() and len(lbl.text()) < 200:
            log("AFTER", repr(lbl.text()))
    grab(pm(), "i4")


def close_login():
    for w in QApplication.topLevelWidgets():
        if isinstance(w, QDialog) and w.isVisible() and w is not pm():
            log("CLOSE", repr(w.windowTitle()))
            grab(w, "login")
            w.reject()


# --- zip ---
def z0():
    grab(pm(), "z0", opt_item("Instalar a partir do ZIP"))


def z1():
    ch("mOptionsListWidget").setCurrentRow(opt_row("Instalar a partir do ZIP"))


def z1g():
    fw = ch("mZipFileWidget")
    btn = [b for b in fw.findChildren(QAbstractButton) if b.isVisible()][-1]
    log("ZIPBTN", repr(btn.text()), repr(btn.toolTip()))
    grab(pm(), "z1", btn)


def z2():
    fw = ch("mZipFileWidget")
    le = fw.findChild(QLineEdit)
    le.setText(ZIP_SHOWN)
    b = ch("buttonInstallFromZip")
    b.setEnabled(True)
    grab(pm(), "z2", b)


def quit_():
    iface.actionExit().trigger()


S.add(5000, open_pm).add(800, setup)
if MODE == "repo":
    for ms, f in [
        (600, o0),
        (800, o1),
        (400, o1g),
        (1500, o2),
        (500, o2g),
        (300, o3),
        (1200, add_rep),
        (300, r0),
        (300, r0g),
        (300, r1),
        (300, r2),
        (12000, r3),
        (300, c0),
        (300, i0),
        (900, i1),
        (300, i1g),
        (1500, i2),
        (600, i2g),
        (2500, i3),
        (300, i3g),
        (2500, i4),
        (300, i4g),
        (2000, close_login),
        (500, quit_),
    ]:
        S.add(ms, f)
else:
    for ms, f in [(600, z0), (900, z1), (300, z1g), (500, z2), (500, quit_)]:
        S.add(ms, f)
S.start(6000)
log("scheduled", MODE)
