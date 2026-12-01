"""Atualização do Feixe pelo próprio QGIS (D-163): ler o manifesto no Pages e instalar a versão nova.

A leitura usa a rede do QGIS (`QgsBlockingNetworkRequest`), que respeita o proxy configurado em Configurações >
Opções > Rede, como o gerenciador de complementos. A instalação baixa o zip que o manifesto aponta, confere a versão,
troca a pasta do plugin e o recarrega na mesma sessão, sem reiniciar o QGIS (D-178); se falhar, volta a versão que
estava, abre o Gerenciador de complementos e explica o que fazer.
"""

from __future__ import annotations

import os
import time
from typing import Optional

from qgis.core import Qgis, QgsBlockingNetworkRequest, QgsSettings
from qgis.PyQt.QtCore import QThread, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

from ..core import log

ID_PLUGIN = "feixe"  # a pasta do plugin, que é o id no instalador do QGIS
# O painel estava aberto no navegador quando a atualização começou: a versão nova o abre de novo (o servidor local
# muda de porta e de token ao recarregar).
CHAVE_REABRIR_PAINEL = "feixe/atualizacao/reabrir_painel"


def baixar(url: str, timeout_ms: int = 15_000) -> Optional[str]:
    """Texto do manifesto, ou None sem rede, com erro HTTP ou fora do tempo. Pode rodar fora da thread principal."""
    pedido = QNetworkRequest(QUrl(f"{url}?t={int(time.time())}"))  # o Pages guarda em cache por alguns minutos
    if hasattr(pedido, "setTransferTimeout"):  # Qt 5.15
        pedido.setTransferTimeout(timeout_ms)
    req = QgsBlockingNetworkRequest()
    if req.get(pedido, True) != QgsBlockingNetworkRequest.NoError:
        log.info(f"manifesto de atualização não lido: {req.errorMessage()}")
        return None
    return bytes(req.reply().content()).decode("utf-8", "replace")


class Leitura(QThread):
    """Lê o manifesto fora da thread principal. QThread, e não threading: a rede do QGIS usa timers (tempo-limite),
    que só funcionam em thread do Qt. `ao_ler(texto ou None)` roda nesta thread; quem chama manda para a principal."""

    def __init__(self, url: str, ao_ler):
        super().__init__()
        self._url = url
        self._ao_ler = ao_ler

    def run(self):
        try:
            texto = baixar(self._url)
        except Exception as e:  # noqa: BLE001
            log.info(f"manifesto de atualização não lido: {e}")
            texto = None
        self._ao_ler(texto)


def baixar_zip(url: str, timeout_ms: int = 120_000) -> bytes:
    """O zip da versão nova (asset da release no GitHub, que redireciona para outro endereço). Levanta com a mensagem
    do QGIS se não baixar."""
    pedido = QNetworkRequest(QUrl(url))
    pedido.setAttribute(QNetworkRequest.FollowRedirectsAttribute, True)
    if hasattr(pedido, "setTransferTimeout"):
        pedido.setTransferTimeout(timeout_ms)
    req = QgsBlockingNetworkRequest()
    if req.get(pedido, True) != QgsBlockingNetworkRequest.NoError:
        raise RuntimeError(f"não baixou o zip: {req.errorMessage()}")
    return bytes(req.reply().content())


def _abrir_gerenciador(iface) -> None:
    try:
        import pyplugin_installer

        pyplugin_installer.instance().showPluginManagerWhenReady()
    except Exception:  # noqa: BLE001
        iface.actionManagePlugins().trigger()


def instalar(iface, zip_url: str, versao: str, reabrir_painel: bool = False) -> None:
    """Atualiza sem reiniciar o QGIS (D-178): baixa e confere o zip, descarrega o Feixe, troca a pasta e carrega de
    novo, como o gerenciador de complementos faz por dentro. Na thread principal e fora do sinal que pediu: depois do
    `unloadPlugin`, o objeto do plugin que chamou (e este módulo, em sys.modules) já não existe; daqui em diante só se
    usa o que foi importado antes."""
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QApplication
    from qgis.utils import loadPlugin, startPlugin, unloadPlugin, updateAvailablePlugins

    from ..core import troca
    from ..core.versao import raiz_plugin

    barra = iface.messageBar()
    pasta = raiz_plugin()

    def falhou(motivo: str) -> None:
        log.erro(f"atualizar: {motivo}")
        barra.pushMessage(
            "Feixe",
            f"Não deu para atualizar sozinho ({motivo}). No Gerenciador de complementos, procure o Feixe e clique em "
            "Atualizar complemento, ou instale o zip da versão nova.",
            Qgis.Warning,
            0,
        )
        _abrir_gerenciador(iface)

    if os.path.islink(pasta):
        falhou("este Feixe é uma instalação de desenvolvimento (link simbólico)")
        return
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        if not zip_url:
            raise RuntimeError("o manifesto não traz o endereço do zip")
        dados = baixar_zip(zip_url)
        troca.conferir(dados, versao)
    except Exception as e:  # noqa: BLE001
        QApplication.restoreOverrideCursor()
        falhou(str(e))
        return
    if reabrir_painel:
        QgsSettings().setValue(CHAVE_REABRIR_PAINEL, True)
    unloadPlugin(ID_PLUGIN)
    erro = None
    try:
        troca.trocar(pasta, dados)
    except Exception as e:  # noqa: BLE001
        erro = str(e)  # a pasta antiga voltou ao lugar: carrega de novo a versão que estava
    updateAvailablePlugins()
    carregou = loadPlugin(ID_PLUGIN) and startPlugin(ID_PLUGIN)
    QApplication.restoreOverrideCursor()
    if erro:
        QgsSettings().remove(CHAVE_REABRIR_PAINEL)
        falhou(f"a troca de arquivos falhou: {erro}")
    elif not carregou:
        barra.pushMessage(
            "Feixe", f"A versão {versao} foi instalada, mas não carregou. Reinicie o QGIS.", Qgis.Critical, 0
        )
    else:
        barra.pushMessage("Feixe", f"Feixe atualizado para a {versao}.", Qgis.Success, 8)
