"""Pacote portátil, etapa 1: o workspace efetivo (o da máquina em ~/.feixe ou o da pasta do pacote) e a troca segura
entre eles, sem QGIS e sem banco. Duas raízes simuladas: `maquina/` no lugar de ~/.feixe e `pasta/feixe/` do pacote."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3

import pytest
from feixe.core.ambiente import Ambiente
from feixe.core.conta import ContaEfetiva
from feixe.sync.efetivo import WorkspaceEfetivo
from feixe.sync.workspace import Workspace, WorkspaceRecusado, caminho

AMB = Ambiente("dev", "Dev", "#000", "127.0.0.1", 5433, "gisdb")


class _Sinc:
    """O `Sincronizacao.usar` do plugin: guarda cada workspace que passou a valer."""

    def __init__(self):
        self.usados = []

    def __call__(self, ws):
        self.usados.append(ws)

    @property
    def atual(self):
        return self.usados[-1] if self.usados else None


def _workspace(path, usuario, uf="DF", eu=None):
    """Um workspace gravado em disco (fechado), com a identidade e uma marca para reconhecer qual é qual."""
    with Workspace.abrir("dev", usuario, uf, path=path) as ws, ws.transacao() as ex:
        if eu:
            ex.definir_meta("eu", json.dumps(eu))
        ex.definir_meta("marca", path)
    return path


@pytest.fixture
def cenario(tmp_path):
    raiz = str(tmp_path / "maquina")
    maq = _workspace(caminho("dev", "u_maquina", raiz), "u_maquina", eu={"conta": "u_maquina", "uf": "DF"})
    pac = _workspace(str(tmp_path / "pasta" / "feixe" / "workspace.gpkg"), "u_pacote",
                     eu={"conta": "u_pacote", "uf": "DF", "papeis": ["operador"]})  # fmt: skip
    cred = {"maquina": ("u_maquina", "s1")}
    conta = ContaEfetiva(lambda amb: cred["maquina"])
    sinc = _Sinc()
    ef = WorkspaceEfetivo(AMB, conta, usar=sinc, raiz=raiz)
    yield {"ef": ef, "conta": conta, "sinc": sinc, "maq": maq, "pac": pac, "cred": cred, "raiz": raiz}
    ef.fechar()


def _marca(ws):
    with ws.leitura() as ex:
        return ex.meta("marca")


def test_sem_pacote_abre_o_da_maquina_como_hoje(cenario):
    ef, sinc = cenario["ef"], cenario["sinc"]
    assert ef.atual is None
    ws = ef.abrir_gravado()
    assert ws is ef.atual and sinc.atual is ws
    assert ws.caminho == cenario["maq"] and ws.usuario == "u_maquina" and ws.uf == "DF"
    assert ef.obter() is ws  # aberto uma vez
    assert ef.caminho() == cenario["maq"]
    assert ef.eu_guardado() == {"conta": "u_maquina", "uf": "DF"}


def test_sem_conta_nenhuma(cenario):
    cenario["cred"]["maquina"] = None
    ef = cenario["ef"]
    assert ef.caminho() is None and ef.abrir_gravado() is None and ef.eu_guardado() is None
    with pytest.raises(RuntimeError, match="não configurados"):
        ef.obter()


def test_usar_pacote_troca_conta_e_workspace_e_largar_volta(cenario):
    ef, conta, sinc = cenario["ef"], cenario["conta"], cenario["sinc"]
    maq = ef.abrir_gravado()
    ws = ef.usar_pacote(cenario["pac"], "u_pacote")
    assert ef.atual is ws and sinc.atual is ws and ws is not maq
    assert ws.caminho == cenario["pac"] and ws.usuario == "u_pacote" and _marca(ws) == cenario["pac"]
    assert conta.conta(AMB) == "u_pacote" and ef.caminho() == cenario["pac"]
    assert maq._conn is None  # o da máquina fechou
    assert None in sinc.usados  # a sincronização largou o antigo antes de pegar o novo
    assert ef.obter() is ws
    assert ef.eu_guardado()["conta"] == "u_pacote"
    # A conta da máquina não mudou: só deixou de valer enquanto o pacote está aberto.
    assert conta.maquina(AMB) == ("u_maquina", "s1")
    volta = ef.largar_pacote()
    assert volta.caminho == cenario["maq"] and volta.usuario == "u_maquina" and sinc.atual is volta
    assert conta.pacote is None and ws._conn is None


def test_workspace_da_pasta_sem_wal(cenario):
    ef = cenario["ef"]
    ws = ef.usar_pacote(cenario["pac"], "u_pacote")
    assert ws.portatil and ws.conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    with ws.transacao() as ex:
        ex.definir_meta("depois", "1")
    wal = cenario["pac"] + "-wal"
    assert not os.path.exists(wal) or os.path.getsize(wal) == 0
    # Só o .gpkg, copiado com o pacote ainda aberto (pendrive tirado sem fechar o QGIS), já tem tudo.
    copia = os.path.join(os.path.dirname(cenario["pac"]), "copia.gpkg")
    shutil.copyfile(cenario["pac"], copia)
    volta = ef.largar_pacote()
    assert not volta.portatil and volta.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    conn = sqlite3.connect(copia)
    try:
        assert conn.execute("SELECT valor FROM meta WHERE chave = 'depois'").fetchone() == ("1",)
    finally:
        conn.close()


def test_pacote_numa_maquina_sem_conta_abre_sem_banco(cenario):
    cenario["cred"]["maquina"] = None
    ef = cenario["ef"]
    ws = ef.usar_pacote(cenario["pac"], "u_pacote")
    assert ef.obter() is ws and ef.eu_guardado()["papeis"] == ["operador"]
    assert ef.largar_pacote() is None and ef.atual is None  # a máquina não tem conta: nada a abrir


def test_pacote_que_nao_abre_volta_ao_que_valia(cenario, tmp_path):
    ef, conta = cenario["ef"], cenario["conta"]
    maq = ef.abrir_gravado()
    with pytest.raises(WorkspaceRecusado, match="não é um workspace"):
        ef.usar_pacote(str(tmp_path / "nada.gpkg"), "u_pacote")
    assert ef.atual is maq and conta.pacote is None  # nem fechou o da máquina
    # Workspace de outra conta: o Workspace recusa, e o da máquina volta a valer.
    with pytest.raises(WorkspaceRecusado, match="usuário 'u_pacote'"):
        ef.usar_pacote(cenario["pac"], "u_outro")
    assert conta.pacote is None and conta.conta(AMB) == "u_maquina"
    assert ef.atual is not None and ef.atual.caminho == cenario["maq"] and cenario["sinc"].atual is ef.atual


def test_pacote_sem_workspace_nao_vai_a_ccar(cenario):
    ef = cenario["ef"]
    ef.usar_pacote(cenario["pac"], "u_pacote")
    os.remove(cenario["pac"])  # sumiu da pasta (pendrive tirado)
    perguntou = []
    ef._uf_da_ccar = lambda: perguntou.append(1) or "DF"
    ef.fechar()
    with pytest.raises(WorkspaceRecusado, match="pacote portátil"):
        ef.obter()
    assert not perguntou


def test_guardar_eu_vai_para_o_workspace_efetivo(cenario):
    ef = cenario["ef"]
    ef.usar_pacote(cenario["pac"], "u_pacote")
    ef.guardar_eu({"conta": "u_maquina", "uf": "DF"})  # identidade de outra conta: ignorada
    assert ef.eu_guardado()["conta"] == "u_pacote"
    ef.guardar_eu({"conta": "u_pacote", "uf": "DF", "papeis": ["operador", "avaliador"]})
    assert ef.atual.caminho == cenario["pac"]
    assert ef.eu_guardado()["papeis"] == ["operador", "avaliador"]
    ef.largar_pacote()
    assert ef.eu_guardado() == {"conta": "u_maquina", "uf": "DF"}


def test_primeira_vez_na_maquina_pela_uf_da_ccar(tmp_path):
    raiz = str(tmp_path / "maquina")
    conta = ContaEfetiva(lambda amb: ("u_novo", "s"))
    ef = WorkspaceEfetivo(AMB, conta, raiz=raiz, uf_da_ccar=lambda: "GO")
    try:
        assert ef.abrir_gravado() is None
        ws = ef.obter()
        assert ws.caminho == caminho("dev", "u_novo", raiz) and ws.uf == "GO"
    finally:
        ef.fechar()
