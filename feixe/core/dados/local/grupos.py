"""Subgrupos da execução nas camadas do QGIS, sobre o workspace (C4, D-102, D3c).

As camadas da execução leem o workspace (online ou offline), então os subgrupos também saem dele: as atividades das
cargas da pessoa em passagens abertas, agrupadas como na CCAR (as de CQ de um tema num subgrupo só). A supervisão
continua na CCAR (`core/dados/grupos.py`).

Aqui fica também o que a montagem precisa decidir sem o QGIS (D3c), para os testes puros: o plano dos subgrupos da
execução (`plano_execucao`), os filtros das camadas do CQ (SQL do SQLite, aplicados pelo OGR como `subsetString`) e o
estado do CQ que a barra usa para mostrar as ações (`estado_cq`).
"""

from __future__ import annotations

from typing import Dict, List, Optional

from ... import recursos
from ..grupos import _agrupar
from . import SQL_ABERTAS, carga_da_folha

EU = "(SELECT valor FROM meta WHERE chave = 'usuario')"  # a conta do workspace, sem citar nada no filtro
_ABERTA = f"(SELECT id FROM lote_etapa WHERE situacao IN {SQL_ABERTAS})"


def _em(ids: List[int]) -> str:
    return ", ".join(str(int(i)) for i in ids) or "NULL"


def execucao(ex) -> List[Dict]:
    """Subgrupos da execução, cada um com `pendentes` (cargas e ocorrências por tratar, D-195). Os de CQ trazem
    `elementos` (uma camada de amostras e uma de ocorrências por atividade, pelo elemento de qualidade); os de
    produção, `expor_ocorrencias` (tenho carga numa passagem aberta planejada com "incluir correções a serem feitas":
    a camada Correções a fazer)."""
    grupos = _agrupar(
        ex.todos(
            "SELECT DISTINCT t.id AS id_tema, t.nome AS tema, fe.fase, f.ordem AS ordem_fase, a.id AS id_atividade, "
            "a.nome AS atividade FROM carga_trabalho c "
            "JOIN lote_etapa le ON le.id = c.id_lote_etapa "
            "JOIN lote l ON l.id = le.id_lote "
            "JOIN fluxo_etapa fe ON fe.id = le.id_fluxo_etapa "
            "JOIN fase f ON f.codigo = fe.fase "
            "JOIN atividade a ON a.id = c.id_atividade "
            "JOIN tema t ON t.id = l.id_tema "
            f"WHERE c.responsavel = ? AND le.situacao IN {SQL_ABERTAS}",
            (ex.usuario,),
        )
    )
    ids = sorted({i for g in grupos for i in g["atividades"]})
    nomes = {
        r["id"]: r["elemento"] or r["nome"]
        for r in ex.todos(f"SELECT id, nome, elemento FROM atividade WHERE id IN ({_em(ids)})")
    }
    expostas = {
        r["id_atividade"]
        for r in ex.todos(
            "SELECT DISTINCT c.id_atividade FROM carga_trabalho c JOIN lote_etapa le ON le.id = c.id_lote_etapa "
            f"WHERE c.responsavel = ? AND le.situacao IN {SQL_ABERTAS} AND le.expor_ocorrencias",
            (ex.usuario,),
        )
    }
    # Correção de inspeção (D5): atividades em que tenho, além da carga da folha, cargas pela grade a concluir.
    com_cargas = {
        r["id_atividade"]
        for r in ex.todos(
            "SELECT DISTINCT c.id_atividade FROM carga_trabalho c JOIN lote_etapa le ON le.id = c.id_lote_etapa "
            f"WHERE c.responsavel = ? AND le.situacao IN {SQL_ABERTAS} AND NOT {carga_da_folha()}",
            (ex.usuario,),
        )
    }
    for g in grupos:
        if g["fase"] == "correcao_inspecao":
            g["cargas"] = any(i in com_cargas for i in g["atividades"])
        elif g["fase"] == "cq":
            g["elementos"] = sorted(
                ({"id_atividade": i, "elemento": nomes.get(i) or f"atividade {i}"} for i in g["atividades"]),
                key=lambda e: (e["elemento"].lower(), e["id_atividade"]),
            )
        else:
            g["expor_ocorrencias"] = any(i in expostas for i in g["atividades"])
    falta = pendentes_por_atividade(ex)
    for g in grupos:
        g["pendentes"] = somar_pendentes(falta, g["atividades"])
        for e in g.get("elementos") or []:
            e["pendentes"] = (falta.get(e["id_atividade"]) or {}).get("amostras", 0)  # o elemento ativo (D-196)
    return grupos


def somar_pendentes(falta: Dict[int, Dict[str, int]], atividades: List[int]) -> Dict[str, int]:
    """O que falta num subgrupo (a soma das atividades dele), de `pendentes_por_atividade`."""
    soma = {k: sum((falta.get(i) or {}).get(k, 0) for i in atividades) for k in ("cargas", "amostras", "ocorrencias")}
    return dict(soma, total=sum(soma.values()))


def plano_execucao(grupos: List[Dict]) -> List[Dict]:
    """O que a Execução monta, subgrupo por subgrupo, na ordem dos grupos.

    - Produção: Minhas cargas e Minhas folhas (e Correções a fazer, com `expor_ocorrencias`), sempre num subgrupo com o
      nome da atividade, mesmo com uma atividade só: quem trabalha vê na árvore o que está fazendo (D-195; antes, no
      D-102, uma atividade só ficava sem subgrupo).
    - CQ (D3c): sempre num subgrupo "CQ · tema", com Ocorrências e Amostras por elemento (uma atividade por medida) e
      Minhas folhas; só o primeiro elemento vem ligado.
    - Correção de inspeção (D5): sempre num subgrupo "Correção · tema", com Ocorrências pendentes (ligada),
      Ocorrências tratadas (desligada), Minhas cargas só se há cargas pela grade além da carga da folha (`cargas`), e
      Minhas folhas.
    - Ninguém com carga aberta: Minhas cargas e Minhas folhas vazias, sem subgrupo, para a barra ter onde mostrar a
      próxima.

    `chave` identifica o subgrupo entre uma montagem e outra (a atividade ativa, D-195).
    """
    if not grupos:
        return [{"tipo": "producao", "chave": None, "rotulo": None, "atividades": None, "correcoes": False}]
    plano = []
    for g in grupos:
        base = {"chave": g["chave"], "rotulo": g["rotulo"], "atividades": g["atividades"]}
        if g.get("fase") == "correcao_inspecao":
            plano.append(dict(base, tipo="correcao", rotulo=f"Correção · {g['tema']}", cargas=bool(g.get("cargas"))))
        elif g.get("fase") == "cq":
            elementos = [dict(e, visivel=i == 0) for i, e in enumerate(g.get("elementos") or [])]
            plano.append(dict(base, tipo="cq", elementos=elementos))
        else:
            plano.append(dict(base, tipo="producao", correcoes=bool(g.get("expor_ocorrencias"))))
    return plano


# --- atividade ativa (D-195) ------------------------------------------------------------------------------------------
# Na Execução, um subgrupo ligado por vez: a atividade ativa. "Próxima carga" só anda nela, e a barra diz qual é.


def escolher_ativa(chaves: List[str], preferidas: List[Optional[str]], pendentes: Dict[str, int]) -> Optional[str]:
    """A atividade ativa ao montar: a primeira das `preferidas` que ainda existe (a que estava ativa, a da carga
    atual); senão a primeira com pendência, na ordem dos subgrupos; senão a primeira. Nenhum subgrupo: None."""
    for p in preferidas:
        if p in chaves:
            return p
    for c in chaves:
        if pendentes.get(c):
            return c
    return chaves[0] if chaves else None


def pendentes_por_atividade(ex) -> Dict[int, Dict[str, int]]:
    """id_atividade -> o que falta nela: `cargas` (de produção, sem as de CQ e sem a carga da folha na correção, que
    andam por outras ações), `amostras` (de CQ, por avaliar, D-196) e `ocorrencias` (por tratar, nas minhas folhas na
    correção de inspeção). Só passagens abertas. O seletor de atividade da barra mostra isso ao lado do nome."""
    saida: Dict[int, Dict[str, int]] = {}

    def de(i):
        return saida.setdefault(i, {"cargas": 0, "amostras": 0, "ocorrencias": 0})

    for r in ex.todos(
        "SELECT c.id_atividade, count(*) AS n FROM carga_trabalho c JOIN lote_etapa le ON le.id = c.id_lote_etapa "
        f"WHERE c.responsavel = ? AND NOT c.concluido AND c.id_cq_plano IS NULL AND le.situacao IN {SQL_ABERTAS} "
        f"AND NOT {carga_da_folha()} GROUP BY c.id_atividade",
        (ex.usuario,),
    ):
        de(r["id_atividade"])["cargas"] = int(r["n"])
    for r in ex.todos(
        "SELECT c.id_atividade, count(*) AS n FROM carga_trabalho c JOIN lote_etapa le ON le.id = c.id_lote_etapa "
        f"WHERE c.responsavel = ? AND NOT c.concluido AND c.id_cq_plano IS NOT NULL AND le.situacao IN {SQL_ABERTAS} "
        "GROUP BY c.id_atividade",
        (ex.usuario,),
    ):
        de(r["id_atividade"])["amostras"] = int(r["n"])
    for r in ex.todos(
        "SELECT c.id_atividade, count(DISTINCT i.uuid) AS n FROM carga_trabalho c "
        "JOIN lote_etapa le ON le.id = c.id_lote_etapa JOIN fluxo_etapa fe ON fe.id = le.id_fluxo_etapa "
        "JOIN cq_inspecao i ON i.id_lote = le.id_lote AND NOT i.tratado "
        f"WHERE c.responsavel = ? AND fe.fase = 'correcao_inspecao' AND le.situacao IN {SQL_ABERTAS} "
        "GROUP BY c.id_atividade",
        (ex.usuario,),
    ):
        de(r["id_atividade"])["ocorrencias"] = int(r["n"])
    return saida


def lotes_da_correcao(ex, atividades: List[int]) -> List[int]:
    """As minhas folhas na correção de inspeção aberta pelas atividades do subgrupo: "Próxima ocorrência" fica nelas
    quando a atividade ativa é uma correção (D-195)."""
    return [
        r["id_lote"]
        for r in ex.todos(
            "SELECT DISTINCT le.id_lote FROM carga_trabalho c JOIN lote_etapa le ON le.id = c.id_lote_etapa "
            "JOIN fluxo_etapa fe ON fe.id = le.id_fluxo_etapa "
            f"WHERE c.responsavel = ? AND fe.fase = 'correcao_inspecao' AND le.situacao IN {SQL_ABERTAS} "
            f"AND c.id_atividade IN ({_em(atividades)})",
            (ex.usuario,),
        )
    ]


def atividade_da_correcao(ex, id_lote: int) -> Optional[int]:
    """A atividade da minha carga na passagem de correção aberta da folha (para ativar o subgrupo dela)."""
    r = ex.um(
        "SELECT c.id_atividade FROM carga_trabalho c JOIN lote_etapa le ON le.id = c.id_lote_etapa "
        "JOIN fluxo_etapa fe ON fe.id = le.id_fluxo_etapa WHERE c.responsavel = ? AND le.id_lote = ? "
        f"AND fe.fase = 'correcao_inspecao' AND le.situacao IN {SQL_ABERTAS} ORDER BY c.id LIMIT 1",
        (ex.usuario, id_lote),
    )
    return r["id_atividade"] if r else None


# --- filtros das camadas do CQ (SQLite, `subsetString` do OGR) -------------------------------------------------------


def filtro_amostras(id_atividade: int) -> str:
    """Cargas de CQ minhas, da atividade (um elemento), em passagens abertas."""
    return (
        f"responsavel = {EU} AND id_cq_plano IS NOT NULL AND id_atividade = {int(id_atividade)} "
        f"AND id_lote_etapa IN {_ABERTA}"
    )


def filtro_ocorrencias(id_atividade: int) -> str:
    """Ocorrências nas minhas amostras da atividade, em passagens abertas (as que registrei e as de outro avaliador na
    mesma amostra, se houver), e as que registrei só no ponto (de outro elemento) nas passagens dessas amostras: o
    ponto aparece na hora, na camada do elemento que a pessoa está avaliando."""
    minhas = (
        f"SELECT c.{{}} FROM carga_trabalho c WHERE c.responsavel = {EU} AND c.id_cq_plano IS NOT NULL "
        f"AND c.id_atividade = {int(id_atividade)} AND c.id_lote_etapa IN {_ABERTA}"
    )
    return (
        f"(id_carga_trabalho IN ({minhas.format('id')}) OR (id_carga_trabalho IS NULL AND responsavel = {EU} "
        f"AND id_lote_etapa IN ({minhas.format('id_lote_etapa')})))"
    )


# Para ciência (D-66): apontam uma carga minha (sou quem fez a carga avaliada) e ainda sem ciência, de qualquer
# passagem (a ciência vale com a passagem encerrada) e de qualquer atividade: o grupo Feedback do CQ (D-208) fica fora
# dos modos e da atividade ativa.
# Só as de atividade com ciência de erros (D-212): sem ela (Hidrografia, no DF), a ocorrência não pede o Ciente. A
# ciência nula (workspace que ainda não releu as atividades) conta como ligada, o padrão da CCAR. Com a ciência de
# erros desligada no Feixe (`recursos`, D-218), nenhuma atividade pede: os filtros não trazem nada.
DIAS_CIENTES = 30  # Com ciência: as que dei nos últimos dias, como a aba Para ciência do painel


def com_ciencia(alias: str = "a") -> str:
    """A atividade (alias `alias`) pede o Ciente: SQL do workspace."""
    return f"coalesce({alias}.ciencia, 1) <> 0" if recursos.ciencia() else "0"


def _minhas() -> str:
    return (
        "id_carga_avaliada IN (SELECT c.id FROM carga_trabalho c LEFT JOIN atividade a ON a.id = c.id_atividade "
        f"WHERE c.responsavel = {EU} AND {com_ciencia()})"
    )


def filtro_ciencia() -> str:
    return f"ciente_em IS NULL AND {_minhas()}"


def filtro_cientes() -> str:
    # ciente_em é texto ISO em UTC no GeoPackage (`iso`): a comparação de texto vale como a de datas.
    return (
        f"ciente_em IS NOT NULL AND {_minhas()} "
        f"AND ciente_em >= strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-{DIAS_CIENTES} days')"
    )


def feedback(ex) -> Dict[str, object]:
    """O que o grupo Feedback do CQ mostra (D-208): quantas esperam a minha ciência, quantas dei nos últimos
    `DIAS_CIENTES` dias e os uuids de umas e outras (a camada base, que serve às duas camadas, sai da CCAR por eles,
    `dados.feedback`)."""
    pendentes = [r["uuid"] for r in ex.todos(f"SELECT uuid FROM cq_inspecao WHERE {filtro_ciencia()} ORDER BY uuid")]
    cientes = [r["uuid"] for r in ex.todos(f"SELECT uuid FROM cq_inspecao WHERE {filtro_cientes()} ORDER BY uuid")]
    return {"pendentes": len(pendentes), "cientes": len(cientes), "uuids": pendentes + cientes}


def filtro_correcoes(atividades: Optional[List[int]] = None) -> str:
    """Lista de correção (D-66, `expor_ocorrencias`): as não tratadas das folhas em que tenho carga numa passagem
    aberta planejada com "incluir correções a serem feitas" (e da atividade do subgrupo, se houver)."""
    extra = f" AND c.id_atividade IN ({_em(atividades)})" if atividades else ""
    return (
        "NOT tratado AND id_lote IN (SELECT le.id_lote FROM lote_etapa le WHERE le.expor_ocorrencias "
        f"AND le.situacao IN {SQL_ABERTAS} AND EXISTS (SELECT 1 FROM carga_trabalho c WHERE c.id_lote_etapa = le.id "
        f"AND c.responsavel = {EU}{extra}))"
    )


def filtro_correcao(tratado: bool, atividades: Optional[List[int]] = None) -> str:
    """Correção de inspeção (D5): as ocorrências (todas as revisões) das folhas em que tenho carga numa passagem de
    correção aberta (e da atividade do subgrupo, se houver): as pendentes (`tratado` False) ou as já tratadas."""
    extra = f" AND c.id_atividade IN ({_em(atividades)})" if atividades else ""
    return (
        f"{'' if tratado else 'NOT '}tratado AND id_lote IN (SELECT le.id_lote FROM lote_etapa le JOIN fluxo_etapa fe "
        f"ON fe.id = le.id_fluxo_etapa WHERE fe.fase = 'correcao_inspecao' AND le.situacao IN {SQL_ABERTAS} "
        f"AND EXISTS (SELECT 1 FROM carga_trabalho c WHERE c.id_lote_etapa = le.id AND c.responsavel = {EU}{extra}))"
    )


# --- estado do CQ para a barra ----------------------------------------------------------------------------------------


def estado_cq(ex) -> Dict[str, int]:
    """Quantas amostras tenho em passagens abertas (e quantas pendentes), quantas ocorrências esperam a minha ciência e
    quantas estão nas minhas folhas na correção de inspeção (e quantas por tratar): a barra mostra as ações do
    avaliador, o Ciente e as da correção só para quem tem o que fazer."""
    a = ex.um(
        "SELECT count(*) AS n, coalesce(sum(CASE WHEN a.status IS NULL THEN 1 ELSE 0 END), 0) AS pendentes "
        "FROM carga_trabalho c JOIN cq_amostra a ON a.id_carga_trabalho = c.id "
        f"JOIN lote_etapa le ON le.id = c.id_lote_etapa WHERE c.responsavel = ? AND le.situacao IN {SQL_ABERTAS}",
        (ex.usuario,),
    )
    c = ex.um(
        "SELECT count(*) AS n FROM cq_inspecao WHERE ciente_em IS NULL AND id_carga_avaliada IN (SELECT c.id FROM "
        f"carga_trabalho c LEFT JOIN atividade a ON a.id = c.id_atividade WHERE c.responsavel = ? AND {com_ciencia()})",
        (ex.usuario,),
    )
    corr = ex.um(
        "SELECT count(*) AS n, coalesce(sum(CASE WHEN tratado THEN 0 ELSE 1 END), 0) AS pendentes FROM cq_inspecao "
        "WHERE id_lote IN (SELECT le.id_lote FROM lote_etapa le JOIN fluxo_etapa fe ON fe.id = le.id_fluxo_etapa "
        f"WHERE fe.fase = 'correcao_inspecao' AND le.situacao IN {SQL_ABERTAS} AND EXISTS (SELECT 1 FROM "
        "carga_trabalho c WHERE c.id_lote_etapa = le.id AND c.responsavel = ?))",
        (ex.usuario,),
    )
    return {
        "amostras": int(a["n"]), "pendentes": int(a["pendentes"]), "ciencia": int(c["n"]),
        "correcao": int(corr["n"]), "correcao_pendentes": int(corr["pendentes"]),
    }  # fmt: skip


def cargas_cq_pendentes(ex) -> List[int]:
    """As minhas cargas de CQ pendentes: "Próxima carga" (produção) as deixa de fora; andam por "Próxima amostra"."""
    return [
        r["id"]
        for r in ex.todos(
            "SELECT id FROM carga_trabalho WHERE responsavel = ? AND NOT concluido AND id_cq_plano IS NOT NULL",
            (ex.usuario,),
        )
    ]


def fora_da_producao(ex) -> List[int]:
    """As minhas cargas pendentes que "Próxima carga" deixa de fora: as de CQ (andam por "Próxima amostra") e a carga
    da folha na correção de inspeção (anda por "Próxima ocorrência", D5)."""
    return cargas_cq_pendentes(ex) + [
        r["id"]
        for r in ex.todos(
            f"SELECT c.id FROM carga_trabalho c WHERE c.responsavel = ? AND NOT c.concluido AND {carga_da_folha()}",
            (ex.usuario,),
        )
    ]


def e_cq(ex, id_lote_etapa: Optional[int]) -> bool:
    """A passagem é de CQ? (o texto da barra de status fala de amostras)."""
    if id_lote_etapa is None:
        return False
    r = ex.um(
        "SELECT fe.fase FROM lote_etapa le JOIN fluxo_etapa fe ON fe.id = le.id_fluxo_etapa WHERE le.id = ?",
        (id_lote_etapa,),
    )
    return bool(r) and r["fase"] == "cq"
