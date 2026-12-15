"""Quem pode levar trabalho (`usuario_feixe.pode_offline`, migração 016): a SQL tolerante à coluna ausente, a rota do
supervisor, a permissão guardada no perfil do QGIS e a sobreposição da chave local da base offline. A SQL de verdade
roda em tests/db/test_atribuir.py."""

from __future__ import annotations

import sys
import types
from contextlib import contextmanager

import pytest
from feixe.core import permissao_offline as po
from feixe.core import recursos
from feixe.core.dados import ErroDados, Executor
from feixe.core.dados import cargas as dc
from feixe.server.api import Contexto, criar_roteador


class _Ex(Executor):
    """Executor falso: responde pelo começo da SQL e guarda o que foi executado."""

    def __init__(self, respostas=None):
        self.respostas = respostas or {}
        self.sqls = []
        self.executados = []

    def todos(self, sql, params=None):
        self.sqls.append(sql)
        for trecho, linhas in self.respostas.items():
            if trecho in sql:
                return linhas
        return []

    def executar(self, sql, params=None):
        self.executados.append((sql, params))
        return 1


@pytest.fixture
def perfil(monkeypatch):
    """O perfil do QGIS (QgsSettings) num dicionário, também para `recursos`."""
    valores: dict = {}

    class Settings:
        def value(self, chave, padrao=None, type=None):  # noqa: A002
            return valores.get(chave, padrao)

        def setValue(self, chave, valor):  # noqa: N802
            valores[chave] = valor

    core = types.ModuleType("qgis.core")
    core.QgsSettings = Settings
    monkeypatch.setitem(sys.modules, "qgis", types.ModuleType("qgis"))
    monkeypatch.setitem(sys.modules, "qgis.core", core)
    return valores


# --- SQL -------------------------------------------------------------------------------------------------------------
def test_leitura_nao_cita_a_coluna_e_por_isso_nao_falha_sem_ela():
    # Sem a coluna, `f.pode_offline` daria erro no banco; pelo JSON da linha, a chave só não existe (nula = falso).
    for sql in (po.SQL_PODE, po.EXPR_EQUIPE):
        assert "to_jsonb(f) ->> 'pode_offline'" in sql and "f.pode_offline" not in sql
    ex = _Ex()
    dc.equipe(ex, "DF", com_fora=True)
    assert "AS pode_offline" in ex.sqls[0] and "f.pode_offline" not in ex.sqls[0]


def test_ler_a_permissao_da_conta():
    assert po.ler(_Ex(), "u_1") is False  # sem linha em usuario_feixe
    assert po.ler(_Ex({"to_jsonb": [{"pode": False}]}), "u_1") is False
    assert po.ler(_Ex({"to_jsonb": [{"pode": True}]}), "u_1") is True


def _equipe(*contas):
    return [{"conta": c, "pendentes": 0, "folhas": 0} for c in contas]


def test_marcar_grava_com_upsert_so_para_quem_e_da_equipe():
    ex = _Ex({"FROM mapcartctrl.t_usuario u": _equipe("u_1", "u_sup"), "pg_attribute": [{"tem": True}]})
    assert dc.marcar_pode_offline(ex, "DF", "u_sup", True) == {"conta": "u_sup", "pode_offline": True}
    ((sql, params),) = ex.executados
    assert "ON CONFLICT (usuario) DO UPDATE SET pode_offline = EXCLUDED.pode_offline" in sql
    assert params == ("u_sup", True)
    with pytest.raises(ErroDados) as e:
        dc.marcar_pode_offline(ex, "DF", "u_go", True)
    assert e.value.status == 404 and len(ex.executados) == 1


def test_marcar_sem_a_coluna_recusa_sem_gravar():
    ex = _Ex({"FROM mapcartctrl.t_usuario u": _equipe("u_1"), "pg_attribute": [{"tem": False}]})
    with pytest.raises(ErroDados) as e:
        dc.marcar_pode_offline(ex, "DF", "u_1", True)
    assert e.value.status == 409 and "ainda não tem" in e.value.mensagem
    assert ex.executados == []


# --- rota ------------------------------------------------------------------------------------------------------------
def _roteador(papeis, eventos):
    @contextmanager
    def tx():
        yield object()

    ctx = Contexto(transacao=tx, publicar=lambda e, d: eventos.append((e, d)), acordar=lambda *_: None)
    ctx._eu = {"papeis": papeis, "uf": "DF", "perfis": []}
    return criar_roteador(ctx)


def test_rota_so_do_supervisor_grava_e_avisa_a_tela_equipe(monkeypatch):
    chamadas = []

    def marcar(ex, uf, conta, pode):
        chamadas.append((uf, conta, pode))
        return {"conta": conta, "pode_offline": pode}

    monkeypatch.setattr(dc, "marcar_pode_offline", marcar)
    eventos: list = []
    r = _roteador(["supervisor", "avaliador", "operador"], eventos)
    status, obj = r.despachar("POST", "/api/equipe/pode_offline", {}, {"conta": "u_1", "pode": True})
    assert status == 200 and obj == {"conta": "u_1", "pode_offline": True}
    assert chamadas == [("DF", "u_1", True)] and eventos == [("equipe", {"conta": "u_1", "pode_offline": True})]
    assert r.despachar("POST", "/api/equipe/pode_offline", {}, {"conta": "u_1", "pode": "sim"})[0] == 400
    assert r.despachar("POST", "/api/equipe/pode_offline", {}, {"pode": True})[0] == 400
    r = _roteador(["avaliador", "operador"], eventos)
    assert r.despachar("POST", "/api/equipe/pode_offline", {}, {"conta": "u_1", "pode": True})[0] == 403
    assert len(chamadas) == 1


def test_rota_sem_a_coluna_volta_409_com_a_mensagem(monkeypatch):
    ex = _Ex({"FROM mapcartctrl.t_usuario u": _equipe("u_1"), "pg_attribute": [{"tem": False}]})

    @contextmanager
    def tx():
        yield ex

    eventos: list = []
    ctx = Contexto(transacao=tx, publicar=lambda e, d: eventos.append((e, d)), acordar=lambda *_: None)
    ctx._eu = {"papeis": ["supervisor"], "uf": "DF", "perfis": []}
    status, obj = criar_roteador(ctx).despachar("POST", "/api/equipe/pode_offline", {}, {"conta": "u_1", "pode": True})
    assert status == 409 and "ainda não tem" in obj["erro"] and eventos == []


# --- guardada e sobreposição -----------------------------------------------------------------------------------------
def test_permissao_guardada_por_ambiente_e_conta(perfil):
    assert po.guardada("dev", "u_1") is False
    assert po.guardar("dev", "u_1", True) is True  # mudou
    assert po.guardar("dev", "u_1", True) is False
    assert po.guardada("dev", "u_1") is True
    assert po.guardada("hml", "u_1") is False and po.guardada("dev", "u_2") is False
    assert po.guardada("dev", None) is False and po.guardar("dev", None, True) is False


def test_sem_qgis_ninguem_tem_permissao_guardada(monkeypatch):
    monkeypatch.setattr(po, "_settings", lambda: None)
    assert po.guardada("dev", "u_1") is False and po.guardar("dev", "u_1", True) is False


def test_chave_local_dispensa_a_permissao_e_o_build_nao(perfil, monkeypatch):
    # Recurso ligado só pelo build: a permissão vale.
    monkeypatch.setattr(recursos, "BASE_OFFLINE", True)
    assert recursos.base_offline() is True and recursos.levar_sem_permissao() is False
    assert po.pode_levar("dev", "u_1") is False
    po.guardar("dev", "u_1", True)
    assert po.pode_levar("dev", "u_1") is True
    po.guardar("dev", "u_1", False)
    # Chave local ligada na máquina: todo mundo pode levar, com ou sem permissão.
    perfil[recursos.CHAVE_LOCAL_BASE_OFFLINE] = True
    assert recursos.levar_sem_permissao() is True
    assert po.pode_levar("dev", "u_1") is True and po.pode_levar("dev", None) is True
    monkeypatch.setattr(recursos, "BASE_OFFLINE", False)
    assert recursos.base_offline() is True and po.pode_levar("dev", "u_2") is True
