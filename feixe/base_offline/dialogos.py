"""Diálogos Qt do Modo Offline: a entrada (Converter), Enviar edições, Escolher versão, Edições não aceitas e o resumo
do fim do envio.

Pouco texto de propósito: uma frase visível e o resto em "Detalhes". A escolha é uma pergunta, duas imagens grandes
para clicar ("Minha versão" e "Versão da base"), Ver no mapa e Próxima; a escolha vale para a feição inteira. A edição
não aceita é o motivo numa frase, Ver no mapa e duas saídas: Corrigir no mapa ou Descartar esta edição.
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
    QHeaderView,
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


def _link(texto: str, cor: str = AZUL) -> QPushButton:
    """Um botão com cara de link: para o que é atalho, não o caminho principal."""
    b = QPushButton(texto)
    b.setFlat(True)
    b.setCursor(Qt.PointingHandCursor)
    b.setStyleSheet(f"QPushButton {{ color: {cor}; text-decoration: underline; border: none; padding: 2px 4px; }}")
    return b


class _BotaoDescartar(QPushButton):
    """Liga e desliga o descarte de uma edição não aceita, com o estado escrito no próprio botão."""

    DESLIGADO = "Descartar esta edição"
    LIGADO = "✓ Vai ser descartada"

    def __init__(self, marcado: bool = False):
        super().__init__(self.DESLIGADO)
        self.setCheckable(True)
        self.setStyleSheet(f"QPushButton:checked {{ background: {LARANJA}; color: white; font-weight: bold; "
                           "padding: 4px 10px; }")  # fmt: skip
        self.toggled.connect(self._mostrar)
        self.setChecked(marcado)
        self._mostrar(marcado)

    def _mostrar(self, marcado: bool) -> None:
        self.setText(self.LIGADO if marcado else self.DESLIGADO)
        self.setToolTip("Clique de novo para manter a edição." if marcado else "A versão da base fica no lugar dela.")


def _botao(texto: str, cor: Optional[str] = None) -> QPushButton:
    b = QPushButton(texto)
    if cor:
        b.setStyleSheet(f"QPushButton {{ background: {cor}; color: white; font-weight: bold; padding: 6px 14px; }}"
                        "QPushButton:disabled { background: #C9CDD2; color: #666; }")  # fmt: skip
    return b


class _Detalhes(QWidget):
    """Um "Detalhes" que abre e fecha: o que só quem quer ver precisa ler."""

    def __init__(self, parent=None, texto: str = "Detalhes"):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.botao = QToolButton(self)
        self.botao.setText(texto)
        self.botao.setCheckable(True)
        self.botao.setAutoRaise(True)
        self.botao.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.botao.setArrowType(Qt.RightArrow)
        self.botao.setStyleSheet(f"QToolButton {{ color: {AZUL}; border: none; }}")
        self.botao.toggled.connect(self._abrir)
        self.conteudo = QWidget(self)
        self.lay = QVBoxLayout(self.conteudo)
        self.lay.setContentsMargins(16, 0, 0, 0)
        self.conteudo.setVisible(False)
        lay.addWidget(self.botao, 0, Qt.AlignLeft)
        lay.addWidget(self.conteudo)

    def adicionar(self, w) -> None:
        if isinstance(w, QWidget):
            self.lay.addWidget(w)
        else:
            self.lay.addLayout(w)

    @property
    def aberto(self) -> bool:
        return self.botao.isChecked()

    def _abrir(self, sim: bool) -> None:
        self.botao.setArrowType(Qt.DownArrow if sim else Qt.RightArrow)
        self.conteudo.setVisible(sim)
        janela = self.window()
        if janela is not None and janela.isVisible():
            janela.adjustSize()


def _obs_camada(obs: str) -> Tuple[str, str]:
    """(texto, dica) da observação de uma camada: o normal sem rótulo; o que não se edita, "só para ver"."""
    if not obs or obs == "editar":
        return "", ""
    if obs == textos.SO_PARA_VER:
        return obs, ""
    return textos.SO_PARA_VER, obs


# --- Modo Offline ---------------------------------------------------------------------------------------------------
class DialogoLevar(QDialog):
    """A entrada no Modo Offline. Visível: as atividades e folhas que vão, para que serve a pasta, o local onde salvar
    (e a pasta que vai ser criada nele) e o Converter. Em "Detalhes": a área, as camadas achadas no projeto (com as
    feições na área), os arquivos do projeto que vão junto, o que fica de fora e o total de feições. `folhas`: os
    rótulos das folhas (o nome, no lote livre), ou pares (atividade, folha) quando há mais de uma atividade.
    `final(escolhida)` diz onde o trabalho vai ficar (a pasta nova dentro do local). `verificar(escolhida)` diz por que
    o local não serve (texto) ou None; o Converter só fecha o diálogo com um local que serve. O campo aceita digitar ou
    colar um caminho; `destino` vem preenchido com a sugestão (a pasta do projeto, ou um pendrive que quem chama tenha
    achado)."""

    def __init__(self, parent, atividade: str, folhas: List, grupos: List[Tuple[str, List[Tuple[str, str, int]]]],
                 fora: List[str], rodape: str, destino: str = "", insumos: str = "",
                 verificar: Optional[Callable[[str], Optional[str]]] = None,
                 final: Optional[Callable[[str], str]] = None):  # fmt: skip
        super().__init__(parent)
        self.setWindowTitle(textos.TITULO_LEVAR)
        self.setMinimumWidth(560)
        self.destino = destino
        self._verificar = verificar
        self._final = final or os.path.abspath
        pares = [f if isinstance(f, tuple) else (atividade, f) for f in folhas]
        lay = QVBoxLayout(self)
        self.intro = _rotulo(textos.converter(pares))
        lay.addWidget(self.intro)
        lay.addSpacing(4)
        lay.addWidget(_rotulo(textos.PARA_QUE))
        lay.addSpacing(4)
        lay.addWidget(_rotulo(textos.ONDE_SALVAR, negrito=True))
        linha = QHBoxLayout()
        self._campo = QLineEdit(destino)
        self._campo.textEdited.connect(self._digitado)
        escolher = QPushButton("Escolher…")
        escolher.clicked.connect(self._escolher)
        linha.addWidget(self._campo, 1)
        linha.addWidget(escolher)
        lay.addLayout(linha)
        # A pasta que vai ser criada no local, antes de confirmar; o caminho inteiro na dica.
        self._onde = _rotulo("", cor="#6A737D")
        lay.addWidget(self._onde)
        self._erro = _rotulo("", cor="#B00020")
        self._erro.setVisible(False)
        lay.addWidget(self._erro)
        if fora:
            lay.addWidget(_rotulo("Algumas camadas do projeto não vão junto (veja em Detalhes).", cor="#6A737D"))

        self.detalhes = _Detalhes(self)
        nomes = sorted({a for a, _f in pares if a})
        self.detalhes.adicionar(_rotulo(f"Sua fila em {', '.join(nomes) or atividade}, com 4 km em volta.",
                                        cor="#444C56"))  # fmt: skip
        if grupos:
            self.detalhes.adicionar(_rotulo("Camadas", negrito=True))
        varios = len(grupos) > 1
        for conexao, camadas in grupos:
            if varios:  # só o nome do banco, sem servidor nem porta
                self.detalhes.adicionar(_rotulo(conexao.split(" · ")[0], cor="#444C56"))
            grade = QGridLayout()
            for i, (nome, obs, n) in enumerate(camadas):
                txt, dica = _obs_camada(obs)
                grade.addWidget(QLabel(nome), i, 0)
                rot = _rotulo(txt, cor="#6A737D")
                if dica:
                    rot.setToolTip(dica)
                grade.addWidget(rot, i, 1)
                grade.addWidget(QLabel(f"{n:,}".replace(",", ".")), i, 2, Qt.AlignRight)
            self.detalhes.adicionar(grade)
        if insumos:
            self.detalhes.adicionar(_rotulo(insumos, cor="#444C56"))
        for frase in fora:
            self.detalhes.adicionar(_rotulo(frase, cor="#6A737D"))
        self.detalhes.adicionar(_rotulo(
            "Outras pessoas podem continuar editando estas folhas. Se alguém mexer na mesma feição, o Feixe pergunta "
            "na hora de enviar.", cor="#444C56",
        ))  # fmt: skip
        if rodape:
            self.detalhes.adicionar(_rotulo(rodape, cor="#6A737D"))
        lay.addWidget(self.detalhes)

        botoes = QHBoxLayout()
        botoes.addStretch(1)
        cancelar = QPushButton("Cancelar")
        self.converter = _botao(textos.CONVERTER, AZUL)
        self.converter.setDefault(True)
        cancelar.clicked.connect(self.reject)
        self.converter.clicked.connect(self._levar)
        botoes.addWidget(cancelar)
        botoes.addWidget(self.converter)
        lay.addLayout(botoes)
        self._atualizar()

    @staticmethod
    def _normalizar(texto: str) -> str:
        """O caminho digitado ou colado: sem espaços nem aspas nas pontas, com `~` expandido."""
        return os.path.expanduser(texto.strip().strip('"').strip())

    def pasta(self) -> str:
        """Onde o trabalho vai ficar: a pasta nova dentro do local escolhido."""
        return self._final(self.destino) if self.destino else ""

    def _atualizar(self) -> None:
        ok = bool(self.destino) and os.path.isabs(self.destino) and not os.path.isfile(self.destino)
        self._onde.setVisible(ok)
        if ok:
            final = self.pasta()
            self._onde.setText(textos.onde_fica(final))
            self._onde.setToolTip(final)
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
        pasta = QFileDialog.getExistingDirectory(self, "Onde salvar o projeto offline", inicio)
        if pasta:
            self.destino = os.path.abspath(pasta)
            self._campo.setText(self.destino)
            self._campo.setCursorPosition(len(self.destino))
            self._erro.setVisible(False)
            self._atualizar()

    def _levar(self) -> None:
        motivo = None
        if not self.destino:
            motivo = 'Escolha onde salvar: digite o caminho ou clique em "Escolher…".'
        elif not os.path.isabs(self.destino):
            motivo = 'Digite o caminho completo (ex.: E:\\) ou clique em "Escolher…".'
        elif os.path.isfile(self.destino):
            motivo = "Isso é um arquivo. Escolha uma pasta."
        elif self._verificar is not None:
            motivo = self._verificar(self.destino)
        if motivo:
            self._erro.setText(motivo)
            self._erro.setVisible(True)
            return
        self.accept()


def _altura_das_linhas(t: QTableWidget, limite: int = 240) -> None:
    """A tabela da altura das linhas (sem sobra embaixo), até `limite`; passou dele, rola."""
    t.resizeRowsToContents()
    altura = t.horizontalHeader().sizeHint().height() + sum(t.rowHeight(i) for i in range(t.rowCount()))
    t.setFixedHeight(min(limite, altura + 2 * t.frameWidth() + 2))


# --- Enviar edições -------------------------------------------------------------------------------------------------
class DialogoDevolver(QDialog):
    """O envio: o que acontece ao enviar (a CCAR, o projeto original, a pasta excluída), as edições por camada, as
    feições para decidir, as edições não aceitas, as cargas concluídas na sessão e a pergunta. O botão verde leva
    sempre ao próximo passo: escolher as versões, resolver as não aceitas e, por fim, enviar. A ação escolhida fica em
    `acao`. `original`: o projeto original, se está neste computador ("" se não está; None se não há o que abrir);
    `concluidas`: as cargas concluídas desde a entrada no Modo Offline (None: não diz)."""

    DEVOLVER, ESCOLHER, RECUSAS, MAPA = "devolver", "escolher", "recusas", "mapa"

    def __init__(self, parent, titulo: str, subtitulo: str, linhas: List[Tuple[str, str, str, str, str]],
                 total: Tuple[int, int, int, int], conflitos: int, pendentes: int, recusas: int,
                 recusas_abertas: int, texto_botao: str, original: Optional[str] = None,
                 concluidas: Optional[int] = None):  # fmt: skip
        super().__init__(parent)
        self.acao: Optional[str] = None
        self.setWindowTitle(f"Feixe — {titulo}")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.addWidget(_rotulo(textos.inicio_envio(original)))

        self.resumo = self._resumo(linhas)
        self.tabela = self._tabela(linhas, total)
        self.detalhes = _Detalhes(self)
        self.com_edicoes = self.resumo.rowCount() > 0
        if self.com_edicoes:
            lay.addSpacing(4)
            lay.addWidget(_rotulo(textos.MODIFICACOES))
            lay.addWidget(self.resumo)
        else:
            self.resumo.setVisible(False)

        if conflitos:
            linha = QHBoxLayout()
            txt = textos.linha_conflitos(conflitos, pendentes)
            rot = _rotulo(txt, cor=LARANJA if pendentes else None)
            rot.setToolTip(textos.QUEM_MUDOU)
            linha.addWidget(rot, 1)
            b = QPushButton("Escolher versão")
            b.clicked.connect(lambda: self._sair(self.ESCOLHER))
            linha.addWidget(b)
            lay.addLayout(linha)
        if recusas:
            linha = QHBoxLayout()
            txt = textos.linha_recusas(recusas, recusas_abertas)
            linha.addWidget(_rotulo(txt, cor=LARANJA if recusas_abertas else None), 1)
            b = QPushButton("Resolver")
            b.clicked.connect(lambda: self._sair(self.RECUSAS))
            linha.addWidget(b)
            lay.addLayout(linha)
        if concluidas is not None:
            lay.addSpacing(4)
            lay.addWidget(_rotulo(textos.concluidas_na_sessao(concluidas)))

        # Um botão principal só, que leva ao próximo passo: quem tem pouca prática só clica nele até acabar.
        if pendentes:
            texto, self.acao_principal = textos.botao_escolher(pendentes), self.ESCOLHER
        elif recusas_abertas:
            texto, self.acao_principal = textos.botao_resolver(recusas_abertas), self.RECUSAS
        else:
            texto, self.acao_principal = texto_botao, self.DEVOLVER
        if self.acao_principal == self.DEVOLVER:
            lay.addSpacing(4)
            lay.addWidget(_rotulo(textos.CERTEZA, negrito=True))

        sub = " · ".join(p.strip() for p in subtitulo.split("·") if p.strip())
        if sub:
            self.detalhes.adicionar(_rotulo(sub, cor="#444C56"))
        if self.com_edicoes:
            self.detalhes.adicionar(self.tabela)
        else:
            self.tabela.setVisible(False)
        self.detalhes.adicionar(_rotulo(textos.RODAPE_ENVIO, cor="#6A737D"))
        self.detalhes.adicionar(_rotulo(textos.DETALHE_ENVIO, cor="#6A737D"))
        lay.addWidget(self.detalhes)

        botoes = QHBoxLayout()
        if self.com_edicoes:
            mapa = QPushButton("Ver no mapa")
            mapa.clicked.connect(lambda: self._sair(self.MAPA))
            botoes.addWidget(mapa)
        botoes.addStretch(1)
        ainda_nao = QPushButton(textos.AINDA_NAO)
        ainda_nao.clicked.connect(self.reject)
        self.principal = _botao(texto, VERDE)
        if self.acao_principal == self.DEVOLVER and texto_botao == textos.ENCERRAR:
            self.principal.setToolTip(textos.DICA_ENCERRAR)
        self.principal.setDefault(True)
        self.principal.clicked.connect(lambda: self._sair(self.acao_principal))
        botoes.addWidget(ainda_nao)
        botoes.addWidget(self.principal)
        lay.addLayout(botoes)

    @staticmethod
    def _resumo(linhas: List[Tuple[str, str, str, str, str]]) -> QTableWidget:
        """A tabela visível: camada e edições, só das camadas com edição; a coluna "Mudaram na base" só quando diz
        alguma coisa."""
        editadas = []
        for ln in linhas:
            if not textos.editavel(ln):
                continue
            n = sum(int(v) for v in ln[1:4])
            if n or (ln[4] or "").strip():
                editadas.append((ln[0], n, (ln[4] or "").strip()))
        com_base = any(b for _n, _e, b in editadas)
        cols = 3 if com_base else 2
        t = QTableWidget(len(editadas), cols)
        t.setHorizontalHeaderLabels(["Camada", "Edições", "Mudaram na base"][:cols])
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        for i, (nome, n, base) in enumerate(editadas):
            t.setItem(i, 0, QTableWidgetItem(nome))
            it = QTableWidgetItem(str(n))
            it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            t.setItem(i, 1, it)
            if com_base:
                t.setItem(i, 2, QTableWidgetItem(base))
        cab = t.horizontalHeader()
        cab.setSectionResizeMode(0, QHeaderView.Stretch)
        for j in range(1, cols):
            cab.setSectionResizeMode(j, QHeaderView.ResizeToContents)
        _altura_das_linhas(t)
        return t

    @staticmethod
    def _tabela(linhas: List[Tuple[str, str, str, str, str]], total: Tuple[int, int, int, int]) -> QTableWidget:
        """A tabela por camada; a coluna "Mudaram na base" some quando está toda vazia."""
        com_base = not textos.coluna_base_vazia(linhas)
        cols = 5 if com_base else 4
        t = QTableWidget(len(linhas) + 1, cols)
        t.setHorizontalHeaderLabels(["Camada", "Novas", "Alteradas", "Apagadas", "Mudaram na base"][:cols])
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        for i, linha in enumerate(list(linhas) + [("Total", *[str(x) for x in total[:3]], "")]):
            linha = list(linha)
            so_ver = i < len(linhas) and not all(str(v).strip().isdigit() for v in linha[1:4])
            if so_ver:
                obs = textos.SO_PARA_VER
                if com_base:
                    linha[4] = obs
                else:
                    linha[0] = f"{linha[0]} ({obs})"
            for j, v in enumerate(linha[:cols]):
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
        _altura_das_linhas(t, 320)
        return t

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
    """Uma feição por vez: "Feição 1 de N", a pergunta, as duas versões para clicar, Ver no mapa e Próxima (Concluir
    na última). Com mais de uma, dois atalhos discretos escolhem a mesma versão para todas e fecham."""

    def __init__(self, parent, itens: List[Dict]):
        """`itens`: {pergunta, minha (geom ou None), outra (geom ou None), rotulo_minha, rotulo_outra, escolha,
        ver_no_mapa (callable)}."""
        super().__init__(parent)
        self.itens = itens
        self.escolhas: Dict[int, str] = {i: it.get("escolha") for i, it in enumerate(itens) if it.get("escolha")}
        self.i = 0
        self.setWindowTitle("Feixe — Escolher versão")
        lay = QVBoxLayout(self)
        self.contador = _rotulo("", cor="#6A737D")
        self.pergunta = _rotulo("", negrito=True)
        self.pergunta.setToolTip(textos.QUEM_MUDOU)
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
        self.mapa = _link("Ver no mapa")
        self.mapa.clicked.connect(lambda: self.itens[self.i]["ver_no_mapa"]())
        baixo.addWidget(self.mapa)
        self.todas_minha = self.todas_base = None
        if len(itens) > 1:
            self.todas_minha = _link("Usar a minha versão em todas", CINZA)
            self.todas_minha.clicked.connect(lambda: self._todas("minha"))
            self.todas_base = _link("Usar a versão da base em todas", CINZA)
            self.todas_base.clicked.connect(lambda: self._todas("outra"))
            baixo.addWidget(self.todas_minha)
            baixo.addWidget(self.todas_base)
        baixo.addStretch(1)
        self.confirmar = _botao("Próxima →", AZUL)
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
        self.contador.setText(f"Feição {self.i + 1} de {len(self.itens)}")
        self.confirmar.setText("Concluir" if self.i + 1 == len(self.itens) else "Próxima →")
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

    def _todas(self, versao: str) -> None:
        for i in range(len(self.itens)):
            self.escolhas[i] = versao
        self.accept()


class DialogoRecusas(QDialog):
    """As edições não aceitas: o motivo numa frase, Ver no mapa, Corrigir no mapa ou Descartar esta edição."""

    def __init__(self, parent, itens: List[Dict]):
        """`itens`: {frase, desfeita (bool), ver_no_mapa (callable)}. Depois: `desfazer` (índice -> bool) e
        `corrigir` (índice escolhido para corrigir, ou None)."""
        super().__init__(parent)
        self.setWindowTitle("Feixe — Edições não aceitas")
        self.setMinimumWidth(560)
        self.desfazer: Dict[int, bool] = {i: bool(it.get("desfeita")) for i, it in enumerate(itens)}
        self.corrigir: Optional[int] = None
        self.botoes_descartar: List[QPushButton] = []
        lay = QVBoxLayout(self)
        for i, it in enumerate(itens):
            caixa = QWidget()
            cl = QVBoxLayout(caixa)
            cl.setContentsMargins(0, 6, 0, 6)
            cl.addWidget(_rotulo(it["frase"]))
            bl = QHBoxLayout()
            ver = QPushButton("Ver no mapa")
            ver.clicked.connect(it["ver_no_mapa"])
            corrigir = QPushButton("Corrigir no mapa")
            corrigir.setToolTip("Fecha esta janela e mostra a feição no mapa.")
            corrigir.clicked.connect(lambda _=False, i=i: self._corrigir(i))
            desfazer = _BotaoDescartar(self.desfazer[i])
            desfazer.toggled.connect(lambda v, i=i: self.desfazer.__setitem__(i, v))
            self.botoes_descartar.append(desfazer)
            for b in (ver, corrigir, desfazer):
                bl.addWidget(b)
            bl.addStretch(1)
            cl.addLayout(bl)
            lay.addWidget(caixa)
        fim = QHBoxLayout()
        fim.addStretch(1)
        ok = _botao("Voltar ao envio", AZUL)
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


# --- resumo do fim do envio ----------------------------------------------------------------------------------------
class DialogoResumo(QDialog):
    """O que foi enviado: as feições por camada e as cargas por folha, em frases curtas. Um botão só, `fechar`: no fim
    do envio, "Abrir o projeto original" (é o que acontece ao fechar o resumo, por ele ou pelo X)."""

    def __init__(self, parent, titulo: str, base: List[str], folhas: List[str], pendentes: List[str],
                 fechar: str = "Fechar"):  # fmt: skip
        super().__init__(parent)
        self.setWindowTitle("Feixe — Envio concluído")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.addWidget(_rotulo(titulo, negrito=True, cor=LARANJA if pendentes else VERDE))
        for cabeca, frases in (("Feições", base), ("Cargas", folhas)):
            lay.addWidget(_rotulo(cabeca, negrito=True))
            for f in frases:
                lay.addWidget(_rotulo(f"• {f}"))
        for f in pendentes:
            lay.addWidget(_rotulo(f, cor=LARANJA))
        botoes = QHBoxLayout()
        botoes.addStretch(1)
        self.fechar = _botao(fechar or "Fechar", AZUL)
        self.fechar.clicked.connect(self.accept)
        botoes.addWidget(self.fechar)
        lay.addLayout(botoes)
