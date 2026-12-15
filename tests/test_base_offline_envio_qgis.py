"""O envio com retorno visual, com o QGIS: a janela de progresso (abre no clique, mostra cada passo, some nos
diálogos, fecha quando o resumo aparece e também num erro), o trabalho pesado numa thread, um envio por vez e o teste de
segundo plano que espera o envio acabar.

Só roda com o Python do QGIS (pula sem ele)::

    /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 -m pytest -p no:cacheprovider \\
        tests/test_base_offline_envio_qgis.py
"""

from __future__ import annotations

import os
import shutil
import threading

import pytest

from tests.test_base_offline_portatil_qgis import (  # noqa: I001 - prepara o QGIS headless antes de importar o resto
    CONTA,
    _icone,
    _levar,
    _maquina_a,
    _Plugin,
)

qcore = pytest.importorskip("qgis.core")

from feixe.base_offline import controle, devolucao, dialogos, progresso, registro  # noqa: E402
from feixe.base_offline.controle import BaseOffline  # noqa: E402
from feixe.sync.workspace import Workspace  # noqa: E402
from qgis.PyQt.QtCore import QEvent, Qt  # noqa: E402
from qgis.PyQt.QtGui import QKeyEvent  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication, QPushButton  # noqa: E402

from tests.test_base_offline_devolver_qgis import _BancoFeixe, _esperar_fim, _PluginB  # noqa: E402

QgsProject = qcore.QgsProject


# --- thread e janela ------------------------------------------------------------------------------------------------
def test_em_thread_roda_fora_da_principal_e_devolve_resultado_e_erro(app):
    principal = threading.current_thread()
    onde = []

    def trabalho(x):
        onde.append(threading.current_thread())
        return x * 2

    assert progresso.em_thread(trabalho, 21) == 42
    assert onde and onde[0] is not principal

    def falha():
        raise ValueError("o banco caiu")

    with pytest.raises(ValueError, match="o banco caiu"):
        progresso.em_thread(falha)


def test_janela_sem_cancelar_e_que_nao_fecha_pelo_esc(app):
    p = progresso.Progresso(None)
    try:
        p.passo(progresso.CONFERINDO)
        assert p.visivel and p.d.labelText() == progresso.CONFERINDO
        assert p.d.findChildren(QPushButton) == []  # nada de "Cancelar"
        assert p.d.maximum() == 0  # sem contagem: a barra só anda
        QApplication.sendEvent(p.d, QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
        p.d.close()
        assert p.visivel  # nem o Esc nem o X fecham
        assert p.rodar(progresso.GRAVANDO, lambda: "ok") == "ok" and p.d.labelText() == progresso.GRAVANDO
        p.esconder()
        assert not p.visivel
        p.passo(progresso.ENVIANDO_CARGAS)
        assert p.visivel
    finally:
        p.fechar()
    assert not p.visivel and p.d is None
    assert p.passos == [progresso.CONFERINDO, progresso.GRAVANDO, progresso.ENVIANDO_CARGAS]
    # sem janela: a função roda ali mesmo, sem thread
    assert progresso.NADA.rodar("x", threading.current_thread) is threading.current_thread()


# --- a janela no envio de uma pasta ---------------------------------------------------------------------------------
EVENTOS = []


class _Gravador(progresso.Progresso):
    """O progresso de verdade, anotando o que acontece com a janela."""

    def passo(self, texto):
        EVENTOS.append(("passo", texto))
        super().passo(texto)

    def esconder(self):
        if self.visivel:
            EVENTOS.append(("esconder",))
        super().esconder()

    def fechar(self):
        if self.d is not None:
            EVENTOS.append(("fechar",))
        super().fechar()


@pytest.fixture
def gravador(monkeypatch):
    EVENTOS.clear()
    monkeypatch.setattr(progresso, "Progresso", _Gravador)
    vistos = []

    class _Resumo:
        def __init__(self, parent, titulo, *a, **k):
            # a janela de progresso já fechou quando o resumo aparece
            abertas = [w for w in QApplication.topLevelWidgets() if isinstance(w, progresso._Janela) and w.isVisible()]
            EVENTOS.append(("resumo", len(abertas)))
            vistos.append(titulo)

        def exec_(self):
            return 1

    def dialogo(self, *a):
        EVENTOS.append(("dialogo", any(isinstance(w, progresso._Janela) and w.isVisible()
                                       for w in QApplication.topLevelWidgets())))  # fmt: skip
        return dialogos.DialogoDevolver.DEVOLVER

    monkeypatch.setattr(dialogos, "DialogoResumo", _Resumo)
    monkeypatch.setattr(BaseOffline, "_dialogo_devolver", dialogo)
    monkeypatch.setattr(controle, "informar", lambda *a, **k: EVENTOS.append(("caixa",)))
    from qgis.PyQt.QtCore import QFile

    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(lambda c: (False, "")))
    return vistos


def _pasta_em_b(tmp_path, monkeypatch):
    raiz_a, _ws, arquivo = _maquina_a(tmp_path)
    monkeypatch.setattr(registro, "raiz_padrao", lambda: raiz_a)
    pa = _Plugin(raiz_a, (CONTA, "senha"))
    base_a = BaseOffline(pa, _icone())
    destino = str(tmp_path / "pendrive")
    os.makedirs(destino)
    try:
        pasta = _levar(base_a, arquivo, destino)
        QgsProject.instance().clear()
    finally:
        base_a.encerrar()
        pa._wse.fechar()
    raiz_b = str(tmp_path / "maquinaB" / ".feixe")
    Workspace.abrir("dev", CONTA, "DF", raiz=raiz_b).fechar()
    pb = _PluginB(raiz_b, (CONTA, "senha"))
    base_b = BaseOffline(pb, _icone())
    assert QgsProject.instance().read(os.path.join(pasta, "Meu Projeto.qgz"))
    base_b.projeto_aberto()
    return pasta, pb, base_b


def test_janela_do_clique_ao_resumo_e_no_fim_do_envio(app, tmp_path, monkeypatch, gravador):
    banco_feixe = _BancoFeixe()
    monkeypatch.setattr(BaseOffline, "_conectar_feixe", lambda self, cred: banco_feixe.conectar(cred))
    threads = []
    orig = BaseOffline._consultar_marca

    def marca_na_thread(self, uid, cred):
        threads.append(threading.current_thread() is threading.main_thread())
        return orig(self, uid, cred)

    monkeypatch.setattr(BaseOffline, "_consultar_marca", marca_na_thread)
    pasta, pb, base = _pasta_em_b(tmp_path, monkeypatch)
    try:
        base.devolver()
        assert threads == [False]  # a consulta ao banco não rodou na thread principal
        assert ("dialogo", False) in EVENTOS  # a janela sai da frente do diálogo de conferência
        passos = [e[1] for e in EVENTOS if e[0] == "passo"]
        assert passos[0] == progresso.CONFERINDO  # o primeiro passo, logo no clique
        assert progresso.GRAVANDO in passos and progresso.ENVIANDO_CARGAS in passos
        i_resumo = EVENTOS.index(("resumo", 0))  # quando o resumo aparece, nenhuma janela de progresso aberta
        assert ("fechar",) in EVENTOS[:i_resumo]
        assert base._prog is progresso.NADA
        # o fim do envio: "Abrindo o projeto original…" até o desfecho
        assert ("passo", progresso.ABRINDO_ORIGINAL) in EVENTOS[i_resumo:]
        _esperar_fim(base)
        assert EVENTOS[-1] == ("fechar",) or EVENTOS[-2:] == [("fechar",), ("caixa",)]
        assert base._prog_fim is progresso.NADA
        assert not [w for w in QApplication.topLevelWidgets() if isinstance(w, progresso._Janela) and w.isVisible()]
    finally:
        QgsProject.instance().clear()
        base.encerrar()
        pb._wse.fechar()
        shutil.rmtree(pasta, ignore_errors=True)


def test_janela_fecha_num_erro(app, tmp_path, monkeypatch, gravador):
    pasta, pb, base = _pasta_em_b(tmp_path, monkeypatch)
    try:
        # o banco do Feixe não responde: aviso na barra, nada enviado, janela fechada
        def fora(self, cred):
            raise OSError("could not connect to server: Connection refused")

        monkeypatch.setattr(BaseOffline, "_conectar_feixe", fora)
        base.devolver()
        assert EVENTOS[0] == ("passo", progresso.CONFERINDO) and EVENTOS[-1] == ("fechar",)
        assert base._prog is progresso.NADA

        # um erro inesperado no meio também fecha a janela (e sobe)
        EVENTOS.clear()

        def quebra(pasta_, passos):
            passos.b._prog.passo(progresso.CONFERINDO)
            raise RuntimeError("inesperado")

        monkeypatch.setattr(devolucao, "devolver_pasta", quebra)
        with pytest.raises(RuntimeError):
            base.devolver()
        assert EVENTOS[-1] == ("fechar",) and base._prog is progresso.NADA
        assert not [w for w in QApplication.topLevelWidgets() if isinstance(w, progresso._Janela) and w.isVisible()]
    finally:
        QgsProject.instance().clear()
        base.encerrar()
        pb._wse.fechar()
        shutil.rmtree(pasta, ignore_errors=True)


def test_um_envio_por_vez_e_o_segundo_plano_espera(app, tmp_path, monkeypatch):
    pb = _Plugin(str(tmp_path / ".feixe"), (CONTA, "senha"))
    base = BaseOffline(pb, _icone())
    try:
        chamadas = []
        monkeypatch.setattr(BaseOffline, "_enviar", lambda self: (chamadas.append(1), self.devolver()))
        monkeypatch.setattr(BaseOffline, "_ensaiar", lambda *a: pytest.fail("o segundo plano não pode ensaiar agora"))
        base.devolver()  # o clique de novo, durante o envio, não abre outro
        assert chamadas == [1] and base._prog is progresso.NADA
        base._estado["gpkg"] = str(tmp_path / "x.gpkg")
        base._prog = progresso.Progresso(None)
        base.verificar_fundo()  # com o envio em andamento, o teste de segundo plano fica para depois
        base._prog.fechar()
        base._prog = progresso.NADA
    finally:
        base.encerrar()
        pb._wse.fechar()
