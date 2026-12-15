"""Pacote portátil: a mesma conta com vários workspaces vivos (o da máquina e o de cada pasta), cada um com a sua
outbox, sincronizando com a CCAR. Sem banco: a CCAR é um dublê em memória que entende só as consultas do push.

- junção por campo: a linha mudou na CCAR por um push que não tocou os campos do item, e o item é aplicado;
- desvio do relógio por máquina: só os itens gravados na máquina que envia são corrigidos;
- outbox copiada para outro workspace e enviada pelos dois: o segundo envio é `repetido`, nada aplica em dobro;
- workspace de pasta portátil: sem WAL e nunca recriado.
"""

from __future__ import annotations

import contextlib
import copy
import datetime as dt
import json
import os
import re
import sqlite3

import pytest
from feixe.sync import esquema, push
from feixe.sync.workspace import Workspace, WorkspaceRecusado, iso_exato

from tests.sync.conftest import USUARIO, VERSAO

UTC = dt.timezone.utc
S = "mapcartacomp."


# --- a CCAR em memória ----------------------------------------------------------------------------------------------


class CcarFalsa:
    """O mínimo da CCAR que o push usa: linhas por tabela e uuid, o `sync_log` (com `detalhe` em JSON) e as etapas.
    `adiante`: quanto o relógio do servidor está à frente do desta máquina. Conta os UPDATEs aplicados."""

    def __init__(self, adiante: dt.timedelta = dt.timedelta(0)):
        self.adiante = adiante
        self.linhas = {}
        self.sync_log = []
        self.etapas = {
            11: {"id": 11, "situacao": "em_andamento", "cod_projeto": 5, "folha": "2534-1", "fase": "aquisicao"},
            21: {"id": 21, "situacao": "pendente", "cod_projeto": 5, "folha": "2535-0", "fase": "aquisicao"},
        }
        self.updates = []
        self._ultima = VERSAO

    def agora(self) -> dt.datetime:
        return dt.datetime.now(UTC) + self.adiante

    def _versao(self) -> dt.datetime:
        self._ultima = max(self.agora(), self._ultima + dt.timedelta(microseconds=1))
        return self._ultima

    def guardar(self, tabela, linha):
        self.linhas.setdefault(tabela, {})[linha["uuid"]] = dict(linha)

    def mudar_direto(self, tabela, uuid, quando=None, **campos):
        """Mudança direta (supervisor, tabela de atributos online): nova versão, sem `sync_log`."""
        linha = self.linhas[tabela][uuid]
        linha.update(campos, atualizado_em=quando or self._versao(), atualizado_por="sup")
        return iso_exato(linha["atualizado_em"])

    def mudar_por_push(self, tabela, uuid, em, usuario=USUARIO, **campos):
        """Um push de outro workspace que gravou `campos` (registrado como o push registra)."""
        antes = iso_exato(self.linhas[tabela][uuid]["atualizado_em"])
        versao = self.mudar_direto(tabela, uuid, **campos)
        self.sync_log.append({
            "usuario": usuario, "tabela": tabela, "uuid": uuid, "operacao": "update", "resultado": "aplicado",
            "detalhe": {"itens": [f"k-{versao}"], "campos": sorted(campos), "versao": versao,
                        "versao_anterior": antes, "local": {"valores": dict(campos), "por": usuario, "em": em}},
        })  # fmt: skip
        return versao

    # --- o executor (ExecutorPg) ---

    def um(self, sql, params=None):
        r = self.todos(sql, params)
        return r[0] if r else None

    def executar(self, sql, params=None):
        self.todos(sql, params)
        return 0

    def todos(self, sql, params=None):
        params = list(params or ())
        sql = re.sub(r"^(RELEASE SAVEPOINT feixe_push; )?SAVEPOINT feixe_push;? ?", "", sql.strip())
        if not sql or sql.startswith(("RELEASE SAVEPOINT", "ROLLBACK TO SAVEPOINT", "SAVEPOINT")):
            return []
        if "statement_timestamp()" in sql:
            return [{"agora": self.agora()}]
        if sql.startswith(f"INSERT INTO {S}sync_log"):
            for i in range(0, len(params), 7):
                usuario, uf, tabela, uuid, operacao, resultado, detalhe = params[i : i + 7]
                self.sync_log.append({"usuario": usuario, "tabela": tabela, "uuid": uuid, "operacao": operacao,
                                      "resultado": resultado, "detalhe": json.loads(detalhe)})  # fmt: skip
            return []
        if f"FROM {S}sync_log s" in sql:
            uuids = set(params[0])
            return [
                {"uuid": r["uuid"], "usuario": r["usuario"], "resultado": r["resultado"],
                 "detalhe": json.dumps(r["detalhe"], default=str)}
                for r in self.sync_log
                if r["uuid"] in uuids and "itens" in r["detalhe"]
            ]  # fmt: skip
        if f"FROM {S}lote_etapa le JOIN" in sql:
            return [dict(self.etapas[i]) for i in params[0] if i in self.etapas]
        if f"FROM {S}atividade WHERE" in sql:
            return []
        m = re.match(rf"SELECT .* FROM {re.escape(S)}(\w+) t WHERE t\.uuid = ANY", sql)
        if m:
            tabela = self.linhas.get(m.group(1), {})
            return [copy.deepcopy(tabela[u]) for u in params[0] if u in tabela]
        m = re.match(rf"UPDATE {re.escape(S)}(\w+) AS t SET (.*) WHERE t\.uuid = %s::uuid RETURNING", sql)
        if m:
            tabela, uuid = m.group(1), params[-1]
            cols = re.findall(r"(\w+) = ", m.group(2))
            linha = self.linhas[tabela][uuid]
            linha.update(dict(zip(cols, params[:-1])), atualizado_em=self._versao(), atualizado_por=USUARIO)
            self.updates.append((tabela, uuid, dict(zip(cols, params[:-1]))))
            return [copy.deepcopy(linha)]
        raise AssertionError(f"consulta que o dublê não conhece: {sql[:120]}")


def _remota(ccar):
    @contextlib.contextmanager
    def abrir():
        yield ccar

    return abrir


def _linha_local(ws, tabela, id_):
    with ws.leitura() as ex:
        return ex.um(f"SELECT * FROM {tabela} WHERE id = ?", (id_,))


def _carga_srv(ws, id_):
    """A carga como a CCAR a tem, igual à do workspace na versão do conftest."""
    loc = _linha_local(ws, "carga_trabalho", id_)
    return {
        "id": id_, "uuid": loc["uuid"], "id_lote_etapa": loc["id_lote_etapa"], "id_atividade": 100, "uf": "DF",
        "responsavel": loc["responsavel"], "geocodigo": None, "concluido": False, "concluido_em": None,
        "criado_em": VERSAO, "criado_por": "sup", "atualizado_em": VERSAO, "atualizado_por": "sup",
    }  # fmt: skip


def _concluir(ws, id_, hora=None):
    with ws.transacao(hora=hora) as ex:
        uuid = ex.um("SELECT uuid FROM carga_trabalho WHERE id = ?", (id_,))["uuid"]
        ex.atualizar("carga_trabalho", uuid, {"concluido": True, "concluido_em": ex.agora})
    return uuid


def _log(ccar, uuid, **filtro):
    return [r for r in ccar.sync_log if r["uuid"] == uuid and all(r[k] == v for k, v in filtro.items())]


# --- 1. junção por campo: a regra pura -------------------------------------------------------------------------------

V0, V1, V2, V3 = "2026-12-01T10:00:00.000000Z", "v1", "v2", "v3"


def _lg(versao, campos, anterior=None, resultado="aplicado", servidor=None, so_valores=False, juntados=None):
    d = {"itens": ["k"], "versao": versao, "local": {"valores": {c: 1 for c in campos if c != "geom"}}}
    if not so_valores:
        d["campos"] = sorted(campos)
    if anterior:
        d["versao_anterior"] = anterior
    if servidor:
        d["servidor"] = {"versao": servidor}
    if juntados:
        d["juntados"] = juntados
    return {"resultado": resultado, "detalhe": d}


CONCLUIR = {"concluido", "concluido_em"}


def test_juncao_por_campo_segue_a_cadeia_de_pushes_ate_a_base():
    logs = [_lg(V1, ["responsavel"], V0), _lg(V2, ["situacao"], V1)]
    assert push.so_outros_campos(logs, V0, V2, CONCLUIR) == logs
    # A mesma versão: não é junção (é o `aplicado` de sempre).
    assert push.so_outros_campos(logs, V2, V2, CONCLUIR) is None
    # Sem versão base (linha inserida offline) não há de onde partir.
    assert push.so_outros_campos(logs, None, V2, CONCLUIR) is None


def test_juncao_por_campo_e_conservadora():
    # Um push no meio tocou um campo do item: disputa pela hora.
    assert push.so_outros_campos([_lg(V1, ["concluido"], V0)], V0, V1, CONCLUIR) is None
    # Mudança direta depois do push (versão atual sem registro): disputa.
    assert push.so_outros_campos([_lg(V1, ["responsavel"], V0)], V0, V2, CONCLUIR) is None
    # Mudança direta antes do push (o elo não chega à base): disputa.
    assert push.so_outros_campos([_lg(V2, ["responsavel"], V1)], V0, V2, CONCLUIR) is None
    # Registro sem a versão de que partiu: não dá para seguir.
    assert push.so_outros_campos([_lg(V1, ["responsavel"])], V0, V1, CONCLUIR) is None
    # Registro que não aplicou (recusa, erro) não explica a versão.
    assert push.so_outros_campos([_lg(V1, ["responsavel"], V0, resultado="recusado")], V0, V1, CONCLUIR) is None
    # Registro antigo (sem `campos`): os valores locais não mostram a geometria; item com geometria disputa.
    antigo = [_lg(V1, ["anotacao"], V0, so_valores=True)]
    assert push.so_outros_campos(antigo, V0, V1, {"geom"}) is None
    assert push.so_outros_campos(antigo, V0, V1, {"tratado"}) == antigo
    # Junção antiga: os campos de cada item juntado contam.
    juntou = [_lg(V1, ["responsavel"], V0, so_valores=True, juntados=[{"campos": {"concluido": True}}])]
    assert push.so_outros_campos(juntou, V0, V1, CONCLUIR) is None


def test_juncao_por_campo_aceita_registro_antigo_com_a_versao_do_servidor():
    """Logs de antes desta regra não têm `versao_anterior`, mas o envio registrava a versão do servidor que leu."""
    logs = [_lg(V1, ["responsavel"], servidor=V0)]
    assert push.so_outros_campos(logs, V0, V1, CONCLUIR) == logs
    # Ciclo (versões que apontam uma para a outra) não trava.
    ciclo = [_lg(V1, ["a"], V2), _lg(V2, ["a"], V1)]
    assert push.so_outros_campos(ciclo, V0, V1, CONCLUIR) is None


# --- 1. junção por campo: o push --------------------------------------------------------------------------------------


def _puxar_offline(ws, ccar):
    """A pasta puxa a folha 2535 da fila, offline (a unidade: cargas, fila entregue), como `local.filas.puxar`."""
    with ws.transacao() as ex:
        for id_ in (2001, 2002):
            u = ex.um("SELECT uuid FROM carga_trabalho WHERE id = ?", (id_,))["uuid"]
            ex.atualizar("carga_trabalho", u, {"responsavel": USUARIO})
        f = ex.um("SELECT uuid FROM fila_folha WHERE id = 501")["uuid"]
        ex.atualizar("fila_folha", f, {"atribuida_em": ex.agora, "atribuidas": 2})
    return f


def _fila_srv(ws):
    loc = _linha_local(ws, "fila_folha", 501)
    return {"id": 501, "uuid": loc["uuid"], "id_lote_etapa": 21, "uf": "DF", "responsavel": USUARIO, "ordem": 1,
            "atribuida_em": None, "atribuidas": None, "criado_em": VERSAO, "criado_por": "sup",
            "atualizado_em": VERSAO, "atualizado_por": "sup"}  # fmt: skip


def test_folha_puxada_nas_duas_pontas_nao_derruba_a_conclusao_da_pasta(ws):
    """CONFLITOS, problema 3: a máquina A puxou a folha (o `responsavel` mudou a versão das cargas) depois de a pasta
    puxar a mesma folha e concluir uma carga dela. A conclusão da pasta é aplicada, não perdida."""
    ccar = CcarFalsa()
    for id_ in (2001, 2002):
        ccar.guardar("carga_trabalho", _carga_srv(ws, id_))
    ccar.guardar("fila_folha", _fila_srv(ws))
    _puxar_offline(ws, ccar)
    hora_pasta = dt.datetime.now(UTC) - dt.timedelta(hours=1)
    uuid = _concluir(ws, 2001, hora=hora_pasta)
    # Depois, a mesma pessoa puxa a folha na máquina A (online): o push de A grava o responsável e entrega a fila.
    em_a = iso_exato(dt.datetime.now(UTC) - dt.timedelta(minutes=5))
    for id_ in (2001, 2002):
        ccar.mudar_por_push("carga_trabalho", _carga_srv(ws, id_)["uuid"], em_a, responsavel=USUARIO)
    ccar.mudar_por_push("fila_folha", _fila_srv(ws)["uuid"], em_a, atribuida_em=dt.datetime.now(UTC), atribuidas=2)

    r = push.enviar(ws, _remota(ccar), USUARIO)

    # A unidade da pasta é recusada (a fila já foi entregue em A); a conclusão é aplicada pela junção por campo.
    (conclusao,) = [lg for lg in _log(ccar, uuid) if "concluido" in lg["detalhe"]["campos"]]
    assert conclusao["resultado"] == "aplicado", conclusao
    assert "outros campos" in conclusao["detalhe"]["nota"] and conclusao["detalhe"]["juncao"] == ["responsavel"]
    assert ccar.linhas["carga_trabalho"][uuid]["concluido"] is True
    assert r["resultados"]["conflito_perdido"] == 0
    # A escrita registra de que versão partiu: é o elo para a junção de um push seguinte.
    assert conclusao["detalhe"]["versao_anterior"] and conclusao["detalhe"]["versao"]
    loc = _linha_local(ws, "carga_trabalho", 2001)
    assert loc["concluido"] == 1 and loc["sujo"] == 0


def test_mudanca_direta_continua_disputando_pela_hora(ws):
    """Sem a cadeia de pushes (o supervisor mudou a linha direto), vale a última escrita, como antes."""
    ccar = CcarFalsa()
    ccar.guardar("carga_trabalho", _carga_srv(ws, 1001))
    uuid = _concluir(ws, 1001, hora=dt.datetime.now(UTC) - dt.timedelta(hours=1))
    ccar.mudar_direto("carga_trabalho", uuid, geocodigo="X")

    r = push.enviar(ws, _remota(ccar), USUARIO)

    assert r["resultados"]["conflito_perdido"] == 1
    assert ccar.linhas["carga_trabalho"][uuid]["concluido"] is False and ccar.updates == []


def test_push_que_tocou_o_mesmo_campo_continua_disputando(ws):
    ccar = CcarFalsa()
    ccar.guardar("carga_trabalho", _carga_srv(ws, 1001))
    uuid = _concluir(ws, 1001, hora=dt.datetime.now(UTC) - dt.timedelta(hours=1))
    # A outra ponta concluiu e desfez (mais tarde): mexeu nos mesmos campos.
    ccar.mudar_por_push("carga_trabalho", uuid, iso_exato(dt.datetime.now(UTC)), concluido=False, concluido_em=None)

    r = push.enviar(ws, _remota(ccar), USUARIO)

    assert r["resultados"]["conflito_perdido"] == 1 and ccar.updates == []


# --- 2. desvio do relógio por máquina ---------------------------------------------------------------------------------


def test_desvio_so_corrige_os_itens_da_maquina_que_envia(ws):
    ccar = CcarFalsa(adiante=dt.timedelta(minutes=30))  # o relógio desta máquina (C) está 30 min atrasado
    for id_ in (1001, 1002):
        ccar.guardar("carga_trabalho", _carga_srv(ws, id_))
    t0 = (dt.datetime.now(UTC) - dt.timedelta(hours=2)).replace(microsecond=0)
    ws.maquina = "maq-b"  # gravado na pasta, noutro computador
    u_b = _concluir(ws, 1001, hora=t0)
    ws.maquina = "maq-c"  # gravado aqui
    u_c = _concluir(ws, 1002, hora=t0)

    push.enviar(ws, _remota(ccar), USUARIO)

    srv = ccar.linhas["carga_trabalho"]
    assert srv[u_b]["concluido_em"] == t0  # a hora como foi gravada, sem o desvio de C
    assert abs(srv[u_c]["concluido_em"] - (t0 + dt.timedelta(minutes=30))) < dt.timedelta(seconds=1)
    (lb,) = _log(ccar, u_b)
    (lc_,) = _log(ccar, u_c)
    assert lb["detalhe"]["desvio_s"] is None and lb["detalhe"]["maquina"] == "maq-b"
    assert "outro computador (maq-b)" in lb["detalhe"]["relogio"]
    assert abs(lc_["detalhe"]["desvio_s"] - 1800) < 1 and "relogio" not in lc_["detalhe"]


def test_item_sem_maquina_e_corrigido_como_antes(ws):
    """Itens gravados antes do esquema 8 (sem máquina) seguem o comportamento de sempre."""
    ccar = CcarFalsa(adiante=dt.timedelta(minutes=30))
    ccar.guardar("carga_trabalho", _carga_srv(ws, 1001))
    t0 = (dt.datetime.now(UTC) - dt.timedelta(hours=2)).replace(microsecond=0)
    uuid = _concluir(ws, 1001, hora=t0)
    with ws.transacao() as ex:
        ex.executar("UPDATE outbox SET maquina = NULL")
    ws.maquina = "maq-c"
    push.enviar(ws, _remota(ccar), USUARIO)
    assert abs(ccar.linhas["carga_trabalho"][uuid]["concluido_em"] - (t0 + dt.timedelta(minutes=30))) < dt.timedelta(
        seconds=1
    )


def test_juntar_nao_junta_itens_de_maquinas_diferentes():
    def item(id_, maquina):
        return {"id": id_, "chave": f"k{id_}", "acao": f"A{id_}", "tabela": "carga_trabalho", "uuid": "a",
                "operacao": "update", "campos": {"concluido": id_ % 2 == 1}, "hora": f"2026-11-24T12:00:0{id_}Z",
                "versao_base": "v0", "tentativas": 0, "maquina": maquina}  # fmt: skip

    assert len(push.juntar([item(1, "b"), item(2, "b")])) == 1
    assert len(push.juntar([item(1, "b"), item(2, "c")])) == 2


def test_outbox_grava_a_maquina(ws):
    ws.maquina = "maq-x"
    _concluir(ws, 1001)
    with ws.leitura() as ex:
        (item,) = ex.pendentes()
    assert item["maquina"] == "maq-x"


# --- 4. outbox copiada para outro workspace -------------------------------------------------------------------------


def _copiar(ws, destino):
    """A cópia do workspace como o levar faz (API de backup do SQLite)."""
    with ws._trava:
        dst = sqlite3.connect(destino)
        try:
            ws.conn.backup(dst)
        finally:
            dst.close()
    return Workspace.abrir("dev", USUARIO, "DF", path=destino, portatil=True)


def test_outbox_copiada_e_enviada_pelos_dois_vira_repetido(ws, tmp_path):
    ccar = CcarFalsa()
    ccar.guardar("carga_trabalho", _carga_srv(ws, 1001))
    uuid = _concluir(ws, 1001)
    pasta = _copiar(ws, str(tmp_path / "pasta.gpkg"))
    try:
        r1 = push.enviar(ws, _remota(ccar), USUARIO)
        assert r1["resultados"]["aplicado"] == 1 and r1["repetidos"] == 0
        r2 = push.enviar(pasta, _remota(ccar), USUARIO)
        assert r2["repetidos"] == 1 and r2["enviados"] == 0
        # Aplicado uma vez só na CCAR; um registro só do envio lá.
        assert [u for _, u, _ in ccar.updates] == [uuid]
        assert len(_log(ccar, uuid)) == 1
        with pasta.leitura() as ex:
            assert ex.pendentes() == []
            log = ex.um("SELECT resultado, detalhe FROM sync_log WHERE uuid = ?", (uuid,))
            loc = ex.um("SELECT concluido, sujo, versao_base FROM carga_trabalho WHERE uuid = ?", (uuid,))
        assert log["resultado"] == "aplicado" and json.loads(log["detalhe"])["repetido"] is True
        srv = ccar.linhas["carga_trabalho"][uuid]
        assert loc["concluido"] == 1 and loc["sujo"] == 0 and loc["versao_base"] == iso_exato(srv["atualizado_em"])
    finally:
        pasta.fechar()


# --- 3. workspace de pasta portátil -----------------------------------------------------------------------------------


def _pasta(ws, tmp_path, **meta):
    with ws.transacao() as ex:
        _concluir(ws, 1001)
        for k, v in meta.items():
            ex.definir_meta(k, v)
    ws.fechar()
    return ws.caminho


@pytest.mark.parametrize(
    "meta, motivo",
    [
        ({"versao_esquema": "0"}, "Feixe antigo"),
        ({"versao_esquema": str(esquema.VERSAO + 1)}, "Feixe mais novo"),
        ({"uf": "GO"}, "lotação 'GO'"),
    ],
)
def test_pasta_portatil_nunca_e_recriada(ws, tmp_path, meta, motivo):
    path = _pasta(ws, tmp_path, **meta)
    tamanho = os.path.getsize(path)
    with pytest.raises(WorkspaceRecusado, match=motivo):
        Workspace.abrir("dev", USUARIO, "DF", path=path, portatil=True)
    assert not os.path.exists(path + ".anterior") and os.path.getsize(path) == tamanho
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("SELECT count(*) FROM carga_trabalho").fetchone()[0] > 0
        assert conn.execute("SELECT count(*) FROM outbox").fetchone()[0] == 1
    finally:
        conn.close()


def test_pasta_portatil_migra_no_lugar(ws, tmp_path):
    """Esquema 7 (sem a máquina na outbox): a migração existe e roda no lugar, sem recriar."""
    _concluir(ws, 1001)
    conn = ws.conn
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("CREATE TABLE outbox_v7 AS SELECT id, tabela, uuid, operacao, campos, hora, versao_base, tentativas, "
                 "erro, chave, acao FROM outbox")  # fmt: skip
    conn.execute("DROP TABLE outbox")
    conn.execute("ALTER TABLE outbox_v7 RENAME TO outbox")
    conn.execute("UPDATE meta SET valor = '7' WHERE chave = 'versao_esquema'")
    conn.execute("COMMIT")
    ws.fechar()
    with Workspace.abrir("dev", USUARIO, "DF", path=ws.caminho, portatil=True) as w2, w2.leitura() as ex:
        (item,) = ex.pendentes()
        assert item["maquina"] is None and item["chave"]
        assert ex.meta("versao_esquema") == str(esquema.VERSAO)
        assert ex.um("SELECT count(*) AS n FROM carga_trabalho")["n"] > 0
        assert w2.conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    assert not os.path.exists(ws.caminho + ".anterior")


def test_workspace_da_maquina_continua_em_wal_e_recriando(ws):
    assert not ws.portatil and ws.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    with ws.transacao() as ex:
        ex.definir_meta("versao_esquema", "0")
    ws.fechar()
    with Workspace.abrir("dev", USUARIO, "DF", path=ws.caminho) as w2, w2.leitura() as ex:
        assert ex.um("SELECT count(*) AS n FROM carga_trabalho")["n"] == 0  # recriado, como sempre
    assert os.path.exists(ws.caminho + ".anterior")
