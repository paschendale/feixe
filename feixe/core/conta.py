"""Conta efetiva: qual conta vale agora no Feixe, a da máquina ou a de um pacote portátil aberto.

Sem pacote, vale a conta configurada na máquina (`config.credenciais`, Authentication Manager), como sempre. Com um
pacote portátil aberto (a pasta do trabalho levado, aberta em outra máquina ou nesta), vale a conta do pacote,
sem mexer na conta configurada: a máquina pode ter outra conta, ou nenhuma.

A senha da conta do pacote, quando ela não é a da máquina, nunca é gravada: fica só na memória do QGIS, depois que a
pessoa a informa no diálogo do Feixe (só quando é preciso falar com o banco). Offline, nada pede senha: a execução usa
o workspace do pacote, que não precisa de banco.

Este módulo não importa o QGIS (a conta da máquina é lida por uma função injetável), para os testes rodarem sem ele.
"""

from __future__ import annotations

import os
import threading
from typing import Callable, Dict, NamedTuple, Optional, Tuple


class Pacote(NamedTuple):
    """O pacote portátil aberto: o caminho do workspace da pasta e a conta dona dele."""

    workspace: str
    conta: str


def _credenciais_da_maquina(amb) -> Optional[Tuple[str, str]]:
    from . import config  # importa o QGIS: só quando é a conta da máquina de verdade

    return config.credenciais(amb)


class ContaEfetiva:
    """Decide a conta (e, com ela, o workspace) que vale agora. Thread-safe: o servidor HTTP, a sincronização e a
    thread principal perguntam ao mesmo tempo."""

    def __init__(self, maquina: Optional[Callable[[object], Optional[Tuple[str, str]]]] = None):
        self._maquina = maquina or _credenciais_da_maquina
        self._trava = threading.Lock()
        self._pacote: Optional[Pacote] = None
        self._senhas: Dict[str, str] = {}  # conta -> senha, só em memória, durante a sessão do QGIS

    # --- pacote ---------------------------------------------------------------------------------------------------
    @property
    def pacote(self) -> Optional[Pacote]:
        return self._pacote

    def usar_pacote(self, caminho_workspace: str, conta: str) -> Pacote:
        if not caminho_workspace or not conta:
            raise ValueError("o pacote precisa do caminho do workspace e da conta")
        p = Pacote(os.path.abspath(caminho_workspace), conta)
        with self._trava:
            self._pacote = p
        return p

    def largar_pacote(self) -> Optional[Pacote]:
        with self._trava:
            p, self._pacote = self._pacote, None
        return p

    # --- conta e credencial ---------------------------------------------------------------------------------------
    def maquina(self, amb) -> Optional[Tuple[str, str]]:
        """A conta configurada na máquina (usuário, senha), ou None."""
        return self._maquina(amb)

    def conta(self, amb) -> Optional[str]:
        """A conta que vale agora (não precisa de senha nem de banco): a do pacote aberto, senão a da máquina."""
        p = self._pacote
        if p is not None:
            return p.conta
        cred = self._maquina(amb)
        return cred[0] if cred else None

    def credenciais(self, amb) -> Optional[Tuple[str, str]]:
        """(conta, senha) para falar com o banco, ou None. Sem pacote: a da máquina, como sempre. Com pacote: a senha
        informada nesta sessão, ou a da máquina quando a conta configurada é a mesma do pacote; senão None (a senha
        ainda não foi pedida)."""
        p = self._pacote
        if p is None:
            return self._maquina(amb)
        senha = self._senhas.get(p.conta)
        if senha:
            return p.conta, senha
        cred = self._maquina(amb)
        if cred and cred[0] == p.conta and cred[1]:
            return cred
        return None

    def precisa_senha(self, amb) -> bool:
        """Há um pacote aberto e a senha da conta dele não está à mão (nem na memória nem na máquina)."""
        return self._pacote is not None and self.credenciais(amb) is None

    def guardar_senha(self, conta: str, senha: str) -> None:
        """A senha de uma conta de pacote, testada no banco, guardada só na memória até o QGIS fechar."""
        if not conta or not senha:
            raise ValueError("conta e senha vazias")
        with self._trava:
            self._senhas[conta] = senha

    def esquecer_senha(self, conta: str) -> None:
        """A senha de uma conta não serviu mais (a base disse que está errada): sai da memória."""
        with self._trava:
            self._senhas.pop(conta, None)

    def esquecer_senhas(self) -> None:
        with self._trava:
            self._senhas.clear()


# A do plugin: o `core.db` e o plugin perguntam a ela.
atual = ContaEfetiva()
