"""Diálogos Qt da base offline: Trabalhar offline, Devolver, Escolher (conflito), as recusas do banco e o resumo do
fim do Devolver.

Pouco texto de propósito. O conflito é uma pergunta, duas imagens grandes para clicar ("A minha" e "A do banco"), Ver
no mapa e Confirmar; a escolha vale para a feição inteira. A recusa é a regra do banco numa frase, Ver
no mapa e duas saídas: Corrigir (vai até a feição no pacote) ou Desfazer a minha alteração (fica a do banco).
"""

from __future__ import annotations

import os
from typing import Callable, Dict, List, Optional, Tuple

from qgis.PyQt.QtCore import QPointF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QFont, QPainter, QPen, QPixmap, QPolygonF
from qgis.PyQt.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import textos

AZUL = "#1F5FA8"
CINZA = "#9AA0A6"
VERDE = "#2E7D32"
LARANJA = "#C45F06"


def _rotulo(texto: str, negrito: bool = False, cor: Optional[str] = None, quebra: bool = True) -> QLabel:
    r = QLabel(texto)
    r.setWordWrap(quebra)
    estilo = []
    if negrito:
        estilo.append("font-weight: bold")
    if cor:
        estilo.append(f"color: {cor}")
    if estilo:
        r.setStyleSheet("; ".join(estilo))
    return r


def _botao(texto: str, cor: Optional[str] = None) -> QPushButton:
    b = QPushButton(texto)
    if cor:
        b.setStyleSheet(f"QPushButton {{ background: {cor}; color: white; font-weight: bold; padding: 6px 14px; }}"
                        "QPushButton:disabled { background: #C9CDD2; color: #666; }")  # fmt: skip
    return b


# --- Trabalhar offline ----------------------------------------------------------------------------------------------
class DialogoLevar(QDialog):
    """As folhas da área, as camadas de banco achadas no projeto (por conexão, com as feições na área), a pasta onde o
    trabalho offline vai ser salvo, os insumos que vão junto e o que fica de fora. `final(escolhida)` diz onde o
    trabalho vai ficar (a própria pasta, se vazia, ou uma pasta nova dentro dela), mostrado antes de confirmar.
    `verificar(escolhida)` diz por que a pasta não serve (texto) ou None; o Levar só fecha o diálogo com uma pasta
    que serve. O campo aceita digitar ou colar um caminho."""

    def __init__(self, parent, atividade: str, folhas: List[str], grupos: List[Tuple[str, List[Tuple[str, str, int]]]],
                 fora: List[str], rodape: str, destino: str = "", insumos: str = "",
                 verificar: Optional[Callable[[str], Optional[str]]] = None,
                 final: Optional[Callable[[str], str]] = None):  # fmt: skip
        super().__init__(parent)
        self.setWindowTitle("Feixe — Trabalhar offline")
        self.setMinimumWidth(560)
        self.destino = destino
        self._verificar = verificar
        self._final = final or os.path.abspath
        lay = QVBoxLayout(self)
        lay.addWidget(_rotulo("Área", negrito=True))
        lay.addWidget(_rotulo(f"As folhas da sua fila em {atividade}, com 4 km em volta: {', '.join(folhas)}."))
        lay.addWidget(_rotulo("Vão para o pacote", negrito=True))
        for conexao, camadas in grupos:
            lay.addWidget(_rotulo(conexao, cor="#444C56"))
            grade = QGridLayout()
            for i, (nome, obs, n) in enumerate(camadas):
                grade.addWidget(QLabel(nome), i, 0)
                grade.addWidget(_rotulo(obs, cor="#6A737D"), i, 1)
                grade.addWidget(QLabel(f"{n:,}".replace(",", ".")), i, 2, Qt.AlignRight)
            lay.addLayout(grade)
        if insumos:
            lay.addWidget(_rotulo(insumos, cor="#444C56"))
        for frase in fora:
            lay.addWidget(_rotulo(frase, cor="#6A737D"))
        lay.addWidget(_rotulo("Salvar o trabalho offline em", negrito=True))
        linha = QHBoxLayout()
        self._campo = QLineEdit(destino)
        self._campo.textEdited.connect(self._digitado)
        escolher = QPushButton("Escolher…")
        escolher.clicked.connect(self._escolher)
        linha.addWidget(self._campo, 1)
        linha.addWidget(escolher)
        lay.addLayout(linha)
        # Onde o trabalho vai ficar de fato (a pasta escolhida ou uma pasta nova dentro dela), antes de confirmar.
        # O caminho num campo só de leitura, sem moldura: caminho longo não quebra no meio e dá para copiar.
        self._linha_onde = QWidget()
        lo = QHBoxLayout(self._linha_onde)
        lo.setContentsMargins(0, 0, 0, 0)
        lo.addWidget(_rotulo("Vai ficar em:", negrito=True, quebra=False))
        self._onde = QLineEdit()
        self._onde.setReadOnly(True)
        self._onde.setFrame(False)
        self._onde.setStyleSheet("QLineEdit { background: transparent; font-weight: bold; }")
        lo.addWidget(self._onde, 1)
        self._porque = _rotulo("", cor="#6A737D")
        lay.addWidget(self._linha_onde)
        lay.addWidget(self._porque)
        lay.addWidget(_rotulo("Pode ser um pendrive.", cor="#6A737D"))
        self._erro = _rotulo("", cor="#B00020")
        self._erro.setVisible(False)
        lay.addWidget(self._erro)
        lay.addWidget(_rotulo(
            "A área não é bloqueada: outras pessoas podem continuar editando no banco. Na volta, o Feixe confere "
            "feição por feição e, se alguém mexeu, pergunta antes de gravar.", cor="#444C56",
        ))  # fmt: skip
        lay.addWidget(_rotulo(rodape, cor="#6A737D"))
        botoes = QHBoxLayout()
        botoes.addStretch(1)
        cancelar = QPushButton("Cancelar")
        levar = _botao("Levar para offline", AZUL)
        cancelar.clicked.connect(self.reject)
        levar.clicked.connect(self._levar)
        botoes.addWidget(cancelar)
        botoes.addWidget(levar)
        lay.addLayout(botoes)
        self._atualizar()

    @staticmethod
    def _normalizar(texto: str) -> str:
        """O caminho digitado ou colado: sem espaços nem aspas nas pontas, com `~` expandido."""
        return os.path.expanduser(texto.strip().strip('"').strip())

    def pasta(self) -> str:
        """Onde o trabalho offline vai ficar: a pasta escolhida, se vazia, ou a pasta nova dentro dela."""
        return self._final(self.destino) if self.destino else ""

    def _atualizar(self) -> None:
        ok = bool(self.destino) and os.path.isabs(self.destino) and not os.path.isfile(self.destino)
        self._linha_onde.setVisible(ok)
        self._porque.setVisible(ok)
        if ok:
            final = self.pasta()
            self._onde.setText(final)
            self._onde.setCursorPosition(len(final))  # o fim do caminho, com a pasta nova, à vista
            self._onde.setToolTip(final)
            self._porque.setText(textos.onde_fica(self.destino, final))
        lay = self.layout()
        if self.isVisible() and lay is not None:  # a frase muda de tamanho entre vazia e não vazia
            lay.activate()
            self.resize(self.width(), max(self.height(), lay.totalHeightForWidth(self.width())))

    def _digitado(self, texto: str) -> None:
        self.destino = self._normalizar(texto)
        self._erro.setVisible(False)
        self._atualizar()

    def _escolher(self) -> None:
        inicio = self.destino or ""
        while inicio and not os.path.isdir(inicio) and os.path.dirname(inicio) != inicio:
            inicio = os.path.dirname(inicio)  # digitada e ainda não existe: abre na mais próxima que existe
        pasta = QFileDialog.getExistingDirectory(self, "Salvar o trabalho offline em", inicio)
        if pasta:
            self.destino = os.path.abspath(pasta)
            self._campo.setText(self.destino)
            self._campo.setCursorPosition(len(self.destino))
            self._erro.setVisible(False)
            self._atualizar()

    def _levar(self) -> None:
        motivo = None
        if not self.destino:
            motivo = "Escolha a pasta onde salvar o trabalho offline."
        elif not os.path.isabs(self.destino):
            motivo = "Digite o caminho completo da pasta ou use o botão Escolher."
        elif os.path.isfile(self.destino):
            motivo = "O caminho digitado é de um arquivo, não de uma pasta."
        elif self._verificar is not None:
            motivo = self._verificar(self.destino)
        if motivo:
            self._erro.setText(motivo)
            self._erro.setVisible(True)
            return
        self.accept()


# --- Devolver -------------------------------------------------------------------------------------------------------
class DialogoDevolver(QDialog):
    """A tabela por camada (novas, alteradas, apagadas e o que mudou no banco), os conflitos e as recusas."""

    DEVOLVER, ESCOLHER, RECUSAS, MAPA = "devolver", "escolher", "recusas", "mapa"

    def __init__(self, parent, titulo: str, subtitulo: str, linhas: List[Tuple[str, str, str, str, str]],
                 total: Tuple[int, int, int, int], conflitos: int, pendentes: int, recusas: int,
                 recusas_abertas: int, texto_botao: str):  # fmt: skip
        super().__init__(parent)
        self.acao: Optional[str] = None
        self.setWindowTitle(f"Feixe — {titulo}")
        self.setMinimumWidth(640)
        lay = QVBoxLayout(self)
        lay.addWidget(_rotulo(subtitulo, cor="#444C56"))
        t = QTableWidget(len(linhas) + 1, 5)
        t.setHorizontalHeaderLabels(["Camada", "Novas", "Alteradas", "Apagadas", "No banco, desde a saída"])
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        for i, linha in enumerate(linhas + [("Total", *[str(x) for x in total[:3]], "")]):
            for j, v in enumerate(linha):
                it = QTableWidgetItem(v)
                if i == len(linhas):
                    f = QFont()
                    f.setBold(True)
                    it.setFont(f)
                if j in (1, 2, 3):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                t.setItem(i, j, it)
        t.resizeColumnsToContents()
        t.horizontalHeader().setStretchLastSection(True)
        t.setMinimumHeight(min(320, 32 * (len(linhas) + 2)))
        lay.addWidget(t)

        if conflitos:
            linha = QHBoxLayout()
            txt = textos.linha_conflitos(conflitos, pendentes)
            linha.addWidget(_rotulo(txt, cor=LARANJA if pendentes else None), 1)
            b = QPushButton("Escolher")
            b.clicked.connect(lambda: self._sair(self.ESCOLHER))
            linha.addWidget(b)
            lay.addLayout(linha)
        if recusas:
            linha = QHBoxLayout()
            txt = textos.linha_recusas(recusas, recusas_abertas)
            linha.addWidget(_rotulo(txt, cor=LARANJA if recusas_abertas else None), 1)
            b = QPushButton("Ver")
            b.clicked.connect(lambda: self._sair(self.RECUSAS))
            linha.addWidget(b)
            lay.addLayout(linha)
        lay.addWidget(_rotulo(
            "Grava a base numa só transação no banco, com a conta do trabalho offline, para os gatilhos e o "
            "histórico do banco registrarem quem editou. Se algo falhar, nada fica pela metade e o trabalho offline "
            "continua como está.", cor="#6A737D",
        ))  # fmt: skip
        botoes = QHBoxLayout()
        mapa = QPushButton("Ver alterações no mapa")
        mapa.clicked.connect(lambda: self._sair(self.MAPA))
        botoes.addWidget(mapa)
        botoes.addStretch(1)
        agora_nao = QPushButton("Agora não")
        agora_nao.clicked.connect(self.reject)
        devolver = _botao(texto_botao, VERDE)
        devolver.setEnabled(not pendentes and not recusas_abertas)
        devolver.clicked.connect(lambda: self._sair(self.DEVOLVER))
        botoes.addWidget(agora_nao)
        botoes.addWidget(devolver)
        lay.addLayout(botoes)

    def _sair(self, acao: str) -> None:
        self.acao = acao
        self.accept()


# --- imagens do conflito --------------------------------------------------------------------------------------------
def _partes(g):
    from qgis.core import QgsGeometry

    for p in g.constParts():
        yield QgsGeometry(p.clone())


def desenhar(principal, contexto, tamanho: Optional[QSize] = None) -> QPixmap:
    """A versão `principal` (QgsGeometry ou None = apagada) em destaque, com a `contexto` em cinza claro atrás."""
    tamanho = tamanho or QSize(260, 200)
    px = QPixmap(tamanho)
    px.fill(QColor("#FFFFFF"))
    geoms = [g for g in (principal, contexto) if g is not None and not g.isEmpty()]
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing)
    if geoms:
        caixa = geoms[0].boundingBox()
        for g in geoms[1:]:
            caixa.combineExtentWith(g.boundingBox())
        caixa.grow(max(caixa.width(), caixa.height(), 1e-5) * 0.15)
        margem = 12
        esc = min((tamanho.width() - 2 * margem) / max(caixa.width(), 1e-9),
                  (tamanho.height() - 2 * margem) / max(caixa.height(), 1e-9))  # fmt: skip

        def ponto(x, y):
            return QPointF(
                margem + (x - caixa.xMinimum()) * esc, tamanho.height() - margem - (y - caixa.yMinimum()) * esc
            )

        def tracar(g, cor, largura, tracejado=False):
            pen = QPen(QColor(cor), largura)
            if tracejado:
                pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            for parte in _partes(g):
                if parte.type() == 0:  # ponto
                    pt = parte.asPoint()
                    p.drawEllipse(ponto(pt.x(), pt.y()), 5, 5)
                    continue
                poli = QPolygonF([ponto(v.x(), v.y()) for v in parte.vertices()])
                if parte.type() == 2:
                    p.drawPolygon(poli)
                else:
                    p.drawPolyline(poli)

        if contexto is not None and not contexto.isEmpty():
            tracar(contexto, "#C9CDD2", 1.5, tracejado=principal is None)
        if principal is not None and not principal.isEmpty():
            tracar(principal, AZUL, 3)
    if principal is None:
        p.setPen(QColor(LARANJA))
        f = QFont()
        f.setBold(True)
        p.setFont(f)
        p.drawText(px.rect(), Qt.AlignCenter, "Apagada")
    p.end()
    return px


class DialogoEscolher(QDialog):
    """Um conflito por vez: "1 de N", a pergunta, as duas versões para clicar, Ver no mapa e Confirmar."""

    def __init__(self, parent, itens: List[Dict]):
        """`itens`: {pergunta, minha (geom ou None), outra (geom ou None), rotulo_minha, rotulo_outra, escolha,
        ver_no_mapa (callable)}."""
        super().__init__(parent)
        self.itens = itens
        self.escolhas: Dict[int, str] = {i: it.get("escolha") for i, it in enumerate(itens) if it.get("escolha")}
        self.i = 0
        self.setWindowTitle("Feixe — Escolher")
        lay = QVBoxLayout(self)
        self.contador = _rotulo("", cor="#6A737D")
        self.pergunta = _rotulo("", negrito=True)
        lay.addWidget(self.contador)
        lay.addWidget(self.pergunta)
        linha = QHBoxLayout()
        self.grupo = QButtonGroup(self)
        self.bt_minha = self._versao()
        self.bt_outra = self._versao()
        self.grupo.addButton(self.bt_minha)
        self.grupo.addButton(self.bt_outra)
        linha.addWidget(self.bt_minha)
        linha.addWidget(self.bt_outra)
        lay.addLayout(linha)
        baixo = QHBoxLayout()
        self.mapa = QPushButton("Ver no mapa")
        self.mapa.setFlat(True)
        self.mapa.setStyleSheet(f"color: {AZUL}; text-decoration: underline;")
        self.mapa.clicked.connect(lambda: self.itens[self.i]["ver_no_mapa"]())
        baixo.addWidget(self.mapa)
        baixo.addStretch(1)
        self.confirmar = _botao("Confirmar", AZUL)
        self.confirmar.clicked.connect(self._confirmar)
        baixo.addWidget(self.confirmar)
        lay.addLayout(baixo)
        self._mostrar()

    def _versao(self) -> QToolButton:
        b = QToolButton(self)
        b.setCheckable(True)
        b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        b.setIconSize(QSize(260, 200))
        b.setStyleSheet("QToolButton { border: 1px solid #C9CDD2; padding: 6px; font-weight: bold; }"
                        f"QToolButton:checked {{ border: 3px solid {AZUL}; }}")  # fmt: skip
        return b

    def _mostrar(self) -> None:
        it = self.itens[self.i]
        self.contador.setText(f"{self.i + 1} de {len(self.itens)}")
        self.pergunta.setText(it["pergunta"])
        from qgis.PyQt.QtGui import QIcon

        self.bt_minha.setIcon(QIcon(desenhar(it["minha"], it["outra"])))
        self.bt_minha.setText(it["rotulo_minha"])
        self.bt_outra.setIcon(QIcon(desenhar(it["outra"], it["minha"])))
        self.bt_outra.setText(it["rotulo_outra"])
        atual = self.escolhas.get(self.i, "minha")
        (self.bt_minha if atual == "minha" else self.bt_outra).setChecked(True)

    def _confirmar(self) -> None:
        self.escolhas[self.i] = "minha" if self.bt_minha.isChecked() else "outra"
        if self.i + 1 < len(self.itens):
            self.i += 1
            self._mostrar()
            return
        self.accept()


class DialogoRecusas(QDialog):
    """As alterações que o banco não aceitou: a regra numa frase, Ver no mapa, Corrigir ou Desfazer a minha."""

    def __init__(self, parent, itens: List[Dict]):
        """`itens`: {frase, desfeita (bool), ver_no_mapa (callable)}. Depois: `desfazer` (índice -> bool) e
        `corrigir` (índice escolhido para corrigir, ou None)."""
        super().__init__(parent)
        self.setWindowTitle("Feixe — O banco não aceitou")
        self.setMinimumWidth(560)
        self.desfazer: Dict[int, bool] = {i: bool(it.get("desfeita")) for i, it in enumerate(itens)}
        self.corrigir: Optional[int] = None
        lay = QVBoxLayout(self)
        for i, it in enumerate(itens):
            caixa = QWidget()
            cl = QVBoxLayout(caixa)
            cl.setContentsMargins(0, 6, 0, 6)
            cl.addWidget(_rotulo(it["frase"]))
            bl = QHBoxLayout()
            ver = QPushButton("Ver no mapa")
            ver.clicked.connect(it["ver_no_mapa"])
            corrigir = QPushButton("Corrigir")
            corrigir.clicked.connect(lambda _=False, i=i: self._corrigir(i))
            desfazer = QPushButton("Desfazer a minha alteração")
            desfazer.setCheckable(True)
            desfazer.setChecked(self.desfazer[i])
            desfazer.toggled.connect(lambda v, i=i: self.desfazer.__setitem__(i, v))
            for b in (ver, corrigir, desfazer):
                bl.addWidget(b)
            bl.addStretch(1)
            cl.addLayout(bl)
            lay.addWidget(caixa)
        fim = QHBoxLayout()
        fim.addStretch(1)
        ok = _botao("Pronto", AZUL)
        ok.clicked.connect(self.accept)
        fim.addWidget(ok)
        lay.addLayout(fim)

    def _corrigir(self, i: int) -> None:
        self.corrigir = i
        self.accept()


def escolher(parent, itens: List[Dict]) -> Optional[Dict[int, str]]:
    d = DialogoEscolher(parent, itens)
    return d.escolhas if d.exec_() == QDialog.Accepted else None


Chamada = Callable[[], None]


# --- resumo do fim do Devolver --------------------------------------------------------------------------------------
class DialogoResumo(QDialog):
    """O que voltou ao banco: a base por camada e as cargas por folha, em frases curtas. `abrir_original`: o botão
    Abrir o projeto original (quando ele existe neste computador)."""

    def __init__(self, parent, titulo: str, base: List[str], folhas: List[str], pendentes: List[str],
                 abrir_original: Optional[Callable[[], None]] = None):  # fmt: skip
        super().__init__(parent)
        self.setWindowTitle("Feixe — Devolver")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.addWidget(_rotulo(titulo, negrito=True, cor=LARANJA if pendentes else VERDE))
        for cabeca, frases in (("Base", base), ("Cargas", folhas)):
            lay.addWidget(_rotulo(cabeca, negrito=True))
            for f in frases:
                lay.addWidget(_rotulo(f"• {f}"))
        for f in pendentes:
            lay.addWidget(_rotulo(f, cor=LARANJA))
        botoes = QHBoxLayout()
        botoes.addStretch(1)
        if abrir_original is not None:
            b = QPushButton(textos.ABRIR_ORIGINAL)
            b.clicked.connect(lambda: (self.accept(), abrir_original()))
            botoes.addWidget(b)
        fechar = _botao("Fechar", AZUL)
        fechar.clicked.connect(self.accept)
        botoes.addWidget(fechar)
        lay.addLayout(botoes)
