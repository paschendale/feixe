"""Diálogos Qt do trabalho levado: Levar trabalho, Enviar edições, Escolher versão, Edições não aceitas e o resumo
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


# --- Levar trabalho -------------------------------------------------------------------------------------------------
class DialogoLevar(QDialog):
    """Visível: as folhas, onde salvar a pasta (e onde ela vai ficar de fato) e o Levar. Em "Detalhes": as camadas
    achadas no projeto (com as feições na área), os arquivos do projeto que vão junto, o que fica de fora e o total de
    feições. `final(escolhida)` diz onde o trabalho vai ficar (a própria pasta, se vazia, ou uma pasta nova dentro
    dela). `verificar(escolhida)` diz por que a pasta não serve (texto) ou None; o Levar só fecha o diálogo com uma
    pasta que serve. O campo aceita digitar ou colar um caminho; `destino` vem preenchido com a sugestão (a pasta do
    projeto, ou um pendrive que quem chama tenha achado)."""

    def __init__(self, parent, atividade: str, folhas: List[str], grupos: List[Tuple[str, List[Tuple[str, str, int]]]],
                 fora: List[str], rodape: str, destino: str = "", insumos: str = "",
                 verificar: Optional[Callable[[str], Optional[str]]] = None,
                 final: Optional[Callable[[str], str]] = None):  # fmt: skip
        super().__init__(parent)
        self.setWindowTitle(f"Feixe — {textos.LEVAR}")
        self.setMinimumWidth(560)
        self.destino = destino
        self._verificar = verificar
        self._final = final or os.path.abspath
        lay = QVBoxLayout(self)
        lay.addWidget(_rotulo("Folhas", negrito=True))
        lista = _rotulo(", ".join(folhas))
        lista.setStyleSheet("font-size: 13pt; font-weight: bold")
        lay.addWidget(lista)
        lay.addWidget(_rotulo(f"Sua fila em {atividade}, com 4 km em volta.", cor="#6A737D"))
        lay.addSpacing(6)
        lay.addWidget(_rotulo("Onde salvar a pasta", negrito=True))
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
        lo.addWidget(_rotulo("A pasta vai ficar em:", negrito=True, quebra=False))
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
        if fora:
            lay.addWidget(_rotulo("Algumas camadas do projeto não vão junto (veja em Detalhes).", cor="#6A737D"))

        self.detalhes = _Detalhes(self)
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
        levar = _botao("Levar", AZUL)
        levar.setDefault(True)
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
        """Onde o trabalho vai ficar: a pasta escolhida, se vazia, ou a pasta nova dentro dela."""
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
        pasta = QFileDialog.getExistingDirectory(self, "Onde salvar a pasta do trabalho", inicio)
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


# --- Enviar edições -------------------------------------------------------------------------------------------------
class DialogoDevolver(QDialog):
    """O envio: o que vai (uma frase, ou a tabela por camada quando ela ajuda), as feições para decidir e as edições
    não aceitas. O botão verde leva sempre ao próximo passo: escolher as versões, resolver as não aceitas e, por fim,
    enviar. A ação escolhida fica em `acao`."""

    DEVOLVER, ESCOLHER, RECUSAS, MAPA = "devolver", "escolher", "recusas", "mapa"

    def __init__(self, parent, titulo: str, subtitulo: str, linhas: List[Tuple[str, str, str, str, str]],
                 total: Tuple[int, int, int, int], conflitos: int, pendentes: int, recusas: int,
                 recusas_abertas: int, texto_botao: str):  # fmt: skip
        super().__init__(parent)
        self.acao: Optional[str] = None
        self.setWindowTitle(f"Feixe — {titulo}")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        sub = " · ".join(p.strip() for p in subtitulo.split("·") if p.strip())
        if sub:
            lay.addWidget(_rotulo(sub, cor="#444C56"))

        self.frase = textos.frase_envio(linhas)
        self.tabela = self._tabela(linhas, total)
        self.detalhes = _Detalhes(self)
        if self.frase:
            lay.addWidget(_rotulo(self.frase, negrito=True))
            self.detalhes.adicionar(self.tabela)
        else:
            lay.addWidget(self.tabela)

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
        lay.addWidget(_rotulo(textos.RODAPE_ENVIO, cor="#6A737D"))
        self.detalhes.adicionar(_rotulo(textos.DETALHE_ENVIO, cor="#6A737D"))
        lay.addWidget(self.detalhes)

        botoes = QHBoxLayout()
        mapa = QPushButton("Ver no mapa")
        mapa.clicked.connect(lambda: self._sair(self.MAPA))
        botoes.addWidget(mapa)
        botoes.addStretch(1)
        agora_nao = QPushButton("Agora não")
        agora_nao.clicked.connect(self.reject)
        # Um botão principal só, que leva ao próximo passo: quem tem pouca prática só clica nele até acabar.
        if pendentes:
            texto, self.acao_principal = textos.botao_escolher(pendentes), self.ESCOLHER
        elif recusas_abertas:
            texto, self.acao_principal = textos.botao_resolver(recusas_abertas), self.RECUSAS
        else:
            texto, self.acao_principal = texto_botao, self.DEVOLVER
        self.principal = _botao(texto, VERDE)
        if self.acao_principal == self.DEVOLVER and texto_botao == textos.ENCERRAR:
            self.principal.setToolTip(textos.DICA_ENCERRAR)
        self.principal.setDefault(True)
        self.principal.clicked.connect(lambda: self._sair(self.acao_principal))
        botoes.addWidget(agora_nao)
        botoes.addWidget(self.principal)
        lay.addLayout(botoes)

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
        t.setMinimumHeight(min(320, 32 * (len(linhas) + 2)))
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
    """O que foi enviado: as feições por camada e as cargas por folha, em frases curtas. `abrir_original`: o botão
    Abrir o projeto original (quando ele existe neste computador)."""

    def __init__(self, parent, titulo: str, base: List[str], folhas: List[str], pendentes: List[str],
                 abrir_original: Optional[Callable[[], None]] = None):  # fmt: skip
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
        if abrir_original is not None:
            b = QPushButton(textos.ABRIR_ORIGINAL)
            b.clicked.connect(lambda: (self.accept(), abrir_original()))
            botoes.addWidget(b)
        fechar = _botao("Fechar", AZUL)
        fechar.clicked.connect(self.accept)
        botoes.addWidget(fechar)
        lay.addLayout(botoes)
