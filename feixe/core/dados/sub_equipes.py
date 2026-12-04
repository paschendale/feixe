"""Sub-equipes da unidade (D-194): grupos com nome de pessoas da equipe que trabalham em certas etapas dos fluxos.

Uma etapa tem no máximo uma sub-equipe (`fluxo_etapa.id_sub_equipe`); uma pessoa pode estar em várias. A sub-equipe é
prioridade ao distribuir (a sugestão sai dela primeiro), nunca filtro: o supervisor escolhe qualquer um da equipe.
Quem está fora da equipe continua na sub-equipe, marcado, e não entra nas sugestões; volta junto se for trazido de
volta. Sem sincronização: é planejamento do supervisor, online."""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Set

from . import ErroDados, Executor, novo_uuid
from . import cargas as dc


def listar(ex: Executor, uf: str) -> Dict:
    """As sub-equipes da UF com as pessoas e as etapas, e as etapas dos fluxos ativos da UF sem sub-equipe."""
    subs = ex.todos("SELECT id, nome FROM mapcartacomp.sub_equipe WHERE uf = %s ORDER BY nome", (uf,))
    pessoas = ex.todos(
        "SELECT sp.id_sub_equipe, sp.usuario AS conta, coalesce(u.nom_usuario::text, sp.usuario) AS nome, "
        "coalesce(f.fora_da_equipe, false) AS fora_da_equipe "
        "FROM mapcartacomp.sub_equipe_pessoa sp JOIN mapcartacomp.sub_equipe s ON s.id = sp.id_sub_equipe "
        "LEFT JOIN mapcartctrl.t_usuario u ON u.nom_contausuario = sp.usuario "
        "LEFT JOIN mapcartacomp.usuario_feixe f ON f.usuario = sp.usuario "
        "WHERE s.uf = %s ORDER BY 3",
        (uf,),
    )
    etapas = ex.todos(
        "SELECT fe.id, fe.id_sub_equipe, fe.nome, fe.fase, fe.ordem, f.id AS id_fluxo, f.nome AS fluxo, f.ativo, "
        "(SELECT count(*) FROM mapcartacomp.lote_etapa le WHERE le.id_fluxo_etapa = fe.id "
        " AND le.situacao IN ('pendente', 'em_andamento')) AS abertas "
        "FROM mapcartacomp.fluxo_etapa fe JOIN mapcartacomp.fluxo f ON f.id = fe.id_fluxo "
        "WHERE f.uf = %s ORDER BY f.nome, fe.ordem",
        (uf,),
    )
    for s in subs:
        s["pessoas"] = [
            {k: p[k] for k in ("conta", "nome", "fora_da_equipe")} for p in pessoas if p["id_sub_equipe"] == s["id"]
        ]
        s["etapas"] = [e for e in etapas if e["id_sub_equipe"] == s["id"]]
    return {"itens": subs, "sem_sub_equipe": [e for e in etapas if e["id_sub_equipe"] is None and e["ativo"]]}


def _etapas_da_uf(ex: Executor, uf: str, ids: Iterable[int]) -> List[int]:
    ids = sorted({int(i) for i in ids})
    if not ids:
        return []
    achadas = {
        r["id"]
        for r in ex.todos(
            "SELECT fe.id FROM mapcartacomp.fluxo_etapa fe JOIN mapcartacomp.fluxo f ON f.id = fe.id_fluxo "
            "WHERE fe.id = ANY(%s) AND f.uf = %s",
            (ids, uf),
        )
    }
    if achadas != set(ids):
        raise ErroDados("etapa de fluxo de outra unidade", 400)
    return ids


def conferir(ex: Executor, uf: str, id_sub_equipe: Optional[int]) -> Optional[int]:
    """A sub-equipe existe e é da UF (para o editor de fluxo); None passa (toda a equipe)."""
    if id_sub_equipe is None:
        return None
    if not ex.um("SELECT 1 AS x FROM mapcartacomp.sub_equipe WHERE id = %s AND uf = %s", (id_sub_equipe, uf)):
        raise ErroDados("sub-equipe não encontrada na sua unidade", 400)
    return id_sub_equipe


def salvar(
    ex: Executor, uf: str, id_sub_equipe: Optional[int], nome: str, pessoas: List[str], etapas: List[int]
) -> Dict:
    """Cria (sem id) ou altera a sub-equipe: nome, pessoas e etapas. As pessoas são da equipe da UF; quem está fora da
    equipe e já estava na sub-equipe fica (volta junto se for trazido de volta). Marcar uma etapa de outra sub-equipe
    passa a etapa para esta (uma sub-equipe por etapa); as desmarcadas voltam a usar toda a equipe."""
    nome = (nome or "").strip()
    if not nome:
        raise ErroDados("dê um nome à sub-equipe", 400)
    if ex.um(
        "SELECT 1 AS x FROM mapcartacomp.sub_equipe WHERE uf = %s AND lower(nome) = lower(%s) AND id <> %s",
        (uf, nome, id_sub_equipe or 0),
    ):
        raise ErroDados(f"já existe a sub-equipe {nome}", 400)
    equipe = {p["conta"]: p for p in dc.equipe(ex, uf, com_fora=True)}
    contas: Set[str] = set(pessoas or [])
    fora_da_uf = sorted(contas - set(equipe))
    if fora_da_uf:
        raise ErroDados(f"{', '.join(fora_da_uf)} não é da equipe da sua unidade", 400)
    ids_etapas = _etapas_da_uf(ex, uf, etapas or [])
    if id_sub_equipe is None:
        id_sub_equipe = ex.um(
            "INSERT INTO mapcartacomp.sub_equipe (uuid, uf, nome) VALUES (%s, %s, %s) RETURNING id",
            (novo_uuid(), uf, nome),
        )["id"]
    else:
        if not ex.um(
            "UPDATE mapcartacomp.sub_equipe SET nome = %s WHERE id = %s AND uf = %s RETURNING id",
            (nome, id_sub_equipe, uf),
        ):
            raise ErroDados("sub-equipe não encontrada na sua unidade", 404)
    # Quem está fora da equipe não aparece no editor: fica como estava.
    ficam_fora = {
        r["usuario"]
        for r in ex.todos(
            "SELECT sp.usuario FROM mapcartacomp.sub_equipe_pessoa sp JOIN mapcartacomp.usuario_feixe f "
            "ON f.usuario = sp.usuario AND f.fora_da_equipe WHERE sp.id_sub_equipe = %s",
            (id_sub_equipe,),
        )
    }
    manter = sorted(contas | ficam_fora)
    saiu = {
        r["usuario"]
        for r in ex.todos(
            "SELECT usuario FROM mapcartacomp.sub_equipe_pessoa WHERE id_sub_equipe = %s AND NOT usuario = ANY(%s)",
            (id_sub_equipe, manter),
        )
    }
    ex.executar(
        "DELETE FROM mapcartacomp.sub_equipe_pessoa WHERE id_sub_equipe = %s AND NOT usuario = ANY(%s)",
        (id_sub_equipe, manter),
    )
    for c in sorted(contas):
        ex.executar(
            "INSERT INTO mapcartacomp.sub_equipe_pessoa (id_sub_equipe, usuario) VALUES (%s, %s) "
            "ON CONFLICT DO NOTHING",
            (id_sub_equipe, c),
        )
    movidas = ex.todos(
        "SELECT fe.id, s.nome AS de FROM mapcartacomp.fluxo_etapa fe JOIN mapcartacomp.sub_equipe s "
        "ON s.id = fe.id_sub_equipe WHERE fe.id = ANY(%s) AND fe.id_sub_equipe <> %s",
        (ids_etapas, id_sub_equipe),
    )
    ex.executar(
        "UPDATE mapcartacomp.fluxo_etapa SET id_sub_equipe = NULL WHERE id_sub_equipe = %s AND NOT id = ANY(%s)",
        (id_sub_equipe, ids_etapas),
    )
    ex.executar(
        "UPDATE mapcartacomp.fluxo_etapa SET id_sub_equipe = %s WHERE id = ANY(%s) "
        "AND id_sub_equipe IS DISTINCT FROM %s",
        (id_sub_equipe, ids_etapas, id_sub_equipe),
    )
    return {
        "id": id_sub_equipe,
        "nome": nome,
        "etapas_movidas": len(movidas),
        "lotes_de_quem_saiu": _lotes_de(ex, uf, sorted(saiu), ids_etapas),
    }


def _lotes_de(ex: Executor, uf: str, contas: List[str], ids_etapas: List[int]) -> List[int]:
    """Os lotes com passagem aberta numa das etapas em que estas pessoas têm cargas (ou amostras) pendentes: o que
    redistribuir depois de tirá-las da sub-equipe."""
    if not contas or not ids_etapas:
        return []
    return [
        r["id_lote"]
        for r in ex.todos(
            "SELECT DISTINCT le.id_lote FROM mapcartacomp.carga_trabalho c "
            "JOIN mapcartacomp.lote_etapa le ON le.id = c.id_lote_etapa "
            "WHERE c.uf = %s AND c.responsavel = ANY(%s) AND NOT c.concluido AND le.id_fluxo_etapa = ANY(%s) "
            "AND le.situacao IN ('pendente', 'em_andamento') ORDER BY le.id_lote",
            (uf, contas, ids_etapas),
        )
    ]


def excluir(ex: Executor, uf: str, id_sub_equipe: int) -> None:
    """Apaga a sub-equipe; as etapas dela voltam a usar toda a equipe (ON DELETE SET NULL)."""
    if not ex.executar("DELETE FROM mapcartacomp.sub_equipe WHERE id = %s AND uf = %s", (id_sub_equipe, uf)):
        raise ErroDados("sub-equipe não encontrada na sua unidade", 404)


def escolher(ex: Executor, uf: str, ids_da_etapa: Iterable[Optional[int]], escolha: Optional[int]) -> Dict:
    """A sub-equipe de cada etapa, ou a que o supervisor escolheu ao distribuir (D-198): `escolha` None = a de cada
    etapa; 0 = nenhuma (toda a equipe); um id = essa, para todas as folhas. Volta {id da etapa ou None: sub-equipe}."""
    if escolha is None:
        return membros(ex, ids_da_etapa)
    if escolha == 0:
        return {}
    conferir(ex, uf, escolha)
    return membros(ex, [escolha])


def membros(ex: Executor, ids: Iterable[Optional[int]]) -> Dict[int, Dict]:
    """Nome e contas de cada sub-equipe pedida (para a sugestão de quem recebe)."""
    ids = sorted({i for i in ids if i})
    if not ids:
        return {}
    r: Dict[int, Dict] = {
        s["id"]: {"id": s["id"], "nome": s["nome"], "contas": []}
        for s in ex.todos("SELECT id, nome FROM mapcartacomp.sub_equipe WHERE id = ANY(%s)", (ids,))
    }
    for p in ex.todos(
        "SELECT id_sub_equipe, usuario FROM mapcartacomp.sub_equipe_pessoa WHERE id_sub_equipe = ANY(%s)", (ids,)
    ):
        r[p["id_sub_equipe"]]["contas"].append(p["usuario"])
    return r
