"""CQ de um fluxo inteiro (Supervisão › CQ): cada lote do fluxo com todas as suas passagens de CQ, o resultado de cada
uma, a decisão do supervisor e onde o lote está agora; e o resultado por elemento no fluxo.

Esperando você mostra só o CQ que espera decisão e a gaveta só o da etapa atual: depois de Aprovar ou Nova revisão o
resultado sumia da supervisão, mas as passagens, os planos e as amostras continuam no banco. Aqui eles são lidos de
novo, sem gravar nada.

Estado do lote em relação ao CQ, pela passagem de CQ mais recente (as puladas não contam):
- `antes`: o lote ainda não passou por CQ;
- `em_avaliacao`: a passagem está aberta e falta avaliar amostra (ou ainda não há amostras sorteadas);
- `esperando`: aberta, com todas as amostras avaliadas: espera Aprovar ou Nova revisão (Esperando você);
- `aprovada` / `nova_revisao`: o supervisor decidiu. A passagem concluída sem decisão gravada (concluída à mão, ou
  convertida do DF) conta pelo que abriu em seguida: uma passagem na revisão seguinte é `nova_revisao` (a nova revisão
  reabre a etapa que conta revisão, que no DF é a aquisição, na revisão seguinte); o resto é `aprovada`, inclusive uma
  revisão pontual na mesma revisão.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from . import ErroDados, Executor
from . import cq as dcq

ABERTAS = ("pendente", "em_andamento")


def decisao(p: Dict) -> Optional[str]:
    """`aprovada`, `reprovada` ou None (passagem aberta). Sem decisão gravada, a passagem seguinte decide: na revisão
    seguinte, a folha voltou (`reprovada`)."""
    if p["situacao"] in ABERTAS:
        return None
    if p.get("resultado") in ("aprovada", "reprovada"):
        return p["resultado"]
    seguinte = p.get("revisao_seguinte")
    return "reprovada" if seguinte is not None and seguinte > (p.get("revisao") or 0) else "aprovada"


def estado(passagens: List[Dict]) -> str:
    """Estado do lote pela passagem de CQ mais recente (`passagens` em ordem, cada uma com `decisao` e `cq`)."""
    if not passagens:
        return "antes"
    p = passagens[-1]
    if p["decisao"] == "aprovada":
        return "aprovada"
    if p["decisao"] == "reprovada":
        return "nova_revisao"
    cq = p["cq"]
    return "esperando" if cq["planos"] and not cq["faltam"] else "em_avaliacao"


def elementos(lotes: List[Dict]) -> List[Dict]:
    """Resultado por elemento no fluxo, somando a passagem de CQ mais recente de cada lote (D-209)."""
    por: Dict[str, Dict] = {}
    for lote in lotes:
        if not lote["passagens"]:
            continue
        for p in lote["passagens"][-1]["cq"]["planos"]:
            nome = p.get("elemento") or p["atividade"]
            e = por.setdefault(
                nome, {"elemento": nome, "amostras": 0, "avaliadas": 0, "nao_conformes": 0, "fracao_critica": None,
                       "lotes": 0, "acima": 0},
            )  # fmt: skip
            e["amostras"] += p["amostras"]
            e["avaliadas"] += p["avaliadas"]
            e["nao_conformes"] += p["nao_conformes"]
            e["lotes"] += 1
            e["acima"] += 1 if p["excede"] else 0
            if e["fracao_critica"] is None:
                e["fracao_critica"] = p.get("fracao_critica")
    return list(por.values())


def fluxo(ex: Executor, uf: Optional[str], id_fluxo: int) -> Dict:
    """`GET /api/fluxos/{id}/cq`. Com UF, só um fluxo da unidade; sem (gerente), qualquer um."""
    f = ex.um(
        "SELECT f.id, f.nome, f.uf, t.nome AS tema FROM mapcartacomp.fluxo f "
        "JOIN mapcartacomp.tema t ON t.id = f.id_tema WHERE f.id = %s",
        (id_fluxo,),
    )
    if not f or (uf and f["uf"] != uf):
        raise ErroDados("fluxo não encontrado na sua unidade", 404)
    lotes = ex.todos(
        "SELECT l.id AS id_lote, l.tipo, l.nome FROM mapcartacomp.lote l WHERE l.id_fluxo = %s ORDER BY l.nome, l.id",
        (id_fluxo,),
    )
    passagens = ex.todos(
        "SELECT le.id AS id_lote_etapa, le.id_lote, le.situacao, le.resultado, le.revisao, "
        "le.concluida_em AS decidida_em, fe.nome AS etapa, "
        "mapcartacomp.f_rotulo(l.tipo, l.nome, le.revisao) AS folha_revisao, "
        "s.revisao AS revisao_seguinte "
        "FROM mapcartacomp.lote_etapa le JOIN mapcartacomp.lote l ON l.id = le.id_lote "
        "JOIN mapcartacomp.fluxo_etapa fe ON fe.id = le.id_fluxo_etapa "
        "LEFT JOIN LATERAL (SELECT x.revisao FROM mapcartacomp.lote_etapa x "
        "WHERE x.id_lote = le.id_lote AND x.id > le.id AND x.situacao <> 'pulada' ORDER BY x.id LIMIT 1) s ON true "
        "WHERE l.id_fluxo = %s AND fe.fase = 'cq' AND le.situacao <> 'pulada' ORDER BY le.id_lote, le.id",
        (id_fluxo,),
    )
    # Onde o lote está agora: a passagem aberta; sem ela, a última (D-105).
    agora = {
        r["id_lote"]: r
        for r in ex.todos(
            "SELECT DISTINCT ON (le.id_lote) le.id_lote, le.id, le.situacao, fe.nome AS etapa, "
            "mapcartacomp.f_rotulo(l.tipo, l.nome, le.revisao) AS folha_revisao "
            "FROM mapcartacomp.lote_etapa le JOIN mapcartacomp.lote l ON l.id = le.id_lote "
            "JOIN mapcartacomp.fluxo_etapa fe ON fe.id = le.id_fluxo_etapa WHERE l.id_fluxo = %s "
            "ORDER BY le.id_lote, le.situacao IN ('pendente', 'em_andamento') DESC, le.id DESC",
            (id_fluxo,),
        )
    }
    # Quem tem cargas por concluir na passagem de agora (no CQ, os avaliadores com amostras por avaliar).
    responsaveis: Dict[int, List[str]] = {}
    ids_agora = [a["id"] for a in agora.values() if a["situacao"] in ABERTAS]
    if ids_agora:
        for r in ex.todos(
            "SELECT DISTINCT c.id_lote_etapa, coalesce(u.nom_usuario::text, c.responsavel) AS nome "
            "FROM mapcartacomp.carga_trabalho c "
            "LEFT JOIN mapcartctrl.t_usuario u ON u.nom_contausuario = c.responsavel "
            "WHERE c.id_lote_etapa = ANY(%s) AND NOT c.concluido AND c.responsavel IS NOT NULL",
            (ids_agora,),
        ):
            responsaveis.setdefault(r["id_lote_etapa"], []).append(r["nome"])
    res = dcq.resultados(ex, [p["id_lote_etapa"] for p in passagens])
    por_lote: Dict[int, List[Dict]] = {}
    for p in passagens:
        lista = por_lote.setdefault(p["id_lote"], [])
        lista.append(
            {
                "id_lote_etapa": p["id_lote_etapa"], "folha_revisao": p["folha_revisao"], "etapa": p["etapa"],
                "ordem": len(lista) + 1, "situacao": p["situacao"], "decisao": decisao(p),
                "decidida_em": p["decidida_em"] if p["situacao"] not in ABERTAS else None,
                "cq": res[p["id_lote_etapa"]],
            }
        )  # fmt: skip
    saida = []
    for lote in lotes:
        ps = por_lote.get(lote["id_lote"], [])
        a = agora.get(lote["id_lote"])
        saida.append(
            {
                **lote, "estado": estado(ps), "passagens": ps,
                "agora": {"folha_revisao": a["folha_revisao"], "etapa": a["etapa"], "situacao": a["situacao"],
                          "responsaveis": sorted(responsaveis.get(a["id"], []))} if a else None,
            }
        )  # fmt: skip
    return {"id_fluxo": f["id"], "fluxo": f["nome"], "tema": f["tema"], "lotes": saida, "elementos": elementos(saida)}
