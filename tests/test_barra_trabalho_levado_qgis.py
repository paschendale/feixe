"""Barra do Feixe no Modo Offline: a etiqueta e Enviar edições ficam no começo da barra e não caem no menu `»` da
janela estreita; o diálogo de senha da conta fixa fala português e mostra o aviso em vermelho.

Só roda com o Python do QGIS (pula sem ele). Os widgets precisam de um QApplication com interface, e o dos outros
testes do QGIS é sem interface: por isso cada verificação roda num processo próprio.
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
import sys
sys.path.insert(0, {raiz!r})
from qgis.PyQt.QtWidgets import QApplication, QMainWindow, QToolBar
app = QApplication([])
from feixe.core.ambiente import Ambiente
from feixe.ui.barra import BarraFeixe, DialogoCredenciais, frase_de_conexao
amb = Ambiente("dev", "Dev", "#000", "127.0.0.1", 1, "x")
"""


def _rodar(corpo: str) -> str:
    codigo = _COMUM.format(raiz=RAIZ) + textwrap.dedent(corpo)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_etiqueta_e_enviar_no_comeco_e_sempre_visiveis_na_janela_estreita():
    saida = _rodar(
        """
        w = QMainWindow()
        outra = QToolBar("outra")
        for i in range(15):
            outra.addAction(f"A{i}")
        w.addToolBar(outra)
        b = BarraFeixe(amb)
        w.addToolBar(b)
        b.mostrar_atividade("Hidro", "Hidrografia · 2534-3 · 12/40")
        b.mostrar_cq({"amostras": 3, "ciencia": 1}, "execucao")
        b.mostrar_base("pronto", "Modo Offline · 2 folhas · 37 edições · 2 cargas concluídas")
        assert b.actions()[0] is b.acao_etiqueta_base  # antes de Conectar
        for largura in (1600, 700, 300):
            w.resize(largura, 300)
            w.show()
            app.processEvents()
            assert b.bloco_levado.isVisible() and b.bt_devolver.isVisible(), largura
        # A janela estreita corta pelo fim: Próxima carga foi para o menu, o bloco não.
        assert not b.widgetForAction(b.acao_proxima).isVisible()
        print(b.bt_devolver.text(), b.etiqueta_base.text(), sep="|")
        b.mostrar_base("offline", "Modo Offline · 1 folha · 3 edições · 0 cargas concluídas")
        app.processEvents()
        assert b.etiqueta_base.isVisible() and not b.bt_devolver.isVisible()
        assert "Enviar edições" in b.etiqueta_base.toolTip()
        b.mostrar_base("online")
        app.processEvents()
        assert not b.bloco_levado.isVisible() and b.acao_offline.isVisible()
        print(b.acao_offline.text())
        b.mostrar_base(None)
        assert not b.acao_etiqueta_base.isVisible() and not b.acao_offline.isVisible()
        """
    )
    assert saida.splitlines() == [
        "Enviar edições|Modo Offline · 2 folhas · 37 edições · 2 cargas concluídas",
        "Modo Offline",
    ]


def test_dialogo_da_senha_com_conta_fixa_aviso_e_botoes_em_portugues():
    saida = _rodar(
        """
        from qgis.PyQt.QtWidgets import QDialogButtonBox, QPushButton
        testes = []
        def testar(u, s):
            testes.append((u, s))
            return {"ok": False, "erro": 'FATAL:  password authentication failed for user "u_1"'}
        d = DialogoCredenciais(amb, "u_1", testar, conta_fixa=True, aviso="Senha incorreta.")
        print(d.windowTitle())
        print(d.aviso.text(), d.aviso.isHidden(), sep="|")
        print(sorted(b.text() for b in d.findChildren(QPushButton)))
        assert not d.ed_usuario.isEnabled() and "u_1" in d.msg.text()
        d.ed_senha.setText("errada")
        d._ao_aceitar()
        assert testes == [("u_1", "errada")] and d.result() == 0
        print(d.aviso.text(), "password authentication" in d.aviso.toolTip(), sep="|")
        sem = DialogoCredenciais(amb, "", testar)
        print(sem.aviso.isHidden(), sorted(b.text() for b in sem.findChildren(QPushButton)))
        """
    )
    assert saida.splitlines() == [
        "Feixe: digite a senha",
        "Senha incorreta.|False",
        "['Cancelar', 'Entrar']",
        "Senha incorreta. Tente de novo.|True",
        "True ['Cancelar', 'Testar e salvar']",
    ]


def test_frase_de_conexao_traduz_os_casos_comuns():
    from feixe.ui.barra import frase_de_conexao

    assert frase_de_conexao('FATAL:  password authentication failed for user "x"') == "Senha incorreta. Tente de novo."
    assert frase_de_conexao("FATAL:  autenticação do tipo senha falhou para o usuário") == (
        "Senha incorreta. Tente de novo."
    )
    assert frase_de_conexao(
        "could not connect to server: Connection refused\n\tIs the server running on host"
    ).startswith("Sem rede do IBGE.")
    assert frase_de_conexao("timeout expired").startswith("Sem rede do IBGE.")
    assert frase_de_conexao("algo estranho") == "Não deu certo."
