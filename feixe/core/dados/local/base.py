"""A área da base offline no workspace: as folhas da fila da pessoa na atividade ativa (Trabalhar offline).

Na execução, são as folhas (e lotes livres) em que ela tem carga pendente em etapa aberta numa das atividades do
subgrupo ativo, mais as da fila dela ainda não puxadas que têm cargas dessas atividades: quem fica dias sem rede
continua tendo a base das próximas folhas. No modo Avaliar, as folhas das amostras dela no elemento ativo.

A forma de cada folha: a geometria do lote quando ele a tem (lote livre); senão as cargas dela ali, que sempre têm
geometria. O lote de folha não guarda a forma (ela é a da articulação SCN, no SGBC, que o workspace não tem), e as
cargas cobrem a parte da folha que é da pessoa: as células da grade, a folha inteira da carga manual ou as amostras
do CQ. A área em si (a união, com 4 km em volta) é feita no QGIS (`base_offline.projeto.area`).
"""

from __future__ import annotations

import datetime as dt
from typing import Dict, List, Optional

from . import SQL_ABERTAS, rotulo


def _em(ids: List[int]) -> str:
    return "(" + ",".join(str(int(i)) for i in ids) + ")"


def folhas_da_fila(ex, atividades: List[int], cq: bool = False) -> List[Dict]:
    """[{id_lote, folha, geoms (blobs do GeoPackage)}], sem repetir lote, pelo rótulo. `geoms` é a do lote, quando ele
    tem, ou as das cargas que dão a folha à pessoa nessas atividades."""
    if not atividades:
        return []
    em = _em(atividades)
    cab = f"SELECT l.id AS id_lote, {rotulo()} AS folha, l.geom AS lgeom, c.geom AS cgeom "
    if cq:
        sql = (
            cab + "FROM carga_trabalho c JOIN cq_amostra a ON a.id_carga_trabalho = c.id "
            "JOIN lote_etapa le ON le.id = c.id_lote_etapa JOIN lote l ON l.id = le.id_lote "
            f"WHERE c.responsavel = ? AND le.situacao IN {SQL_ABERTAS} AND c.id_atividade IN {em}"
        )
        params: tuple = (ex.usuario,)
    else:
        # As minhas cargas pendentes, e as da passagem que espera na minha fila (ainda sem responsável).
        sql = (
            cab
            + "FROM carga_trabalho c JOIN lote_etapa le ON le.id = c.id_lote_etapa JOIN lote l ON l.id = le.id_lote "
            f"WHERE c.responsavel = ? AND NOT c.concluido AND le.situacao IN {SQL_ABERTAS} AND c.id_atividade IN {em} "
            "UNION ALL " + cab + "FROM fila_folha f JOIN lote_etapa le ON le.id = f.id_lote_etapa "
            "JOIN lote l ON l.id = le.id_lote JOIN carga_trabalho c ON c.id_lote_etapa = le.id "
            f"WHERE f.responsavel = ? AND f.atribuida_em IS NULL AND le.situacao IN {SQL_ABERTAS} "
            f"AND c.id_atividade IN {em} AND NOT c.concluido AND (c.responsavel IS NULL OR c.responsavel = ?)"
        )
        params = (ex.usuario, ex.usuario, ex.usuario)
    por: Dict[int, Dict] = {}
    for r in ex.todos(sql, params):
        f = por.setdefault(
            r["id_lote"], {"id_lote": r["id_lote"], "folha": r["folha"], "lote": r["lgeom"], "cargas": []}
        )
        if r["cgeom"] is not None:
            f["cargas"].append(r["cgeom"])
    saida = []
    for f in sorted(por.values(), key=lambda f: (f["folha"] or "", f["id_lote"])):
        geoms = [f["lote"]] if f["lote"] is not None else f["cargas"]
        if geoms:
            saida.append({"id_lote": f["id_lote"], "folha": f["folha"], "geoms": geoms})
    return saida


def _iso_gpkg(iso: str) -> str:
    """Uma hora ISO qualquer no formato em que o workspace grava `concluido_em` (UTC, milissegundos, "Z"), para
    comparar como texto."""
    d = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    d = (d if d.tzinfo is not None else d.replace(tzinfo=dt.timezone.utc)).astimezone(dt.timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def concluidas_desde(ex, desde: Optional[str]) -> int:
    """Quantas cargas a pessoa concluiu depois de `desde` (a hora ISO em que entrou no Modo Offline): as dela que estão
    concluídas, com `concluido_em` depois dessa hora. A conclusão desfeita deixa de contar (ela apaga o
    `concluido_em`). Sem `desde`, 0."""
    if not desde:
        return 0
    try:
        limite = _iso_gpkg(desde)
    except ValueError:
        return 0
    r = ex.um(
        "SELECT count(*) AS n FROM carga_trabalho WHERE responsavel = ? AND concluido AND concluido_em > ?",
        (ex.usuario, limite),
    )
    return int(r["n"] or 0) if r else 0
