"""A janela de progresso do envio e do levar trabalho, e o trabalho pesado fora da thread principal.

Regra: enquanto o Feixe trabalha, a pessoa vê o que está acontecendo. Do clique em "Enviar edições" até o resumo, uma
janela pequena e modal diz o passo em uma frase curta, com a barra em movimento (sem contagem) e sem botão de
cancelar: depois de começar a gravar, parar no meio não é seguro, e a retomada do envio já cuida de uma queda. Ela some
enquanto um diálogo do envio (a conferência, as escolhas, as recusas, a senha) está aberto e volta no passo seguinte.

`Progresso.rodar(texto, funcao, ...)` roda `funcao` numa thread e, enquanto ela trabalha, mantém a tela viva (a janela
se repinta, a barra anda). Só vai para a thread o que não toca objetos do QGIS: banco (psycopg2), GeoPackage e
workspace (sqlite3). Camadas, projeto e diálogos ficam na thread principal. Para quem chama, é uma chamada comum: volta
o resultado ou levanta a exceção da thread.

`NADA` é o progresso de quando não há janela (o teste de segundo plano, a volta ao abrir o projeto): `rodar` chama a
função ali mesmo, sem thread.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, Optional

from qgis.PyQt.QtCore import QEventLoop, Qt
from qgis.PyQt.QtWidgets import QApplication, QProgressDialog

TITULO = "Feixe"

# Os passos, numa frase curta (quem lê tem pouca prática com computador e não lê textos longos).
CONFERINDO = "Conferindo as edições…"
GRAVANDO = "Gravando na base…"
ENVIANDO_CARGAS = "Enviando as cargas…"
TERMINANDO = "Terminando…"
ABRINDO_ORIGINAL = "Abrindo o projeto original…"
BUSCANDO_CARGAS = "Buscando as suas cargas…"
PREPARANDO = "Preparando o trabalho…"

INTERVALO_MS = 30  # de quanto em quanto tempo a tela é atendida enquanto a thread trabalha


def em_thread(funcao: Callable[..., Any], *a, **k) -> Any:
    """Roda `funcao(*a, **k)` numa thread e atende a tela até ela acabar. Volta o resultado ou levanta a exceção."""
    saida: Dict[str, Any] = {}

    def alvo() -> None:
        try:
            saida["valor"] = funcao(*a, **k)
        except BaseException as e:  # noqa: BLE001 - sobe na thread principal
            saida["erro"] = e

    t = threading.Thread(target=alvo, name="feixe-envio", daemon=True)
    t.start()
    while t.is_alive():
        QApplication.processEvents(QEventLoop.AllEvents, INTERVALO_MS)
        t.join(INTERVALO_MS / 1000)
    QApplication.processEvents()  # os sinais que a thread mandou (a sincronização avisa a barra) chegam agora
    if "erro" in saida:
        raise saida["erro"]
    return saida.get("valor")


def sincronizar_esperando(sinc, limite_s: float = 30.0, intervalo_s: float = 0.2) -> Optional[Dict]:
    """Uma sincronização (push e pull) pela `Sincronizacao` do plugin. Se a de segundo plano está no meio, espera ela
    acabar e roda a sua, até `limite_s` (depois volta o `em_andamento`). Para a thread do envio: aqui só se espera."""
    fim = time.monotonic() + limite_s
    while True:
        r = sinc.sincronizar()
        if r.get("estado") != "em_andamento" or time.monotonic() >= fim:
            return r
        time.sleep(intervalo_s)


class _Janela(QProgressDialog):
    """O QProgressDialog sem cancelar: sem botão, sem o X da janela, e o Esc não fecha."""

    def __init__(self, janela, texto: str):
        super().__init__(texto, "", 0, 0, janela)
        self.setCancelButton(None)
        self.setWindowTitle(TITULO)
        self.setWindowModality(Qt.WindowModal)
        self.setWindowFlags(Qt.Dialog | Qt.CustomizeWindowHint | Qt.WindowTitleHint)
        self.setAutoClose(False)
        self.setAutoReset(False)
        self.setMinimumDuration(0)
        self.setMinimumWidth(340)

    def reject(self) -> None:  # Esc
        pass

    def closeEvent(self, evento) -> None:  # noqa: N802 - API do Qt
        evento.ignore()


class Progresso:
    """A janela de um envio (ou de um levar), do clique ao resumo. `fechar` é idempotente; depois dele, `passo` abre
    outra janela."""

    ativo = True

    def __init__(self, janela):
        self.janela = janela
        self.d: Optional[_Janela] = None
        self.texto = ""
        self.passos = []  # os textos mostrados, em ordem (para o log e os testes)

    def passo(self, texto: str) -> None:
        """Mostra (ou volta a mostrar) a janela com `texto`, já pintada."""
        if self.d is None:
            self.d = _Janela(self.janela, texto)
        if texto != self.texto or not self.passos:
            self.passos.append(texto)
        self.texto = texto
        self.d.setLabelText(texto)
        if not self.d.isVisible():
            self.d.show()
        QApplication.processEvents()

    def esconder(self) -> None:
        """Antes de um diálogo do envio: a janela sai da frente; o próximo `passo` a traz de volta."""
        if self.d is not None and self.d.isVisible():
            self.d.hide()
            QApplication.processEvents()

    def fechar(self) -> None:
        d, self.d = self.d, None
        if d is not None:
            d.hide()
            d.deleteLater()
            QApplication.processEvents()

    @property
    def visivel(self) -> bool:
        return self.d is not None and self.d.isVisible()

    def rodar(self, texto: str, funcao: Callable[..., Any], *a, **k) -> Any:
        """`passo(texto)` e `funcao` numa thread (`em_thread`)."""
        self.passo(texto)
        return em_thread(funcao, *a, **k)


class _Nada(Progresso):
    """Sem janela: os passos não aparecem e `rodar` chama a função ali mesmo."""

    ativo = False

    def __init__(self):
        super().__init__(None)

    def passo(self, texto: str) -> None:
        pass

    def esconder(self) -> None:
        pass

    def fechar(self) -> None:
        pass

    def rodar(self, texto: str, funcao: Callable[..., Any], *a, **k) -> Any:
        return funcao(*a, **k)


NADA = _Nada()
