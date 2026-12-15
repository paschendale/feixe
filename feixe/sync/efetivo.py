"""O workspace efetivo: o workspace aberto que vale agora, o da conta da máquina (em `~/.feixe`) ou o de um pacote
portátil aberto (o arquivo da pasta), e a troca segura entre eles.

A escolha da conta é do `core.conta.ContaEfetiva`; aqui ficam a abertura (pela UF gravada, sem banco; ou pela UF da
identidade que veio da CCAR, só para o workspace da máquina), a identidade guardada no workspace e a troca: fecha o
atual com checkpoint do WAL (a pasta pode ser copiada ou levada), abre o outro e avisa a sincronização (`usar`).

Sem QGIS: o plugin injeta o que depende dele (a UF da CCAR e o `Sincronizacao.usar`).
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
from typing import Callable, Dict, Optional

from . import workspace as wsmod
from .workspace import Workspace, WorkspaceRecusado


def _mesmo_arquivo(a: Optional[str], b: Optional[str]) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


class WorkspaceEfetivo:
    def __init__(
        self,
        amb,
        conta,
        usar: Callable[[Optional[Workspace]], None] = None,
        uf_da_ccar: Callable[[], Optional[str]] = None,
        raiz: Optional[str] = None,
    ):
        self.amb = amb
        self.conta = conta  # core.conta.ContaEfetiva
        self._usar = usar or (lambda ws: None)
        self._uf_da_ccar = uf_da_ccar or (lambda: None)
        self._raiz = raiz  # testes: outra raiz no lugar de ~/.feixe
        self._ws: Optional[Workspace] = None
        self.trava = threading.RLock()  # as threads do servidor HTTP e a da sincronização pedem ao mesmo tempo

    @property
    def atual(self) -> Optional[Workspace]:
        """O workspace aberto agora (None se nenhum), sem abrir nada."""
        return self._ws

    def caminho(self) -> Optional[str]:
        """O arquivo do workspace que vale agora: o do pacote aberto, senão o da conta da máquina em `~/.feixe`."""
        p = self.conta.pacote
        if p is not None:
            return p.workspace
        conta = self.conta.conta(self.amb)
        return wsmod.caminho(self.amb.nome, conta, self._raiz) if conta else None

    def caminho_da_maquina(self, conta: str) -> str:
        """O arquivo do workspace de uma conta em `~/.feixe` desta máquina (exista ou não), com ou sem pacote aberto."""
        return wsmod.caminho(self.amb.nome, conta, self._raiz)

    def _vale(self, conta: str, caminho: str) -> bool:
        ws = self._ws
        return ws is not None and ws.usuario == conta and _mesmo_arquivo(ws.caminho, caminho)

    def _abrir(self, caminho: str, conta: str, uf: str) -> Workspace:
        # O do pacote é o arquivo da pasta (talvez num pendrive): sem WAL e nunca recriado.
        portatil = self.conta.pacote is not None
        self._ws = Workspace.abrir(self.amb.nome, conta, uf, path=caminho, portatil=portatil)
        self._usar(self._ws)
        return self._ws

    # --- abrir e fechar -------------------------------------------------------------------------------------------
    def obter(self) -> Workspace:
        """O workspace da conta efetiva, aberto uma vez. Se o arquivo já existe, abre com a UF gravada nele (sem banco:
        a execução funciona offline); senão, com a UF da lotação no SGBC (precisa da CCAR, uma vez), e só para o
        workspace da máquina: o de um pacote vem pronto na pasta."""
        conta = self.conta.conta(self.amb)
        if not conta:
            raise RuntimeError("usuário e senha ainda não configurados")
        with self.trava:
            caminho = self.caminho()
            if self._vale(conta, caminho):
                return self._ws
            self.fechar()
            uf = wsmod.uf_gravada(caminho)
            if not uf:
                if self.conta.pacote is not None:
                    raise WorkspaceRecusado(f"o workspace do pacote portátil não está em {caminho}")
                uf = self._uf_da_ccar()  # pode abrir o workspace (guardar_eu)
                if self._vale(conta, caminho):
                    return self._ws
            if not uf:
                raise RuntimeError("a conta não tem UF de lotação no SGBC: sem ela não há escopo para sincronizar")
            return self._abrir(caminho, conta, uf)

    def abrir_gravado(self) -> Optional[Workspace]:
        """Abre o workspace efetivo se ele já existe (pela UF gravada), sem ir ao banco; senão, nada."""
        conta = self.conta.conta(self.amb)
        if not conta:
            return None
        with self.trava:
            caminho = self.caminho()
            if self._vale(conta, caminho):
                return self._ws
            uf = wsmod.uf_gravada(caminho)
            if not uf:
                return None
            self.fechar()
            return self._abrir(caminho, conta, uf)

    def fechar(self, checkpoint: bool = False) -> None:
        with self.trava:
            self._usar(None)
            if self._ws is not None:
                self._ws.fechar(checkpoint=checkpoint)
                self._ws = None

    # --- identidade ----------------------------------------------------------------------------------------------
    def guardar_eu(self, eu: Dict) -> None:
        """A identidade veio da CCAR: fica no workspace (meta), para a execução abrir offline com os mesmos papéis. UF
        diferente da do workspace (lotação mudou) reabre, e o workspace é recriado levando a outbox (D-114)."""
        conta = self.conta.conta(self.amb)
        if not conta or eu.get("conta") != conta or not eu.get("uf"):
            return
        with self.trava:
            caminho = self.caminho()
            if self.conta.pacote is not None:
                # A pasta portátil nunca é recriada: lotação nova não troca a UF dela (vale quando o trabalho voltar
                # ao workspace da máquina).
                uf = self._ws.uf if self._vale(conta, caminho) else wsmod.uf_gravada(caminho)
                if uf != eu["uf"]:
                    return
            if self._ws is not None and (self._ws.uf != eu["uf"] or not self._vale(conta, caminho)):
                self.fechar()
            if self._ws is None:
                self._abrir(caminho, conta, eu["uf"])
            with self._ws.transacao() as ex:
                ex.definir_meta("eu", json.dumps(eu, ensure_ascii=False, default=str))

    def eu_guardado(self) -> Optional[Dict]:
        """A identidade guardada no workspace efetivo. Só abre um workspace que já existe (pela UF gravada): sem ele não
        há o que ler, e ir ao banco aqui seria pedir à CCAR que não respondeu."""
        conta = self.conta.conta(self.amb)
        if not conta:
            return None
        if self._ws is None and not wsmod.uf_gravada(self.caminho()):
            return None
        try:
            ws = self.obter()
        except Exception:  # noqa: BLE001 - sem workspace, sem identidade guardada
            return None
        with ws.leitura() as ex:
            texto = ex.meta("eu")
        return json.loads(texto) if texto else None

    # --- pacote portátil -----------------------------------------------------------------------------------------
    def usar_pacote(self, caminho_workspace: str, conta: str) -> Workspace:
        """Passa a valer o workspace da pasta do pacote, com a conta dele. O atual fecha com checkpoint do WAL. Se o
        do pacote não abre (não existe, é de outro ambiente ou de outra conta), volta ao que valia antes e repassa o
        erro."""
        caminho = os.path.abspath(caminho_workspace)
        uf = wsmod.uf_gravada(caminho)
        if not uf:
            raise WorkspaceRecusado(f"{caminho} não é um workspace do Feixe")
        with self.trava:
            anterior = self.conta.pacote
            self.fechar(checkpoint=True)
            self.conta.usar_pacote(caminho, conta)
            try:
                return self._abrir(caminho, conta, uf)
            except Exception:
                self._ws = None
                self._usar(None)
                if anterior is None:
                    self.conta.largar_pacote()
                else:
                    self.conta.usar_pacote(anterior.workspace, anterior.conta)
                with contextlib.suppress(Exception):  # o erro que importa é o do pacote
                    self.abrir_gravado()
                raise

    def largar_pacote(self) -> Optional[Workspace]:
        """Volta a valer o workspace da conta da máquina (o do pacote fecha com checkpoint do WAL). Devolve o workspace
        da máquina já aberto, ou None se ela não tem (ainda) workspace ou conta."""
        with self.trava:
            if self.conta.pacote is None:
                return self._ws
            self.fechar(checkpoint=True)
            self.conta.largar_pacote()
            return self.abrir_gravado()
