"""CQ. D2: planos de amostragem numa passagem; só o supervisor cria ou refaz, na CCAR, como o resto da supervisão.
D3a: a execução do CQ (amostras, ocorrências, ciência) sobre o workspace, online ou offline, como minhas cargas
(D-111, D-123); cada escrita acorda a sincronização. D5: a correção de inspeção (tratar, próxima ocorrência), do
mesmo jeito. As ocorrências da folha para o supervisor leem a CCAR.

Registrado antes de `fluxos`, porque `POST /api/lote_etapas/{id}/{acao}` (iniciar, concluir...) casaria também com
`/cq_plano`."""

from __future__ import annotations

import contextlib
import re
from typing import Dict

from ...core.dados import cq as dq
from ...core.dados.local import cargas as lc
from ...core.dados.local import cq as lq
from ..api import ErroApi, campo, inteiro
from .cargas import EXECUTORES, _no_qgis, _publicar
from .lotes import uf_de

_UUID = re.compile(r"^[0-9a-fA-F-]{36}$")


def _uuid(v: str) -> str:
    if not _UUID.match(v or ""):
        raise ErroApi(400, "ocorrência inválida")
    return v.lower()


def _bool(v) -> bool:
    if isinstance(v, bool):
        return v
    raise ValueError(v)


def _status(v) -> int:
    if isinstance(v, bool) or v not in (0, 1):
        raise ValueError(v)
    return int(v)


def _num(v) -> float:
    if isinstance(v, bool):
        raise ValueError(v)
    return float(v)


def _mudou_cq(ctx, dados: Dict, progresso=None) -> None:
    """Depois de uma escrita do CQ no workspace: o painel recarrega (`cq`) e as camadas do workspace mostram já."""
    ctx.publicar("cq", dados)
    _no_qgis(ctx, "cargas_mudaram", progresso, True)


def avaliar(ctx, id_amostra: int, status: int, observacao=lq._NADA, atividades=None) -> Dict:
    """Avaliar a amostra (rota e, no D3c, a barra do Feixe): a carga de CQ conclui e a resposta aponta a próxima (na
    barra, só do elemento ativo: `atividades`, D-196)."""
    ctx.exigir_pronto()
    with ctx.local() as ex:
        r = lq.avaliar(ex, id_amostra, status, observacao, atividades)
    _publicar(ctx, r)
    _mudou_cq(ctx, {"amostra": id_amostra, "status": status}, r["progresso"])
    return r


def registrar_ocorrencia(ctx, x, y, id_carga: int, anotacao=None, elemento=None) -> Dict:
    ctx.exigir_pronto()
    with ctx.local() as ex:
        r = lq.registrar(ex, x, y, id_carga, anotacao, elemento)
    _mudou_cq(ctx, {"ocorrencia": r["ocorrencia"]["uuid"], "registrada": True})
    return r


# Meia largura da janela do "Ver no QGIS" de uma ocorrência, em graus (~450 m): o ponto e o entorno da célula.
_RAIO_ZOOM = 0.004


def _zoom_ponto(ctx, x, y) -> Dict:
    if ctx.zoom_para is None:
        raise ErroApi(503, "QGIS indisponível")
    ctx.zoom_para(x - _RAIO_ZOOM, y - _RAIO_ZOOM, x + _RAIO_ZOOM, y + _RAIO_ZOOM, 4674)
    return {"ok": True}


def proxima_amostra(ctx, id_lote=None) -> Dict:
    """Continuar no QGIS, da Execução › CQ: a próxima amostra pendente (na folha, se dada) vira a carga atual. Sem a
    folha, só no elemento ativo no QGIS (D-196); com ela, a escolha é da pessoa, e o QGIS passa para o elemento."""
    ctx.exigir_pronto()
    ativas = None
    if id_lote is None:
        with contextlib.suppress(ErroApi):
            ativas = ctx.qgis("atividades_cq_ativas")
    with ctx.leitura() as ex:
        r = lq.proxima_amostra(ex, id_lote, None, ativas)
        progresso = lc.progresso(ex, r["carga"]["id_lote_etapa"]) if r else None
    if r:
        _no_qgis(ctx, "focar_amostra", r["carga"], progresso)
    return {"carga": r["carga"] if r else None, "amostra": r["amostra"] if r else None, "progresso": progresso}


def focar_amostra(ctx, id_amostra: int) -> Dict:
    """Trabalhar nesta (ou Ver no QGIS) numa amostra minha: a carga de CQ dela vira a amostra atual no QGIS."""
    ctx.exigir_pronto()
    with ctx.leitura() as ex:
        a = lq.amostra(ex, id_amostra)
        if a is None or a["responsavel"] != ex.usuario:
            raise ErroApi(404, "amostra não encontrada")
        carga = lc.uma(ex, a["id_carga_trabalho"])
        progresso = lc.progresso(ex, carga["id_lote_etapa"])
    carga.pop("responsavel", None)
    ctx.qgis("focar_amostra", carga, progresso)
    return {"carga": carga, "amostra": a, "progresso": progresso}


def ciente(ctx, uuid: str) -> Dict:
    """Ciência do operador numa ocorrência (rota e barra do Feixe): grava no workspace e avisa o painel e as camadas."""
    ctx.exigir_pronto()
    with ctx.local() as ex:
        res = lq.ciente(ex, uuid)
    _mudou_cq(ctx, {"ocorrencia": uuid, "ciente": True})
    return res


def tratar(ctx, uuid: str, tratado: bool = True) -> Dict:
    """Correção de inspeção (D5, rota e barra do Feixe): marca ou desmarca a ocorrência como tratada no workspace; a
    carga da folha conclui com a última, e a resposta aponta a próxima por tratar."""
    ctx.exigir_pronto()
    with ctx.local() as ex:
        res = lq.tratar(ex, uuid, tratado)
    if res.get("fila"):
        ctx.publicar("fila", {"atribuida": res["fila"]})
        ctx.publicar("lote", {"fila": res["fila"]["id_lote"]})
    ctx.publicar("carga", {"correcao": res["ocorrencia"]["id_lote"]})
    _mudou_cq(ctx, {"ocorrencia": uuid, "tratado": bool(tratado)})
    return res


def proxima_ocorrencia(ctx, referencia=None, id_lote=None, so_lotes=None) -> Dict:
    """Próxima ocorrência por tratar (barra do Feixe e "Continuar no QGIS" da Execução › Correção): vira a ocorrência
    atual no QGIS, sem mudar a escala. `so_lotes`: só as folhas da atividade ativa (a barra, D-195). Nenhuma:
    ocorrência nula, com o andamento da folha."""
    ctx.exigir_pronto()
    with ctx.leitura() as ex:
        o = lq.proxima_ocorrencia(ex, referencia, id_lote, so_lotes)
        progresso = lq.progresso_correcao(ex, o["id_lote"] if o else id_lote) if (o or id_lote) else None
    if o:
        _no_qgis(ctx, "focar_ocorrencia", o, progresso)
    return {"ocorrencia": o, "progresso": progresso}


def registrar(r, ctx) -> None:
    # --- D3d: antes das rotas com {id}/{uuid} no mesmo lugar, que casariam com "proxima" e "ciente" ---

    @r.rota("POST", "/api/inspecoes/proxima", exige=EXECUTORES)
    def _proxima_ocorrencia(req):
        ref = campo(req, "referencia", str, padrao=None)
        return 200, proxima_ocorrencia(
            ctx, _uuid(ref) if ref else None, campo(req, "id_lote", int, padrao=None)
        )  # fmt: skip

    @r.rota("POST", "/api/amostras/proxima", exige=EXECUTORES)
    def _proxima(req):
        return 200, proxima_amostra(ctx, campo(req, "id_lote", int, padrao=None))

    @r.rota("POST", "/api/amostras/{id}/zoom", exige=EXECUTORES)
    def _zoom_amostra(req):
        return 200, focar_amostra(ctx, inteiro(req.params["id"]))

    @r.rota("POST", "/api/inspecoes/ciente", exige=EXECUTORES)
    def _ciente_folha(req):
        id_lote = campo(req, "id_lote", int)
        ctx.exigir_pronto()
        with ctx.local() as ex:
            res = lq.ciente_da_folha(ex, id_lote)
        if res["cientes"]:
            _mudou_cq(ctx, {"id_lote": id_lote, "ciente": True, "uuids": res["uuids"]})
        return 200, res

    @r.rota("POST", "/api/inspecoes/{uuid}/zoom", exige=EXECUTORES)
    def _zoom_ocorrencia(req):
        u = _uuid(req.params["uuid"])
        ctx.exigir_pronto()
        with ctx.leitura() as ex:
            o = lq.ocorrencia(ex, u)
        if o is None:
            raise ErroApi(404, "ocorrência não encontrada")
        return 200, _zoom_ponto(ctx, o["x"], o["y"])

    @r.rota("POST", "/api/lotes/{id}/ocorrencias/{uuid}/zoom", exige=("supervisor",))
    def _zoom_da_folha(req):
        u = _uuid(req.params["uuid"])
        with ctx.tx() as ex:
            itens = dq.ocorrencias_do_lote(ex, uf_de(ctx.eu()), inteiro(req.params["id"]))["itens"]
        o = next((i for i in itens if i["uuid"] == u), None)
        if o is None:
            raise ErroApi(404, "ocorrência não encontrada neste lote")
        return 200, _zoom_ponto(ctx, o["x"], o["y"])

    # --- execução sobre o workspace (D3a) ---

    @r.rota("GET", "/api/amostras", exige=EXECUTORES)
    def _amostras(req):
        le = req.query.get("lote_etapa")
        situacao = req.query.get("situacao")
        pendente = {"pendente": True, "avaliada": False}.get(situacao or "")
        if situacao and pendente is None:
            raise ErroApi(400, "situacao deve ser pendente ou avaliada")
        id_le = inteiro(le, "lote_etapa") if le else None
        if ctx.preparando():
            return 200, {"itens": [], "preparando": True}
        with ctx.leitura() as ex:
            return 200, {"itens": lq.amostras(ex, id_le, pendente)}

    @r.rota("POST", "/api/amostras/{id}", exige=EXECUTORES)
    def _avaliar(req):
        corpo = req.corpo if isinstance(req.corpo, dict) else {}
        obs = corpo.get("observacao", lq._NADA)
        return 200, avaliar(ctx, inteiro(req.params["id"]), campo(req, "status", _status), obs)

    @r.rota("GET", "/api/inspecoes", exige=EXECUTORES)
    def _inspecoes(req):
        lote, le = req.query.get("id_lote"), req.query.get("id_lote_etapa")
        if ctx.preparando():
            return 200, {"itens": [], "preparando": True}
        with ctx.leitura() as ex:
            itens = lq.ocorrencias(
                ex, inteiro(lote, "id_lote") if lote else None, inteiro(le, "id_lote_etapa") if le else None
            )
        return 200, {"itens": itens}

    @r.rota("POST", "/api/inspecoes", exige=EXECUTORES)
    def _registrar(req):
        return 200, registrar_ocorrencia(
            ctx, campo(req, "x", _num), campo(req, "y", _num), campo(req, "id_carga_trabalho", int),
            campo(req, "anotacao", padrao=None), campo(req, "elemento", padrao=None),
        )  # fmt: skip

    @r.rota("POST", "/api/inspecoes/{uuid}", exige=EXECUTORES)
    def _editar(req):
        u = _uuid(req.params["uuid"])
        corpo = req.corpo if isinstance(req.corpo, dict) else {}
        anotacao = corpo.get("anotacao", lq._NADA)
        x, y = campo(req, "x", _num, padrao=None), campo(req, "y", _num, padrao=None)
        if (x is None) != (y is None):
            raise ErroApi(400, "para mudar o ponto, informe x e y")
        ctx.exigir_pronto()
        with ctx.local() as ex:
            res = lq.editar(ex, u, anotacao, x, y)
        _mudou_cq(ctx, {"ocorrencia": u})
        return 200, res

    @r.rota("DELETE", "/api/inspecoes/{uuid}", exige=EXECUTORES)
    def _apagar(req):
        u = _uuid(req.params["uuid"])
        ctx.exigir_pronto()
        with ctx.local() as ex:
            res = lq.apagar(ex, u)
        _mudou_cq(ctx, {"ocorrencia": u, "apagada": True})
        return 200, res

    @r.rota("POST", "/api/inspecoes/{uuid}/ciente", exige=EXECUTORES)
    def _ciente(req):
        return 200, ciente(ctx, _uuid(req.params["uuid"]))

    @r.rota("POST", "/api/inspecoes/{uuid}/tratar", exige=EXECUTORES)
    def _tratar(req):
        return 200, tratar(ctx, _uuid(req.params["uuid"]), campo(req, "tratado", _bool, padrao=True))

    # --- supervisão, na CCAR ---

    @r.rota("GET", "/api/lotes/{id}/ocorrencias", exige=("supervisor",))
    def _do_lote(req):
        with ctx.tx() as ex:
            return 200, dq.ocorrencias_do_lote(ex, uf_de(ctx.eu()), inteiro(req.params["id"]))

    # --- planos (D2) e resultado (D4), na CCAR ---

    @r.rota("GET", "/api/cq_planos/{id}", exige=("supervisor",))
    def _um_plano(req):
        with ctx.tx() as ex:
            return 200, dq.plano(ex, uf_de(ctx.eu()), inteiro(req.params["id"]))

    @r.rota("GET", "/api/lote_etapas/{id}/cq_planos", exige=("supervisor",))
    def _planos(req):
        with ctx.tx() as ex:
            return 200, dq.planos(ex, uf_de(ctx.eu()), inteiro(req.params["id"]))

    @r.rota("POST", "/api/cq_regua", exige=("supervisor",))
    def _regua(req):
        # Régua nova do CQ (D-193): prévia por padrão. Com `lqa` no corpo, a régua dada (a do fluxo ainda não salvo);
        # sem ele, o padrão atual da etapa de cada passagem.
        previa = campo(req, "previa", _bool, padrao=True)
        id_fe = campo(req, "id_fluxo_etapa", int, padrao=None)
        ids = campo(req, "lotes_etapas", padrao=None)
        if id_fe is None and not ids:
            raise ErroApi(400, "informe a etapa do fluxo ou as passagens")
        corpo = req.corpo if isinstance(req.corpo, dict) else {}
        padrao = None
        if "lqa" in corpo:
            padrao = {"lqa": corpo.get("lqa"), "fracao_critica": corpo.get("fracao_critica")}
        with ctx.tx() as ex:
            res = dq.regua(
                ex, uf_de(ctx.eu()), ids_le=[inteiro(i) for i in ids or []], id_fluxo_etapa=id_fe, padrao=padrao,
                previa=previa,
            )  # fmt: skip
        if not previa and res["mudam"]:
            ctx.publicar("lote", {"cq_regua": [i["id_lote_etapa"] for i in res["itens"] if i["muda"]]})
        return 200, res

    @r.rota("POST", "/api/lote_etapas/{id}/cq_plano", exige=("supervisor",))
    def _plano(req):
        id_le = inteiro(req.params["id"])
        previa = campo(req, "previa", _bool, padrao=False)
        semente = campo(req, "semente", int, padrao=None)
        if semente is not None and semente <= 0:
            raise ErroApi(400, "semente inválida")
        with ctx.tx() as ex:
            res = dq.criar_plano(
                ex, uf_de(ctx.eu()), id_le, campo(req, "id_atividade", int), campo(req, "nivel"), campo(req, "lqa"),
                campo(req, "fracao_critica", padrao=None), previa=previa,
                refazer=campo(req, "refazer", _bool, padrao=False), semente=semente,
            )  # fmt: skip
        if not previa:
            # As amostras são cargas da passagem: o painel (gaveta, Distribuir) e as camadas do QGIS acompanham.
            ctx.publicar("carga", {"geradas": [id_le]})
            ctx.publicar("lote", {"cq_plano": id_le})
            _no_qgis(ctx, "cargas_geradas")
        return 200, res
