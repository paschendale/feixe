"""Diálogos mínimos do CQ (Não conforme, Registrar ocorrência) chamados como o plugin chama, sem o QGIS.

O plugin guarda os diálogos em lambdas trocáveis (`self.pedir_observacao`), e os testes de fluxo trocam o lambda
inteiro: o caminho real (lambda -> função de ui/barra.py -> QInputDialog) nunca rodava fora do QGIS. Aqui o Qt é
falso, a função é a de verdade e o lambda é o mesmo texto de plugin.py.
"""

from __future__ import annotations

import ast
import importlib
import pathlib
import sys
import types

import pytest

PLUGIN = pathlib.Path(__file__).resolve().parent.parent / "feixe" / "plugin.py"


class _Qualquer:
    """Classe genérica do Qt falso: aceita qualquer construção e qualquer atributo."""

    def __init__(self, *a, **k):
        pass

    def __getattr__(self, nome):
        return _Qualquer()

    def __call__(self, *a, **k):
        return _Qualquer()


def _modulo_falso(nome):
    m = types.ModuleType(nome)
    m.__getattr__ = lambda attr: type(attr, (_Qualquer,), {})
    return m


class _Dialogo:
    """QInputDialog falso: guarda o que foi pedido e devolve a resposta combinada."""

    resposta = ("", True)
    chamadas = []

    @classmethod
    def getText(cls, parent, titulo, rotulo, modo, texto):
        cls.chamadas.append(("getText", parent, titulo, texto))
        return cls.resposta

    @classmethod
    def getMultiLineText(cls, parent, titulo, rotulo, texto):
        cls.chamadas.append(("getMultiLineText", parent, titulo, texto))
        return cls.resposta


@pytest.fixture
def barra(monkeypatch):
    for nome in ("qgis", "qgis.PyQt", "qgis.PyQt.QtCore", "qgis.PyQt.QtGui", "qgis.PyQt.QtWidgets"):
        monkeypatch.setitem(sys.modules, nome, _modulo_falso(nome))
    sys.modules["qgis.PyQt.QtCore"].pyqtSignal = lambda *a: None
    sys.modules["qgis.PyQt.QtWidgets"].QInputDialog = _Dialogo
    sys.modules["qgis.PyQt.QtWidgets"].QLineEdit = types.SimpleNamespace(Normal=0)
    monkeypatch.delitem(sys.modules, "feixe.ui.barra", raising=False)
    mod = importlib.import_module("feixe.ui.barra")
    monkeypatch.delitem(sys.modules, "feixe.ui.barra")
    _Dialogo.chamadas = []
    _Dialogo.resposta = ("", True)
    return mod


def _lambda_do_plugin(atributo, barra):
    """O lambda que FeixePlugin.__init__ guarda em `self.<atributo>`, avaliado com o módulo barra real."""
    janela = object()
    for n in ast.walk(ast.parse(PLUGIN.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Assign) and any(
            isinstance(t, ast.Attribute) and t.attr == atributo and getattr(t.value, "id", "") == "self"
            for t in n.targets
        ):
            ns = {
                "self": types.SimpleNamespace(iface=types.SimpleNamespace(mainWindow=lambda: janela)),
                "pedir_observacao": barra.pedir_observacao,
                "pedir_anotacao": barra.pedir_anotacao,
                "avisar_troca_de_atividade": barra.avisar_troca_de_atividade,
            }
            return eval(compile(ast.Expression(n.value), str(PLUGIN), "eval"), ns), janela
    raise AssertionError(f"self.{atributo} não encontrado em plugin.py")


def test_nao_conforme_abre_o_dialogo_com_a_observacao_atual(barra):
    # Como nao_conforme chama: self.pedir_observacao((atual or {}).get("observacao") or "").
    pedir, janela = _lambda_do_plugin("pedir_observacao", barra)
    _Dialogo.resposta = ("  área vetorizada além do limite  ", True)
    assert pedir("já anotada") == "área vetorizada além do limite"
    assert _Dialogo.chamadas == [("getText", janela, "Não conforme", "já anotada")]
    # Amostra nova (sem observação) e cancelar: None, nada é avaliado.
    _Dialogo.resposta = ("", False)
    assert pedir("") is None
    assert _Dialogo.chamadas[-1][3] == ""


def test_registrar_ocorrencia_abre_o_dialogo(barra):
    pedir, janela = _lambda_do_plugin("pedir_anotacao", barra)
    _Dialogo.resposta = ("faltou drenagem", True)
    assert pedir("Área Densamente Edificada", "2605-2") == ("Área Densamente Edificada", "faltou drenagem")
    assert _Dialogo.chamadas[-1][:3] == ("getMultiLineText", janela, "Registrar ocorrência")
    # Um elemento só na passagem: o mesmo diálogo de anotação, sem escolha.
    assert pedir("Omissão", "2605-2", ["Omissão"]) == ("Omissão", "faltou drenagem")
    _Dialogo.resposta = ("", False)
    assert pedir("Omissão", "2605-2") is None


class _DialogoOcorrencia:
    """DialogoOcorrencia falso: guarda os elementos e devolve a escolha combinada."""

    aceito, escolha, ultimo = True, ("Comissão", "sobrando"), None

    def __init__(self, parent, elemento, folha, elementos):
        self.args = (parent, elemento, folha, list(elementos))
        _DialogoOcorrencia.ultimo = self

    def exec_(self):
        return 1 if _DialogoOcorrencia.aceito else 0

    def resultado(self):
        return _DialogoOcorrencia.escolha


def test_registrar_ocorrencia_escolhe_o_elemento(barra, monkeypatch):
    pedir, janela = _lambda_do_plugin("pedir_anotacao", barra)
    monkeypatch.setattr(barra, "DialogoOcorrencia", _DialogoOcorrencia)
    monkeypatch.setattr(barra.QDialog, "Accepted", 1, raising=False)
    assert pedir("Omissão", "2534-1", ["Comissão", "Omissão"]) == ("Comissão", "sobrando")
    assert _DialogoOcorrencia.ultimo.args == (janela, "Omissão", "2534-1", ["Comissão", "Omissão"])
    # O elemento da amostra sempre entra na lista (amostra de elemento sem plano no workspace).
    pedir("Acurácia temporal", "2534-1", ["Comissão", "Omissão"])
    assert _DialogoOcorrencia.ultimo.args[3] == ["Acurácia temporal", "Comissão", "Omissão"]
    _DialogoOcorrencia.aceito = False
    assert pedir("Omissão", "2534-1", ["Comissão", "Omissão"]) is None
    _DialogoOcorrencia.aceito = True


class _Caixa:
    """QMessageBox falso: guarda o que foi montado e o exec_."""

    Information, AcceptRole = 1, 0
    ultima = None

    def __init__(self, parent=None):
        self.parent, self.botoes, self.executada = parent, [], False
        _Caixa.ultima = self

    def setIcon(self, i):
        pass

    def setWindowTitle(self, t):
        self.titulo = t

    def setTextFormat(self, f):
        pass

    def setText(self, t):
        self.texto = t

    def addButton(self, texto, papel):
        self.botoes.append(texto)
        return texto

    def setDefaultButton(self, b):
        self.padrao = b

    def setEscapeButton(self, b):
        self.esc = b

    def exec_(self):
        self.executada = True


def test_troca_de_atividade_abre_o_aviso_com_um_botao(barra, monkeypatch):
    """D-213: o aviso da troca automática tem um botão só, que também é o do Esc: a troca não é uma pergunta."""
    monkeypatch.setattr(barra, "QMessageBox", _Caixa)
    monkeypatch.setattr(barra, "Qt", types.SimpleNamespace(RichText=1))
    avisar, janela = _lambda_do_plugin("avisar_troca", barra)
    avisar({"titulo": "Atividade terminada", "texto": "Você terminou X.", "botao": "Ir para Y"})
    c = _Caixa.ultima
    assert c.parent is janela and c.executada and c.botoes == ["Ir para Y"] and c.padrao == c.esc == "Ir para Y"
    assert c.titulo == "Feixe · Atividade terminada" and c.texto == "Você terminou X."
