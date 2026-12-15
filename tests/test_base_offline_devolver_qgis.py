"""Devolver da pasta portátil com o QGIS, com dublês no lugar do banco e da sincronização: levar na "máquina A",
devolver na "máquina B" com outra conta configurada (a base vai com a conta do pacote), os registros de recusa
copiados para o workspace da conta em B, o resumo por folha, a pasta devolvida; e a cópia velha da mesma pasta,
recusada. Mais a conta fixa nos parâmetros da base, a fonte da volta sem `authcfg` alheio e o `authcfg` das camadas
do Feixe com um pacote de outra conta.

Só roda com o Python do QGIS (pula sem ele), isolado neste processo::

    /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 -m pytest -p no:cacheprovider \\
        tests/test_base_offline_devolver_qgis.py
"""

from __future__ import annotations

import json
import os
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
    app,  # noqa: F401 - fixture
)

qcore = pytest.importorskip("qgis.core")

from feixe.base_offline import dialogos, marca, portatil, registro  # noqa: E402
from feixe.base_offline import projeto as prj  # noqa: E402
from feixe.base_offline.controle import BaseOffline  # noqa: E402
from feixe.sync.workspace import Workspace  # noqa: E402

QgsProject = qcore.QgsProject
QgsDataSourceUri = qcore.QgsDataSourceUri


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
        def __init__(self, parent, titulo, base, folhas, pendentes, abrir_original=None):
            vistos.append({"titulo": titulo, "base": base, "folhas": folhas, "pendentes": pendentes,
                           "abrir": abrir_original})  # fmt: skip

        def exec_(self):
            return 1

    monkeypatch.setattr(dialogos, "DialogoResumo", _Dlg)
    monkeypatch.setattr(BaseOffline, "_dialogo_devolver", lambda self, *a: dialogos.DialogoDevolver.DEVOLVER)
    return vistos


def test_devolver_em_outra_maquina_com_a_conta_do_pacote(app, tmp_path, monkeypatch, resumos):  # noqa: F811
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
        assert prj.ler_propriedade() is None and base_b.gpkg_ativo() is None  # as camadas voltaram ao banco
        assert pr.fileName() == os.path.join(pasta, "Meu Projeto.qgz")  # o projeto continua sendo a cópia
        r = resumos[-1]
        assert r["titulo"] == "O trabalho offline voltou ao banco."
        assert "Folha 2534-3: 1 alteração não ficou: esta carga não está mais atribuída a você." in r["folhas"]
        assert r["abrir"] is not None  # o original existe neste disco
        # a recusa também no workspace da conta em B, para ver depois que a pasta fechar
        con = sqlite3.connect(os.path.join(raiz_b, "dev", CONTA, "workspace.gpkg"))
        assert con.execute("SELECT count(*) FROM sync_log WHERE resultado = 'recusado'").fetchone()[0] == 1
        con.close()
        # Devolver de novo a mesma pasta: já voltou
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
        assert any("Esta cópia da pasta é antiga e não é devolvida de novo" in m for m in pb.iface.barra.mensagens)
        assert any("no computador" in m for m in pb.iface.barra.mensagens)
        assert prj.ler_propriedade() is None
        pr.clear()
    finally:
        QgsProject.instance().clear()
        base_b.encerrar()
        pb._wse.fechar()


# --- conta do pacote e fontes ---------------------------------------------------------------------------------------
def test_params_da_base_sempre_com_a_conta_do_pacote(app):  # noqa: F811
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


def test_fonte_da_volta_sem_authcfg_de_outro_computador(app):  # noqa: F811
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


def test_authcfg_das_camadas_do_feixe_com_pacote_de_outra_conta(app, monkeypatch):  # noqa: F811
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
