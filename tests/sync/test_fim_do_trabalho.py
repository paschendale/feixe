"""D-207 com banco: a barra esmaece quando o executor conclui a última carga e religa quando a sincronização traz
carga nova, sem reiniciar o QGIS (marcador `db`, nos dois bancos de dev).

A barra relê `regras.execucao_habilitada` sobre `pendentes_por_atividade` do workspace, na mesma releitura do botão da
atividade (`FeixePlugin._mostrar_atividade`), que a sincronização dispara quando `mudou` (`_aplicar_sincronizacao` >
`_atualizar_cq` > `_mostrar_barra_cq`). Aqui roda a `Sincronizacao` de verdade (push e pull) contra o banco, e a
leitura que a barra faz é refeita do mesmo jeito que o plugin a monta.

O cenário é gravado de verdade (o pull abre transações novas) e apagado no fim. A conta do workspace é a da conexão
(`current_user`), porque a `Sincronizacao` confere que as duas batem; ela não tem cargas fora do cenário.
"""

from __future__ import annotations

import contextlib
import uuid

import pytest
from feixe.core.dados import ExecutorPg
from feixe.core.dados.local import cargas as lc
from feixe.core.dados.local import grupos as lg
from feixe.sync.sincronizar import Sincronizacao
from feixe.sync.workspace import Workspace
from feixe.ui import regras

from tests.db.conftest import url

pytestmark = pytest.mark.db
psycopg2 = pytest.importorskip("psycopg2")
extras = pytest.importorskip("psycopg2.extras")

S = "mapcartacomp"


def _uid() -> str:
    return str(uuid.uuid4())


class Cenario:
    """Tema, atividade e fluxo próprios, um lote livre no DF com a aquisição em andamento e duas cargas minhas. Sem
    fila de folhas: concluir a última não puxa outra folha, então o trabalho acaba de verdade."""

    def __init__(self, conn):
        self.conn = conn
        self.eu = self.um("SELECT current_user")
        tag = uuid.uuid4().hex[:8]
        self.cod_usuario = self._conta()
        self.tema = self.um(f"INSERT INTO {S}.tema (nome) VALUES (%s) RETURNING id", (f"teste_fim_{tag}",))
        self.ativ = self.um(
            f"INSERT INTO {S}.atividade (cod_projeto, id_tema, fase, nome) VALUES (5, %s, 'aquisicao', %s) "
            "RETURNING id",
            (self.tema, f"teste fim {tag}"),
        )
        self.fluxo = self.um(
            f"INSERT INTO {S}.fluxo (cod_projeto, id_tema, uf, nome) VALUES (5, %s, 'DF', %s) RETURNING id",
            (self.tema, f"DF teste fim {tag}"),
        )
        self.etapa = self.um(
            f"INSERT INTO {S}.fluxo_etapa (id_fluxo, ordem, fase, nome, conta_revisao, repetivel) "
            "VALUES (%s, 1, 'aquisicao', 'Aquisição', true, true) RETURNING id",
            (self.fluxo,),
        )
        self.um(
            f"INSERT INTO {S}.fluxo_etapa_atividade (id_fluxo_etapa, id_atividade) VALUES (%s, %s) RETURNING 1",
            (self.etapa, self.ativ),
        )
        self.lote = self.um(
            f"INSERT INTO {S}.lote (uuid, cod_projeto, id_tema, id_fluxo, uf, tipo, nome, geom) VALUES "
            "(%s, 5, %s, %s, 'DF', 'livre', %s, ST_Multi(ST_MakeEnvelope(-45, -20.5, -44, -19.5, 4674))) RETURNING id",
            (_uid(), self.tema, self.fluxo, f"F{tag}"),
        )
        self.le = self.um(
            f"INSERT INTO {S}.lote_etapa (uuid, id_lote, id_fluxo_etapa, situacao, iniciada_em) VALUES "
            "(%s, %s, %s, 'em_andamento', now()) RETURNING id",
            (_uid(), self.lote, self.etapa),
        )
        self.uuids = []
        self.minhas = [self.carga(x) for x in (-44.9, -44.8)]

    def um(self, sql, params=()):
        with self.conn, self.conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchone()[0]

    def executar(self, sql, params=()):
        with self.conn, self.conn.cursor() as cur:
            cur.execute(sql, params)

    def _conta(self):
        """A conta da conexão como operador do projeto 5 no SGBC, se ainda não for (desfeito no fim)."""
        with self.conn, self.conn.cursor() as cur:
            cur.execute("SELECT cod_usuario FROM mapcartctrl.t_usuario WHERE nom_contausuario = %s", (self.eu,))
            if cur.fetchone():
                return None
            cur.execute("SET LOCAL session_replication_role = replica")
            cur.execute(
                "INSERT INTO mapcartctrl.t_usuario (nom_contausuario, nom_usuario, dsc_lotacao, ind_contaativa) "
                "VALUES (%s, %s, 'DF', true) RETURNING cod_usuario",
                (self.eu, "Teste fim do trabalho"),
            )
            cod = cur.fetchone()[0]
            cur.execute(
                "INSERT INTO mapcartctrl.t_prd_perfil_usuarioprojeto (cd_usuario, cd_projeto, cd_perfil) "
                "VALUES (%s, 5, 'O')",
                (cod,),
            )
            return cod

    def carga(self, x):
        """Uma carga minha na passagem (o supervisor atribuindo, quando chamada depois do primeiro pull)."""
        u = _uid()
        self.uuids.append(u)
        return self.um(
            f"INSERT INTO {S}.carga_trabalho (uuid, id_lote_etapa, id_atividade, responsavel, geom) VALUES "
            "(%s, %s, %s, %s, ST_Multi(ST_MakeEnvelope(%s, -20.0, %s + 0.05, -19.95, 4674))) RETURNING id",
            (u, self.le, self.ativ, self.eu, x, x),
        )

    def concluida(self, id_):
        return self.um(f"SELECT concluido FROM {S}.carga_trabalho WHERE id = %s", (id_,))

    def limpar(self):
        self.conn.rollback()
        self.executar(f"DELETE FROM {S}.lote WHERE id = %s", (self.lote,))
        self.executar(f"DELETE FROM {S}.fluxo WHERE id = %s", (self.fluxo,))
        self.executar(f"DELETE FROM {S}.atividade WHERE id = %s", (self.ativ,))
        self.executar(f"DELETE FROM {S}.tema WHERE id = %s", (self.tema,))
        if self.uuids:
            self.executar(f"DELETE FROM {S}.sync_log WHERE uuid::text = ANY(%s)", (self.uuids,))
        if self.cod_usuario is not None:
            with self.conn, self.conn.cursor() as cur:
                cur.execute("SET LOCAL session_replication_role = replica")
                cur.execute(
                    "DELETE FROM mapcartctrl.t_prd_perfil_usuarioprojeto WHERE cd_usuario = %s", (self.cod_usuario,)
                )
                cur.execute("DELETE FROM mapcartctrl.t_usuario WHERE cod_usuario = %s", (self.cod_usuario,))


@pytest.fixture(params=["FEIXE_CCAR", "FEIXE_GGC"], ids=["ccar17", "ggc96"])
def conn(request):
    c = psycopg2.connect(url(request.param))
    try:
        yield c
    finally:
        c.close()


@pytest.fixture
def cen(conn):
    c = Cenario(conn)
    try:
        yield c
    finally:
        c.limpar()


@pytest.fixture
def ws(tmp_path, cen):
    w = Workspace.abrir("dev", cen.eu, "DF", raiz=str(tmp_path))
    yield w
    w.fechar()


def _sincronizacao(conn, ws, terminou):
    @contextlib.contextmanager
    def remota():
        with conn, conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
            yield ExecutorPg(cur)

    return Sincronizacao(lambda: ws, remota, ao_terminar=terminou.append)


def _barra(ws, cen):
    """O que `FeixePlugin._mostrar_atividade` passa à barra, com a atividade do cenário como a ativa."""
    with ws.leitura() as ex:
        falta = lg.pendentes_por_atividade(ex)
    ativa = {"chave": "a-1", "rotulo": "Hidrografia", "atividades": [cen.ativ]}
    ativa["pendentes"] = lg.somar_pendentes(falta, ativa["atividades"])
    no_ws = sum((f or {}).get("cargas", 0) for f in falta.values())
    h = regras.execucao_habilitada(ativa, [ativa], no_ws)
    return h, ativa["pendentes"]["cargas"]


def test_ultima_carga_esmaece_e_carga_nova_religa_na_sincronizacao(conn, cen, ws):
    terminou = []
    sinc = _sincronizacao(conn, ws, terminou)
    assert sinc.sincronizar()["estado"] == "ok"
    assert _barra(ws, cen) == ({"cargas": True, "atividade": True}, 2)

    # O executor conclui as duas, offline-first: a barra esmaece já pelo workspace, antes de qualquer envio.
    for i in cen.minhas:
        with ws.transacao() as ex:
            assert lc.concluir(ex, i)["fila"] is None  # sem fila: nenhuma folha nova entra
    assert _barra(ws, cen) == ({"cargas": False, "atividade": False}, 0)

    # A sincronização leva as conclusões e não traz nada novo: continua esmaecida.
    r = sinc.sincronizar()
    assert r["estado"] == "ok" and r["push"]["resultados"]["aplicado"] == 2
    assert all(cen.concluida(i) for i in cen.minhas)
    assert _barra(ws, cen) == ({"cargas": False, "atividade": False}, 0)

    # O supervisor passa uma carga nova. A sincronização seguinte a traz e avisa que mudou (o que faz o plugin
    # reler a barra): religa, sem reabrir o workspace nem reiniciar nada.
    nova = cen.carga(-44.7)
    terminou.clear()
    r = sinc.sincronizar()
    assert r["estado"] == "ok" and r["pull"]["tabelas"]["carga_trabalho"]["inseridas"] == 1
    assert terminou and terminou[-1]["mudou"] is True
    assert _barra(ws, cen) == ({"cargas": True, "atividade": True}, 1)

    # Concluída também essa, esmaece de novo; o supervisor devolve uma (concluido = false) e religa outra vez.
    with ws.transacao() as ex:
        lc.concluir(ex, nova)
    assert sinc.sincronizar()["estado"] == "ok"
    assert _barra(ws, cen)[0] == {"cargas": False, "atividade": False}
    cen.executar(f"UPDATE {S}.carga_trabalho SET concluido = false, concluido_em = NULL WHERE id = %s", (nova,))
    terminou.clear()
    assert sinc.sincronizar()["estado"] == "ok"
    assert terminou[-1]["mudou"] is True
    assert _barra(ws, cen) == ({"cargas": True, "atividade": True}, 1)
