"""Barra do Feixe e a permissão do Modo Offline: o botão Modo Offline só aparece para quem o supervisor liberou; com
a pasta convertida, a etiqueta e Enviar edições aparecem com ou sem a permissão; ao levar, a recusa do banco para antes
de qualquer coisa, com a frase curta.

Só roda com o Python do QGIS (pula sem ele). Os widgets precisam de um QApplication com interface, e o dos outros
testes do QGIS é sem interface: por isso a verificação roda num processo próprio.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap

import pytest

pytest.importorskip("qgis.PyQt.QtWidgets")

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_COMUM = """
import os, sys
sys.path.insert(0, {raiz!r})
from qgis.core import QgsApplication
QgsApplication.setPrefixPath(os.path.dirname(os.path.dirname(os.path.abspath(sys.executable))), True)
app = QgsApplication([], True)
app.initQgis()
from qgis.PyQt.QtGui import QIcon
from feixe.base_offline import controle
from feixe.base_offline.controle import BaseOffline
from feixe.core import permissao_offline
from feixe.core.ambiente import Ambiente
from feixe.ui.barra import BarraFeixe
amb = Ambiente("dev", "Dev", "#000", "127.0.0.1", 1, "x")


class Mensagens:
    def __init__(self):
        self.textos = []

    def pushMessage(self, titulo, texto, nivel=None, segundos=0):
        self.textos.append(texto)


class Iface:
    def __init__(self):
        self.mensagens = Mensagens()

    def mainWindow(self):
        return None

    def messageBar(self):
        return self.mensagens

    def layerTreeView(self):
        return None


class Plugin:
    def __init__(self):
        self.amb = amb
        self.iface = Iface()
        self.barra = BarraFeixe(amb)
        self.pode = False
        self.recusa = permissao_offline.SEM_PERMISSAO
        self.conferidas = 0

    def pode_levar(self):
        return self.pode

    def conferir_permissao_levar(self):
        self.conferidas += 1
        return self.recusa

    def pacote_ativo(self):
        return None

    def conta_efetiva(self):
        return "u_1"


p = Plugin()
base = BaseOffline(p, QIcon())
b = p.barra
"""


def _rodar(corpo: str) -> str:
    codigo = _COMUM.format(raiz=RAIZ) + textwrap.dedent(corpo)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_levar_so_com_permissao_e_enviar_sempre():
    saida = _rodar(
        """
        base.mostrar()
        assert not b.acao_offline.isVisible() and not b.acao_etiqueta_base.isVisible()
        p.pode = True
        base.mostrar()
        assert b.acao_offline.isVisible() and b.acao_bt_offline.isVisible()
        # No Modo Offline, a permissão tirada não esconde a etiqueta nem Enviar edições.
        p.pode = False
        base._estado.update(gpkg="levado.gpkg", folhas=1, alteracoes=3, pronto=True)
        base.mostrar()
        assert b.acao_etiqueta_base.isVisible() and b.acao_devolver.isVisible() and not b.acao_offline.isVisible()
        print("ok")
        """
    )
    assert saida.splitlines() == ["ok"]


def test_levar_sem_permissao_no_banco_para_com_a_frase_curta():
    saida = _rodar(
        """
        def nao_devia(*a, **k):
            raise AssertionError("passou da permissão")

        controle.prj.camadas_de_banco = nao_devia
        base.trabalhar_offline()
        assert p.conferidas == 1
        print(p.iface.mensagens.textos[-1])
        # Liberada: segue para o levar (aqui, até as camadas do projeto).
        p.recusa = None
        try:
            base.trabalhar_offline()
        except AssertionError as e:
            print(e)
        """
    )
    assert saida.splitlines() == ["Seu supervisor ainda não liberou o Modo Offline para você.", "passou da permissão"]


def test_etiqueta_conta_as_cargas_concluidas_e_se_atualiza_ao_concluir():
    saida = _rodar(
        """
        feitas = [0]
        base._concluidas = lambda gpkg: feitas[0]
        base._estado.update(gpkg="levado.gpkg", folhas=1, alteracoes=23, pronto=False)
        base.mostrar()
        print(b.etiqueta_base.text())
        feitas[0] = 2  # concluiu duas cargas: a barra avisa o Modo Offline
        base.cargas_mudaram()
        print(b.etiqueta_base.text())
        """
    )
    assert saida.splitlines() == [
        "Modo Offline · 1 folha · 23 edições · 0 cargas concluídas",
        "Modo Offline · 1 folha · 23 edições · 2 cargas concluídas",
    ]
