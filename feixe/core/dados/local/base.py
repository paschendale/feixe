"""A área da base offline no workspace: as folhas da fila da pessoa na atividade ativa (Trabalhar offline).

Na execução, são as folhas (e lotes livres) em que ela tem carga pendente em etapa aberta numa das atividades do
subgrupo ativo, mais as da fila dela ainda não puxadas que têm cargas dessas atividades: quem fica dias sem rede
continua tendo a base das próximas folhas. No modo Avaliar, as folhas das amostras dela no elemento ativo.

A área em si (a união, com 4 km em volta) é feita no QGIS (`base_offline.projeto.area`).
"""

from __future__ import annotations

from typing import Dict, List

from . import SQL_ABERTAS, rotulo


def _em(ids: List[int]) -> str:
    return "(" + ",".join(str(int(i)) for i in ids) + ")"


def folhas_da_fila(ex, atividades: List[int], cq: bool = False) -> List[Dict]:
    """[{id_lote, folha, geom (blob do GeoPackage)}], sem repetir lote, pelo rótulo."""
    if not atividades:
        return []
    em = _em(atividades)
    if cq:
        sql = (
            f"SELECT DISTINCT l.id AS id_lote, {rotulo()} AS folha, l.geom AS geom FROM carga_trabalho c "
            "JOIN cq_amostra a ON a.id_carga_trabalho = c.id JOIN lote_etapa le ON le.id = c.id_lote_etapa "
            f"JOIN lote l ON l.id = le.id_lote WHERE c.responsavel = ? AND le.situacao IN {SQL_ABERTAS} "
            f"AND c.id_atividade IN {em}"
        )
        params: tuple = (ex.usuario,)
    else:
        sql = (
            f"SELECT DISTINCT l.id AS id_lote, {rotulo()} AS folha, l.geom AS geom FROM carga_trabalho c "
            "JOIN lote_etapa le ON le.id = c.id_lote_etapa JOIN lote l ON l.id = le.id_lote "
            f"WHERE c.responsavel = ? AND NOT c.concluido AND le.situacao IN {SQL_ABERTAS} AND c.id_atividade IN {em} "
            f"UNION SELECT DISTINCT l.id AS id_lote, {rotulo()} AS folha, l.geom AS geom FROM fila_folha f "
            "JOIN lote_etapa le ON le.id = f.id_lote_etapa JOIN lote l ON l.id = le.id_lote "
            f"WHERE f.responsavel = ? AND f.atribuida_em IS NULL AND le.situacao IN {SQL_ABERTAS} "
            f"AND EXISTS (SELECT 1 FROM carga_trabalho c WHERE c.id_lote_etapa = le.id AND c.id_atividade IN {em})"
        )
        params = (ex.usuario, ex.usuario)
    vistos = set()
    saida = []
    for r in sorted(ex.todos(sql, params), key=lambda r: (r["folha"] or "", r["id_lote"])):
        if r["id_lote"] in vistos or r["geom"] is None:
            continue
        vistos.add(r["id_lote"])
        saida.append({"id_lote": r["id_lote"], "folha": r["folha"], "geom": r["geom"]})
    return saida
