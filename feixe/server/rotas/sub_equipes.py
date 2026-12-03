"""Sub-equipes da unidade (D-194). Só supervisor, na UF dele."""

from __future__ import annotations

from ...core.dados import sub_equipes as dse
from ..api import campo, inteiro
from .lotes import uf_de


def _lista_de(conv):
    def f(v):
        if not isinstance(v, list):
            raise ValueError(v)
        return [conv(x) for x in v]

    return f


def registrar(r, ctx) -> None:
    @r.rota("GET", "/api/sub_equipes", exige=("supervisor",))
    def _lista(req):
        with ctx.tx() as ex:
            return 200, dse.listar(ex, uf_de(ctx.eu()))

    def _salvar(req, id_sub_equipe):
        with ctx.tx() as ex:
            r = dse.salvar(
                ex,
                uf_de(ctx.eu()),
                id_sub_equipe,
                campo(req, "nome", str),
                campo(req, "pessoas", _lista_de(str), []),
                campo(req, "etapas", _lista_de(int), []),
            )
        ctx.publicar("equipe", {"sub_equipe": r["id"]})
        ctx.publicar("fluxo", {"sub_equipe": r["id"]})
        return 200, r

    @r.rota("POST", "/api/sub_equipes", exige=("supervisor",))
    def _criar(req):
        return _salvar(req, None)

    @r.rota("PUT", "/api/sub_equipes/{id}", exige=("supervisor",))
    def _alterar(req):
        return _salvar(req, inteiro(req.params["id"]))

    @r.rota("DELETE", "/api/sub_equipes/{id}", exige=("supervisor",))
    def _excluir(req):
        with ctx.tx() as ex:
            dse.excluir(ex, uf_de(ctx.eu()), inteiro(req.params["id"]))
        ctx.publicar("equipe", {"sub_equipe": None})
        ctx.publicar("fluxo", {"sub_equipe": None})
        return 200, {"ok": True}
