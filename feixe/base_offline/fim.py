"""O fim do envio da pasta do trabalho, depois que tudo chegou ao banco (pasta `devolvido`).

A cópia do projeto não é mexida nem gravada. Em vez disso, nesta ordem:

1. Abre o projeto original (`projeto_origem` do `pacote.json`), que nunca mudou e lê a base; isso fecha a cópia. Se
   ele não está neste computador (o envio foi feito em outra estação), abre um projeto em branco, sem perguntar se a
   cópia deve ser salva.
2. Fechar a cópia devolve a conta e o workspace da máquina (`projeto_fechado` → `largar_pacote`, que fecha o
   workspace da pasta) e solta as camadas que liam arquivos da pasta.
3. Renomeia a pasta para `<Projeto>-sincronizado-AAAA-MM-DD` (`portatil.nome_sincronizado`).
4. Manda a pasta renomeada para a Lixeira (`QFile.moveToTrash`, Qt 5.15). Se não dá (pendrive sem Lixeira, Qt mais
   velho, arquivo travado), ela fica renomeada onde está. Pasta com arquivos alterados só nela
   (`portatil.arquivos_alterados`) é renomeada e fica onde está.
5. Diz o que aconteceu: na barra de mensagens do QGIS, ou numa caixa quando o original não abriu ou há arquivos
   alterados (`textos.fim_do_envio`).

No Windows, os arquivos podem ficar travados alguns instantes depois de fechar o projeto (o QGIS solta as conexões
OGR no laço de eventos): renomear e mandar para a Lixeira são tentados de novo por `QTimer`, com intervalos curtos,
sem travar a tela.
"""

from __future__ import annotations

import contextlib
import gc
import os
from typing import Callable, List, Optional

from qgis.core import Qgis, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QFile, QTimer

from ..core import log
from . import portatil, textos

# Esperas (ms) antes de cada tentativa de renomear: a primeira logo depois de o QGIS processar a troca de projeto.
ESPERAS_RENOMEAR = (50, 250, 500, 1000, 1500, 2500)
# Renomeada a pasta, nada dela está aberto: a Lixeira que falha é quase sempre a que não existe (pendrive).
ESPERAS_LIXEIRA = (0, 500)


def mover_para_lixeira(caminho: str) -> bool:
    """Manda `caminho` para a Lixeira (`QFile.moveToTrash`, Qt 5.15). False se o Qt não tem o método, se o volume
    não tem Lixeira ou se deu erro: aí nada é apagado."""
    mover = getattr(QFile, "moveToTrash", None)
    if mover is None:
        return False
    try:
        r = mover(caminho)
    except Exception as e:  # noqa: BLE001
        log.erro(f"base offline: Lixeira: {e}")
        return False
    ok = r[0] if isinstance(r, tuple) else r
    return bool(ok) and not os.path.lexists(caminho)


def _edicoes_abertas() -> list:
    return [c for c in QgsProject.instance().mapLayers().values()
            if isinstance(c, QgsVectorLayer) and c.isEditable() and c.isModified()]  # fmt: skip


class FimDoEnvio:
    """Um fim do envio em andamento. `base`: o `BaseOffline`; `informar(texto)`: a caixa com o desfecho;
    `ao_terminar()`: chamado no fim, deu certo ou não."""

    def __init__(self, base, pasta: str, informar: Callable[[str], None], ao_terminar: Callable[[], None]):
        self.b = base
        self.pasta = os.path.abspath(pasta)
        self.informar = informar
        self.ao_terminar = ao_terminar
        self.original = ""
        self.abriu: Optional[bool] = None
        self.alterados: List[str] = []
        self.novo = self.pasta
        self.onde = self.pasta
        self.lixeira = False
        self.terminou = False

    # --- 1 e 2: o original no lugar da cópia ------------------------------------------------------------------------
    def comecar(self) -> None:
        try:
            dados = portatil.ler(self.pasta)
        except portatil.PacoteInvalido as e:
            log.erro(f"base offline: fim do envio: {e} ({e.detalhe})")
            self._acabar()
            return
        if _edicoes_abertas() and not self.b._salvar_antes(_edicoes_abertas()):
            self.b._avisar(textos.SALVE_PARA_TERMINAR, Qgis.Warning, 0)
            self._acabar()
            return
        self.original = dados.get("projeto_origem") or ""
        self.alterados = portatil.arquivos_alterados(self.pasta, dados)
        self.novo = portatil.nome_sincronizado(self.pasta, portatil.data_local(dados.get("devolvido_em")))
        iface = self.b.iface
        QgsProject.instance().setDirty(False)  # a cópia nunca é gravada: nada de "Salvar o projeto?" ao trocar
        if self.original and os.path.isfile(self.original):
            try:
                self.abriu = bool(iface.addProject(self.original))
            except Exception as e:  # noqa: BLE001
                log.erro(f"base offline: abrir o projeto original: {e}")
                self.abriu = False
        if not self.abriu:
            if self.abriu is not None:
                log.erro(f"base offline: o projeto original não abriu: {self.original}")
            iface.newProject(False)
        if _mesmo(QgsProject.instance().fileName(), portatil.caminhos(self.pasta).pasta, dentro=True):
            QgsProject.instance().clear()  # a cópia não pode ficar aberta: os arquivos dela travariam a pasta
        self.b._largar()  # o `cleared` já devolveu a conta e o workspace da máquina; idempotente
        log.info(f"base offline: fim do envio de {self.pasta}: original {'aberto' if self.abriu else 'ausente'}; "
                 f"{len(self.alterados)} arquivos alterados")  # fmt: skip
        self._depois(ESPERAS_RENOMEAR[0], lambda: self._renomear(0))

    # --- 3: renomear --------------------------------------------------------------------------------------------------
    def _renomear(self, i: int) -> None:
        if self.novo == self.pasta:
            self.onde = self.pasta
            self._para_a_lixeira(0)
            return
        gc.collect()  # objetos Python que ainda seguram camadas da cópia
        try:
            os.rename(self.pasta, self.novo)
        except OSError as e:
            if i + 1 < len(ESPERAS_RENOMEAR):
                self._depois(ESPERAS_RENOMEAR[i + 1], lambda: self._renomear(i + 1))
                return
            log.erro(f"base offline: renomear {self.pasta} para {self.novo}: {e}")
            self.onde = self.pasta
            self._terminar()
            return
        self.onde = self.novo
        self._para_a_lixeira(0)

    # --- 4: Lixeira ---------------------------------------------------------------------------------------------------
    def _para_a_lixeira(self, i: int) -> None:
        if not portatil.vai_para_lixeira(self.onde, self.alterados):
            self._terminar()
            return
        if mover_para_lixeira(self.onde):
            self.lixeira = True
            self._terminar()
            return
        if i + 1 < len(ESPERAS_LIXEIRA):
            self._depois(ESPERAS_LIXEIRA[i + 1], lambda: self._para_a_lixeira(i + 1))
            return
        log.info(f"base offline: a pasta enviada não foi para a Lixeira: ficou em {self.onde}")
        self._terminar()

    # --- 5: dizer o que aconteceu -----------------------------------------------------------------------------------
    def _terminar(self) -> None:
        texto = textos.fim_do_envio(self.original, self.abriu, self.onde, self.lixeira, self.alterados)
        log.info(f"base offline: fim do envio: {texto}")
        try:
            if not self.abriu or self.alterados:
                self.informar(texto)
            elif self.lixeira:
                self.b._avisar(texto, Qgis.Success, 10)
            else:
                self.b._avisar(texto, Qgis.Info, 0)
        finally:
            self._acabar()

    def _acabar(self) -> None:
        self.terminou = True
        with contextlib.suppress(Exception):
            self.ao_terminar()

    @staticmethod
    def _depois(ms: int, f: Callable[[], None]) -> None:
        QTimer.singleShot(int(ms), f)


def _mesmo(arquivo: str, pasta: str, dentro: bool = False) -> bool:
    """O `arquivo` está na `pasta` (ou embaixo dela, com `dentro`)?"""
    if not arquivo:
        return False
    a = os.path.normcase(os.path.realpath(arquivo))
    p = os.path.normcase(os.path.realpath(pasta))
    return os.path.dirname(a) == p or (dentro and a.startswith(p + os.sep))
