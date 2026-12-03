"""B8: fila de folhas por pessoa. Só supervisor, na UF dele. A atribuição pela fila acontece no concluir (cargas)."""

from __future__ import annotations

import contextlib

from ...core.dados import ErroDados
from ...core.dados import distribuir_cq as dcq
from ...core.dados import filas as dfi
from ..api import ErroApi, campo, inteiro
from .lotes import uf_de


def _sub_equipe(v) -> int:
    """Sub-equipe escolhida no diálogo de distribuir (D-198): 0 = toda a equipe, um id = essa."""
    if isinstance(v, bool) or int(v) < 0:
        raise ValueError(v)
    return int(v)


def registrar(r, ctx) -> None:
    @r.rota("GET", "/api/filas", exige=("supervisor",))
    def _lista(req):
        with ctx.tx() as ex:
            return 200, dfi.listar(ex, uf_de(ctx.eu()))

    @r.rota("POST", "/api/filas", exige=("supervisor",))
    def _adicionar(req):
        with ctx.tx() as ex:
            item = dfi.adicionar(ex, uf_de(ctx.eu()), campo(req, "responsavel", str), campo(req, "id_lote_etapa", int))
        ctx.publicar("fila", {"adicionado": item["id"]})
        if item.get("atribuida"):
            ctx.publicar("carga", {"fila": item["atribuida"]})
            ctx.publicar("lote", {"fila": item["atribuida"]["id_lote"]})
            with contextlib.suppress(ErroApi):
                ctx.qgis("cargas_mudaram", None)
        return 200, item

    @r.rota("PUT", "/api/filas/ordem", exige=("supervisor",))
    def _reordenar(req):
        ids = campo(req, "ids", lambda v: [int(x) for x in v])
        with ctx.tx() as ex:
            dfi.reordenar(ex, uf_de(ctx.eu()), campo(req, "responsavel", str), ids)
        ctx.publicar("fila", {"reordenada": True})
        return 200, {"ok": True}

    @r.rota("DELETE", "/api/filas/{id}", exige=("supervisor",))
    def _remover(req):
        with ctx.tx() as ex:
            dfi.remover(ex, uf_de(ctx.eu()), inteiro(req.params["id"]))
        ctx.publicar("fila", {"removido": True})
        return 200, {"ok": True}

    @r.rota("POST", "/api/equipe/passar", exige=("supervisor",))
    def _passar(req):
        # Equipe › Passar pendentes: folha a folha, com a regra de uma folha por pessoa (o resto entra na fila).
        with ctx.tx() as ex:
            res = dfi.passar_pendentes(ex, uf_de(ctx.eu()), campo(req, "de", str), campo(req, "para", str, padrao=None))
        ctx.publicar("fila", {"passadas": len(res["na_fila"])})
        ctx.publicar("carga", {"passadas": res["agora"] + res["liberadas"]})
        ctx.publicar("lote", {"passadas": res["agora"] + res["liberadas"]})
        with contextlib.suppress(ErroApi):
            ctx.qgis("cargas_mudaram", None)
        return 200, res

    @r.rota("POST", "/api/distribuir/sugestao", exige=("supervisor",))
    def _sugestao(req):
        with ctx.tx() as ex:
            return 200, dfi.sugestao(ex, uf_de(ctx.eu()), campo(req, "lotes", lambda v: [int(x) for x in v]),
                                     campo(req, "lote_etapas", lambda v: [int(x) for x in v], padrao=None),
                                     campo(req, "sub_equipe", _sub_equipe, padrao=None))  # fmt: skip

    @r.rota("POST", "/api/distribuir", exige=("supervisor",))
    def _distribuir(req):
        # Uma folha por pessoa (D-109): cada item entra na fila da pessoa, numa transação própria (a recusa de um não
        # impede os outros). Redistribuir (D-112) tira as cargas pendentes de quem estava com a folha. Só depois de
        # todos os itens as filas andam (quem recebeu e quem ficou sem carga), para a troca entre duas pessoas não
        # depender da ordem.
        uf = uf_de(ctx.eu())
        itens = campo(req, "itens", list)
        pedidos, recebidas, erros = [], {}, []
        puxar: list = []
        for it in itens:
            try:
                id_le, resp = int(it["id_lote_etapa"]), str(it["responsavel"])
            except (KeyError, TypeError, ValueError):
                raise ErroApi(400, "cada item precisa de id_lote_etapa e responsavel") from None
            try:
                with ctx.tx() as ex:
                    r = dfi.distribuir_uma(ex, uf, id_le, resp, puxar_agora=False)
            except ErroDados as e:
                erros.append({"id_lote_etapa": id_le, "erro": e.mensagem})
                continue
            pedidos.append((id_le, resp))
            if r.get("atribuida"):
                recebidas[id_le] = r["atribuida"]
            puxar += [resp] + r.get("liberados", [])
        for conta in dict.fromkeys(puxar):
            with ctx.tx() as ex:
                a = dfi.puxar(ex, conta)
            if a:
                recebidas[a["id_lote_etapa"]] = a
        agora = [
            {"id_lote_etapa": i, "responsavel": c, "atribuida": recebidas[i]} for i, c in pedidos if i in recebidas
        ]
        na_fila = [{"id_lote_etapa": i, "responsavel": c, "atribuida": None} for i, c in pedidos if i not in recebidas]
        if pedidos:
            ctx.publicar("fila", {"distribuidas": len(pedidos)})
            ctx.publicar("carga", {"distribuidas": len(agora)})
            ctx.publicar("lote", {"distribuidas": len(agora)})
            with contextlib.suppress(ErroApi):
                ctx.qgis("cargas_mudaram", None)
        return 200, {"agora": agora, "na_fila": na_fila, "erros": erros}

    # --- CQ (D-147): as amostras de várias folhas juntas, repartidas entre avaliadores na proporção dos pesos -------

    @r.rota("POST", "/api/distribuir_cq/sugestao", exige=("supervisor",))
    def _sugestao_cq(req):
        with ctx.tx() as ex:
            return 200, dcq.sugestao(ex, uf_de(ctx.eu()), campo(req, "lotes", lambda v: [int(x) for x in v]),
                                     campo(req, "sub_equipe", _sub_equipe, padrao=None))  # fmt: skip

    @r.rota("POST", "/api/distribuir_cq", exige=("supervisor",))
    def _distribuir_cq(req):
        lotes = campo(req, "lotes", lambda v: [int(x) for x in v])
        pesos = campo(req, "pesos", lambda v: {str(k): float(x) for k, x in dict(v).items()})
        previa = campo(req, "previa", bool, padrao=False)
        with ctx.tx() as ex:
            r = dcq.distribuir(ex, uf_de(ctx.eu()), lotes, pesos, previa)
        if not previa and r["movidas"]:
            ctx.publicar("fila", {"cq": True})
            ctx.publicar("carga", {"distribuidas_cq": r["movidas"]})
            ctx.publicar("lote", {"distribuidas_cq": r["ids_lote"]})
            with contextlib.suppress(ErroApi):
                ctx.qgis("cargas_mudaram", None)
        return 200, r
