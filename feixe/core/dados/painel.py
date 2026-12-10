"""Leituras agregadas do painel no navegador: o Início por papel e as abas da Supervisão (D-103).

Atividade em produção segue o mesmo corte dos subgrupos do QGIS (D-102, `grupos`): atividade da etapa aberta de um
lote (pendente ou em andamento, no máximo uma por lote; D-105); as de CQ de um tema ficam num grupo só. Assim o painel
e as camadas contam a mesma história.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from . import Executor
from . import cq as dcq
from . import fluxos as df
from .grupos import _agrupar

_ABERTAS = "('pendente', 'em_andamento')"


def _membros(ex: Executor, uf: Optional[str]) -> List[Dict]:
    """Lote x atividade das etapas atuais e abertas da UF, com o que o agrupamento precisa."""
    return ex.todos(
        "SELECT l.id AS id_lote, t.id AS id_tema, t.nome AS tema, fe.fase, f.ordem AS ordem_fase, "
        "a.id AS id_atividade, a.nome AS atividade FROM mapcartacomp.lote l "
        "JOIN mapcartacomp.lote_etapa le ON le.id_lote = l.id "
        "JOIN mapcartacomp.fluxo_etapa fe ON fe.id = le.id_fluxo_etapa "
        "JOIN mapcartacomp.fase f ON f.codigo = fe.fase "
        "JOIN mapcartacomp.fluxo_etapa_atividade fa ON fa.id_fluxo_etapa = fe.id "
        "JOIN mapcartacomp.atividade a ON a.id = fa.id_atividade "
        "JOIN mapcartacomp.tema t ON t.id = l.id_tema "
        f"WHERE le.situacao IN {_ABERTAS} AND (%s::text IS NULL OR l.uf = %s)",
        (uf, uf),
    )


def _cargas(ex: Executor, uf: Optional[str]) -> List[Dict]:
    """Cargas das etapas atuais e abertas, por atividade, lote e responsável (nulo = a atribuir)."""
    return ex.todos(
        "SELECT c.id_atividade, le.id_lote, c.responsavel, coalesce(u.nom_usuario::text, c.responsavel) AS nome, "
        "count(*) AS total, count(*) FILTER (WHERE c.concluido) AS concluidas, "
        "count(*) FILTER (WHERE c.concluido AND c.concluido_em > now() - interval '7 days') AS concluidas_7d, "
        "max(c.concluido_em) AS ultima "
        "FROM mapcartacomp.carga_trabalho c "
        "JOIN mapcartacomp.lote_etapa le ON le.id = c.id_lote_etapa "
        "JOIN mapcartacomp.lote l ON l.id = le.id_lote "
        "LEFT JOIN mapcartctrl.t_usuario u ON u.nom_contausuario = c.responsavel "
        f"WHERE le.situacao IN {_ABERTAS} AND (%s::text IS NULL OR l.uf = %s) GROUP BY 1, 2, 3, 4",
        (uf, uf),
    )


def _chave(fase: str, id_tema: int, id_atividade: int) -> str:
    return f"cq-{id_tema}" if fase == "cq" else f"a-{id_atividade}"


def _fila_de(r: Optional[Dict]) -> Dict:
    """Quem tem a folha na fila: o nome (`fila_de`) e a conta (`fila_de_conta`)."""
    return {"fila_de": r["nome"] if r else None, "fila_de_conta": r["conta"] if r else None}


def _mais_recente(a, b):
    return b if a is None or (b is not None and b > a) else a


def supervisao(ex: Executor, uf: Optional[str]) -> Dict:
    """Atividades em produção com folhas, pessoas e o andamento das cargas; o detalhe de cada lote (para a tabela
    Folhas) e de cada pessoa (para a Equipe); e o status nacional da unidade."""
    membros = _membros(ex, uf)
    grupos = _agrupar(membros)
    fase_da_atividade = {m["id_atividade"]: (m["fase"], m["id_tema"]) for m in membros}
    por_chave = {g["chave"]: g for g in grupos}
    for g in grupos:
        g.update(lotes=set(), pessoas=set(), total=0, concluidas=0, com_alguem=0, a_atribuir=0, concluidas_7d=0)
    for m in membros:
        por_chave[_chave(m["fase"], m["id_tema"], m["id_atividade"])]["lotes"].add(m["id_lote"])

    # Folha na fila de alguém já tem destino: as cargas a atribuir dela contam como "na fila", não como sem dono.
    fila = {
        r["id_lote"]: r
        for r in ex.todos(
            "SELECT le.id_lote, f.responsavel AS conta, coalesce(u.nom_usuario::text, f.responsavel) AS nome "
            "FROM mapcartacomp.fila_folha f "
            "JOIN mapcartacomp.lote_etapa le ON le.id = f.id_lote_etapa "
            "LEFT JOIN mapcartctrl.t_usuario u ON u.nom_contausuario = f.responsavel "
            f"WHERE f.atribuida_em IS NULL AND le.situacao IN {_ABERTAS} AND (%s::text IS NULL OR f.uf = %s)",
            (uf, uf),
        )
    }
    for g in grupos:
        g["na_fila"] = 0
    lotes: Dict[int, Dict] = {}
    pessoas: Dict[str, Dict] = {}
    # Amostras de CQ sem avaliador, por atividade (elemento): o "Precisa de você" do Início (D3d). Separadas das cargas
    # de produção a atribuir (D-101), que nunca contam amostra.
    sem_avaliador: Dict[int, Dict] = {}
    for c in _cargas(ex, uf):
        fase, id_tema = fase_da_atividade.get(c["id_atividade"], (None, None))
        g = por_chave.get(_chave(fase, id_tema, c["id_atividade"])) if fase else None
        pendentes = c["total"] - c["concluidas"]
        if g:
            g["total"] += c["total"]
            g["concluidas"] += c["concluidas"]
            g["concluidas_7d"] += c["concluidas_7d"]
            if c["responsavel"]:
                g["com_alguem"] += pendentes
                g["pessoas"].add(c["responsavel"])
            elif c["id_lote"] in fila:
                g["na_fila"] += pendentes
            else:
                g["a_atribuir"] += pendentes
                if fase == "cq" and pendentes:
                    s = sem_avaliador.setdefault(
                        c["id_atividade"], {"id_atividade": c["id_atividade"], "chave": g["chave"], "amostras": 0,
                                            "lotes": set()},
                    )  # fmt: skip
                    s["amostras"] += pendentes
                    s["lotes"].add(c["id_lote"])
        lote = lotes.setdefault(c["id_lote"], {"responsaveis": {}, "a_atribuir": 0, "na_fila": 0, "ultima": None})
        lote["ultima"] = _mais_recente(lote["ultima"], c["ultima"])
        if c["responsavel"]:
            lote["responsaveis"][c["responsavel"]] = c["nome"]
            p = pessoas.setdefault(
                c["responsavel"],
                {"conta": c["responsavel"], "nome": c["nome"], "pendentes": 0, "concluidas_7d": 0, "ultima": None,
                 "grupos": set(), "lotes": set(), "por_grupo": {}, "por_lote": {}},
            )  # fmt: skip
            p["pendentes"] += pendentes
            p["concluidas_7d"] += c["concluidas_7d"]
            p["ultima"] = _mais_recente(p["ultima"], c["ultima"])
            if g and pendentes:
                p["grupos"].add(g["chave"])
                p["lotes"].add(c["id_lote"])
                # Pendentes por atividade em produção: a Equipe diz "12 amostras" no CQ e "30 cargas" na produção.
                p["por_grupo"][g["chave"]] = p["por_grupo"].get(g["chave"], 0) + pendentes
                # O que a pessoa tem agora, lote a lote: em Filas, a primeira linha da fila de cada atividade. No CQ,
                # também por elemento (cada atividade de CQ do tema é um elemento).
                e = p["por_lote"].setdefault((c["id_lote"], g["chave"]), {"pendentes": 0, "por_atividade": {}})
                e["pendentes"] += pendentes
                if fase == "cq":
                    e["por_atividade"][c["id_atividade"]] = e["por_atividade"].get(c["id_atividade"], 0) + pendentes
        elif c["id_lote"] in fila:
            lote["na_fila"] += pendentes
        else:
            lote["a_atribuir"] += pendentes

    for g in grupos:
        g["lotes"] = sorted(g["lotes"])
        g["pessoas"] = len(g["pessoas"])
    iniciadas = {
        r["id_lote"]: r["iniciada_em"]
        for r in ex.todos(
            "SELECT l.id AS id_lote, coalesce(le.iniciada_em, le.criado_em) AS iniciada_em FROM mapcartacomp.lote l "
            "JOIN mapcartacomp.lote_etapa le ON le.id_lote = l.id "
            f"WHERE le.situacao IN {_ABERTAS} AND (%s::text IS NULL OR l.uf = %s)",
            (uf, uf),
        )
    }
    # `fila_de` e `responsaveis` são os nomes (o filtro da tabela Folhas); `fila_de_conta` e `quem` levam a conta junto,
    # para o nome inteiro e a conta no hover.
    detalhe_lotes = [
        {"id_lote": i, "responsaveis": sorted(d["responsaveis"].values()),
         "quem": sorted(({"conta": c, "nome": n} for c, n in d["responsaveis"].items()), key=lambda x: x["nome"]),
         "a_atribuir": d["a_atribuir"], "na_fila": d["na_fila"], **_fila_de(fila.get(i)), "ultima": d["ultima"],
         "iniciada_em": iniciadas.get(i)}
        for i, d in lotes.items()
    ]  # fmt: skip
    for i, inicio in iniciadas.items():
        if i not in lotes:
            detalhe_lotes.append(
                {
                    "id_lote": i,
                    "responsaveis": [],
                    "quem": [],
                    "a_atribuir": 0,
                    "na_fila": 0,
                    **_fila_de(fila.get(i)),
                    "ultima": None,
                    "iniciada_em": inicio,
                }
            )
    nomes_cq = elementos(
        ex, {a for p in pessoas.values() for e in p["por_lote"].values() for a in e["por_atividade"]}, membros
    )
    for p in pessoas.values():
        p["grupos"] = sorted(p["grupos"])
        p["lotes"] = sorted(p["lotes"])
        p["por_lote"] = [
            {"id_lote": i, "chave": k, "pendentes": e["pendentes"],
             "elementos": por_elemento(e["por_atividade"], nomes_cq)}
            for (i, k), e in sorted(p["por_lote"].items())
        ]  # fmt: skip
    status = ex.todos(
        "SELECT status_nacional, count(*) AS n FROM mapcartacomp.lote WHERE (%s::text IS NULL OR uf = %s) GROUP BY 1",
        (uf, uf),
    )
    return {
        "grupos": grupos,
        "lotes": detalhe_lotes,
        "pessoas": sorted(pessoas.values(), key=lambda p: p["nome"]),
        "status": {r["status_nacional"]: r["n"] for r in status},
        "amostras_sem_avaliador": _sem_avaliador(ex, sem_avaliador, membros),
    }


def _nomes_elemento(ex: Executor, ids) -> Dict[int, Optional[str]]:
    """Nome do elemento de cada atividade de CQ (`f_elemento_nome`, como no pull)."""
    if not ids:
        return {}
    return {
        r["id"]: r["elemento"]
        for r in ex.todos(
            "SELECT a.id, mapcartacomp.f_elemento_nome(a.id_medidadequalidade) AS elemento "
            "FROM mapcartacomp.atividade a WHERE a.id = ANY(%s)",
            (sorted(ids),),
        )
    }


def elementos(ex: Executor, ids, membros: Optional[List[Dict]] = None) -> Dict[int, str]:
    """Como chamar cada atividade de CQ na tela: o elemento; sem ele, o nome da atividade."""
    nomes = _nomes_elemento(ex, ids)
    atividades = {m["id_atividade"]: m["atividade"] for m in membros or []}
    faltam = [i for i in ids if not nomes.get(i) and i not in atividades]
    if faltam:
        atividades.update(
            {r["id"]: r["nome"] for r in ex.todos("SELECT id, nome FROM mapcartacomp.atividade WHERE id = ANY(%s)",
                                                  (sorted(faltam),))}
        )  # fmt: skip
    return {i: nomes.get(i) or atividades.get(i) or f"atividade {i}" for i in ids}


def por_elemento(por_atividade: Dict[int, int], nomes: Dict[int, str]) -> List[Dict]:
    """Amostras por elemento, da maior para a menor; elementos com o mesmo nome somam."""
    soma: Dict[str, int] = {}
    for a, n in por_atividade.items():
        if n:
            soma[nomes.get(a, f"atividade {a}")] = soma.get(nomes.get(a, f"atividade {a}"), 0) + n
    return [{"elemento": k, "pendentes": n} for k, n in sorted(soma.items(), key=lambda x: (-x[1], x[0]))]


def _sem_avaliador(ex: Executor, por_atividade: Dict[int, Dict], membros: List[Dict]) -> List[Dict]:
    """As amostras sem avaliador por atividade de CQ, com o nome do elemento (`f_elemento_nome`, como no pull)."""
    if not por_atividade:
        return []
    nomes = {m["id_atividade"]: (m["atividade"], m["tema"]) for m in membros}
    elementos = _nomes_elemento(ex, por_atividade)
    saida = []
    for ativ, s in por_atividade.items():
        nome, tema = nomes.get(ativ, (None, None))
        saida.append(
            {**s, "atividade": nome, "tema": tema, "elemento": elementos.get(ativ), "lotes": sorted(s["lotes"])}
        )
    return sorted(saida, key=lambda s: (s["chave"], -s["amostras"], s["elemento"] or s["atividade"] or ""))


def nomes(ex: Executor, contas: List[str]) -> Dict[str, str]:
    """Nome de cada conta no SGBC (`mapcartctrl.t_usuario`); conta sem cadastro fica de fora."""
    if not contas:
        return {}
    return {
        r["conta"]: r["nome"]
        for r in ex.todos(
            "SELECT nom_contausuario AS conta, nom_usuario::text AS nome FROM mapcartctrl.t_usuario "
            "WHERE nom_contausuario = ANY(%s)",
            (sorted(set(contas)),),
        )
        if r["nome"]
    }


def esperando(ex: Executor, uf: str) -> List[Dict]:
    """Folhas cuja última etapa terminou (concluída ou pulada, ou em andamento com todas as cargas concluídas) e que só
    andam quando o supervisor abrir a próxima. No CQ, todas as amostras avaliadas: a folha vem com o resultado
    (`cq.resultados`) e espera Aprovar ou Nova revisão (D4).

    Agrupadas pela decisão: tema, etapa que terminou e a próxima do fluxo (nula = fim do fluxo). Folha já CONCLUIDA
    para a CCAR fica de fora.
    """
    linhas = ex.todos(
        "SELECT l.id AS id_lote, l.tipo, mapcartacomp.f_rotulo(l.tipo, l.nome, le.revisao) AS folha_revisao, "
        "l.id_tema, t.nome AS tema, fe.id AS id_etapa, fe.nome AS etapa, le.situacao, le.id AS id_lote_etapa, "
        "fe.fase, le.resultado, coalesce(le.concluida_em, le.atualizado_em) AS desde, l.id_fluxo, fl.nome AS fluxo, "
        "n.id AS id_proxima, n.nome AS proxima "
        "FROM mapcartacomp.lote l "
        f"JOIN mapcartacomp.lote_etapa le ON le.id = {df._ULTIMA} "
        "JOIN mapcartacomp.fluxo_etapa fe ON fe.id = le.id_fluxo_etapa "
        "JOIN mapcartacomp.fluxo fl ON fl.id = l.id_fluxo "
        "JOIN mapcartacomp.tema t ON t.id = l.id_tema "
        "LEFT JOIN LATERAL (SELECT x.id, x.nome FROM mapcartacomp.fluxo_etapa x WHERE x.id_fluxo = l.id_fluxo "
        "AND x.ordem > fe.ordem ORDER BY x.ordem LIMIT 1) n ON true "
        f"WHERE le.situacao NOT IN {_ABERTAS} AND l.status_nacional <> 'CONCLUIDA' AND l.uf = %s "
        "AND NOT EXISTS (SELECT 1 FROM mapcartacomp.lote_etapa x WHERE x.id_lote = l.id "
        f"AND x.situacao IN {_ABERTAS}) "
        "ORDER BY t.nome, fe.ordem, folha_revisao",
        (uf,),
    )
    # E as que terminaram as cargas (D-109): etapa em andamento com todas as cargas concluídas. Para o supervisor é a
    # mesma decisão; abrir a próxima conclui a etapa (`fluxos.avancar`). Na correção de inspeção (D5), os dois
    # critérios juntos: todas as ocorrências da folha tratadas (de todas as revisões) e todas as cargas concluídas (a
    # carga da folha conclui sozinha com a última tratada; carga pela grade, quem a tem conclui); sem carga nenhuma
    # (nada a tratar ao abrir), basta não ter ocorrência por tratar.
    linhas += ex.todos(
        "SELECT l.id AS id_lote, l.tipo, mapcartacomp.f_rotulo(l.tipo, l.nome, le.revisao) AS folha_revisao, "
        "l.id_tema, t.nome AS tema, fe.id AS id_etapa, fe.nome AS etapa, le.situacao, le.id AS id_lote_etapa, "
        "fe.fase, le.resultado, "
        "coalesce((SELECT max(c.concluido_em) FROM mapcartacomp.carga_trabalho c WHERE c.id_lote_etapa = le.id), "
        "(SELECT max(i.tratado_em) FROM mapcartacomp.cq_inspecao i WHERE i.id_lote = l.id), le.iniciada_em) AS desde, "
        "l.id_fluxo, fl.nome AS fluxo, n.id AS id_proxima, n.nome AS proxima "
        "FROM mapcartacomp.lote l "
        "JOIN mapcartacomp.lote_etapa le ON le.id_lote = l.id AND le.situacao = 'em_andamento' "
        "JOIN mapcartacomp.fluxo_etapa fe ON fe.id = le.id_fluxo_etapa "
        "JOIN mapcartacomp.fluxo fl ON fl.id = l.id_fluxo "
        "JOIN mapcartacomp.tema t ON t.id = l.id_tema "
        "LEFT JOIN LATERAL (SELECT x.id, x.nome FROM mapcartacomp.fluxo_etapa x WHERE x.id_fluxo = l.id_fluxo "
        "AND x.ordem > fe.ordem ORDER BY x.ordem LIMIT 1) n ON true "
        "WHERE l.uf = %s AND fe.fase <> 'envio_gcq' "
        "AND (fe.fase = 'correcao_inspecao' OR EXISTS (SELECT 1 FROM mapcartacomp.carga_trabalho c "
        "WHERE c.id_lote_etapa = le.id)) "
        "AND NOT EXISTS (SELECT 1 FROM mapcartacomp.carga_trabalho c WHERE c.id_lote_etapa = le.id "
        "AND NOT c.concluido) "
        "AND (fe.fase <> 'correcao_inspecao' OR NOT EXISTS (SELECT 1 FROM mapcartacomp.cq_inspecao i "
        "WHERE i.id_lote = l.id AND NOT i.tratado)) ORDER BY t.nome, fe.ordem, folha_revisao",
        (uf,),
    )
    # CQ (D4): a folha com o CQ avaliado espera a decisão sobre o resultado (Aprovar ou Nova revisão), e as folhas com
    # o mesmo resultado ficam juntas, para decidir em lote. CQ já decidido (aprovado no fim do fluxo) é só fim do fluxo.
    for r in linhas:
        if r["fase"] == "cq" and r["resultado"]:
            r["fase"] = None
    res = dcq.resultados(ex, [r["id_lote_etapa"] for r in linhas if r["fase"] == "cq"])
    # Correção (D5): quantas ocorrências a folha teve e foram tratadas, para a frase do grupo.
    tratadas = {
        o["id_lote"]: o["n"]
        for o in ex.todos(
            "SELECT id_lote, count(*) AS n FROM mapcartacomp.cq_inspecao WHERE id_lote = ANY(%s) AND tratado "
            "GROUP BY id_lote",
            ([r["id_lote"] for r in linhas if r["fase"] == "correcao_inspecao"],),
        )
    } if any(r["fase"] == "correcao_inspecao" for r in linhas) else {}  # fmt: skip
    grupos: Dict[tuple, Dict] = {}
    for r in linhas:
        cq = res.get(r["id_lote_etapa"]) if r["fase"] == "cq" else None
        resultado = cq["resultado"] if cq else None
        g = grupos.setdefault(
            (r["id_tema"], r["id_etapa"], r["id_proxima"], resultado),
            {"tema": r["tema"], "etapa": r["etapa"], "fluxo": r["fluxo"], "id_proxima": r["id_proxima"],
             "proxima": r["proxima"], "fase": r["fase"], "resultado": resultado, "folhas": [], "desde": None,
             "ate": None},
        )  # fmt: skip
        g["folhas"].append(
            {
                "id_lote": r["id_lote"],
                "folha_revisao": r["folha_revisao"],
                "tipo": r["tipo"],
                "situacao": r["situacao"],
                "desde": r["desde"],
                "cq": cq,
                "ocorrencias_tratadas": tratadas.get(r["id_lote"], 0) if r["fase"] == "correcao_inspecao" else None,
            }
        )
        if r["desde"] is not None:
            g["desde"] = r["desde"] if g["desde"] is None else min(g["desde"], r["desde"])
            g["ate"] = r["desde"] if g["ate"] is None else max(g["ate"], r["desde"])
    # Fim do fluxo por último: é outra decisão (encerrar a folha), não abrir a próxima. O CQ decide mesmo no fim.
    return sorted(grupos.values(), key=lambda g: (g["id_proxima"] is None and g["fase"] != "cq", -len(g["folhas"])))
