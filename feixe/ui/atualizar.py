"""Atualização do Feixe pelo próprio QGIS (D-163): ler o manifesto no Pages e instalar a versão nova.

A leitura usa a rede do QGIS (`QgsBlockingNetworkRequest`), que respeita o proxy configurado em Configurações >
Opções > Rede, como o gerenciador de complementos. A instalação usa o instalador de complementos do QGIS, a partir do
repositório do Feixe já cadastrado; se ele falhar (repositório não cadastrado, plugin instalado pelo zip, proxy), abre
o Gerenciador de complementos e explica o que fazer.
"""

from __future__ import annotations

import time
from typing import Optional

from qgis.core import Qgis, QgsBlockingNetworkRequest, QgsSettings
from qgis.PyQt.QtCore import QThread, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

from ..core import log

ID_PLUGIN = "feixe"  # a pasta do plugin, que é o id no instalador do QGIS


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


def instalar(iface, canal: str) -> None:
    """Na thread principal, fora do sinal que pediu (o instalador descarrega o Feixe antes de instalar). Não toca em
    nada do plugin carregado: depois do `installPlugin`, o objeto do plugin que chamou já foi descarregado."""
    barra = iface.messageBar()
    try:
        import pyplugin_installer
        from pyplugin_installer.installer_data import plugins

        if canal == "hml":
            # As rc são experimentais: o gerenciador só as vê com esta opção (Complementos > Configurações).
            QgsSettings().setValue("app/plugin_installer/allowExperimental", True)
        inst = pyplugin_installer.instance()
        inst.fetchAvailablePlugins(True)
        if ID_PLUGIN not in plugins.all():
            raise RuntimeError("o repositório do Feixe não está cadastrado no gerenciador de complementos")
        try:
            inst.installPlugin(ID_PLUGIN, quiet=True, stable=canal != "hml")
        except TypeError:  # QGIS sem o parâmetro stable (3.22)
            inst.installPlugin(ID_PLUGIN, quiet=True)
        barra.pushMessage("Feixe", "Feixe atualizado. Reinicie o QGIS para terminar.", Qgis.Success, 0)
    except Exception as e:  # noqa: BLE001
        log.erro(f"atualizar: {e}")
        barra.pushMessage(
            "Feixe",
            f"Não deu para atualizar sozinho ({e}). No Gerenciador de complementos, procure o Feixe e clique em "
            "Atualizar complemento.",
            Qgis.Warning,
            0,
        )
        try:
            import pyplugin_installer

            pyplugin_installer.instance().showPluginManagerWhenReady()
        except Exception:  # noqa: BLE001
            iface.actionManagePlugins().trigger()
