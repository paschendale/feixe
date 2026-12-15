"""Devolver da pasta portátil com o QGIS, com dublês no lugar do banco e da sincronização: levar na "máquina A",
devolver na "máquina B" com outra conta configurada (a base vai com a conta do pacote), os registros de recusa
copiados para o workspace da conta em B, o resumo por folha, a pasta devolvida; e a cópia velha da mesma pasta,
recusada. Mais a conta fixa nos parâmetros da base, a fonte da volta sem `authcfg` alheio e o `authcfg` das camadas
do Feixe com um pacote de outra conta.

Só roda com o Python do QGIS (pula sem ele); o QgsApplication é o da fixture `app` do conftest::

    /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 -m pytest -p no:cacheprovider \\
        tests/test_base_offline_devolver_qgis.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3

import pytest

from tests.test_base_offline_portatil_qgis import (  # noqa: I001 - prepara o QGIS headless antes de importar o resto
    AMB,
    CONTA,
    _icone,
    _levar,
    _maquina_a,
    _Plugin,
    _qgs,
)

qcore = pytest.importorskip("qgis.core")

from feixe.base_offline import controle, dialogos, marca, portatil, registro, textos  # noqa: E402
from feixe.base_offline import projeto as prj  # noqa: E402
from feixe.base_offline.controle import BaseOffline  # noqa: E402
from feixe.sync.workspace import Workspace  # noqa: E402

QgsProject = qcore.QgsProject
QgsDataSourceUri = qcore.QgsDataSourceUri
QgsApplication = qcore.QgsApplication


# --- dublês do banco do Feixe e da sincronização --------------------------------------------------------------------
class _BancoFeixe:
    """O `sync_log` da CCAR, só com as marcas de devolvido, e quem conectou."""

    def __init__(self):
        self.marcas = {}
        self.contas = []

    def conectar(self, cred):
        self.contas.append(cred[0])
        return _Conn(self)


class _Cur:
    def __init__(self, b, conn):
        self.b, self.conn, self.linha = b, conn, None

    def execute(self, sql, params=None):
        if sql == marca.SQL_CONSULTAR:
            m = self.b.marcas.get(params[0])
            self.linha = None if m is None else (m["em"], m["detalhe"])
        elif sql == marca.SQL_GRAVAR:
            self.conn.pendente = (params[1], {"em": "2026-12-15T16:05:00+00:00", "detalhe": json.loads(params[2])})

    def fetchone(self):
        return self.linha


class _Conn:
    def __init__(self, b):
        self.b, self.pendente = b, None

    def cursor(self):
        return _Cur(self.b, self)

    def commit(self):
        if self.pendente:
            self.b.marcas[self.pendente[0]] = self.pendente[1]
        self.pendente = None

    def rollback(self):
        self.pendente = None

    def close(self):
        pass


class _Sinc:
    """A sincronização: o push esvazia a outbox da pasta e registra uma recusa (com a folha), como o `push.enviar`."""

    def __init__(self, plugin):
        self.p = plugin
        self.rodadas = 0

    def sincronizar(self):
        self.rodadas += 1
        ws = self.p.workspace()
        with ws.transacao() as ex:
            ex.executar("DELETE FROM outbox")
            ex.registrar_log("carga_trabalho", "c-1", "update", "recusado",
                             {"motivo": "esta carga não está mais atribuída a você", "ref": {"folha": "2534-3"},
                              "local": {"valores": {"concluido": True}}})  # fmt: skip
        return {"estado": "ok"}


class _PluginB(_Plugin):
    def __init__(self, raiz, maquina):
        super().__init__(raiz, maquina)
        self.raiz = raiz
        self.sinc = _Sinc(self)

    def workspace_da_maquina(self, conta):
        return self._wse.caminho_da_maquina(conta)


@pytest.fixture
def resumos(monkeypatch):
    vistos = []

    class _Dlg:
        def __init__(self, parent, titulo, base, folhas, pendentes, fechar="Fechar"):
            vistos.append({"titulo": titulo, "base": base, "folhas": folhas, "pendentes": pendentes,
                           "fechar": fechar})  # fmt: skip

        def exec_(self):
            return 1

    monkeypatch.setattr(dialogos, "DialogoResumo", _Dlg)
    monkeypatch.setattr(BaseOffline, "_dialogo_devolver", lambda self, *a: dialogos.DialogoDevolver.DEVOLVER)
    return vistos


class _Lixeira:
    """`QFile.moveToTrash` de mentira: move para uma pasta do teste (nada vai para a Lixeira de verdade)."""

    def __init__(self, raiz):
        self.raiz = raiz
        self.itens = []
        self.falha = False  # um volume sem Lixeira (pendrive no Windows)

    def __call__(self, caminho):
        if self.falha:
            return False, ""
        os.makedirs(self.raiz, exist_ok=True)
        destino = os.path.join(self.raiz, os.path.basename(caminho))
        shutil.move(caminho, destino)
        self.itens.append(destino)
        return True, destino


@pytest.fixture
def lixeira(monkeypatch, tmp_path):
    from qgis.PyQt.QtCore import QFile

    lx = _Lixeira(str(tmp_path / "Lixeira"))
    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(lx))
    return lx


@pytest.fixture
def caixas(monkeypatch):
    """As caixas (`controle.informar`) que o Feixe mostraria."""
    vistas = []
    monkeypatch.setattr(controle, "informar", lambda janela, texto, *a, **k: vistas.append(texto))
    return vistas


def _esperar_fim(base, segundos=15.0):
    """Roda o laço de eventos até o fim do envio (agendado por QTimer) acabar."""
    import time

    limite = time.monotonic() + segundos
    QgsApplication.processEvents()
    while base._fim is not None and time.monotonic() < limite:
        QgsApplication.processEvents()
        time.sleep(0.02)
    assert base._fim is None, "o fim do envio não terminou"


def test_devolver_em_outra_maquina_com_a_conta_do_pacote(app, tmp_path, monkeypatch, resumos, lixeira, caixas):
    raiz_a, _ws_a, arquivo = _maquina_a(tmp_path)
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
    velha = str(tmp_path / "copia-velha")
    shutil.copytree(pasta, velha)  # alguém copiou a pasta antes de devolver

    # máquina B: outra conta configurada, e a conta do pacote também tem workspace aqui
    raiz_b = str(tmp_path / "maquinaB" / ".feixe")
    Workspace.abrir("dev", CONTA, "DF", raiz=raiz_b).fechar()
    banco = _BancoFeixe()
    monkeypatch.setattr(BaseOffline, "_conectar_feixe", lambda self, cred: banco.conectar(cred))
    pb = _PluginB(raiz_b, ("u_outra", "outra"))
    base_b = BaseOffline(pb, _icone())
    try:
        pr = QgsProject.instance()
        assert pr.read(os.path.join(pasta, "Meu Projeto.qgz"))
        base_b.projeto_aberto()
        assert pb.conta_efetiva() == CONTA
        # sem a senha da conta do pacote, nada vai (o diálogo do Feixe a pede; aqui a pessoa cancelou)
        base_b.devolver()
        assert banco.contas == [] and portatil.ler(pasta)["estado"] == portatil.OFFLINE
        pb.conta.guardar_senha(CONTA, "senha")  # o que o diálogo do Feixe faz
        base_b.devolver()
        assert banco.contas and set(banco.contas) == {CONTA}  # nunca a conta da máquina
        dados = portatil.ler(pasta)
        assert dados["estado"] == portatil.DEVOLVIDO and dados["base_gravada_em"] and dados["devolvido_em"]
        assert banco.marcas[dados["uuid"]]["detalhe"]["devolucao"] == dados["devolucao"]
        assert pb.sinc.rodadas == 1
        assert portatil.meta_workspace(portatil.caminhos(pasta).workspace)["pacote.estado"] == portatil.DEVOLVIDO
        r = resumos[-1]
        assert r["titulo"] == "Tudo enviado."
        assert "Folha 2534-3: 1 ação não aceita. Motivo: esta carga não está mais atribuída a você." in r["folhas"]
        assert r["fechar"] == textos.ABRIR_ORIGINAL  # o original existe neste disco: é o que abre ao fechar
        # o fim do envio: o original no lugar da cópia (que não foi gravada), a pasta renomeada e na Lixeira
        _esperar_fim(base_b)
        assert pr.fileName() == arquivo and pb.iface.abertos == [arquivo]
        assert prj.ler_propriedade() is None and base_b.gpkg_ativo() is None
        assert pb.conta.pacote is None and pb.conta_efetiva() == "u_outra"
        assert not os.path.exists(pasta) and len(lixeira.itens) == 1
        assert re.fullmatch(r"Hidrografia - Sincronizado - \d{4}-\d{2}-\d{2}", os.path.basename(lixeira.itens[0]))
        assert pb.iface.barra.mensagens[-1] == (
            "Edições enviadas. O projeto original foi aberto e a pasta do trabalho foi para a Lixeira."
        )
        assert caixas == []
        # a recusa também no workspace da conta em B, para ver depois que a pasta fechar
        con = sqlite3.connect(os.path.join(raiz_b, "dev", CONTA, "workspace.gpkg"))
        assert con.execute("SELECT count(*) FROM sync_log WHERE resultado = 'recusado'").fetchone()[0] == 1
        con.close()
        # Enviar de novo, já no original: nada a enviar
        base_b.devolver()
        assert pb.sinc.rodadas == 1
        pr.clear()

        # a cópia velha: recusada, sem sincronizar nada, e marcada devolvida
        assert pr.read(os.path.join(velha, "Meu Projeto.qgz"))
        base_b.projeto_aberto()
        assert base_b.gpkg_ativo() is not None
        base_b.devolver()
        dv = portatil.ler(velha)
        assert dv["estado"] == portatil.DEVOLVIDO and dv["copia_antiga"] is True
        assert pb.sinc.rodadas == 1
        assert any("Esta é uma cópia velha da pasta: o trabalho já foi enviado" in m for m in pb.iface.barra.mensagens)
        assert any("Abra a pasta mais nova; se não tiver, avise o supervisor." in m for m in pb.iface.barra.mensagens)
        assert prj.ler_propriedade() is None
        assert base_b._fim is None and os.path.isdir(velha)  # a cópia velha fica onde está, sem o fim do envio
        # o projeto da cópia velha é gravado depois da troca das camadas, nunca na mesma pilha do setDataSource
        copia_velha = os.path.join(velha, "Meu Projeto.qgz")
        assert "base_offline" in _qgs(copia_velha)
        import time

        limite = time.monotonic() + 5
        while "base_offline" in _qgs(copia_velha) and time.monotonic() < limite:
            QgsApplication.processEvents()
            time.sleep(0.02)
        assert "base_offline" not in _qgs(copia_velha)
        pr.clear()
    finally:
        QgsProject.instance().clear()
        base_b.encerrar()
        pb._wse.fechar()


# --- conta do pacote e fontes ---------------------------------------------------------------------------------------
def test_params_da_base_sempre_com_a_conta_do_pacote(app):
    c = {"host": "h", "port": 5432, "dbname": "bc", "user": "u_outra", "authcfg": "naoexiste", "service": "",
         "sslmode": ""}  # fmt: skip
    p = prj.params_conexao(c, AMB, (CONTA, "s1"), perguntar=False, senha_fonte="da_fonte", conta_fixa=CONTA)
    assert p["user"] == CONTA and p["password"] == "s1"  # nem o usuário nem a senha gravados na fonte
    c2 = dict(c, user=CONTA)
    assert prj.params_conexao(c2, AMB, None, perguntar=False, senha_fonte="sf", conta_fixa=CONTA)["password"] == "sf"
    sem = prj.params_conexao(c, AMB, ("u_outra", "x"), perguntar=False, conta_fixa=CONTA)
    assert sem["user"] == CONTA and sem["password"] is None  # a credencial de outra conta não serve
    # sem pacote, como antes: a credencial do Feixe só no mesmo banco
    assert prj.params_conexao(dict(c, user=""), AMB, ("u_maquina", "m"), perguntar=False)["password"] is None


def test_fonte_da_volta_sem_authcfg_de_outro_computador(app):
    fonte = (
        "dbname='bc' host=10.0.0.1 port=5432 authcfg=abc1234 key='id' srid=4674 type=Point "
        'checkPrimaryKeyUnicity=\'1\' table="bc"."loc" (geom)'
    )
    nova = QgsDataSourceUri(prj.fonte_nesta_maquina(fonte, CONTA))
    assert nova.authConfigId() == "" and nova.username() == CONTA and nova.password() == ""
    assert nova.table() == "loc" and nova.schema() == "bc" and nova.host() == "10.0.0.1"
    com = QgsDataSourceUri(prj.fonte_nesta_maquina(fonte, CONTA, "feixe01"))
    assert com.authConfigId() == "feixe01" and com.username() == ""
    sem_authcfg = "dbname='bc' host=10.0.0.1 port=5432 user='x' key='id' table=\"bc\".\"loc\" (geom)"
    assert prj.fonte_nesta_maquina(sem_authcfg, CONTA) == sem_authcfg


def test_authcfg_das_camadas_do_feixe_com_pacote_de_outra_conta(app, monkeypatch):
    from feixe.core import config
    from feixe.core.conta import ContaEfetiva
    from feixe.plugin import FeixePlugin

    monkeypatch.setattr(config, "authcfg_id", lambda amb: "cfgmaq")

    class _P:
        amb = AMB
        conta = ContaEfetiva(maquina=lambda _a: ("u_a", "s"))

    p = _P()
    assert FeixePlugin.authcfg_efetivo(p) == "cfgmaq"
    p.conta.usar_pacote("/x/feixe/workspace.gpkg", "u_a")
    assert FeixePlugin.authcfg_efetivo(p) == "cfgmaq"  # a mesma conta: o authcfg do Feixe desta máquina serve
    p.conta.usar_pacote("/x/feixe/workspace.gpkg", "u_b")
    assert FeixePlugin.authcfg_efetivo(p) == ""  # outra conta: essas camadas ficam de fora


# --- o fim do envio -------------------------------------------------------------------------------------------------
def _levada(tmp_path, monkeypatch):
    """A pasta do trabalho levada na máquina A (com o projeto original lá) e fechada."""
    raiz_a, _ws, arquivo = _maquina_a(tmp_path)
    monkeypatch.setattr(registro, "raiz_padrao", lambda: raiz_a)
    pa = _Plugin(raiz_a, (CONTA, "senha"))
    base_a = BaseOffline(pa, _icone())
    destino = str(tmp_path / "pendrive")
    os.makedirs(destino)
    open(os.path.join(destino, "outra coisa.txt"), "w").close()  # a pasta fica dentro: <Atividade> - Offline - <data>
    try:
        pasta = _levar(base_a, arquivo, destino)
        QgsProject.instance().clear()
    finally:
        base_a.encerrar()
        pa._wse.fechar()
    return pasta, arquivo


def _maquina_b(tmp_path, monkeypatch):
    raiz_b = str(tmp_path / "maquinaB" / ".feixe")
    banco = _BancoFeixe()
    monkeypatch.setattr(BaseOffline, "_conectar_feixe", lambda self, cred: banco.conectar(cred))
    pb = _PluginB(raiz_b, (CONTA, "senha"))
    return pb, BaseOffline(pb, _icone())


def _abrir(base, pasta):
    assert QgsProject.instance().read(os.path.join(pasta, "Meu Projeto.qgz"))
    base.projeto_aberto()


def test_fim_sem_o_projeto_original_neste_computador(app, tmp_path, monkeypatch, resumos, lixeira, caixas):
    pasta, arquivo = _levada(tmp_path, monkeypatch)
    portatil.marcar(pasta, projeto_origem="/outro/computador/Meu Projeto.qgz")  # o envio é feito em outra estação
    pb, base = _maquina_b(tmp_path, monkeypatch)
    try:
        _abrir(base, pasta)
        base.devolver()
        assert resumos[-1]["fechar"] == "Fechar"
        _esperar_fim(base)
        assert pb.iface.abertos == [""] and QgsProject.instance().fileName() == ""  # um projeto em branco
        assert QgsProject.instance().mapLayers() == {} and pb.conta.pacote is None
        assert not os.path.exists(pasta) and len(lixeira.itens) == 1
        assert os.path.basename(lixeira.itens[0]).startswith("Hidrografia - Sincronizado - ")
        assert caixas == [
            "Edições enviadas. O projeto original não está neste computador (estava em /outro/computador/Meu "
            "Projeto.qgz). A pasta do trabalho foi para a Lixeira."
        ]
    finally:
        QgsProject.instance().clear()
        base.encerrar()
        pb._wse.fechar()


def test_fim_com_arquivo_alterado_na_pasta_nao_vai_para_a_lixeira(app, tmp_path, monkeypatch, resumos, lixeira,
                                                                  caixas):  # fmt: skip
    pasta, arquivo = _levada(tmp_path, monkeypatch)
    pb, base = _maquina_b(tmp_path, monkeypatch)
    try:
        _abrir(base, pasta)
        csv = os.path.join(pasta, "insumos", "pontos.csv")  # um arquivo novo, que só existe na pasta
        with open(csv, "w") as f:
            f.write("x,y\n1,2\n")
        base.devolver()
        _esperar_fim(base)
        assert QgsProject.instance().fileName() == arquivo
        assert lixeira.itens == [] and not os.path.exists(pasta)
        renomeada = [n for n in os.listdir(os.path.dirname(pasta)) if " - Sincronizado - " in n]
        assert len(renomeada) == 1 and re.fullmatch(r"Hidrografia - Sincronizado - \d{4}-\d{2}-\d{2}", renomeada[0])
        onde = os.path.join(os.path.dirname(pasta), renomeada[0])
        assert os.path.isfile(os.path.join(onde, "insumos", "pontos.csv"))
        assert caixas == [
            "Edições enviadas. O projeto original foi aberto. Estes arquivos foram alterados só na pasta do trabalho: "
            f"insumos/pontos.csv. A pasta ficou em {onde}."
        ]
    finally:
        QgsProject.instance().clear()
        base.encerrar()
        pb._wse.fechar()


def test_fim_sem_lixeira_deixa_a_pasta_renomeada(app, tmp_path, monkeypatch, resumos, lixeira, caixas):
    pasta, arquivo = _levada(tmp_path, monkeypatch)
    lixeira.falha = True  # pendrive sem Lixeira
    pb, base = _maquina_b(tmp_path, monkeypatch)
    try:
        _abrir(base, pasta)
        base.devolver()
        _esperar_fim(base)
        assert QgsProject.instance().fileName() == arquivo and lixeira.itens == []
        renomeada = [n for n in os.listdir(os.path.dirname(pasta)) if " - Sincronizado - " in n]
        onde = os.path.join(os.path.dirname(pasta), renomeada[0])
        assert caixas == [] and pb.iface.barra.mensagens[-1] == (
            f"Edições enviadas. O projeto original foi aberto. A pasta do trabalho ficou em {onde}. Pode apagá-la."
        )
    finally:
        QgsProject.instance().clear()
        base.encerrar()
        pb._wse.fechar()


def test_pasta_ja_enviada_e_aberta_de_novo_faz_o_fim(app, tmp_path, monkeypatch, lixeira, caixas):
    """O caso da queda no Windows: a base e as cargas chegaram, a pasta ficou `devolvido`, mas a cópia continuou com
    as camadas no GeoPackage. Abri-la de novo (ou clicar em Enviar edições) termina o envio."""
    pasta, arquivo = _levada(tmp_path, monkeypatch)
    portatil.marcar(pasta, estado=portatil.DEVOLVIDO, base_gravada_em="2026-12-15T15:00:00+00:00",
                    devolvido_em="2026-12-15T15:01:00+00:00", devolucao="d-1")  # fmt: skip
    pb, base = _maquina_b(tmp_path, monkeypatch)
    try:
        _abrir(base, pasta)
        assert base._fim is not None  # agendado, fora do sinal de projeto aberto
        assert QgsProject.instance().fileName().startswith(pasta)
        _esperar_fim(base)
        assert QgsProject.instance().fileName() == arquivo and prj.ler_propriedade() is None
        assert len(lixeira.itens) == 1 and not os.path.exists(pasta)
        assert os.path.basename(lixeira.itens[0]).startswith("Hidrografia - Sincronizado - 2026-12-15")
        assert caixas == [] and pb.iface.barra.mensagens[-1].startswith("Edições enviadas.")
    finally:
        QgsProject.instance().clear()
        base.encerrar()
        pb._wse.fechar()


def test_outbox_que_esvazia_depois_faz_o_fim(app, tmp_path, monkeypatch, resumos, lixeira, caixas):
    """Enviar edições com a rede caindo nas cargas: a pasta fica aberta, com as camadas da base só para ver; a
    sincronização de segundo plano esvazia a outbox, e vêm o resumo e o fim do envio."""
    pasta, arquivo = _levada(tmp_path, monkeypatch)
    pb, base = _maquina_b(tmp_path, monkeypatch)
    pb.sinc.sincronizar = lambda: {"estado": "offline"}  # a rede cai depois da base
    try:
        _abrir(base, pasta)
        base.devolver()
        dados = portatil.ler(pasta)
        assert dados["estado"] == portatil.DEVOLVENDO and dados["base_gravada_em"]
        _esperar_fim(base)
        assert QgsProject.instance().fileName() == os.path.join(pasta, "Meu Projeto.qgz")  # continua aberta
        assert base.gpkg_ativo() is not None
        ws = pb.workspace()
        with ws.transacao() as ex:
            ex.executar("DELETE FROM outbox")  # o Trabalhador enviou
        base.sincronizou({"pendentes": 0})
        assert base._fim is not None
        _esperar_fim(base)
        assert resumos[-1]["titulo"] == "Tudo enviado." and resumos[-1]["fechar"] == textos.ABRIR_ORIGINAL
        assert QgsProject.instance().fileName() == arquivo and len(lixeira.itens) == 1
    finally:
        QgsProject.instance().clear()
        base.encerrar()
        pb._wse.fechar()
