"""Devolver da pasta portátil sem QGIS e sem banco: a ordem (base primeiro, depois as cargas), o estado no
`pacote.json`, a retomada depois de uma queda em cada ponto, a marca de devolvido no banco (cópia velha), o envio da
outbox segurado até a base voltar, a cópia dos registros para o workspace da máquina, o resumo e o checkpoint do
workspace portátil."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import time

import pytest
from feixe.base_offline import devolucao as dv
from feixe.base_offline import marca, portatil, resumo
from feixe.base_offline.devolucao import ResumoBase
from feixe.base_offline.marca import JaDevolvido, Marca
from feixe.sync.sincronizar import Sincronizacao
from feixe.sync.workspace import Workspace

CONTA = "u_teste"
UID = "6f1c2a3e-1111-4222-8333-444455556666"


def _pasta(tmp_path, **extra):
    pasta = str(tmp_path / "Projeto-offline-20261215")
    dados = portatil.novo(CONTA, "dev", "0.1.0", 8, "/orig/Projeto.qgz", "Projeto.qgz", "note-01", uuid=UID,
                          extra=dict({"folhas": ["2534-3"]}, **extra))  # fmt: skip
    portatil.gravar(pasta, dados)
    return pasta


class _Banco:
    """O `sync_log` da CCAR, só com a marca."""

    def __init__(self):
        self.marcas = {}
        self.fora = False

    def consultar(self, uid):
        if self.fora:
            raise ConnectionError("o banco não respondeu")
        return self.marcas.get(uid)


class _Passos(dv.Passos):
    def __init__(self, banco, outbox=2, grava=True, cai_depois_do_commit=False):
        self.banco = banco
        self.outbox = outbox
        self.grava = grava
        self.cai = cai_depois_do_commit
        self.chamadas = []
        self.estados = []
        self.envia = True  # a rede volta (ou não) no sincronizar

    def consultar_marca(self, uuid):
        self.chamadas.append("marca")
        return self.banco.consultar(uuid)

    def gravar_base(self, uuid, devolucao, antes):
        self.chamadas.append("base")
        if not self.grava:
            return None
        antes()
        m = self.banco.marcas.get(uuid)
        if m is not None and m.devolucao != devolucao:
            raise JaDevolvido(m)
        self.banco.marcas[uuid] = Marca("2026-12-15T13:00:00+00:00", {"devolucao": devolucao, "maquina": "est-07"})
        if self.cai:
            self.cai = False
            raise KeyboardInterrupt("o QGIS fechou depois do commit")
        return ["gravou"]

    def travar_camadas(self):
        self.chamadas.append("travar")

    def voltar_camadas(self):  # só a cópia velha
        self.chamadas.append("camadas")

    def sincronizar(self):
        self.chamadas.append("sinc")
        if self.envia:
            self.outbox = 0
        return {"estado": "ok" if self.envia else "offline"}

    def pendentes(self):
        return self.outbox

    def estado_no_workspace(self, estado):
        self.estados.append(estado)


# --- ordem e estado -------------------------------------------------------------------------------------------------
def test_base_primeiro_depois_as_cargas_e_estados(tmp_path):
    pasta = _pasta(tmp_path)
    p = _Passos(_Banco())
    d = dv.devolver_pasta(pasta, p)
    assert d.tipo == dv.DEVOLVIDO and d.base == ["gravou"]
    assert p.chamadas == ["marca", "base", "travar", "sinc"]
    dados = portatil.ler(pasta)
    assert dados["estado"] == portatil.DEVOLVIDO and dados["devolvido_em"] and dados["base_gravada_em"]
    assert dados["devolucao"] == p.banco.marcas[UID].devolucao
    assert p.estados == [portatil.DEVOLVENDO, portatil.DEVOLVENDO, portatil.DEVOLVIDO]
    # devolvida: um segundo Devolver não faz nada
    p.chamadas.clear()
    assert dv.devolver_pasta(pasta, p).tipo == dv.JA_DEVOLVIDO and p.chamadas == []


def test_sem_o_banco_do_feixe_nada_vai(tmp_path):
    pasta = _pasta(tmp_path)
    b = _Banco()
    b.fora = True
    p = _Passos(b)
    d = dv.devolver_pasta(pasta, p)
    assert d.tipo == dv.SEM_BANCO and "não respondeu" in d.erro
    assert p.chamadas == ["marca"] and portatil.ler(pasta)["estado"] == portatil.OFFLINE


def test_saiu_do_dialogo_fica_offline_e_repete(tmp_path):
    pasta = _pasta(tmp_path)
    p = _Passos(_Banco(), grava=False)
    assert dv.devolver_pasta(pasta, p).tipo == dv.BASE_PENDENTE
    assert portatil.ler(pasta)["estado"] == portatil.OFFLINE and "sinc" not in p.chamadas
    p.grava = True
    assert dv.devolver_pasta(pasta, p).tipo == dv.DEVOLVIDO


def test_queda_depois_do_commit_da_base_nao_grava_de_novo(tmp_path):
    pasta = _pasta(tmp_path)
    b = _Banco()
    p = _Passos(b, cai_depois_do_commit=True)
    with pytest.raises(KeyboardInterrupt):
        dv.devolver_pasta(pasta, p)
    dados = portatil.ler(pasta)
    assert dados["estado"] == portatil.DEVOLVENDO and not dados.get("base_gravada_em") and dados["devolucao"]
    assert not dv.envio_liberado(portatil.caminhos(pasta).workspace)  # as cargas ainda não vão
    p.chamadas.clear()
    d = dv.devolver_pasta(pasta, p)
    # a marca é desta cópia (mesma devolução): a base não vai de novo, só as cargas
    assert d.tipo == dv.DEVOLVIDO and d.base is None and d.marca is not None
    assert p.chamadas == ["marca", "travar", "sinc"]
    assert portatil.ler(pasta)["base_gravada_em"] == "2026-12-15T13:00:00+00:00"


def test_rede_cai_nas_cargas_fica_devolvendo_e_continua(tmp_path):
    pasta = _pasta(tmp_path)
    p = _Passos(_Banco(), outbox=3)
    p.envia = False
    d = dv.devolver_pasta(pasta, p)
    assert d.tipo == dv.FALTA_CARGAS and d.pendentes == 3
    dados = portatil.ler(pasta)
    assert dados["estado"] == portatil.DEVOLVENDO and dados["base_gravada_em"]
    assert dv.envio_liberado(portatil.caminhos(pasta).workspace)  # agora a outbox pode sair
    # de novo: a base não é consultada nem gravada outra vez
    p.chamadas.clear()
    p.envia = True
    d = dv.devolver_pasta(pasta, p)
    assert d.tipo == dv.DEVOLVIDO and p.chamadas == ["travar", "sinc"]


def test_terminar_pela_sincronizacao_de_fundo(tmp_path):
    pasta = _pasta(tmp_path)
    p = _Passos(_Banco(), outbox=1)
    p.envia = False
    assert dv.devolver_pasta(pasta, p).tipo == dv.FALTA_CARGAS
    p.chamadas.clear()
    assert dv.terminar(pasta, p, sincronizar=False).tipo == dv.FALTA_CARGAS
    p.outbox = 0  # o Trabalhador enviou
    assert dv.terminar(pasta, p, sincronizar=False).tipo == dv.DEVOLVIDO
    assert "sinc" not in p.chamadas and portatil.ler(pasta)["estado"] == portatil.DEVOLVIDO


# --- cópia velha ----------------------------------------------------------------------------------------------------
def test_copia_velha_da_pasta_e_recusada(tmp_path):
    pasta = _pasta(tmp_path)
    velha = str(tmp_path / "copia")
    shutil.copytree(pasta, velha)
    b = _Banco()
    assert dv.devolver_pasta(pasta, _Passos(b)).tipo == dv.DEVOLVIDO
    p = _Passos(b)
    d = dv.devolver_pasta(velha, p)
    assert d.tipo == dv.COPIA_ANTIGA and d.marca.maquina == "est-07"
    assert p.chamadas == ["marca", "camadas"]  # nem base, nem cargas
    dados = portatil.ler(velha)
    assert dados["estado"] == portatil.DEVOLVIDO and dados["copia_antiga"] is True
    assert dados["devolvido_em"] == "2026-12-15T13:00:00+00:00"


def test_duas_copias_ao_mesmo_tempo_a_segunda_para_na_gravacao(tmp_path):
    pasta = _pasta(tmp_path)
    b = _Banco()
    p = _Passos(b)
    # a outra cópia gravou entre a consulta e a gravação desta (a trava no banco confere de novo)
    real = p.consultar_marca
    p.consultar_marca = lambda u: (real(u), b.marcas.setdefault(u, Marca("2026-12-15T12:00:00+00:00",
                                                                        {"devolucao": "outra"})))[0]  # fmt: skip
    d = dv.devolver_pasta(pasta, p)
    assert d.tipo == dv.COPIA_ANTIGA and portatil.ler(pasta)["estado"] == portatil.DEVOLVIDO
    assert "sinc" not in p.chamadas


# --- envio liberado -------------------------------------------------------------------------------------------------
def test_envio_liberado(tmp_path):
    pasta = _pasta(tmp_path)
    ws = portatil.caminhos(pasta).workspace
    assert not dv.envio_liberado(ws)
    portatil.marcar(pasta, estado=portatil.DEVOLVENDO, devolucao="x")
    assert not dv.envio_liberado(ws)
    portatil.marcar(pasta, base_gravada_em="2026-12-15T13:00:00+00:00")
    assert dv.envio_liberado(ws)
    portatil.marcar(pasta, estado=portatil.DEVOLVIDO)
    assert dv.envio_liberado(ws)
    assert dv.envio_liberado(str(tmp_path / ".feixe" / "dev" / CONTA / "workspace.gpkg"))  # o da máquina
    assert dv.envio_liberado(None)
    with open(portatil.caminhos(pasta).json, "w") as f:
        f.write("{quebrado")
    assert not dv.envio_liberado(ws)  # na dúvida, a base primeiro


def test_sincronizacao_segura_o_push_e_puxa(monkeypatch):
    from feixe.sync import pull

    enviados, puxados = [], []
    monkeypatch.setattr(pull, "puxar", lambda ws, rx: puxados.append(1) or {"linhas": 0})

    class _Rx:
        def executar(self, *a):
            pass

        def um(self, *a):
            return {"conta": CONTA, "n": 1}

        def meta(self, chave):
            return None

    class _Ws:
        usuario = CONTA

        @contextlib.contextmanager
        def leitura(self):
            yield _Rx()

    libera = {"v": False}
    s = Sincronizacao(lambda: _Ws(), lambda: contextlib.nullcontext(_Rx()), pode_enviar=lambda ws: libera["v"])
    s._push = lambda ws: enviados.append(1)
    r = s.sincronizar()
    assert r["estado"] == "ok" and r["push"] is None and not enviados and puxados
    libera["v"] = True
    s.sincronizar()
    assert enviados


# --- marca no banco -------------------------------------------------------------------------------------------------
class _Cur:
    def __init__(self, linha=None):
        self.sql = []
        self.linha = linha

    def execute(self, sql, params=None):
        self.sql.append((sql, params))

    def fetchone(self):
        return self.linha


def test_marca_consulta_trava_e_grava():
    import datetime as dt

    cur = _Cur()
    assert marca.consultar(cur, UID) is None
    assert "sync_log" in cur.sql[0][0] and "'pacote_offline'" in cur.sql[0][0] and cur.sql[0][1] == (UID,)
    em = dt.datetime(2026, 12, 15, 13, 0, tzinfo=dt.timezone.utc)
    cur = _Cur((em, {"devolucao": "d1", "maquina": "est-07"}))
    assert marca.travar_e_conferir(cur, UID, "d1").maquina == "est-07"  # a mesma devolução: segue
    assert cur.sql[0][0].startswith("SELECT pg_advisory_xact_lock(hashtext(")
    with pytest.raises(JaDevolvido) as e:
        marca.travar_e_conferir(_Cur((em, json.dumps({"devolucao": "d0"}))), UID, "d1")
    assert e.value.marca.em == "2026-12-15T13:00:00+00:00"
    cur = _Cur()
    marca.gravar(cur, UID, "df", {"devolucao": "d1", "aplicadas": {"loc": {"inserir": 2}}})
    sql, params = cur.sql[0]
    assert sql.startswith("INSERT INTO mapcartacomp.sync_log (uf, tabela, uuid, operacao, resultado, detalhe)")
    assert params[0] == "DF" and params[1] == UID and json.loads(params[2])["devolucao"] == "d1"
    marca.gravar(cur, UID, "?", {})
    assert cur.sql[1][1][0] is None  # UF que a coluna não aceita vai nula


# --- registros para o workspace da máquina -------------------------------------------------------------------------
def _ws(path, conta=CONTA):
    ws = Workspace.abrir("dev", conta, "DF", path=path)
    return ws


def test_copiar_registros_de_recusa_para_o_workspace_da_maquina(tmp_path):
    origem = _ws(str(tmp_path / "pasta" / "feixe" / "workspace.gpkg"))
    with origem.transacao() as ex:
        ex.registrar_log("carga_trabalho", "u0", "update", "recusado", {"motivo": "veio da máquina, antes da cópia"})
    time.sleep(0.01)
    with origem.transacao() as ex:
        ex.registrar_log("carga_trabalho", "u1", "update", "recusado", {"motivo": "esta carga não está mais "
                                                                                    "atribuída a você"})  # fmt: skip
        ex.registrar_log("carga_trabalho", "u2", "update", "aplicado", {})
        ex.registrar_log("cq_amostra", "u3", "update", "conflito_perdido", {})
        ex.registrar_log("base:bc.loc", None, "devolver", "base_devolvida", {"camada": "loc"})
    origem.fechar()
    destino_path = str(tmp_path / ".feixe" / "dev" / CONTA / "workspace.gpkg")
    _ws(destino_path).fechar()
    desde = dv.registros(origem.caminho, None)[1]["em"]
    n = dv.copiar_registros(origem.caminho, destino_path, desde, CONTA, "dev")
    assert n == 3
    assert dv.copiar_registros(origem.caminho, destino_path, desde, CONTA, "dev") == 0  # não repete
    copiados = dv.registros(destino_path, None)
    assert sorted(r["uuid"] or "" for r in copiados) == ["", "u1", "u3"]
    # outra conta ou workspace que não existe: nada
    outro = str(tmp_path / ".feixe" / "dev" / "u_outro" / "workspace.gpkg")
    _ws(outro, "u_outro").fechar()
    assert dv.copiar_registros(origem.caminho, outro, None, CONTA, "dev") == 0
    assert dv.copiar_registros(origem.caminho, str(tmp_path / "nada.gpkg"), None, CONTA, "dev") == 0


# --- resumo ---------------------------------------------------------------------------------------------------------
def _log(tabela, resultado, folha, valores=None, operacao="update", **extra):
    d = {"ref": {"folha": folha}, "local": {"valores": valores or {}}}
    d.update(extra)
    return {"tabela": tabela, "resultado": resultado, "operacao": operacao, "detalhe": json.dumps(d)}


ATRIBUIDA = "esta carga não está mais atribuída a você"


def test_resumo_por_folha_em_portugues_simples():
    linhas = [
        _log("carga_trabalho", "aplicado", "2534-3", {"concluido": True}),
        _log("carga_trabalho", "aplicado", "2534-3", {"concluido": True}),
        _log("carga_trabalho", "conflito_vencido", "2534-3", {"concluido": 1}),
        _log("carga_trabalho", "recusado", "2534-1", {"concluido": True}, motivo=ATRIBUIDA),
        _log("carga_trabalho", "recusado", "2534-1", {"concluido": True}, motivo=ATRIBUIDA),
        _log("cq_amostra", "aplicado", "2534-1", {"status": 1}),
        _log("cq_inspecao", "aplicado", "2534-1", {"descricao": "x"}, operacao="insert"),
        _log("carga_trabalho", "conflito_perdido", "2534-3", {"concluido": False}),
        _log("carga_trabalho", "aplicado", "2534-3", {"concluido": True}, repetido=True),  # já estava na CCAR
        _log("carga_trabalho", "erro", "2534-3", {"concluido": True}),  # ainda na outbox
        {"tabela": "base:bc.loc", "resultado": "base_devolvida", "operacao": "devolver", "detalhe": "{}"},
    ]
    base = [ResumoBase("Localidades", novas=12, alteradas=3, apagadas=1, ja_no_banco=2, do_banco=1)]
    r = resumo.montar(base, linhas, pendentes=0, folhas_base=["2534-3", "2534-1"])
    assert r.titulo == "Tudo enviado."
    assert r.base[0] == "Folhas: 2534-3 e 2534-1."
    assert "Localidades: 12 novas, 3 alteradas e 1 apagada." in r.base
    assert "Localidades: 2 feições novas já tinham sido enviadas antes." in r.base
    assert "Localidades: 1 feição ficou com a versão da base (sua escolha)." in r.base
    assert r.folhas == [
        "Folha 2534-3: 3 cargas concluídas.",
        "Folha 2534-3: 1 ação sua foi substituída por uma mais nova, feita depois na base.",
        "Folha 2534-1: 1 amostra avaliada e 1 ocorrência anotada.",
        "Folha 2534-1: 2 ações não aceitas. Motivo: esta carga não está mais atribuída a você.",
    ]
    texto = resumo.texto(r)
    for proibido in ("uuid", "outbox", "sync_log", "outra pessoa", "banco", "offline"):
        assert proibido not in texto.lower()
    falta = resumo.montar([], [], pendentes=2)
    assert falta.titulo == "Feições enviadas. Faltam algumas cargas."
    assert falta.pendentes[0].startswith("Faltam enviar 2 ações nas cargas. Deixe este projeto aberto")
    assert falta.base == ["Nenhuma feição editada."] and falta.folhas == ["Nenhuma ação nas cargas."]
    volta = resumo.base_de_json(resumo.base_para_json(base))
    assert volta == base


# --- checkpoint do workspace portátil -------------------------------------------------------------------------------
def test_workspace_portatil_sempre_completo_no_gpkg(tmp_path):
    path = str(tmp_path / "pendrive" / "feixe" / "workspace.gpkg")
    Workspace.abrir("dev", CONTA, "DF", path=path).fechar()
    ws = Workspace.abrir("dev", CONTA, "DF", path=path, portatil=True)
    ws.conn  # noqa: B018 - abre a conexão do plugin
    ogr = sqlite3.connect(path)  # o OGR do QGIS abre as camadas e liga o WAL
    assert ogr.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    ogr.execute("SELECT count(*) FROM meta").fetchone()
    t0 = time.perf_counter()
    for i in range(50):
        with ws.transacao() as ex:
            ex.definir_meta(f"teste.{i}", str(i))
    por_escrita = (time.perf_counter() - t0) / 50
    # só o .gpkg, sem o -wal (o pendrive tirado com o QGIS aberto, ou a pasta copiada pela metade)
    copia = str(tmp_path / "so_o_gpkg.gpkg")
    shutil.copyfile(path, copia)
    c = sqlite3.connect(copia)
    assert c.execute("SELECT valor FROM meta WHERE chave = 'teste.49'").fetchone() == ("49",)
    c.close()
    ogr.close()
    ws.fechar()
    assert por_escrita < 0.25, por_escrita  # o checkpoint não pesa (uns 2 ms por escrita num SSD)
    with contextlib.suppress(OSError):
        os.remove(copia)


# --- feição nova já igual no banco ----------------------------------------------------------------------------------
class _CurBanco:
    """Cursor do psycopg2 de mentira para `banco.devolver`: tipos da tabela e as linhas que a busca da feição igual
    encontra."""

    def __init__(self, iguais):
        self.iguais = iguais
        self.sql = []
        self._ultimo = ""

    def execute(self, sql, params=None):
        self.sql.append(sql)
        self._ultimo = sql

    def fetchall(self):
        if "pg_attribute" in self._ultimo:
            return [("id", "integer"), ("nome", "text"), ("validado", "boolean"), ("geom", "geometry(Point,4674)")]
        if "ST_Equals" in self._ultimo:
            return self.iguais
        return []

    def fetchone(self):
        if "Find_SRID" in self._ultimo:
            return (4674,)
        if "INSERT" in self._ultimo:
            return ("8",)
        return None

    def close(self):
        pass


class _ConnBanco:
    def __init__(self, cur):
        self.cur = cur
        self.commits = 0

    def cursor(self):
        return self.cur

    def commit(self):
        self.commits += 1

    def rollback(self):
        pass


def test_feicao_nova_igual_no_banco_nao_vai_de_novo():
    pytest.importorskip("psycopg2")
    from feixe.base_offline import banco as b
    from feixe.base_offline import diferencas as d
    from feixe.base_offline.pacote import CamadaPacote

    camada = CamadaPacote(layer_id="l", nome="Localidades", tabela="loc", provider="postgres", fonte="", editavel=True,
                          esquema="bc", tabela_banco="loc", chave="id", coluna_geom="geom",
                          colunas=["id", "nome", "validado"])  # fmt: skip
    wkb = bytes.fromhex("0101000000cdcccccccc f447c0cdcccccccc8c2fc0".replace(" ", ""))
    linha = ({"id": None, "nome": "Vila", "validado": 1}, wkb)
    plano = b.Plano(camada, [d.Operacao(d.INSERIR, 9, None)], {}, {9: linha})

    marcas = []
    cur = _CurBanco([("7", "Vila", True)])  # já está lá, igual
    conn = _ConnBanco(cur)
    r = b.devolver(conn, [plano], gravar=True, antes_do_commit=lambda c, res: marcas.append(dict(res.novas_chaves)))
    assert r.gravado and conn.commits == 1
    assert r.ja_no_banco == {"loc": 1} and r.aplicadas["loc"] == {} and r.novas_chaves == {("loc", 9): "7"}
    assert not any(s.startswith("INSERT") for s in cur.sql)
    assert marcas == [{("loc", 9): "7"}]  # a marca vai na mesma transação, antes do commit

    cur = _CurBanco([("7", "Vila Nova", True)])  # mesma geometria, outro nome: é outra feição
    r = b.devolver(_ConnBanco(cur), [plano], gravar=True)
    assert r.aplicadas["loc"] == {d.INSERIR: 1} and r.novas_chaves == {("loc", 9): "8"} and not r.ja_no_banco

    # ensaio: o mesmo caminho, sem commit e sem a marca
    conn = _ConnBanco(_CurBanco([("7", "Vila", True)]))
    r = b.devolver(conn, [plano], gravar=False, antes_do_commit=lambda c, res: marcas.append("não"))
    assert not r.gravado and conn.commits == 0 and marcas[-1] != "não"

    # sem geometria não se compara: atributos iguais não bastam
    sem_geom = ({"id": None, "nome": "Vila", "validado": 1}, None)
    assert b.igual_no_banco(_CurBanco([("7", "Vila", True)]), camada, b.Tipos({"nome": "text"}, 0), sem_geom) is None
