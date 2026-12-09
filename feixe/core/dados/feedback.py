"""Feedback do CQ (D-208): a camada base em que as ocorrências para ciência foram registradas, lida na CCAR.

O operador recebe a ocorrência pelo workspace (pull, D-66). Para ler o erro no mapa ele precisa também da camada que o
avaliador inspecionou: a da EDGV ligada à atividade de CQ. Ela sai das camadas vinculadas ao fluxo do CQ: a etapa de CQ
da passagem em que a ocorrência foi registrada (`fluxo_etapa_atividade`), a atividade dela (a da amostra, quando a
ocorrência tem amostra; senão todas as da etapa) e as camadas da atividade (`atividade_camada`), no schema da base
cartográfica do projeto e da UF do lote (`base_cartografica`).

Só entram as camadas que existem na base (`geometry_columns`) e têm feição na extensão dos lotes das ocorrências: o
grupo de hidrografia tem dezenas de camadas, e a pessoa só precisa das que têm o que ver ali. A camada no QGIS é
filtrada pela mesma extensão.

SQL compatível com PostgreSQL 9.6. Os nomes de schema e de camada são conferidos (os CHECKs das tabelas usam a mesma
regra) antes de entrar no SQL, que não aceita identificador como parâmetro.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence

from . import Executor

S = "mapcartacomp"
_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")
MARGEM = 0.01  # graus em volta da extensão: a ocorrência na borda do lote ainda mostra a feição vizinha


def _ident(nome: str) -> str:
    if not _IDENT.match(nome or ""):
        raise ValueError(f"nome inválido: {nome!r}")
    return f'"{nome}"'


def camadas_vinculadas(ex: Executor, uuids: Sequence[str]) -> List[Dict]:
    """(esquema, camada) de cada camada vinculada à atividade de CQ das ocorrências, sem repetir."""
    if not uuids:
        return []
    return ex.todos(
        f"SELECT DISTINCT b.esquema, ac.camada FROM {S}.cq_inspecao i "
        f"JOIN {S}.lote l ON l.id = i.id_lote "
        f"JOIN {S}.base_cartografica b ON b.cod_projeto = l.cod_projeto AND b.uf = l.uf "
        f"JOIN {S}.lote_etapa le ON le.id = i.id_lote_etapa "
        f"JOIN {S}.fluxo_etapa_atividade fa ON fa.id_fluxo_etapa = le.id_fluxo_etapa "
        f"JOIN {S}.atividade_camada ac ON ac.id_atividade = fa.id_atividade "
        f"LEFT JOIN {S}.carga_trabalho c ON c.id = i.id_carga_trabalho "
        "WHERE i.uuid::text = ANY(%s) AND (c.id_atividade IS NULL OR fa.id_atividade = c.id_atividade) "
        "ORDER BY b.esquema, ac.camada",
        (list(uuids),),
    )


def extensao(ex: Executor, uuids: Sequence[str]) -> Optional[List[float]]:
    """xmin, ymin, xmax, ymax (EPSG:4674) dos lotes das ocorrências (o lote folha pela articulação, que ele não guarda
    em `geom`), com os pontos, mais a margem. None sem ocorrência."""
    if not uuids:
        return None
    r = ex.um(
        "SELECT ST_XMin(e) AS xmin, ST_YMin(e) AS ymin, ST_XMax(e) AS xmax, ST_YMax(e) AS ymax FROM ("
        "SELECT ST_Extent(g) AS e FROM ("
        f"SELECT coalesce(l.geom, ST_Multi(ar.geom)) AS g FROM {S}.lote l "
        "LEFT JOIN mapcartctrl.t_articulacao_scn ar ON ar.id_articulacao_scn = l.id_articulacao_scn "
        f"WHERE l.id IN (SELECT id_lote FROM {S}.cq_inspecao WHERE uuid::text = ANY(%s)) "
        f"UNION ALL SELECT i.geom FROM {S}.cq_inspecao i WHERE i.uuid::text = ANY(%s)) x) y",
        (list(uuids), list(uuids)),
    )
    if not r or r["xmin"] is None:
        return None
    return [r["xmin"] - MARGEM, r["ymin"] - MARGEM, r["xmax"] + MARGEM, r["ymax"] + MARGEM]


def _metadados(ex: Executor, pares: List[Dict]) -> Dict[tuple, Dict]:
    """Geometria, SRID, tipo e chave primária de cada camada que existe na base."""
    if not pares:
        return {}
    linhas = ex.todos(
        "SELECT g.f_table_schema AS esquema, g.f_table_name AS camada, g.f_geometry_column AS geom, g.srid, g.type, "
        "(SELECT a.attname FROM pg_index ix JOIN pg_attribute a ON a.attrelid = ix.indrelid "
        "AND a.attnum = ix.indkey[0] WHERE ix.indrelid = (quote_ident(g.f_table_schema) || '.' || "
        "quote_ident(g.f_table_name))::regclass AND ix.indisprimary AND ix.indnatts = 1) AS chave "
        "FROM geometry_columns g JOIN unnest(%s::text[], %s::text[]) AS p(esquema, camada) "
        "ON g.f_table_schema = p.esquema AND g.f_table_name = p.camada",
        ([p["esquema"] for p in pares], [p["camada"] for p in pares]),
    )
    saida: Dict[tuple, Dict] = {}
    for r in linhas:
        saida.setdefault((r["esquema"], r["camada"]), r)  # uma coluna de geometria por camada na EDGV
    return saida


def filtro_extensao(geom: str, srid: int, ext: Sequence[float]) -> str:
    """WHERE da camada base: as feições na extensão (o mesmo texto vai para o subsetString do QGIS)."""
    env = f"ST_MakeEnvelope({float(ext[0])!r}, {float(ext[1])!r}, {float(ext[2])!r}, {float(ext[3])!r}, 4674)"
    if int(srid or 0) not in (0, 4674):
        env = f"ST_Transform({env}, {int(srid)})"
    return f"{_ident(geom)} && {env}"


def camadas_base(ex: Executor, uuids: Sequence[str]) -> Dict:
    """As camadas base das ocorrências (as que existem e têm feição na extensão), com o que o QGIS precisa para
    abri-las, e a extensão. `faltam`: camadas vinculadas que a base não tem (aviso, não erro)."""
    vinculadas = camadas_vinculadas(ex, uuids)
    ext = extensao(ex, uuids)
    if not vinculadas or ext is None:
        return {"camadas": [], "extensao": ext, "faltam": []}
    meta = _metadados(ex, vinculadas)
    faltam = [f"{p['esquema']}.{p['camada']}" for p in vinculadas if (p["esquema"], p["camada"]) not in meta]
    existentes = [meta[k] for k in sorted(meta)]
    if not existentes:
        return {"camadas": [], "extensao": ext, "faltam": faltam}
    partes = [
        f"SELECT %s AS esquema, %s AS camada WHERE EXISTS (SELECT 1 FROM {_ident(m['esquema'])}.{_ident(m['camada'])} "
        f"WHERE {filtro_extensao(m['geom'], m['srid'], ext)})"
        for m in existentes
    ]
    params: List[str] = []
    for m in existentes:
        params += [m["esquema"], m["camada"]]
    com_feicao = {(r["esquema"], r["camada"]) for r in ex.todos(" UNION ALL ".join(partes), tuple(params))}
    camadas = [
        {"esquema": m["esquema"], "camada": m["camada"], "geom": m["geom"], "srid": int(m["srid"] or 0),
         "tipo": m["type"], "chave": m["chave"], "filtro": filtro_extensao(m["geom"], m["srid"], ext)}
        for m in existentes if (m["esquema"], m["camada"]) in com_feicao
    ]  # fmt: skip
    return {"camadas": camadas, "extensao": ext, "faltam": faltam}
