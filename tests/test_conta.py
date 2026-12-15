"""Pacote portátil, etapa 1: a conta efetiva (a da máquina ou a do pacote aberto) e a credencial que o banco usa, sem
QGIS e sem banco."""

from __future__ import annotations

import os

import pytest
from feixe.core import conta as contamod
from feixe.core.ambiente import Ambiente

AMB = Ambiente("dev", "Dev", "#000", "127.0.0.1", 5433, "gisdb")


class _Maquina:
    """A conta configurada na máquina (o Authentication Manager), trocável no teste."""

    def __init__(self, cred=None):
        self.cred = cred
        self.leituras = 0

    def __call__(self, amb):
        self.leituras += 1
        return self.cred


def test_sem_pacote_vale_a_conta_da_maquina_como_sempre():
    maq = _Maquina(("u_maquina", "s1"))
    c = contamod.ContaEfetiva(maq)
    assert c.pacote is None
    assert c.conta(AMB) == "u_maquina"
    assert c.credenciais(AMB) == ("u_maquina", "s1")
    assert not c.precisa_senha(AMB)
    maq.cred = None
    assert c.conta(AMB) is None and c.credenciais(AMB) is None and not c.precisa_senha(AMB)


def test_pacote_de_outra_conta_vale_a_dele_e_a_senha_so_na_memoria(tmp_path):
    maq = _Maquina(("u_maquina", "s1"))
    c = contamod.ContaEfetiva(maq)
    p = c.usar_pacote(str(tmp_path / "feixe" / "workspace.gpkg"), "u_pacote")
    assert p.conta == "u_pacote" and os.path.isabs(p.workspace)
    assert c.conta(AMB) == "u_pacote"
    # A senha da máquina é de outra conta: não serve. Falta a senha, e nada a inventa.
    assert c.credenciais(AMB) is None and c.precisa_senha(AMB)
    c.guardar_senha("u_pacote", "s2")
    assert c.credenciais(AMB) == ("u_pacote", "s2") and not c.precisa_senha(AMB)
    # Largar o pacote volta à conta da máquina, intacta.
    assert c.largar_pacote() == p
    assert c.conta(AMB) == "u_maquina" and c.credenciais(AMB) == ("u_maquina", "s1")
    # A senha fica na memória da sessão: reabrir o mesmo pacote não pede de novo; esquecer apaga.
    c.usar_pacote(p.workspace, "u_pacote")
    assert c.credenciais(AMB) == ("u_pacote", "s2")
    c.esquecer_senhas()
    assert c.precisa_senha(AMB)


def test_senha_que_nao_serviu_sai_da_memoria_so_a_daquela_conta(tmp_path):
    c = contamod.ContaEfetiva(_Maquina(None))
    c.usar_pacote(str(tmp_path / "w.gpkg"), "u_pacote")
    c.guardar_senha("u_pacote", "errada")
    c.guardar_senha("u_outra", "s3")
    c.esquecer_senha("u_pacote")
    assert c.precisa_senha(AMB)
    c.esquecer_senha("u_nunca_vista")  # conta sem senha guardada: nada acontece
    c.usar_pacote(str(tmp_path / "w2.gpkg"), "u_outra")
    assert c.credenciais(AMB) == ("u_outra", "s3")


def test_pacote_da_mesma_conta_usa_a_senha_da_maquina(tmp_path):
    c = contamod.ContaEfetiva(_Maquina(("u_mesma", "s1")))
    c.usar_pacote(str(tmp_path / "w.gpkg"), "u_mesma")
    assert c.credenciais(AMB) == ("u_mesma", "s1") and not c.precisa_senha(AMB)


def test_pacote_numa_maquina_sem_conta(tmp_path):
    c = contamod.ContaEfetiva(_Maquina(None))
    assert c.conta(AMB) is None
    c.usar_pacote(str(tmp_path / "w.gpkg"), "u_pacote")
    assert c.conta(AMB) == "u_pacote" and c.precisa_senha(AMB)


def test_pacote_e_senha_vazios_recusados(tmp_path):
    c = contamod.ContaEfetiva(_Maquina(None))
    with pytest.raises(ValueError):
        c.usar_pacote("", "u")
    with pytest.raises(ValueError):
        c.usar_pacote(str(tmp_path / "w.gpkg"), "")
    with pytest.raises(ValueError):
        c.guardar_senha("u", "")


@pytest.fixture
def db():
    """O `core.db` precisa do psycopg2, que só existe com o QGIS (o CI roda sem)."""
    return pytest.importorskip("feixe.core.db")


@pytest.fixture
def conta_atual(monkeypatch, db):
    """A conta efetiva do plugin (a que o `core.db` usa), com uma máquina de teste."""
    maq = _Maquina(("u_maquina", "s1"))
    c = contamod.ContaEfetiva(maq)
    monkeypatch.setattr(contamod, "atual", c)
    db.esquecer()
    yield c, maq
    db.esquecer()


def test_banco_usa_a_credencial_da_conta_efetiva(conta_atual, db, tmp_path):
    c, maq = conta_atual
    assert "user='u_maquina'" in db.conninfo(AMB) and "password='s1'" in db.conninfo(AMB)
    assert maq.leituras == 1  # lida uma vez (o Authentication Manager decifra a cada leitura)
    c.usar_pacote(str(tmp_path / "w.gpkg"), "u_pacote")
    # Sem a senha do pacote: "sem conexão" (a execução segue pelo workspace, como offline), nunca a conta da máquina.
    with pytest.raises(db.SemSenhaDoPacote) as e:
        db.conninfo(AMB)
    assert isinstance(e.value, db.SemCredencial) and isinstance(e.value, ConnectionError)
    c.guardar_senha("u_pacote", "s2")
    info = db.conninfo(AMB)
    assert "user='u_pacote'" in info and "password='s2'" in info
    c.largar_pacote()
    assert "user='u_maquina'" in db.conninfo(AMB)


def test_banco_sem_conta_nenhuma_continua_sem_credencial(conta_atual, db):
    _, maq = conta_atual
    maq.cred = None
    with pytest.raises(db.SemCredencial) as e:
        db.conninfo(AMB)
    assert not isinstance(e.value, db.SemSenhaDoPacote)
