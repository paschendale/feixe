"""Barra do Feixe dentro do QGIS: guia o usuário na ordem do trabalho, com ícones e um só texto, a atividade ativa.

Da esquerda para a direita: 1. conectar (o ponto diz o estado da conexão; a dica diz conta e modo), 2. carregar
camadas (o clique carrega; a seta troca o modo de trabalho: Executar, Avaliar ou Supervisionar), 3. abrir o Feixe no
navegador (o ícone tem a seta de link externo), 4. a atividade ativa (o único botão com texto: o nome da atividade, o
lote e o andamento; o clique abre a lista para trocar, D-195), 5. próxima carga, 6. pular carga, 7. concluir carga,
8. desfazer conclusão.
Modo Offline (`mostrar_base`, botão com texto) fica no fim; no Modo Offline, a etiqueta laranja (folhas, edições e
cargas concluídas) e, com a rede do IBGE, Enviar edições (botão verde) vão juntos para o começo da barra, antes de
Conectar: a QToolBar corta pelo fim e sempre mostra o primeiro item, então os dois nunca caem no menu `»` da janela
estreita.
Depois, só para quem tem amostras de CQ (D3c): próxima amostra, conforme, não conforme e registrar ocorrência; só
com ocorrência esperando a ciência, Ciente; e, só para quem está com uma folha na correção de inspeção (D5), próxima
ocorrência e tratada. Tudo o mais vive no painel web; a barra é Qt puro e deve continuar pequena.

Toda ação tem nome próprio (objectName) e é registrada no QGIS pelo plugin, com atalho padrão que a pessoa troca em
Configurações > Atalhos de teclado. A dica de cada botão mostra o atalho em uso.
"""

from __future__ import annotations

import os
from typing import Dict, List, Optional, Tuple

from qgis.PyQt.QtCore import QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon, QPainter, QPixmap
from qgis.PyQt.QtWidgets import (
    QAction,
    QActionGroup,
    QBoxLayout,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QToolBar,
    QToolButton,
    QWidget,
)

from ..base_offline import erros
from ..core import log
from ..core.ambiente import Ambiente
from . import regras

PASTA_ICONES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "icones")

# Modos de trabalho (D-101): cada um liga o seu subgrupo no grupo Feixe e desliga o outro; o modo que ainda não está no
# projeto é carregado na hora, sozinho (D-197).
MODOS: List[Tuple[str, str, str, str]] = [
    (
        "execucao",
        "Executar",
        "modo_execucao",
        "Mostra só o subgrupo Execução: Minhas cargas e Meus lotes, para trabalhar sobre a imagem. Se ainda não "
        "estiver no projeto, carrega só ele.",
    ),
    (
        "cq",
        "Avaliar",
        "modo_cq",
        "Só para quem tem amostras de CQ. Mostra só o subgrupo Controle de qualidade: as amostras e as ocorrências "
        "do elemento ativo, com o nome dele na camada. Se ainda não estiver no projeto, carrega só ele.",
    ),
    (
        "supervisao",
        "Supervisionar",
        "modo_supervisao",
        "Só supervisor. Mostra só o subgrupo Supervisão: cargas por responsável, cargas a atribuir e lotes, uma "
        "atividade por vez. Se ainda não estiver no projeto, carrega só ele.",
    ),
]

ESTADOS = {
    "conectado": ("#3FA45B", "Conectado"),
    "fora": ("#F0A040", "Sem a CCAR (offline)"),
    "sem_conta": ("#9AA0A6", "Usuário e senha não configurados"),
}


def icone(nome: str) -> QIcon:
    return QIcon(os.path.join(PASTA_ICONES, f"{nome}.svg"))


def icone_com_ponto(nome: str, cor: str, lado: int = 40) -> QIcon:
    """Ícone com um ponto de estado no canto de baixo à direita (verde, laranja ou cinza)."""
    pm = icone(nome).pixmap(lado, lado)
    if pm.isNull():
        pm = QPixmap(lado, lado)
        pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    r = lado * 0.42
    p.setPen(QColor("white"))
    p.setBrush(QColor(cor))
    p.drawEllipse(int(lado - r - 1), int(lado - r - 1), int(r), int(r))
    p.end()
    return QIcon(pm)


def _dica(titulo: str, texto: str, atalho: str = "") -> str:
    atalho = f" <span style='color:gray'>({atalho})</span>" if atalho else ""
    return f"<b>{titulo}</b>{atalho}<br>{texto}"


class BarraFeixe(QToolBar):
    abrir_painel = pyqtSignal()
    camadas = pyqtSignal()
    modo = pyqtSignal(str)
    conta = pyqtSignal()
    sincronizar = pyqtSignal()
    proxima = pyqtSignal()
    pular = pyqtSignal()
    concluir = pyqtSignal()
    desfazer = pyqtSignal()
    proxima_amostra = pyqtSignal()
    conforme = pyqtSignal()
    nao_conforme = pyqtSignal()
    ocorrencia = pyqtSignal()
    ciente = pyqtSignal()
    proxima_ocorrencia = pyqtSignal()
    tratada = pyqtSignal()
    atualizar = pyqtSignal()
    atividade = pyqtSignal(str)  # a chave do subgrupo escolhido no seletor (D-195)
    listar_atividades = pyqtSignal()  # o seletor vai abrir: o plugin preenche (`preencher_atividades`)
    trocar_atividade = pyqtSignal()  # o atalho e o menu Complementos: o plugin garante o modo e abre o seletor
    trabalhar_offline = pyqtSignal()
    devolver = pyqtSignal()
    diagnostico = pyqtSignal()

    # Atalhos padrão (livres no QGIS 3.40: o QGIS não usa Alt+Shift). Configuráveis no QGIS.
    ATALHOS: Dict[str, str] = {
        "conectar": "Alt+Shift+U",
        "verificar": "Alt+Shift+V",
        "camadas": "Alt+Shift+L",
        "modo_execucao": "Alt+Shift+E",
        "modo_cq": "Alt+Shift+Q",
        "modo_supervisao": "Alt+Shift+S",
        "abrir": "Alt+Shift+F",
        "atividade": "Alt+Shift+A",
        "proxima": "Alt+Shift+N",
        "pular": "Alt+Shift+P",
        "concluir": "Alt+Shift+C",
        "desfazer": "Alt+Shift+Z",
        "proxima_amostra": "Alt+Shift+M",
        "conforme": "Alt+Shift+K",
        "nao_conforme": "Alt+Shift+X",
        "ocorrencia": "Alt+Shift+O",
        "ciente": "Alt+Shift+I",
        "proxima_ocorrencia": "Alt+Shift+J",
        "tratada": "Alt+Shift+T",
        "trabalhar_offline": "Alt+Shift+B",
        "devolver": "Alt+Shift+D",
    }

    TEXTO_ATUALIZAR = "Atualizar o Feixe"

    TEXTO_SINCRONIZAR = (
        "Envia o que você fez e traz da CCAR as suas cargas, a sua fila e os lotes da UF. O Feixe testa a "
        "conexão sozinho a cada minuto."
    )

    def __init__(self, amb: Ambiente, parent=None):
        super().__init__("Feixe", parent)
        self.setObjectName("FeixeBarra")  # o QGIS lembra posição e visibilidade pelo nome
        self.setIconSize(QSize(20, 20))
        self.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.amb = amb
        self._dicas: Dict[QAction, Tuple[str, str]] = {}
        self._estado = ("sem_conta", "", None)
        self._sincronizacao = ""

        # 1. Conectar: clique abre usuário e senha. "Sincronizar agora" fica no menu Complementos > Feixe e no atalho
        # (o nome do objeto continua "verificar", para não perder o atalho que a pessoa já configurou).
        self.acao_conta = self._acao("conectar", "conectar", "Conectar ao Feixe", "", self.conta)
        self.acao_verificar = self._acao(
            "verificar", "verificar", "Sincronizar agora", self.TEXTO_SINCRONIZAR, self.sincronizar,
        )  # fmt: skip
        self.addAction(self.acao_conta)
        # Exportar diagnóstico: fica só no menu Complementos > Feixe (e no aviso de queda), fora da barra.
        self.acao_diagnostico = self._acao(
            "diagnostico", "diagnostico", "Exportar diagnóstico",
            "Salva um arquivo ZIP com o registro do Feixe na sua estação (log, versões e, se o QGIS caiu, o que ele "
            "fazia na hora), para mandar ao suporte. Não leva senha, dados de conexão nem as suas cargas.",
            self.diagnostico,
        )  # fmt: skip

        # 2. Camadas: o clique carrega (ou recarrega) o grupo Feixe; a seta troca o modo de trabalho.
        self.acao_camadas = self._acao(
            "camadas", "camadas", "Carregar as camadas do Feixe",
            "Monta o grupo Feixe no projeto com as camadas do seu papel, organizadas por tarefa: Execução, Controle de "
            "qualidade (quem avalia) e Supervisão (supervisor). Carregar de novo relê o banco e substitui o grupo. Na "
            "seta, troque o modo: o que ainda não estiver no projeto é carregado sozinho.",
            self.camadas,
        )  # fmt: skip
        self.acoes_modo: Dict[str, QAction] = {}
        grupo_modos = QActionGroup(self)
        grupo_modos.setExclusive(True)
        for chave, nome, ic, texto in MODOS:
            a = self._acao(f"modo_{chave}", ic, nome, texto, lambda _=False, m=chave: self.modo.emit(m))
            a.setCheckable(True)
            grupo_modos.addAction(a)
            self.acoes_modo[chave] = a
        self.bt_camadas = self._botao(self.acao_camadas, [self.acao_camadas, None, *self.acoes_modo.values()])

        # 3. Abrir o painel no navegador (o ícone tem a seta de link externo).
        self.acao_painel = self._acao(
            "abrir", "abrir", "Abrir o Feixe no navegador",
            "Abre o painel do Feixe no navegador padrão: lotes, fluxos, equipe e atribuição.", self.abrir_painel,
        )  # fmt: skip
        self.addAction(self.acao_painel)
        # Atualizar (D-163): só aparece quando há versão nova; na versão obrigatória, é o único botão ligado.
        self.acao_atualizar = self._acao(
            "atualizar", "atualizar", "Atualizar o Feixe",
            "Há uma versão nova do Feixe: baixa e instala sem precisar reiniciar o QGIS. O que você fez e ainda não "
            "foi enviado fica guardado e vai pela versão nova.", self.atualizar,
        )  # fmt: skip
        self.acao_atualizar.setVisible(False)
        # Na barra, um botão com texto e em relevo, para não se confundir com os ícones do trabalho (o Desfazer
        # conclusão também é laranja). A ação fica para o atalho e para o menu Complementos > Feixe.
        self.bt_atualizar = QToolButton(self)
        self.bt_atualizar.setObjectName("FeixeAtualizar")
        self.bt_atualizar.setText(self.TEXTO_ATUALIZAR)
        self.bt_atualizar.setIcon(icone("atualizar"))
        self.bt_atualizar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.bt_atualizar.setAutoRaise(False)
        self.bt_atualizar.setCursor(Qt.PointingHandCursor)
        self.bt_atualizar.setStyleSheet(
            "QToolButton#FeixeAtualizar { font-weight: bold; color: #7a3a00; background: #fde7cf; "
            "border: 1px solid #c45f06; border-bottom: 2px solid #9a4a05; border-radius: 4px; padding: 2px 8px; "
            "margin: 0 4px; }"
            "QToolButton#FeixeAtualizar:hover { background: #fbd5ad; }"
            "QToolButton#FeixeAtualizar:pressed { background: #f6c08a; border-bottom-width: 1px; }"
        )
        self.bt_atualizar.clicked.connect(self.acao_atualizar.trigger)
        self.acao_bt_atualizar = self.addWidget(self.bt_atualizar)
        self.acao_bt_atualizar.setVisible(False)
        self.separador_execucao = self.addSeparator()

        # 4. A atividade ativa (D-195): texto, para quem está trabalhando ver sem passar o mouse o que está fazendo.
        # "Próxima carga" só anda nela. O clique abre a lista das atividades com o que falta em cada uma.
        self.acao_atividade = self._acao(
            "atividade", "atividade", "Trocar de atividade",
            "Mostra as suas atividades com o que falta em cada uma. Próxima carga, Pular e Concluir andam só na "
            "atividade escolhida, e ela é a única ligada em Feixe › Execução. No modo Avaliar, mostra os elementos "
            "de controle de qualidade: Próxima amostra, Conforme e Não conforme andam só no escolhido, e as camadas "
            "Amostras e Ocorrências passam a mostrar só ele. Ligar outro subgrupo da Execução na árvore também troca "
            "a atividade.", self.trocar_atividade,
        )  # fmt: skip
        self.menu_atividade = QMenu(self)
        self.menu_atividade.setToolTipsVisible(True)
        self.menu_atividade.aboutToShow.connect(self.listar_atividades)
        self.bt_atividade = QToolButton(self)
        self.bt_atividade.setObjectName("FeixeAtividade")
        self.bt_atividade.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.bt_atividade.setPopupMode(QToolButton.InstantPopup)
        self.bt_atividade.setMenu(self.menu_atividade)
        self.bt_atividade.setStyleSheet("QToolButton#FeixeAtividade { font-weight: bold; padding: 0 6px; }")
        self.acao_bt_atividade = self.addWidget(self.bt_atividade)
        self._texto_atividade = ""
        self._habilitada = {"cargas": True, "atividade": True, "fim": ""}
        self.mostrar_atividade(None)

        # 5 a 7. Ações de alta frequência (B2). As de CQ entram na fase D, antes da âncora.
        self.acao_proxima = self._acao(
            "proxima", "proxima", "Próxima carga",
            "Vai para a sua carga pendente mais próxima da atual: ela vira a carga atual (contorno magenta em Minhas "
            "cargas) e o mapa a enquadra.", self.proxima,
        )  # fmt: skip
        self.acao_concluir = self._acao(
            "concluir", "concluir", "Concluir carga",
            "Conclui a carga atual (contorno magenta) e já passa para a próxima. Se você selecionou outra em Minhas "
            "cargas, conclui a selecionada.", self.concluir,
        )  # fmt: skip
        self.acao_desfazer = self._acao(
            "desfazer", "desfazer", "Desfazer conclusão",
            "Volta a pendente a última carga que você concluiu nesta atividade, e ela vira a carga atual. Se você "
            "selecionou uma concluída em Minhas cargas, desfaz a selecionada. Vale até 24 horas depois de concluir e "
            "enquanto o supervisor não encerrar a etapa.", self.desfazer,
        )  # fmt: skip
        self.acao_pular = self._acao(
            "pular", "pular", "Pular carga",
            "Deixa a carga atual para depois e vai para a próxima. Ela volta quando acabarem as outras deste lote, "
            "ou quando você reabrir o QGIS.", self.pular,
        )  # fmt: skip
        self.addAction(self.acao_proxima)
        self.addAction(self.acao_pular)
        self.addAction(self.acao_concluir)
        self.addAction(self.acao_desfazer)

        # CQ (D3c): só aparecem para quem tem o que fazer (`mostrar_cq`), na barra e no menu Complementos > Feixe.
        self.acoes_cq: Dict[str, QAction] = {
            "proxima_amostra": self._acao(
                "proxima_amostra", "proxima_amostra", "Próxima amostra",
                "Vai para a sua próxima amostra de CQ pendente: ela vira a amostra atual (contorno magenta em "
                "Amostras, com o elemento no rótulo) e o mapa dá zoom nela, sem sair do elemento ativo.",
                self.proxima_amostra,
            ),
            "conforme": self._acao(
                "conforme", "conforme", "Conforme",
                "Avalia a amostra atual (ou a selecionada em Amostras) como conforme e já vai para a próxima.",
                self.conforme,
            ),
            "nao_conforme": self._acao(
                "nao_conforme", "nao_conforme", "Não conforme",
                "Avalia a amostra atual (ou a selecionada) como não conforme, com uma observação curta opcional, e já "
                "vai para a próxima.", self.nao_conforme,
            ),
            "ocorrencia": self._acao(
                "ocorrencia", "ocorrencia", "Registrar ocorrência",
                "Liga a ferramenta de ponto: clique dentro da amostra para registrar a ocorrência ali, com uma "
                "anotação. Fica ligada para a próxima; Esc ou outra ferramenta desliga.", self.ocorrencia,
            ),
            "ciente": self._acao(
                "ciente", "ciente", "Ciente",
                "Dá ciência da ocorrência selecionada em Ocorrências para ciência (ou da primeira, sem seleção): o "
                "avaliador encontrou isto numa carga sua.", self.ciente,
            ),
            # Correção de inspeção (D5): só para quem está com uma folha na correção aberta.
            "proxima_ocorrencia": self._acao(
                "proxima_ocorrencia", "proxima_ocorrencia", "Próxima ocorrência",
                "Vai para a próxima ocorrência por tratar do lote na correção de inspeção: ela vira a ocorrência "
                "atual (pino maior em Ocorrências pendentes) e o mapa a mostra, sem mudar a escala.",
                self.proxima_ocorrencia,
            ),
            "tratada": self._acao(
                "tratada", "tratada", "Tratada",
                "Marca a ocorrência atual (ou a selecionada em Ocorrências pendentes) como tratada e já vai para a "
                "próxima. Na última, o lote terminou e o supervisor decide o próximo passo.", self.tratada,
            ),
        }  # fmt: skip
        self.acao_ocorrencia = self.acoes_cq["ocorrencia"]
        self.acao_ocorrencia.setCheckable(True)
        self.separador_cq = self.addSeparator()
        for a in self.acoes_cq.values():
            self.addAction(a)
        self.mostrar_cq({})
        self._montar_base()
        self.mostrar_estado("sem_conta")

    def _montar_base(self) -> None:
        """Modo Offline no fim da barra; a etiqueta laranja e Enviar edições num bloco só, no começo. Escondidos até o
        plugin chamar `mostrar_base` (a chave `recursos.BASE_OFFLINE` desligada: nunca aparecem; ligada, o Modo Offline
        só para quem o supervisor liberou).

        O bloco é um widget só, inserido antes de Conectar: quando a janela estreita, a QToolBar manda para o menu `»`
        os itens do fim e nunca o primeiro, então quem está no Modo Offline sempre vê o estado e o botão de enviar."""
        self.acao_offline = self._acao(
            "trabalhar_offline", "offline", "Modo Offline",
            "Salva as folhas da sua fila numa pasta (pode ser um pendrive), para editar sem a rede do IBGE.",
            self.trabalhar_offline,
        )  # fmt: skip
        self.acao_devolver = self._acao(
            "devolver", "devolver", "Enviar edições",
            "Envia para a base o que você editou no Modo Offline. Antes, mostra o que vai e pergunta se algo precisar "
            "de decisão.", self.devolver,
        )  # fmt: skip
        self.separador_base = self.addSeparator()
        self.bt_offline = QToolButton(self)
        self.bt_offline.setObjectName("FeixeOffline")
        self.bt_offline.setDefaultAction(self.acao_offline)
        self.bt_offline.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.acao_bt_offline = self.addWidget(self.bt_offline)

        self.bloco_levado = QWidget(self)
        self.bloco_levado.setObjectName("FeixeTrabalhoLevado")
        self._layout_levado = QBoxLayout(QBoxLayout.LeftToRight, self.bloco_levado)
        self._layout_levado.setContentsMargins(0, 0, 0, 0)
        self._layout_levado.setSpacing(0)
        self.etiqueta_base = QLabel(self.bloco_levado)
        self.etiqueta_base.setObjectName("FeixeEtiquetaBase")
        self.etiqueta_base.setStyleSheet(
            "QLabel#FeixeEtiquetaBase { color: #7a3a00; background: #fde7cf; border: 1px solid #e0a060; "
            "border-radius: 9px; padding: 1px 8px; margin: 0 4px; }"
        )
        self.bt_devolver = QToolButton(self.bloco_levado)
        self.bt_devolver.setObjectName("FeixeDevolver")
        self.bt_devolver.setDefaultAction(self.acao_devolver)
        self.bt_devolver.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.bt_devolver.setIconSize(self.iconSize())
        self.bt_devolver.setCursor(Qt.PointingHandCursor)
        # No estilo do Atualizar o Feixe: fundo claro, texto escuro e borda na cor do ícone. Fundo e texto fixos, para
        # ler igual no tema claro e no escuro do QGIS; o ícone verde fica à vista (no fundo verde de antes, sumia).
        self.bt_devolver.setStyleSheet(
            "QToolButton#FeixeDevolver { font-weight: bold; color: #14532d; background: #dcf1e3; "
            "border: 1px solid #2f8f4e; border-bottom: 2px solid #23703c; border-radius: 4px; padding: 2px 8px; "
            "margin: 0 4px; }"
            "QToolButton#FeixeDevolver:hover { background: #c4e7cf; }"
            "QToolButton#FeixeDevolver:pressed { background: #a9dbb9; border-bottom-width: 1px; }"
        )
        self._layout_levado.addWidget(self.etiqueta_base)
        self._layout_levado.addWidget(self.bt_devolver)
        self.acao_etiqueta_base = self.insertWidget(self.acao_conta, self.bloco_levado)
        self.separador_levado = self.insertSeparator(self.acao_conta)
        self.orientationChanged.connect(self._orientar_levado)
        self.iconSizeChanged.connect(self.bt_devolver.setIconSize)
        self.mostrar_base(None)

    def _orientar_levado(self, orientacao) -> None:
        """Barra na vertical: a etiqueta fica em cima do botão, como os outros itens."""
        vertical = orientacao == Qt.Vertical
        self._layout_levado.setDirection(QBoxLayout.TopToBottom if vertical else QBoxLayout.LeftToRight)

    def mostrar_base(self, estado: Optional[str], texto: str = "") -> None:
        """`online`: só o Modo Offline, no fim. `offline`: a etiqueta laranja (`texto`), sem Enviar edições. `pronto`: a
        etiqueta e Enviar edições. Os dois últimos no começo da barra. None: nada (recurso desligado)."""
        levado = estado in ("offline", "pronto")
        self.acao_offline.setVisible(estado == "online")
        self.acao_bt_offline.setVisible(estado == "online")
        self.separador_base.setVisible(estado == "online")
        self.acao_devolver.setVisible(estado == "pronto")
        self.bt_devolver.setVisible(estado == "pronto")
        self.etiqueta_base.setText(texto)
        self.etiqueta_base.setVisible(levado)
        self.acao_etiqueta_base.setVisible(levado)
        self.separador_levado.setVisible(levado)
        if estado == "offline":
            self.etiqueta_base.setToolTip(
                "Você está no Modo Offline. O botão “Enviar edições” aparece quando houver rede do IBGE."
            )
        elif estado == "pronto":
            self.etiqueta_base.setToolTip("Rede do IBGE disponível: clique em “Enviar edições” quando terminar.")

    # --- montagem -------------------------------------------------------------------------------
    def _acao(self, chave: str, ic: str, titulo: str, texto: str, ao_disparar) -> QAction:
        a = QAction(icone(ic), titulo, self)
        a.setObjectName(f"feixe_{chave}")
        a.setShortcut(self.ATALHOS.get(chave, ""))
        a.setShortcutContext(Qt.ApplicationShortcut)
        a.triggered.connect(ao_disparar)
        self._dicas[a] = (titulo, texto)
        a.changed.connect(lambda a=a: self._atualizar_dica(a))  # atalho trocado no QGIS: a dica acompanha
        self._atualizar_dica(a)
        return a

    def _botao(self, padrao: QAction, menu: List[Optional[QAction]]) -> QToolButton:
        bt = QToolButton(self)
        bt.setDefaultAction(padrao)
        m = QMenu(bt)
        m.setToolTipsVisible(True)
        for a in menu:
            if a is None:
                m.addSeparator()
            else:
                m.addAction(a)
        bt.setMenu(m)
        bt.setPopupMode(QToolButton.MenuButtonPopup)
        bt.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.addWidget(bt)
        return bt

    def _atualizar_dica(self, a: QAction) -> None:
        titulo, texto = self._dicas[a]
        fim = getattr(self, "_habilitada", {}).get("fim")
        if fim and not a.isEnabled() and a.objectName() in ("feixe_proxima", "feixe_pular", "feixe_concluir"):
            texto = f"{fim}<br>{texto}"  # desligada porque o trabalho acabou (D-207): a dica diz onde ainda há
        a.setToolTip(_dica(titulo, texto, a.shortcut().toString()))  # o Qt só emite changed se o texto mudar

    def todas_acoes(self) -> List[QAction]:
        """Para o plugin registrar no QGIS (atalhos configuráveis) e no menu Complementos > Feixe."""
        return [self.acao_conta, self.acao_verificar, self.acao_camadas, *self.acoes_modo.values(),
                self.acao_painel, self.acao_atualizar, self.acao_atividade, self.acao_proxima, self.acao_pular,
                self.acao_concluir, self.acao_desfazer, *self.acoes_cq.values(), self.acao_offline,
                self.acao_devolver, self.acao_diagnostico]  # fmt: skip

    def mostrar_atualizacao(self, estado: Optional[str], versao: Optional[str] = None) -> None:
        """Versão nova: mostra Atualizar. Versão obrigatória: desliga todos os botões, menos Atualizar e o painel (que
        mostra o mesmo aviso e o mesmo botão)."""
        ha_nova = estado in ("disponivel", "obrigatoria")
        self.acao_atualizar.setVisible(ha_nova)
        self.acao_bt_atualizar.setVisible(ha_nova)
        # A versão só entra no nome quando há uma mais nova: em dia, `versao` é a própria versão instalada.
        titulo = regras.titulo_atualizar(estado, versao)
        self._dicas[self.acao_atualizar] = (titulo, self._dicas[self.acao_atualizar][1])
        self.acao_atualizar.setText(titulo)
        self.bt_atualizar.setToolTip(self.acao_atualizar.toolTip())
        self._bloqueada = estado == "obrigatoria"
        for a in self.todas_acoes():
            if a not in (self.acao_atualizar, self.acao_painel):
                a.setEnabled(not self._bloqueada)
        self.bt_camadas.setEnabled(not self._bloqueada)
        self.habilitar_execucao(**self._habilitada)  # sem o bloqueio, volta o que o trabalho permite (D-207)

    def habilitar_execucao(self, cargas: bool = True, atividade: bool = True, fim: str = "") -> None:
        """Terminou o trabalho (D-207, `regras.execucao_habilitada`): Próxima carga, Pular e Concluir desligam sem
        carga pendente na atividade ativa (a dica diz onde ainda há trabalho, `fim`), e o botão da atividade, sem nada
        pendente em nenhuma. Ficam visíveis, só esmaecidos, e religam quando chega trabalho. A versão obrigatória
        desliga tudo por cima disso."""
        self._habilitada = {"cargas": cargas, "atividade": atividade, "fim": fim}
        livre = not getattr(self, "_bloqueada", False)
        for a in (self.acao_proxima, self.acao_pular, self.acao_concluir):
            a.setEnabled(livre and cargas)
            self._atualizar_dica(a)
        self.acao_atividade.setEnabled(livre and atividade)
        self.bt_atividade.setEnabled(livre and atividade)
        self._dica_atividade()

    def mostrar_cq(self, estado: Optional[Dict], modo: Optional[str] = None) -> Dict[str, bool]:
        """Mostra as ações do CQ conforme o estado (amostras e ocorrências para ciência) e o modo (as do avaliador só no
        modo Avaliar), por `regras.acoes_visiveis`. A ação escondida some também do menu e o atalho dela não
        dispara."""
        vis = regras.acoes_visiveis(estado, modo)
        for chave, a in self.acoes_cq.items():
            a.setVisible(vis[chave])
        execucao = {
            "proxima": self.acao_proxima, "pular": self.acao_pular, "concluir": self.acao_concluir,
            "desfazer": self.acao_desfazer,
        }  # fmt: skip
        for chave, a in execucao.items():
            a.setVisible(vis[chave])
        modo_com_lista = vis["proxima"] or vis["proxima_amostra"]  # Executar, ou Avaliar com amostras (D-196)
        self.acao_bt_atividade.setVisible(modo_com_lista and bool(self._texto_atividade))
        self.separador_execucao.setVisible(any(vis.values()))
        self.separador_cq.setVisible(any(vis[c] for c in self.acoes_cq) and any(vis[c] for c in execucao))
        return vis

    def mostrar_atividade(self, rotulo: Optional[str], texto: str = "", cq: bool = False) -> None:
        """O botão da atividade ativa (`regras.texto_atividade`), ou do elemento ativo no modo Avaliar (`cq`, D-196);
        sem atividade, some. A visibilidade acompanha o modo (`mostrar_cq`)."""
        self._texto_atividade = texto if rotulo else ""
        self.bt_atividade.setText(self._texto_atividade)
        dica = ""
        if rotulo:
            if cq:
                titulo = f"Elemento: {rotulo}"
                texto_dica = "Próxima amostra, Conforme e Não conforme andam só neste elemento. Clique para trocar."
            else:
                titulo = f"Atividade: {rotulo}"
                texto_dica = "Próxima carga, Pular e Concluir andam só nesta atividade. Clique para trocar."
            dica = _dica(titulo, texto_dica, self.acao_atividade.shortcut().toString())
        self._dica_atividade_ativa = dica
        self._dica_atividade()
        if not rotulo:
            self.acao_bt_atividade.setVisible(False)

    def _dica_atividade(self) -> None:
        """A dica do botão da atividade; desligado (D-207), diz que acabou tudo e que volta sozinho."""
        dica = getattr(self, "_dica_atividade_ativa", "")
        if dica and not self._habilitada["atividade"]:
            dica = _dica(self.bt_atividade.text(), regras.SEM_TRABALHO, "")
        self.bt_atividade.setToolTip(dica)

    def preencher_atividades(self, itens: List[Dict]) -> None:
        """O seletor: uma linha por subgrupo da Execução ({chave, texto, ativa}), a ativa marcada."""
        self.menu_atividade.clear()
        grupo = QActionGroup(self.menu_atividade)
        grupo.setExclusive(True)
        for it in itens:
            a = self.menu_atividade.addAction(it["texto"])
            a.setCheckable(True)
            a.setChecked(bool(it.get("ativa")))
            grupo.addAction(a)
            a.triggered.connect(lambda _=False, c=it["chave"]: self.atividade.emit(c))
        if not itens:
            self.menu_atividade.addAction("Nenhuma atividade com cargas abertas").setEnabled(False)

    def abrir_seletor(self) -> None:
        """O atalho de Trocar de atividade: abre a lista embaixo do botão."""
        if self.acao_bt_atividade.isVisible():
            self.bt_atividade.showMenu()

    def mostrar_modo(self, chave: Optional[str]) -> None:
        """Marca no menu o modo ligado (None: grupo Feixe ausente)."""
        for k, a in self.acoes_modo.items():
            a.setChecked(k == chave)

    # --- estado ---------------------------------------------------------------------------------
    def mostrar_estado(self, estado: str, conta: str = "", detalhe: Optional[str] = None, pendentes: int = 0) -> None:
        """Pinta o botão de conectar: verde conectado, laranja sem a CCAR, cinza sem usuário e senha."""
        cor, situacao = ESTADOS[estado]
        self.acao_conta.setIcon(icone_com_ponto("conectar", cor))
        linhas = [f"<span style='color:{cor}'>●</span> {situacao}" + (f" como <b>{conta}</b>" if conta else "")]
        linhas.append(f"Modo: <b>{self.amb.rotulo}</b> · banco {self.amb.descricao_banco}")
        if detalhe:
            linhas.append(detalhe)
        if self._sincronizacao:
            linhas.append(self._sincronizacao)
        if estado == "fora":
            linhas.append(
                "Minhas cargas continuam funcionando: o que você fizer fica guardado e vai quando a conexão voltar."
            )
        if pendentes:
            linhas.append(f"{pendentes} alteração a enviar" if pendentes == 1 else f"{pendentes} alterações a enviar")
        clique = "trocar de usuário" if estado != "sem_conta" else "informar usuário e senha"
        linhas.append(f"Clique para {clique}.")
        self._dicas[self.acao_conta] = ("Conectar ao Feixe", "<br>".join(linhas))
        self._atualizar_dica(self.acao_conta)

    def mostrar_sincronizacao(self, texto: str) -> None:
        """Última sincronização ("Sincronizado às 14:05", "Sincronizando…") na dica de Sincronizar agora e de Conectar
        (a de Conectar é refeita no próximo `mostrar_estado`)."""
        self._sincronizacao = texto
        self._dicas[self.acao_verificar] = ("Sincronizar agora", f"{texto}<br>{self.TEXTO_SINCRONIZAR}")
        self._atualizar_dica(self.acao_verificar)


def pedir_observacao(parent=None, atual: str = "") -> Optional[str]:
    """Não conforme: observação curta opcional, já preenchida com a da amostra (`atual`) quando ela é reavaliada.
    None = cancelou (nada é avaliado); texto vazio = sem observação."""
    texto, ok = QInputDialog.getText(parent, "Não conforme", "Observação (opcional):", QLineEdit.Normal, atual or "")
    return texto.strip() if ok else None


class DialogoOcorrencia(QDialog):
    """Registrar ocorrência com escolha do elemento: o da amostra vem marcado, e os outros elementos com plano de CQ
    na passagem ficam na lista (o erro de outro elemento visto durante a avaliação, para a correção de inspeção)."""

    def __init__(self, parent=None, elemento: str = "", folha: str = "", elementos=()):
        super().__init__(parent)
        self.setWindowTitle("Registrar ocorrência")
        self.setMinimumWidth(420)
        form = QFormLayout(self)
        if folha:
            form.addRow("Lote:", QLabel(folha))
        self.cb_elemento = QComboBox()
        for e in elementos:
            self.cb_elemento.addItem(e if e != elemento else f"{e} (amostra atual)", e)
        self.cb_elemento.setCurrentIndex(elementos.index(elemento) if elemento in elementos else 0)
        self.cb_elemento.setToolTip(
            "Outro elemento: a ocorrência fica só no ponto, para a correção de inspeção, sem contar nesta amostra."
        )
        form.addRow("Elemento:", self.cb_elemento)
        self.nota = QLabel("Outro elemento: a ocorrência fica só no ponto e não conta nesta amostra.")
        self.nota.setWordWrap(True)
        self.nota.setStyleSheet("color: #b45309;")
        form.addRow("", self.nota)
        self._elemento_amostra = elemento
        self.cb_elemento.currentIndexChanged.connect(self._ao_trocar)
        self._ao_trocar()
        self.ed_anotacao = QPlainTextEdit()
        form.addRow("Anotação:", self.ed_anotacao)
        botoes = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        botoes.accepted.connect(self.accept)
        botoes.rejected.connect(self.reject)
        form.addRow(botoes)
        self.ed_anotacao.setFocus()

    def _ao_trocar(self, *_):
        self.nota.setVisible((self.cb_elemento.currentData() or "") != self._elemento_amostra)

    def resultado(self) -> Tuple[str, str]:
        return self.cb_elemento.currentData() or "", self.ed_anotacao.toPlainText().strip()


def pedir_anotacao(parent=None, elemento: str = "", folha: str = "", elementos=()) -> Optional[Tuple[str, str]]:
    """Registrar ocorrência: (elemento, anotação). Com mais de um elemento com plano de CQ na passagem (`elementos`),
    a pessoa escolhe o elemento, com o da amostra marcado; com um só, só a anotação. None = cancelou (nada é
    registrado)."""
    elementos = [e for e in (elementos or ()) if e]
    if elemento and elemento not in elementos:
        elementos.insert(0, elemento)  # o da amostra sempre está na lista e vem marcado
    if len(elementos) > 1:
        dialogo = DialogoOcorrencia(parent, elemento, folha, elementos)
        return dialogo.resultado() if dialogo.exec_() == QDialog.Accepted else None
    onde = " · ".join(p for p in (elemento, folha) if p)
    texto, ok = QInputDialog.getMultiLineText(
        parent, "Registrar ocorrência", f"Anotação{f' ({onde})' if onde else ''}:", ""
    )
    return (elemento, texto.strip()) if ok else None


def avisar_troca_de_atividade(parent=None, titulo: str = "", texto: str = "", botao: str = "") -> None:
    """A troca automática de atividade (D-213): um aviso que para o trabalho e diz para onde a pessoa está indo, com
    um botão só. Fechar de outro jeito (Esc, o x da janela) também segue: a troca não é uma pergunta."""
    caixa = QMessageBox(parent)
    caixa.setIcon(QMessageBox.Information)
    caixa.setWindowTitle(f"Feixe · {titulo}")
    caixa.setTextFormat(Qt.RichText)
    caixa.setText(texto)
    ir = caixa.addButton(botao, QMessageBox.AcceptRole)
    caixa.setDefaultButton(ir)
    caixa.setEscapeButton(ir)
    caixa.exec_()


def frase_de_conexao(erro: str) -> str:
    """A frase curta da tela para um erro de conexão (`base_offline.erros`; o texto original vai para o log e para a
    dica do aviso), com o próximo passo de quem está no diálogo de senha."""
    e = erros.traduzir(erro)
    if e.tipo == erros.SENHA:
        return "Senha incorreta. Tente de novo."
    if e.tipo == erros.REDE:
        return "Sem rede do IBGE. Tente de novo quando estiver na rede."
    return e.frase


class DialogoCredenciais(QDialog):
    """Só o que o usuário precisa informar: matrícula (usuário do banco) e senha. O resto vem do build.

    Em dev (`listar_contas` dado), um seletor "Entrar como" com as contas do banco de dev, nome e papel: escolher uma
    preenche o usuário; a senha salva vem preenchida, porque as contas de teste têm todas a mesma.

    Com `conta_fixa` (pasta do Modo Offline aberta), a conta vem preenchida e não se troca: só a senha dela, testada
    e guardada pelo plugin só na memória.

    `aviso` ("Senha incorreta.") aparece em vermelho no alto, para quem volta ao diálogo depois de um erro."""

    def __init__(
        self,
        amb: Ambiente,
        usuario_atual: str,
        testar,
        parent=None,
        listar_contas=None,
        senha_atual: str = "",
        conta_fixa: bool = False,
        aviso: Optional[str] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Feixe: usuário e senha")
        self.setMinimumWidth(380)
        self._testar = testar
        self._listar = listar_contas
        self.resultado_teste = None
        form = QFormLayout(self)
        self.aviso = QLabel(aviso or "")
        self.aviso.setObjectName("FeixeAvisoCredenciais")
        self.aviso.setWordWrap(True)
        self.aviso.setStyleSheet("QLabel#FeixeAvisoCredenciais { color: #dc2626; font-weight: bold; }")
        self.aviso.setVisible(bool(aviso))
        form.addRow(self.aviso)
        self.ed_usuario = QLineEdit(usuario_atual)
        self.ed_usuario.setPlaceholderText("u_1234567")
        self.ed_senha = QLineEdit()
        self.ed_senha.setEchoMode(QLineEdit.Password)
        if listar_contas is not None:
            self.setMinimumWidth(520)
            self.ed_senha.setText(senha_atual)
            self.cb_contas = QComboBox()
            self.cb_contas.setEditable(True)
            self.cb_contas.setInsertPolicy(QComboBox.NoInsert)
            self.cb_contas.lineEdit().setPlaceholderText("Buscar pelo nome ou pela conta")
            self.cb_contas.completer().setFilterMode(Qt.MatchContains)
            self.cb_contas.completer().setCompletionMode(QCompleter.PopupCompletion)
            self.cb_contas.activated.connect(self._ao_escolher)
            self.cb_contas.currentIndexChanged.connect(self._ao_escolher)
            bt = QPushButton("Carregar")
            bt.setToolTip("Lista as contas do banco de dev com o usuário e a senha dos campos abaixo")
            bt.clicked.connect(self._carregar_contas)
            linha = QHBoxLayout()
            linha.addWidget(self.cb_contas, 1)
            linha.addWidget(bt)
            form.addRow("Entrar como", linha)
        form.addRow("Usuário", self.ed_usuario)
        form.addRow("Senha", self.ed_senha)
        self.msg = QLabel("Use o mesmo usuário e senha do banco de dados cartográfico.")
        self.msg.setWordWrap(True)
        form.addRow(self.msg)
        if conta_fixa:
            self.setWindowTitle("Feixe: digite a senha")
            self.ed_usuario.setReadOnly(True)
            self.ed_usuario.setEnabled(False)  # cinza: não é para mexer
            self.ed_senha.setToolTip("Não fica salva neste computador.")
            self.ed_senha.setFocus()
            self.msg.setText(
                f"Esta pasta do Modo Offline é de {usuario_atual}. Digite a senha de {usuario_atual} para enviar."
            )
        botoes = QDialogButtonBox()
        self.bt_ok = botoes.addButton("Entrar" if conta_fixa else "Testar e salvar", QDialogButtonBox.AcceptRole)
        self.bt_ok.setDefault(True)
        botoes.addButton("Cancelar", QDialogButtonBox.RejectRole)
        botoes.accepted.connect(self._ao_aceitar)
        botoes.rejected.connect(self.reject)
        form.addRow(botoes)
        if listar_contas is not None:
            if usuario_atual and senha_atual:
                self._carregar_contas()
            else:
                self.msg.setText("Dev: informe uma conta de teste e a senha e clique em Carregar para ver as outras.")

    def _carregar_contas(self):
        usuario, senha = self.ed_usuario.text().strip(), self.ed_senha.text()
        if not usuario or not senha:
            self.msg.setText("Informe uma conta de teste e a senha para carregar as outras.")
            return
        try:
            contas = self._listar(usuario, senha)
        except Exception as e:  # noqa: BLE001
            self.msg.setText(f"Não listou as contas: {str(e).strip()}")
            return
        self.cb_contas.clear()
        for c in contas:
            self.cb_contas.addItem(c["rotulo"], c["conta"])
        atual = self.cb_contas.findData(usuario)
        self.cb_contas.setCurrentIndex(atual)
        if atual < 0:
            self.cb_contas.setEditText("")
        self.msg.setText(f"{len(contas)} contas no banco de dev. Escolha uma e clique em Testar e salvar.")

    def _ao_escolher(self, indice: int):
        conta = self.cb_contas.itemData(indice)
        if conta:
            self.ed_usuario.setText(conta)

    def _ao_aceitar(self):
        usuario, senha = self.ed_usuario.text().strip(), self.ed_senha.text()
        if not usuario or not senha:
            self._mostrar_aviso("Informe usuário e senha.")
            return
        self.bt_ok.setEnabled(False)
        self._mostrar_aviso("")
        texto_antes = self.msg.text()
        self.msg.setText("Testando a conexão…")
        self.repaint()
        r = self._testar(usuario, senha)
        self.bt_ok.setEnabled(True)
        self.msg.setText(texto_antes)
        if r.get("ok"):
            self.resultado_teste = r
            self.accept()
            return
        detalhe = r.get("erro") or "erro desconhecido"
        log.aviso(f"credenciais: não conectou como {usuario}: {detalhe}")
        self._mostrar_aviso(frase_de_conexao(detalhe), detalhe)
        self.ed_senha.selectAll()
        self.ed_senha.setFocus()

    def _mostrar_aviso(self, texto: str, detalhe: str = "") -> None:
        self.aviso.setText(texto)
        self.aviso.setToolTip(detalhe)
        self.aviso.setVisible(bool(texto))

    def valores(self) -> tuple:
        return self.ed_usuario.text().strip(), self.ed_senha.text()
