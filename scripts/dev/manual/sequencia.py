# Base da segunda rodada (gerenciador.py): sequenciador de passos e captura com destaque.
# Cada passo roda num QTimer próprio; o próximo é agendado antes de rodar o atual,
# porque abrir um diálogo modal (exec) só volta quando ele fecha.
import builtins
import os
import traceback

from qgis.PyQt.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer
from qgis.PyQt.QtGui import QBrush, QColor, QPainter, QPen, QPolygonF

OUT = os.environ["REC_OUT"]
LOG = open(os.path.join(OUT, "run.txt"), "w", buffering=1)  # noqa: SIM115 (fica aberto durante toda a gravação)


def log(*a):
    LOG.write(" ".join(str(x) for x in a) + "\n")


class Seq:
    def __init__(self):
        self.q = []
        self.keep = []

    def add(self, ms, fn):
        self.q.append((ms, fn))
        return self

    def start(self, first=4000):
        self._at(first)

    def _at(self, ms):
        t = QTimer()
        t.setSingleShot(True)
        t.timeout.connect(self._run)
        t.start(ms)
        self.keep.append(t)

    def _run(self):
        if not self.q:
            return
        ms, fn = self.q.pop(0)
        self._at(ms)
        try:
            log("run", getattr(fn, "__name__", fn))
            fn()
        except Exception:
            log(traceback.format_exc())


builtins._rec_seq = Seq()  # guardado em builtins para os timers não serem coletados

# --- captura: moldura magenta e cursor desenhados por cima da janela ---
ROSA = QColor(214, 31, 105)


def rect_of(top, target):
    if isinstance(target, QRect):
        return target
    p = target.mapTo(top, QPoint(0, 0))
    return QRect(p, target.size())


def cursor(p, pt):
    x, y = pt.x(), pt.y()
    pts = [(0, 0), (0, 17), (4, 13), (7, 20), (10, 19), (7, 12), (12, 12)]
    poly = QPolygonF([QPointF(x + a, y + b) for a, b in pts])
    p.setPen(QPen(Qt.white, 1.6))
    p.setBrush(QBrush(Qt.black))
    p.drawPolygon(poly)


def grab(top, name, hl=None, at=None):
    pm = top.grab()
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    if hl is not None:
        r = QRectF(rect_of(top, hl)).adjusted(-3, -3, 3, 3)
        r = r.intersected(QRectF(1.5, 1.5, top.width() - 3, top.height() - 3))
        p.setBrush(QColor(214, 31, 105, 38))
        p.setPen(QPen(ROSA, 3))
        p.drawRoundedRect(r, 5, 5)
        if at is None:
            at = QPoint(int(r.center().x()), int(r.center().y()))
    if at is not None:
        cursor(p, at)
    p.end()
    f = os.path.join(OUT, name + ".png")
    pm.save(f)
    log("saved", f, pm.width(), pm.height())
