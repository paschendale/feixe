# Base da primeira rodada (tutorial.py, tutorial_zip.py): roteiro de passos com QTimer
# e captura de uma janela com moldura magenta e seta do mouse desenhadas por cima.
import os
import traceback

from qgis.PyQt.QtCore import QPointF, QRect, QTimer
from qgis.PyQt.QtGui import QColor, QPainter, QPen, QPolygonF
from qgis.PyQt.QtWidgets import QApplication

LOG = None
FR = None


def init():
    global LOG, FR
    FR = os.environ["REC_OUT"]
    os.makedirs(FR, exist_ok=True)
    LOG = open(f"{FR}/log.txt", "w")  # noqa: SIM115 (fica aberto durante toda a gravação)
    app = QApplication.instance()
    app.setStyle("Fusion")
    app.setPalette(app.style().standardPalette())


def log(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n")
    LOG.flush()


def rect_em(w, alvo, r=None):
    """retângulo de `alvo` (ou r, nas coords de alvo) nas coords de w"""
    r = r or alvo.rect()
    tl = alvo.mapTo(w, r.topLeft())
    return QRect(tl, r.size())


def salvar(w, nome, marca=None, pix=None):
    pix = pix or w.grab()
    if marca is not None:
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        m = marca.adjusted(-4, -4, 4, 4)
        p.setPen(QPen(QColor(230, 0, 90), 3))
        p.setBrush(QColor(230, 0, 90, 35))
        p.drawRoundedRect(m, 6, 6)
        # seta do mouse
        c = QPointF(m.center().x() + min(m.width() / 4, 40), m.center().y() + 2)
        seta = QPolygonF(
            [
                c,
                c + QPointF(0, 22),
                c + QPointF(6, 16),
                c + QPointF(11, 26),
                c + QPointF(15, 24),
                c + QPointF(10, 14),
                c + QPointF(17, 14),
            ]
        )
        p.setPen(QPen(QColor(255, 255, 255), 1.5))
        p.setBrush(QColor(20, 20, 20))
        p.drawPolygon(seta)
        p.end()
    pix.save(f"{FR}/{nome}.png")
    log("salvo", nome, pix.width(), pix.height())


class Roteiro:
    def __init__(self, passos):
        self.passos = passos
        self.i = 0

    def iniciar(self, atraso=3000):
        global ATIVO
        ATIVO = self
        QTimer.singleShot(atraso, self.proximo)

    def proximo(self):
        if self.i >= len(self.passos):
            log("fim")
            QTimer.singleShot(1500, QApplication.instance().quit)
            return
        atraso, fn = self.passos[self.i]
        self.i += 1
        QTimer.singleShot(atraso, self.proximo)  # agenda antes: o passo pode abrir um diálogo modal
        try:
            log("passo", self.i, fn.__name__)
            fn()
        except Exception:
            log(traceback.format_exc())


def topo(nome_classe=None, titulo=None):
    for w in QApplication.topLevelWidgets():
        if not w.isVisible():
            continue
        if nome_classe and (type(w).__name__ == nome_classe or w.objectName() == nome_classe):
            return w
        if titulo and titulo in w.windowTitle():
            return w
    return None


def lista_topos():
    return [
        (type(w).__name__, w.objectName(), w.windowTitle()) for w in QApplication.topLevelWidgets() if w.isVisible()
    ]
