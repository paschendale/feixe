#!/usr/bin/env python3
"""Converte o sistema atual da GGC-DF (schema bc100ggcdf_apoio, no banco da GGC) para o mapcartacomp (banco da CCAR).

Uso:
    python3 scripts/db/migrar_df.py <conninfo_ggc> <conninfo_ccar> [--ensaio] [--relatorio arquivo.txt]
                                    [--limiar 0.5] [--sem-grade]

Lê o banco da GGC (só leitura) e escreve no da CCAR numa única transação, conectado como dono do mapcartacomp.
Com --ensaio tudo é desfeito no fim. Pode ser rodado de novo: os uuid são derivados das chaves de origem (uuid5) e
cada linha é inserida ou atualizada, nunca duplicada. Precisa de psycopg2 (o Python do QGIS já traz).

Mapeamento (decisões no build log do projeto):
- atividade -> as atividades do BC100 do pré-seed do catálogo (002_referencias.sql), pelo nome; fluxos
  "DF Hidrografia", "DF Área Densamente Edificada", "DF Posição Geográfica de Localidade" e "DF Nome Local"
  (a aquisição de nome local, atividade 22, é um tema com fluxo próprio, D-186);
- folha_revisao "2534-3" -> lote 2534 do tema, passagem de etapa na revisão 3;
- "NNNN-E" e "NNNN-R" -> correção de inspeção; "FINAL" -> correção topológica; "INSUMO_NOME" e "CORTE_M_DAGUA" ->
  revisões pontuais que não contam revisão; estas três são repartidas pela folha onde está a maior parte da carga;
- CQ: uma atividade por tema + medida (o nome da medida é o do SGBC) e um plano retroativo por medida em cada
  passagem. Cada amostra de origem vira uma carga da atividade da sua medida, com uma amostra: a carga de hidrografia
  com três amostras (nome, omissão, comissão) vira três cargas na mesma célula. A medida vem da amostra, não da
  atividade da carga. Na ADE, omissão e acurácia temporal foram sorteadas na grade completa e comissão e consistência
  topológica nas células com ADE. A letra-código é a do tamanho de amostra tabelado mais próximo do n observado; o LQA
  é 4% na hidrografia e o da etapa de CQ do DF (2,5%) nos outros temas, o Ac sai da letra e do LQA pelo Quadro 6 e a
  fração crítica é a da etapa (2,5%), como num plano criado no Feixe;
- as passagens das atividades pela grade (aquisição e revisões de hidrografia, ADE, localidade e nome local),
  concluídas e em andamento, passam para a grade estatística no nível da atividade (D-158, D-160). A célula entra na
  folha quando tem área em comum com ela (D-188), e a da borda entra nas folhas vizinhas; tudo se mede na parte da
  célula dentro da folha, porque as cargas antigas (0,05°) encaixam na folha e a faixa da borda já foi feita dentro
  dela. Entram as células com o centroide dessa parte dentro das cargas antigas da passagem (no miolo, o centroide da
  célula; uma revisão parcial fica parcial); a célula fica concluída quando as cargas antigas concluídas cobrem ao
  menos o limiar dessa parte (padrão 50%) ou quando a passagem toda já está concluída, com a conclusão mais recente
  entre elas e quem tem mais área concluída nela; a pendente fica com quem tem mais área pendente nela (ou sem
  responsável). O CQ (amostras avaliadas nas células antigas) e as etapas que não
  são pela grade ficam com as cargas antigas. --sem-grade desliga a passagem para a grade;
- ignorados (e listados no relatório): atividade nula, massa d'água (não executado), "NNNN-X", "SHOW",
  rótulos que são uma conta de usuário ("u_<número>", lotes de teste), as células de CQ não sorteadas e cargas com
  mais da metade da área fora da folha (exceto grupos de CQ inteiros fora da folha do rótulo, que são erro de
  digitação do rótulo e vão para a folha onde estão);
- CQ planejado e não sorteado no sistema atual (passagem de CQ em andamento sem nenhuma amostra): as células dele
  ficam de fora e o Feixe sorteia os planos pelo padrão da etapa, com o código do plugin, prontos para distribuir.
"""

from __future__ import annotations

import argparse
import collections
import datetime
import os
import re
import sys
import uuid
from typing import Dict, List, Optional, Tuple

# O sorteio dos CQs que o sistema atual não sorteou usa o mesmo código do plugin (feixe/core/dados/cq.py).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from feixe.core.cq import amostragem  # noqa: E402
from feixe.core.dados import ExecutorPg  # noqa: E402
from feixe.core.dados import cq as cq_feixe  # noqa: E402

NAMESPACE = uuid.UUID("5b0f0d3e-6c1e-4f43-9a54-3c1b8f2f1d00")
UF = "DF"
PROJETO = "BC100"
FUSO = "America/Sao_Paulo"

TEMAS = {
    "hid": "Hidrografia",
    "ade": "Área Densamente Edificada",
    "lml": "Posição Geográfica de Localidade",
    "nl": "Nome Local",
}

# Medidas de qualidade (nome em mapcartctrl.t_qua_medidadequalidade) das atividades de CQ do DF.
NOME, OMISSAO, COMISSAO = "Nome Geográfico", "Omissão", "Comissão"
ACURACIA, TOPOLOGIA = "Acurácia Temporal", "Consistência Topológica"
POSICIONAL, TEMATICA = "Acurácia Posicional", "Acurácia Temática"
_LML = "BC100 - Posição Geográfica de Localidade"

# Atividades do DF: as do pré-seed do catálogo (002_referencias.sql, D-87, com os nomes da 008), procuradas pelo nome;
# a conversão não as cria nem muda os padrões de geração delas. chave: (tema, fase, nome, medida de qualidade)
_HID = "BC100 - Hidrografia"
_ADE = "BC100 - Área Densamente Edificada"
ATIVIDADES = {
    "hid_aq": ("hid", "aquisicao", f"Aquisição {_HID}", None),
    "hid_cq_nome": ("hid", "cq", f"CQ {_HID} - {NOME}", NOME),
    "hid_cq_omi": ("hid", "cq", f"CQ {_HID} - {OMISSAO}", OMISSAO),
    "hid_cq_com": ("hid", "cq", f"CQ {_HID} - {COMISSAO}", COMISSAO),
    "hid_ci": ("hid", "correcao_inspecao", f"Correção de inspeção {_HID}", None),
    "hid_ct": ("hid", "correcao_topologica", f"Correção topológica {_HID}", None),
    "hid_gcq": ("hid", "envio_gcq", f"Envio à GCQ {_HID}", None),
    "hid_ins": ("hid", "revisao", f"Revisão pontual {_HID} - nomes de insumo", None),
    "hid_cor": ("hid", "revisao", f"Revisão pontual {_HID} - corte de massa d'água", None),
    "ade_aq": ("ade", "aquisicao", f"Aquisição {_ADE}", None),
    "ade_cq_omi": ("ade", "cq", f"CQ {_ADE} - {OMISSAO}", OMISSAO),
    "ade_cq_acu": ("ade", "cq", f"CQ {_ADE} - {ACURACIA}", ACURACIA),
    "ade_cq_com": ("ade", "cq", f"CQ {_ADE} - {COMISSAO}", COMISSAO),
    "ade_cq_top": ("ade", "cq", f"CQ {_ADE} - {TOPOLOGIA}", TOPOLOGIA),
    "ade_ci": ("ade", "correcao_inspecao", f"Correção de inspeção {_ADE}", None),
    "ade_ct": ("ade", "correcao_topologica", f"Correção topológica {_ADE}", None),
    "ade_gcq": ("ade", "envio_gcq", f"Envio à GCQ {_ADE}", None),
    "lml_aq": ("lml", "aquisicao", f"Aquisição {_LML}", None),
    "lml_cq_com": ("lml", "cq", f"CQ {_LML} - {COMISSAO}", COMISSAO),
    "lml_cq_omi": ("lml", "cq", f"CQ {_LML} - {OMISSAO}", OMISSAO),
    "lml_cq_pos": ("lml", "cq", f"CQ {_LML} - {POSICIONAL}", POSICIONAL),
    "lml_cq_tem": ("lml", "cq", f"CQ {_LML} - {TEMATICA}", TEMATICA),
    "lml_ci": ("lml", "correcao_inspecao", f"Correção de inspeção {_LML}", None),
    "lml_gcq": ("lml", "envio_gcq", f"Envio à GCQ {_LML}", None),
    "nl_aq": ("nl", "aquisicao", "Aquisição BC100 - Nome Local", None),
    "nl_ci": ("nl", "correcao_inspecao", "Correção de inspeção BC100 - Nome Local", None),
    "nl_gcq": ("nl", "envio_gcq", "Envio à GCQ BC100 - Nome Local", None),
}  # fmt: skip

# Fluxos: tema -> (nome, [(chave da etapa, fase, [atividades], nome, obrigatória, repetível, conta revisão)]).
# O CQ de localidade tem as medidas da proposta da equipe de CQ do DF (009, D-187); o de nome local ainda não tem: a
# etapa fica sem atividade até a GGC escolher as medidas. Todos têm correção de inspeção e envio à GCQ; correção
# topológica só a hidrografia e a ADE (localidade e nome local são pontos, D-190).
# Padrão dos planos na etapa de CQ do fluxo convertido (D-135): (nível de inspeção, LQA %, fração crítica %).
PADRAO_CQ_DF = ("II", 2.5, 2.5)
# LQA dos planos de hidrografia no sistema atual (D-52).
LQA_HID_DF = 4.0

FLUXOS = {
    "hid": ("DF Hidrografia", [
        ("aq", "aquisicao", ["hid_aq"], "Aquisição e revisão", True, True, True),
        ("cq", "cq", ["hid_cq_nome", "hid_cq_omi", "hid_cq_com"], "Controle de qualidade", False, True, False),
        ("ci", "correcao_inspecao", ["hid_ci"], "Correção de inspeção", False, True, False),
        ("ct", "correcao_topologica", ["hid_ct"], "Correção topológica", True, True, False),
        ("gcq", "envio_gcq", ["hid_gcq"], "Envio à GCQ", True, True, False),
        ("ins", "revisao", ["hid_ins"], "Revisão pontual: nomes de insumo", False, True, False),
        ("cor", "revisao", ["hid_cor"], "Revisão pontual: corte de massa d'água", False, True, False),
    ]),
    "ade": ("DF Área Densamente Edificada", [
        ("aq", "aquisicao", ["ade_aq"], "Aquisição e revisão", True, True, True),
        ("cq", "cq", ["ade_cq_omi", "ade_cq_acu", "ade_cq_com", "ade_cq_top"], "Controle de qualidade", False, True,
         False),
        ("ci", "correcao_inspecao", ["ade_ci"], "Correção de inspeção", False, True, False),
        ("ct", "correcao_topologica", ["ade_ct"], "Correção topológica", True, True, False),
        ("gcq", "envio_gcq", ["ade_gcq"], "Envio à GCQ", True, True, False),
    ]),
    "lml": ("DF Posição Geográfica de Localidade", [
        ("aq", "aquisicao", ["lml_aq"], "Aquisição e revisão", True, True, True),
        ("cq", "cq", ["lml_cq_com", "lml_cq_omi", "lml_cq_pos", "lml_cq_tem"], "Controle de qualidade", False, True,
         False),
        ("ci", "correcao_inspecao", ["lml_ci"], "Correção de inspeção", False, True, False),
        ("gcq", "envio_gcq", ["lml_gcq"], "Envio à GCQ", True, True, False),
    ]),
    "nl": ("DF Nome Local", [
        ("aq", "aquisicao", ["nl_aq"], "Aquisição e revisão", True, True, True),
        ("cq", "cq", [], "Controle de qualidade", False, True, False),
        ("ci", "correcao_inspecao", ["nl_ci"], "Correção de inspeção", False, True, False),
        ("gcq", "envio_gcq", ["nl_gcq"], "Envio à GCQ", True, True, False),
    ]),
}  # fmt: skip

# Elemento gravado no sistema atual -> medida de qualidade.
ELEMENTOS = {
    "Nome": NOME,
    "nome": NOME,
    "Omissão": OMISSAO,
    "Comissão": COMISSAO,
    "Omissão - ADE": OMISSAO,
    "Comissão - ADE": COMISSAO,
    "Acuracia Temporal - ADE": ACURACIA,
    "Consistência Topológica - ADE": TOPOLOGIA,
}
# Atividade de CQ de cada tema + medida.
ATIVIDADE_DA_MEDIDA = {(v[0], v[3]): k for k, v in ATIVIDADES.items() if v[1] == "cq"}
# Universo de sorteio de cada medida na ADE (oficina de 2026-09-29).
UNIVERSO_ADE = {
    OMISSAO: "todas as células da grade sobre a folha",
    ACURACIA: "todas as células da grade sobre a folha",
    COMISSAO: "células da grade que intersectam ADE",
    TOPOLOGIA: "células da grade que intersectam ADE",
}

# Tamanhos de amostra do quadro de amostragem simples (letra-código -> n).
TAMANHOS = [("A", 2), ("B", 3), ("C", 5), ("D", 8), ("E", 13), ("F", 20), ("G", 32), ("H", 50), ("J", 80),
            ("K", 125), ("L", 200), ("M", 315), ("N", 500), ("P", 800), ("Q", 1250), ("R", 2000)]  # fmt: skip

# Nível de inspeção conhecido de passagens de CQ específicas (rótulo de origem -> nível).
NIVEL_POR_ROTULO = {"2470-5": "II", "2570-5": "III"}

ROTULO_NUM = re.compile(r"^(\d{4})[-_](\d+)$")
ROTULO_SUFIXO = re.compile(r"^(\d{4})-([A-Z])$")
# Lote de teste: o rótulo é a conta de quem testou, não uma folha.
ROTULO_CONTA = re.compile(r"^u_\d+$")


def letra_mais_proxima(n: int) -> Optional[str]:
    """Letra-código do tamanho tabelado mais próximo de n (empate: o maior, já que amostras foram apagadas)."""
    if not n:
        return None
    return min(TAMANHOS, key=lambda t: (abs(t[1] - n), -t[1]))[0]


def parametros_plano(tema: str, n: int) -> Tuple[Optional[str], float, Optional[int], float]:
    """Letra-código, LQA, Ac e fração crítica de um plano de CQ convertido.

    O sistema atual não guardava LQA nem Ac: a letra é a do n tabelado mais próximo do n observado, o LQA é o da
    hidrografia no DF (4%) ou o padrão da etapa de CQ do DF, e o Ac sai da letra e do LQA pelo Quadro 6, com as setas
    como no plugin. Sem letra (n = 0), fica sem Ac.
    """
    _, lqa_padrao, fracao = PADRAO_CQ_DF
    lqa = LQA_HID_DF if tema == "hid" else lqa_padrao
    letra = letra_mais_proxima(n)
    ac = amostragem.plano(letra, lqa).ac if letra else None
    return letra, lqa, ac, fracao


def uid(*partes) -> str:
    return str(uuid.uuid5(NAMESPACE, "/".join(str(p) for p in partes)))


# --- passagem para a grade estatística (D-158) ----------------------------------------------------------------------

LIMIAR_PADRAO = 0.5
LIMIARES_RELATORIO = (0.25, 0.4, 0.5, 0.6, 0.75)


def transferir(area: float, pedacos: List[dict], limiar: float = LIMIAR_PADRAO, concluida: bool = False) -> dict:
    """Andamento de uma célula da grade a partir das cargas antigas que a cobrem.

    `pedacos`: a interseção da célula com cada carga antiga ({area, concluido, concluido_em, responsavel}). Concluída
    quando as concluídas cobrem ao menos `limiar` da área, ou sempre que a passagem toda já está concluída
    (`concluida`); então vale a conclusão mais recente e o responsável com mais área concluída na célula. Pendente: o
    responsável com mais área pendente, ou ninguém.
    """
    feitos = [q for q in pedacos if q["concluido"] and q["area"] > 0]
    cobertura = min(1.0, sum(q["area"] for q in feitos) / area) if area > 0 else 0.0
    concluido = (concluida or cobertura >= limiar) and bool(feitos)

    def maior(qs):
        por: Dict[str, float] = collections.defaultdict(float)
        for q in qs:
            if q["responsavel"] and q["area"] > 0:
                por[q["responsavel"]] += q["area"]
        return max(sorted(por), key=lambda r: por[r]) if por else None

    if concluido:
        datas = [q["concluido_em"] for q in feitos if q["concluido_em"] is not None]
        return {
            "concluido": True,
            "concluido_em": max(datas) if datas else None,
            "responsavel": maior(feitos),
            "cobertura": cobertura,
        }
    return {
        "concluido": False,
        "concluido_em": None,
        "responsavel": maior([q for q in pedacos if not q["concluido"]]),
        "cobertura": cobertura,
    }


# --- extração (banco da GGC) ---------------------------------------------------------------------------------------

SQL_ARTICULACAO = """
CREATE TEMP TABLE feixe_art AS SELECT cd_mi::text AS cd_mi, geom FROM mapcartctrl.v_articulacao_scn_100000;
CREATE INDEX ON feixe_art USING gist (geom);
ANALYZE feixe_art;
"""

SQL_CARGAS = f"""
WITH c AS (
    SELECT c.id_carga_trabalho, c.id_atividade, c.folha_revisao, c.responsavel,
           coalesce(c.concluido, false) AS concluido,
           c.concluido_em AT TIME ZONE '{FUSO}' AS concluido_em,
           coalesce(c.criada_em, c.concluido_em) AT TIME ZONE '{FUSO}' AS criada_em,
           ST_Multi(CASE WHEN ST_IsValid(c.geom) THEN c.geom
                         ELSE ST_CollectionExtract(ST_MakeValid(c.geom), 3) END) AS g,
           substring(c.folha_revisao FROM '^(\\d{{4}})[-_]') AS folha_rotulo
      FROM bc100ggcdf_apoio.carga_trabalho c
)
SELECT c.id_carga_trabalho, c.id_atividade, c.folha_revisao, c.responsavel, c.concluido, c.concluido_em, c.criada_em,
       encode(ST_AsEWKB(c.g), 'hex') AS geom, NOT ST_IsValid(c.g) OR ST_IsEmpty(c.g) AS geom_ruim,
       c.folha_rotulo,
       ST_Area(ST_Intersection(c.g, ar.geom)) / nullif(ST_Area(c.g), 0) AS frac_rotulo,
       m.cd_mi AS folha_maior, m.frac AS frac_maior
  FROM c
  LEFT JOIN feixe_art ar ON ar.cd_mi = c.folha_rotulo
  LEFT JOIN LATERAL (
        SELECT a.cd_mi, ST_Area(ST_Intersection(c.g, a.geom)) / nullif(ST_Area(c.g), 0) AS frac
          FROM feixe_art a WHERE a.geom && c.g ORDER BY 2 DESC NULLS LAST LIMIT 1) m ON true
"""

SQL_AMOSTRAS = f"""
SELECT id_cq_amostra, id_carga_trabalho, elemento, status, criado_em AT TIME ZONE '{FUSO}' AS criado_em
  FROM bc100ggcdf_apoio.cq_amostra
"""

SQL_INSPECOES = f"""
SELECT id_cq_inspecao, elemento, responsavel, anotacao, criado_em AT TIME ZONE '{FUSO}' AS criado_em,
       encode(ST_AsEWKB(geom), 'hex') AS geom
  FROM bc100ggcdf_apoio.cq_inspecao
"""


def _dicts(cur) -> List[dict]:
    nomes = [d[0] for d in cur.description]
    return [dict(zip(nomes, r)) for r in cur.fetchall()]


def extrair(ggc) -> dict:
    with ggc.cursor() as cur:
        cur.execute(SQL_ARTICULACAO)
        cur.execute(SQL_CARGAS)
        cargas = _dicts(cur)
        cur.execute(SQL_AMOSTRAS)
        amostras = _dicts(cur)
        cur.execute(SQL_INSPECOES)
        inspecoes = _dicts(cur)
        cur.execute("SELECT usuario, nullif(trim(equipe), '') AS equipe FROM bc100ggcdf_apoio.equipe")
        equipe = _dicts(cur)
        cur.execute("SELECT data, dia_util, descricao FROM bc100ggcdf_apoio.calendario")
        calendario = _dicts(cur)
    ggc.rollback()
    return {"cargas": cargas, "amostras": amostras, "inspecoes": inspecoes, "equipe": equipe, "calendario": calendario}


# --- classificação ---------------------------------------------------------------------------------------------------


class Relatorio:
    def __init__(self):
        self.ignoradas = collections.defaultdict(list)  # motivo -> [id de origem]
        self.amostras_ignoradas = collections.defaultdict(int)
        self.avisos: List[str] = []
        self.contagens: Dict[str, int] = collections.Counter()
        self.grade: List[dict] = []  # uma linha por passagem levada para a grade
        self.limiar = LIMIAR_PADRAO

    def ignorar(self, motivo: str, carga: dict):
        self.ignoradas[motivo].append(carga["id_carga_trabalho"])

    def texto(self) -> str:
        linhas = [f"Conversão bc100ggcdf_apoio -> mapcartacomp ({datetime.datetime.now():%Y-%m-%d %H:%M})", ""]
        for k in sorted(self.contagens):
            linhas.append(f"  {k}: {self.contagens[k]}")
        linhas += ["", "Cargas ignoradas:"]
        for motivo, ids in sorted(self.ignoradas.items(), key=lambda kv: -len(kv[1])):
            amostra = ", ".join(str(i) for i in sorted(ids)[:15]) + (" ..." if len(ids) > 15 else "")
            linhas.append(f"  {len(ids):6d}  {motivo}  [{amostra}]")
        linhas += ["", "Amostras ignoradas:"]
        for motivo, n in sorted(self.amostras_ignoradas.items()):
            linhas.append(f"  {n:6d}  {motivo}")
        if self.grade:
            abertas = [g for g in self.grade if not g["concluida"]]
            fechadas = [g for g in self.grade if g["concluida"]]
            linhas += ["", "Grade estatística (D-158, D-160):"]
            linhas.append(
                f"  {len(fechadas)} passagens concluídas: {sum(g['cargas_antes'] for g in fechadas)} cargas antigas "
                f"viraram {sum(g['celulas'] for g in fechadas)} células, todas concluídas"
            )
            if abertas:
                linhas += ["", f"  Passagens em andamento (limiar {self.limiar:.0%}):"]
                linhas.append(
                    f"  {'passagem':24s} {'nível':>6s} {'antes':>15s} {'na grade':>15s} {'no limite':>9s} "
                    f"{'borda':>11s}"
                )
                for g in sorted(abertas, key=lambda g: g["rotulo"]):
                    antes = f"{g['concluidas_antes']}/{g['cargas_antes']} ({g['perc_antes']:.0f}%)"
                    depois = f"{g['concluidas']}/{g['celulas']} ({g['perc']:.0f}%)"
                    borda = f"{g['borda_concluidas']}/{g['borda']}"
                    linhas.append(
                        f"  {g['rotulo']:24s} {g['nivel']:>6d} {antes:>15s} {depois:>15s} {g['no_limite']:>9d} "
                        f"{borda:>11s}"
                    )
                total = sum(g["celulas"] for g in abertas)
                linhas += ["", "  Células concluídas nas passagens em andamento conforme o limiar:"]
                for lim in LIMIARES_RELATORIO:
                    n = sum(1 for g in abertas for c in g["coberturas"] if c >= lim and c > 0)
                    linhas.append(f"    {lim:.0%}: {n} de {total}")
        linhas += ["", "Avisos:"] + [f"  - {a}" for a in self.avisos]
        return "\n".join(linhas) + "\n"


class Passagem:
    """Uma passagem de um lote por uma etapa (vira lote_etapa)."""

    def __init__(self, tema: str, folha: str, etapa: str, rotulo: str, revisao: Optional[int]):
        self.tema, self.folha, self.etapa, self.rotulo, self.revisao = tema, folha, etapa, rotulo, revisao
        self.cargas: List[dict] = []
        self.nivel: Optional[str] = None
        self.instancia = 0

    @property
    def chave(self):
        return (self.tema, self.folha, self.etapa, self.rotulo)

    @property
    def inicio(self):
        return min(c["criada_em"] for c in self.cargas)


def classificar(dados: dict, rel: Relatorio) -> Tuple[Dict[tuple, Passagem], Dict[int, List[dict]]]:
    amostras_por_carga: Dict[int, List[dict]] = collections.defaultdict(list)
    for a in dados["amostras"]:
        amostras_por_carga[a["id_carga_trabalho"]].append(a)

    # Grupos de CQ de hidrografia inteiramente fora da folha do rótulo: erro de digitação do rótulo.
    grupos = collections.defaultdict(list)
    for c in dados["cargas"]:
        if c["id_atividade"] == 2 and c["folha_revisao"]:
            grupos[c["folha_revisao"]].append(c)
    folha_corrigida = {}
    for rotulo, cs in grupos.items():
        fora = [c for c in cs if (c["frac_rotulo"] or 0) < 0.5]
        if len(fora) * 2 > len(cs):
            destino = collections.Counter(c["folha_maior"] for c in fora).most_common(1)[0][0]
            folha_corrigida[rotulo] = destino
            rel.avisos.append(f"CQ '{rotulo}' ({len(cs)} cargas) está na folha {destino}: convertido como dela")

    passagens: Dict[tuple, Passagem] = {}

    def por(c, tema, folha, etapa, rotulo, revisao):
        k = (tema, folha, etapa, rotulo)
        if k not in passagens:
            passagens[k] = Passagem(tema, folha, etapa, rotulo, revisao)
        passagens[k].cargas.append(c)

    for c in dados["cargas"]:
        a, fr = c["id_atividade"], c["folha_revisao"]
        m = ROTULO_NUM.match(fr or "")
        sufixo = ROTULO_SUFIXO.match(fr or "")
        if a is None:
            rel.ignorar("atividade nula", c)
        elif a in (5, 8):
            rel.ignorar("referência de massa d'água (não executado)", c)
        elif fr is None:
            rel.ignorar("sem folha_revisao", c)
        elif fr == "SHOW":
            rel.ignorar("demonstração (SHOW)", c)
        elif ROTULO_CONTA.match(fr):
            rel.ignorar("lote de teste (rótulo com conta de usuário)", c)
        elif sufixo and sufixo.group(2) == "X":
            rel.ignorar("revisão X (fora da conta)", c)
        elif c["geom_ruim"]:
            rel.ignorar("geometria inválida ou vazia mesmo depois de corrigida", c)
        elif fr in ("FINAL", "INSUMO_NOME", "CORTE_M_DAGUA") and a == 1:
            if (c["frac_maior"] or 0) < 0.5:
                rel.ignorar(f"{fr}: nenhuma folha tem metade da carga", c)
            else:
                etapa = {"FINAL": "ct", "INSUMO_NOME": "ins", "CORTE_M_DAGUA": "cor"}[fr]
                por(c, "hid", c["folha_maior"], etapa, fr, None)
        elif sufixo and sufixo.group(2) in ("E", "R") and a == 1:
            if (c["frac_rotulo"] or 0) < 0.5:
                rel.ignorar("correção de inspeção fora da folha do rótulo", c)
            else:
                por(c, "hid", sufixo.group(1), "ci", fr, None)
        elif m and a in (1, 2, 11, 12, 13, 14, 15, 21, 22):
            folha, revisao = m.group(1), int(m.group(2))
            if a == 2 and fr in folha_corrigida:
                folha = folha_corrigida[fr]
            elif (c["frac_rotulo"] or 0) < 0.5:
                rel.ignorar("mais da metade da área fora da folha do rótulo", c)
                continue
            if a == 1:
                por(c, "hid", folha, "aq", f"{folha}-{revisao}", revisao)
            elif a == 2:
                por(c, "hid", folha, "cq", fr, revisao)
            elif a == 11:
                por(c, "ade", folha, "aq", f"{folha}-{revisao}", revisao)
            elif a in (12, 13, 14, 15):
                # Sem amostra também entra: o CQ que o sistema atual não sorteou é sorteado no Feixe (`_sortear`).
                por(c, "ade", folha, "cq", f"{folha}-{revisao}", revisao)
            elif a == 21:
                por(c, "lml", folha, "aq", f"{folha}-{revisao}", revisao)
            else:  # 22: aquisição de nome local (não é CQ: o DF nunca teve CQ de localidade nem de nome local)
                por(c, "nl", folha, "aq", f"{folha}-{revisao}", revisao)
        else:
            rel.ignorar(f"sem mapeamento (atividade {a}, rótulo {fr})", c)

    # Instâncias por lote e etapa, em ordem cronológica; revisão das etapas que não contam revisão = a revisão de
    # aquisição mais recente iniciada antes delas (ou a maior, se nenhuma).
    por_lote_etapa = collections.defaultdict(list)
    for p in passagens.values():
        por_lote_etapa[(p.tema, p.folha, p.etapa)].append(p)
    for lista in por_lote_etapa.values():
        lista.sort(key=lambda p: (p.inicio, p.rotulo))
        for i, p in enumerate(lista, start=1):
            p.instancia = i
    for p in passagens.values():
        if p.revisao is None:
            aqs = por_lote_etapa.get((p.tema, p.folha, "aq"), [])
            antes = [q.revisao for q in aqs if q.inicio <= p.inicio] or [q.revisao for q in aqs] or [0]
            p.revisao = max(antes)
        if p.etapa == "cq":
            p.nivel = "II" if p.tema == "ade" else NIVEL_POR_ROTULO.get(p.rotulo)
    return passagens, amostras_por_carga


# --- carga (banco da CCAR) -------------------------------------------------------------------------------------------


def _executar_valores(cur, sql, linhas, template=None, page_size=500):
    from psycopg2.extras import execute_values

    if not linhas:
        return []
    return execute_values(cur, sql, linhas, template=template, page_size=page_size, fetch=True)


def _referencias(cur, rel) -> dict:
    cur.execute("SELECT cod_projeto FROM mapcartctrl.t_projeto WHERE nom_projeto = %s", (PROJETO,))
    projeto = cur.fetchone()[0]
    # Temas e atividades vêm do pré-seed do catálogo (002_referencias.sql): aqui só se procura pelo nome.
    temas = {}
    for k, nome in TEMAS.items():
        cur.execute("SELECT id FROM mapcartacomp.tema WHERE nome = %s", (nome,))
        linha = cur.fetchone()
        if linha is None:
            raise RuntimeError(f"tema {nome!r} ausente: aplique as migrações (002 a 011) antes")
        temas[k] = linha[0]
    ativ, niveis = {}, {}
    for k, (tema, fase, nome, _medida) in ATIVIDADES.items():
        cur.execute(
            "SELECT id, id_tema, fase, CASE WHEN geracao = 'grade' THEN grade_nivel END "
            "FROM mapcartacomp.atividade WHERE cod_projeto = %s AND nome = %s",
            (projeto, nome),
        )
        linha = cur.fetchone()
        if linha is None or (linha[1], linha[2]) != (temas[tema], fase):
            raise RuntimeError(f"atividade {nome!r} ausente ou diferente no catálogo (002 a 011: tema e fase)")
        ativ[k] = linha[0]
        niveis[linha[0]] = linha[3]
    fluxos, etapas, etapa_ativ = {}, {}, {}
    for tema, (nome, lista) in FLUXOS.items():
        cur.execute(
            "INSERT INTO mapcartacomp.fluxo (cod_projeto, id_tema, uf, nome) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (cod_projeto, id_tema, uf, nome) DO UPDATE SET ativo = true RETURNING id",
            (projeto, temas[tema], UF, nome),
        )
        fluxos[tema] = cur.fetchone()[0]
        for ordem, (chave, fase, atividades, nome_etapa, obrig, repet, conta) in enumerate(lista, start=1):
            # Padrão dos planos de CQ do DF (D-135): nível II, LQA 2,5% e fração crítica 2,5%.
            nivel, lqa, fracao = PADRAO_CQ_DF if fase == "cq" else (None, None, None)
            # A unicidade (fluxo, ordem) é adiável e não serve para ON CONFLICT: atualiza ou insere à mão.
            cur.execute(
                "UPDATE mapcartacomp.fluxo_etapa SET fase = %s, nome = %s, obrigatoria = %s, repetivel = %s, "
                "conta_revisao = %s, nivel_inspecao = %s, lqa = %s, fracao_critica = %s "
                "WHERE id_fluxo = %s AND ordem = %s RETURNING id",
                (fase, nome_etapa, obrig, repet, conta, nivel, lqa, fracao, fluxos[tema], ordem),
            )
            linha = cur.fetchone()
            if linha is None:
                cur.execute(
                    "INSERT INTO mapcartacomp.fluxo_etapa (id_fluxo, ordem, fase, nome, obrigatoria, repetivel, "
                    "conta_revisao, nivel_inspecao, lqa, fracao_critica) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                    (fluxos[tema], ordem, fase, nome_etapa, obrig, repet, conta, nivel, lqa, fracao),
                )
                linha = cur.fetchone()
            etapas[(tema, chave)] = linha[0]
            ids = [ativ[a] for a in atividades]
            cur.execute(
                "DELETE FROM mapcartacomp.fluxo_etapa_atividade WHERE id_fluxo_etapa = %s AND id_atividade <> ALL(%s)",
                (linha[0], ids),
            )
            for i in ids:
                cur.execute(
                    "INSERT INTO mapcartacomp.fluxo_etapa_atividade (id_fluxo_etapa, id_atividade) VALUES (%s, %s) "
                    "ON CONFLICT DO NOTHING",
                    (linha[0], i),
                )
            if len(ids) == 1:
                etapa_ativ[(tema, chave)] = ids[0]
    cur.execute("SELECT cd_mi::text, id_articulacao_scn FROM mapcartctrl.v_articulacao_scn_100000")
    folhas = dict(cur.fetchall())
    return {
        "projeto": projeto,
        "temas": temas,
        "fluxos": fluxos,
        "etapas": etapas,
        "etapa_ativ": etapa_ativ,
        "ativ": ativ,
        "nivel": niveis,
        "folhas": folhas,
    }


def _planos(p: Passagem, amostras_por_carga, rel: Relatorio) -> List[dict]:
    """Planos retroativos de uma passagem de CQ: um por medida, com os pares (carga de origem, amostra) dela.

    Carga sem amostra é ignorada (não há medida para dar a ela); amostra de elemento sem atividade também.
    """
    por_medida: Dict[str, list] = collections.defaultdict(list)
    for c in p.cargas:
        amostras = amostras_por_carga.get(c["id_carga_trabalho"], [])
        if not amostras:
            rel.ignorar("CQ sem amostra", c)
            continue
        medidas = [ELEMENTOS.get((a["elemento"] or "").strip()) for a in amostras]
        usadas = [(m, a) for m, a in zip(medidas, amostras) if (p.tema, m) in ATIVIDADE_DA_MEDIDA]
        if not usadas:
            rel.ignorar("CQ com elemento fora dos planos", c)  # as amostras contam como "da carga ignorada"
            continue
        rel.amostras_ignoradas["elemento sem atividade de CQ no tema"] += len(amostras) - len(usadas)
        for m, a in usadas:
            por_medida[m].append((c, a))
    planos = []
    for medida, itens in sorted(por_medida.items()):
        planos.append({
            "medida": medida,
            "atividade": ATIVIDADE_DA_MEDIDA[(p.tema, medida)],
            "universo": UNIVERSO_ADE.get(medida) if p.tema == "ade" else None,
            "itens": itens,
        })  # fmt: skip
    return planos


SQL_GRADE = """
WITH grade AS (
    SELECT p.id_le, c.geocodigo, c.geom, ST_Intersection(c.geom, ar.geom) AS parte
      FROM feixe_para_grade p
      JOIN mapcartctrl.t_articulacao_scn ar ON ar.id_articulacao_scn = p.id_articulacao_scn
     CROSS JOIN LATERAL mapcartacomp.f_grade_celulas(ST_Multi(ar.geom), p.nivel) c
), cel AS (
    SELECT g.* FROM grade g
     WHERE EXISTS (SELECT 1 FROM feixe_legado l
                    WHERE l.id_le = g.id_le AND l.geom && g.parte AND ST_Intersects(l.geom, ST_Centroid(g.parte)))
)
SELECT cel.id_le, cel.geocodigo, encode(ST_AsEWKB(cel.geom), 'hex') AS geom, ST_Area(cel.parte::geography) AS area,
       l.responsavel, l.concluido, l.concluido_em,
       ST_Area(ST_Intersection(cel.parte, l.geom)::geography) AS area_pedaco,
       ST_Area(cel.parte::geography) < 0.999 * ST_Area(cel.geom::geography) AS borda
  FROM cel
  LEFT JOIN feixe_legado l ON l.id_le = cel.id_le AND l.geom && cel.parte AND ST_Intersects(l.geom, cel.parte)
 ORDER BY cel.id_le, cel.geocodigo
"""


def _para_grade(cur, itens: List[dict], rel: Relatorio, limiar: float) -> List[tuple]:
    """Leva as passagens em andamento para a grade estatística (D-158) e devolve as linhas de carga_trabalho.

    `itens`: {passagem, le_uuid, id_le, id_atividade, nivel, id_articulacao_scn}. As cargas antigas sobem para uma
    tabela temporária; a grade e as interseções saem do banco (f_grade_celulas, a mesma da geração de cargas).
    """
    if not itens:
        return []
    cur.execute(
        "CREATE TEMP TABLE IF NOT EXISTS feixe_para_grade (id_le integer, nivel integer, id_articulacao_scn integer) "
        "ON COMMIT DROP"
    )
    cur.execute(
        "CREATE TEMP TABLE IF NOT EXISTS feixe_legado (id_le integer, responsavel text, concluido boolean, "
        "concluido_em timestamptz, geom geometry) ON COMMIT DROP"
    )
    cur.execute("TRUNCATE feixe_para_grade, feixe_legado")
    from psycopg2.extras import execute_values

    execute_values(
        cur,
        "INSERT INTO feixe_para_grade VALUES %s",
        [(i["id_le"], i["nivel"], i["id_articulacao_scn"]) for i in itens],
    )
    legado = []
    for i in itens:
        for c in i["passagem"].cargas:
            resp = None if c["responsavel"] in (None, "", "DISPONIVEL") else c["responsavel"]
            legado.append((i["id_le"], resp, c["concluido"], c["concluido_em"], c["geom"]))
    execute_values(
        cur,
        "INSERT INTO feixe_legado VALUES %s",
        legado,
        template="(%s, %s, %s, %s, ST_SetSRID(%s::geometry, 4674))",
        page_size=1000,
    )
    cur.execute("CREATE INDEX IF NOT EXISTS feixe_legado_geom ON feixe_legado USING gist (geom)")
    cur.execute("ANALYZE feixe_legado")
    cur.execute(SQL_GRADE)
    celulas: Dict[tuple, dict] = {}
    for id_le, geocodigo, geom, area, resp, concl, concl_em, area_pedaco, borda in cur.fetchall():
        c = celulas.setdefault((id_le, geocodigo), {"geom": geom, "area": area, "borda": borda, "pedacos": []})
        if area_pedaco:
            c["pedacos"].append(
                {"responsavel": resp, "concluido": concl, "concluido_em": concl_em, "area": area_pedaco}
            )
    por_le = {i["id_le"]: i for i in itens}
    linhas = []
    resumo: Dict[int, dict] = {}
    for (id_le, geocodigo), c in celulas.items():
        i = por_le[id_le]
        t = transferir(c["area"], c["pedacos"], limiar, i["concluida"])
        linhas.append((uid("carga_trabalho", "grade", i["le_uuid"], geocodigo), id_le, i["id_atividade"], None, UF,
                       t["responsavel"], c["geom"], t["concluido"], t["concluido_em"], i["passagem"].inicio,
                       geocodigo))  # fmt: skip
        r = resumo.setdefault(id_le, _resumo_vazio())
        r["celulas"] += 1
        r["concluidas"] += t["concluido"]
        r["borda"] += bool(c["borda"])
        r["borda_concluidas"] += bool(c["borda"]) and t["concluido"]
        r["no_limite"] += abs(t["cobertura"] - limiar) < 0.1
        r["coberturas"].append(t["cobertura"])
    rel.limiar = limiar
    for i in itens:
        p = i["passagem"]
        r = resumo.get(i["id_le"], _resumo_vazio())
        antes = sum(1 for c in p.cargas if c["concluido"])
        rel.grade.append({
            "rotulo": f"{TEMAS[p.tema]} {p.rotulo}",
            "concluida": i["concluida"],
            "nivel": i["nivel"],
            "cargas_antes": len(p.cargas),
            "concluidas_antes": antes,
            "perc_antes": 100.0 * antes / len(p.cargas),
            "perc": 100.0 * r["concluidas"] / r["celulas"] if r["celulas"] else 0.0,
            **r,
        })  # fmt: skip
        if not r["celulas"]:
            rel.avisos.append(f"{TEMAS[p.tema]} {p.rotulo}: nenhuma célula da grade com área nas cargas antigas")
    rel.contagens["passagens levadas para a grade"] = len(itens)
    rel.contagens["células da grade gravadas"] = len(linhas)
    rel.contagens["células da grade gravadas: de borda (D-188)"] = sum(r["borda"] for r in resumo.values())
    rel.contagens["células da grade gravadas: de borda e concluídas"] = sum(
        r["borda_concluidas"] for r in resumo.values()
    )
    return linhas


def _resumo_vazio() -> dict:
    return {"celulas": 0, "concluidas": 0, "borda": 0, "borda_concluidas": 0, "no_limite": 0, "coberturas": []}


def _limpar_grade(cur, ids_le: List[int], manter: List[str], rel: Relatorio) -> None:
    """Apaga das passagens levadas para a grade as cargas que não são as da grade (de uma rodada anterior, sem a
    grade ou com outro desenho). Ocorrência ligada a uma delas passa para a célula da grade que contém o ponto; carga
    usada por amostra fica (amostra é do CQ, que não vai para a grade)."""
    if not ids_le:
        return
    cur.execute(
        "UPDATE mapcartacomp.cq_inspecao i SET id_carga_trabalho = ("
        " SELECT n.id FROM mapcartacomp.carga_trabalho n WHERE n.id_lote_etapa = v.id_lote_etapa "
        " AND n.uuid::text = ANY(%s) AND n.geom && i.geom AND ST_Intersects(n.geom, i.geom) LIMIT 1) "
        "FROM mapcartacomp.carga_trabalho v WHERE i.id_carga_trabalho = v.id AND v.id_lote_etapa = ANY(%s) "
        "AND v.uuid::text <> ALL(%s)",
        (manter, ids_le, manter),
    )
    cur.execute(
        "DELETE FROM mapcartacomp.carga_trabalho c WHERE c.id_lote_etapa = ANY(%s) AND c.uuid::text <> ALL(%s) "
        "AND NOT EXISTS (SELECT 1 FROM mapcartacomp.cq_amostra a WHERE a.id_carga_trabalho = c.id)",
        (ids_le, manter),
    )
    if cur.rowcount:
        rel.avisos.append(f"{cur.rowcount} cargas de uma conversão anterior saíram das passagens levadas para a grade")


def carregar(
    ccar,
    dados: dict,
    passagens: Dict[tuple, Passagem],
    amostras_por_carga,
    rel: Relatorio,
    grade: bool = True,
    limiar: float = LIMIAR_PADRAO,
) -> None:
    with ccar.cursor() as cur:
        cur.execute("SET LOCAL client_min_messages = warning")
        ref = _referencias(cur, rel)

        # Lotes (um por tema e folha).
        lotes = {}
        for tema, folha in sorted({(p.tema, p.folha) for p in passagens.values()}):
            if folha not in ref["folhas"]:
                rel.avisos.append(f"folha {folha} não está na articulação 1:100.000 da CCAR")
                continue
            cur.execute(
                "INSERT INTO mapcartacomp.lote (uuid, cod_projeto, id_tema, id_fluxo, uf, tipo, id_articulacao_scn, "
                "nome) VALUES (%s, %s, %s, %s, %s, 'folha', %s, %s) ON CONFLICT (uuid) DO UPDATE SET "
                "id_fluxo = EXCLUDED.id_fluxo RETURNING id",
                (
                    uid("lote", PROJETO, tema, folha),
                    ref["projeto"],
                    ref["temas"][tema],
                    ref["fluxos"][tema],
                    UF,
                    ref["folhas"][folha],
                    folha,
                ),  # fmt: skip
            )
            lotes[(tema, folha)] = cur.fetchone()[0]
        rel.contagens["lotes"] = len(lotes)

        cargas_linhas, amostras_linhas, hist, para_grade, a_sortear = [], [], [], [], []
        convertidas = set()
        n_planos = 0
        for p in sorted(passagens.values(), key=lambda q: (q.tema, q.folha, q.inicio)):
            if (p.tema, p.folha) not in lotes:
                for c in p.cargas:
                    rel.ignorar("folha fora da articulação da CCAR", c)
                continue
            concl = [c for c in p.cargas if c["concluido"]]
            situacao = "concluida" if len(concl) == len(p.cargas) else "em_andamento"
            fim = max((c["concluido_em"] for c in concl if c["concluido_em"]), default=None)
            le_uuid = uid("lote_etapa", p.tema, p.folha, p.etapa, p.rotulo)
            cur.execute(
                "INSERT INTO mapcartacomp.lote_etapa (uuid, id_lote, id_fluxo_etapa, uf, instancia, revisao, "
                "situacao, iniciada_em, concluida_em) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (uuid) DO UPDATE SET instancia = EXCLUDED.instancia, revisao = EXCLUDED.revisao, "
                "situacao = EXCLUDED.situacao, iniciada_em = EXCLUDED.iniciada_em, "
                "concluida_em = EXCLUDED.concluida_em RETURNING id",
                (
                    le_uuid,
                    lotes[(p.tema, p.folha)],
                    ref["etapas"][(p.tema, p.etapa)],
                    UF,
                    p.instancia,
                    p.revisao,
                    situacao,
                    p.inicio,
                    fim if situacao == "concluida" else None,
                ),  # fmt: skip
            )
            id_le = cur.fetchone()[0]
            hist.append((uid("lote_etapa_hist", le_uuid), id_le, UF, "importar", p.inicio,
                         f"convertido de bc100ggcdf_apoio ({p.rotulo})"))  # fmt: skip

            if p.etapa != "cq":
                id_ativ = ref["etapa_ativ"][(p.tema, p.etapa)]
                if grade and ref["nivel"].get(id_ativ):
                    para_grade.append({
                        "passagem": p, "le_uuid": le_uuid, "id_le": id_le, "id_atividade": id_ativ,
                        "nivel": ref["nivel"][id_ativ], "id_articulacao_scn": ref["folhas"][p.folha],
                        "concluida": situacao == "concluida",
                    })  # fmt: skip
                    convertidas.update(c["id_carga_trabalho"] for c in p.cargas)
                    continue
                for c in p.cargas:
                    responsavel = None if c["responsavel"] in (None, "", "DISPONIVEL") else c["responsavel"]
                    cargas_linhas.append((uid("carga_trabalho", c["id_carga_trabalho"]), id_le, id_ativ, None, UF,
                                          responsavel, c["geom"], c["concluido"], c["concluido_em"], c["criada_em"],
                                          None))  # fmt: skip
                    convertidas.add(c["id_carga_trabalho"])
                continue
            planos_p = _planos(p, amostras_por_carga, rel)
            if not planos_p and situacao != "concluida":
                # CQ planejado e não sorteado no sistema atual: as células dele não são trabalho feito; o Feixe sorteia
                # os planos pelo padrão da etapa, prontos para distribuir (D-184).
                a_sortear.append((id_le, le_uuid))
                ids = {c["id_carga_trabalho"] for c in p.cargas}
                rel.ignoradas["CQ sem amostra"] = [i for i in rel.ignoradas["CQ sem amostra"] if i not in ids]
                rel.ignoradas["CQ não sorteado no sistema atual (sorteado de novo no Feixe)"] += sorted(ids)
            for plano in planos_p:
                n = len(plano["itens"])
                id_ativ = ref["ativ"][plano["atividade"]]
                letra, lqa, ac, fracao = parametros_plano(p.tema, n)
                cur.execute(
                    "INSERT INTO mapcartacomp.cq_plano (uuid, id_lote_etapa, id_atividade, uf, orientacao, universo, "
                    "nivel_inspecao, letra_codigo, tamanho_amostra_n, lqa, numero_aceitacao_ac, fracao_critica) "
                    "VALUES (%s, %s, %s, %s, 'area', %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (uuid) DO UPDATE SET "
                    "id_atividade = EXCLUDED.id_atividade, universo = EXCLUDED.universo, "
                    "nivel_inspecao = EXCLUDED.nivel_inspecao, letra_codigo = EXCLUDED.letra_codigo, "
                    "tamanho_amostra_n = EXCLUDED.tamanho_amostra_n, lqa = EXCLUDED.lqa, "
                    "numero_aceitacao_ac = EXCLUDED.numero_aceitacao_ac, fracao_critica = EXCLUDED.fracao_critica "
                    "RETURNING id",
                    (
                        uid("cq_plano", le_uuid, plano["medida"]),
                        id_le,
                        id_ativ,
                        UF,
                        plano["universo"],
                        p.nivel,
                        letra,
                        n,
                        lqa,
                        ac,
                        fracao,
                    ),  # fmt: skip
                )
                id_plano = cur.fetchone()[0]
                n_planos += 1
                for c, a in plano["itens"]:
                    # Uma carga por amostra: concluída se a amostra foi avaliada, na hora de conclusão da carga de
                    # origem ou, sem ela, na da amostra.
                    avaliada = a["status"] is not None
                    concluido_em = (c["concluido_em"] if c["concluido"] else None) or a["criado_em"]
                    if avaliada and not c["concluido"]:
                        rel.contagens["cargas de CQ concluídas na conversão (amostra avaliada)"] += 1
                    responsavel = None if c["responsavel"] in (None, "", "DISPONIVEL") else c["responsavel"]
                    u_carga = uid("carga_trabalho", c["id_carga_trabalho"], plano["medida"])
                    cargas_linhas.append((u_carga, id_le, id_ativ, id_plano, UF, responsavel, c["geom"], avaliada,
                                          concluido_em if avaliada else None, c["criada_em"], None))  # fmt: skip
                    amostras_linhas.append((uid("cq_amostra", a["id_cq_amostra"]), id_plano, u_carga, UF, a["status"],
                                            concluido_em if avaliada else None, responsavel if avaliada else None,
                                            a["criado_em"]))  # fmt: skip
                    convertidas.add(c["id_carga_trabalho"])
        linhas_grade = _para_grade(cur, para_grade, rel, limiar)
        cargas_linhas += linhas_grade
        rel.contagens["passagens de etapa"] = len(hist)
        rel.contagens["planos de CQ"] = n_planos

        _executar_valores(
            cur,
            "INSERT INTO mapcartacomp.lote_etapa_hist (uuid, id_lote_etapa, uf, acao, em, observacao) VALUES %s "
            "ON CONFLICT (uuid) DO UPDATE SET observacao = EXCLUDED.observacao RETURNING id",
            hist,
        )
        ids_carga = {}
        for u, i in _executar_valores(
            cur,
            "INSERT INTO mapcartacomp.carga_trabalho (uuid, id_lote_etapa, id_atividade, id_cq_plano, uf, responsavel, "
            "geom, concluido, concluido_em, criado_em, geocodigo) VALUES %s ON CONFLICT (uuid) DO UPDATE SET "
            "id_lote_etapa = EXCLUDED.id_lote_etapa, id_atividade = EXCLUDED.id_atividade, "
            "id_cq_plano = EXCLUDED.id_cq_plano, "
            "responsavel = EXCLUDED.responsavel, geom = EXCLUDED.geom, concluido = EXCLUDED.concluido, "
            "concluido_em = EXCLUDED.concluido_em, geocodigo = EXCLUDED.geocodigo RETURNING uuid::text, id",
            cargas_linhas,
            template="(%s, %s, %s, %s, %s, %s, %s::geometry, %s, %s, %s, %s)",
        ):
            ids_carga[u] = i
        rel.contagens["cargas convertidas"] = len(convertidas)
        rel.contagens["cargas gravadas"] = len(ids_carga)

        _executar_valores(
            cur,
            "INSERT INTO mapcartacomp.cq_amostra (uuid, id_cq_plano, id_carga_trabalho, uf, status, "
            "avaliado_em, avaliado_por, criado_em) VALUES %s ON CONFLICT (uuid) DO UPDATE SET "
            "id_cq_plano = EXCLUDED.id_cq_plano, status = EXCLUDED.status, "
            "avaliado_em = EXCLUDED.avaliado_em, avaliado_por = EXCLUDED.avaliado_por RETURNING id",
            [(a[0], a[1], ids_carga[a[2]], *a[3:]) for a in amostras_linhas],
        )
        rel.contagens["amostras convertidas"] = len(amostras_linhas)
        ignoradas = {i for ids in rel.ignoradas.values() for i in ids}
        for a in dados["amostras"]:
            if a["id_carga_trabalho"] in ignoradas:
                rel.amostras_ignoradas["da carga ignorada"] += 1

        _sem_repetidas(cur, rel)
        _inspecoes(cur, dados["inspecoes"], rel)
        _limpar_grade(cur, [i["id_le"] for i in para_grade], [linha[0] for linha in linhas_grade], rel)
        _equipe_e_calendario(cur, dados, rel)
    if not rel.ignoradas["CQ sem amostra"]:
        del rel.ignoradas["CQ sem amostra"]
    _sortear(ccar, a_sortear, rel)


def _sortear(ccar, a_sortear, rel):
    """Planos e amostras dos CQs que o sistema atual não sorteou, pelo padrão da etapa do fluxo (nível II, LQA 2,5% no
    DF), com o mesmo código do plugin ao abrir uma etapa de CQ (`gerar_padrao`, D-136). As amostras ficam sem
    avaliador, prontas para distribuir. A semente sai do uuid da passagem e da atividade: rodar de novo sorteia igual, e
    o plano já feito não é refeito."""
    if not a_sortear:
        return
    import psycopg2.extras

    uuids = dict(a_sortear)

    def semente(id_le, id_atividade):
        return uuid.uuid5(NAMESPACE, f"sorteio:{uuids[id_le]}:{id_atividade}").int % (2**31 - 2) + 1

    with ccar.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as dcur:
        geradas, avisos = cq_feixe.gerar_padrao(ExecutorPg(dcur), [{"id": i} for i, _ in a_sortear], semente=semente)
    rel.contagens["CQ não sorteados no sistema atual"] = len(a_sortear)
    rel.contagens["CQ sorteados no Feixe: passagens"] = len(geradas)
    rel.contagens["CQ sorteados no Feixe: planos"] = sum(g["planos"] for g in geradas)
    rel.contagens["CQ sorteados no Feixe: amostras (sem avaliador)"] = sum(g["gravadas"] for g in geradas)
    for g in geradas:
        rel.avisos.append(f"CQ {g['folha_revisao']} sorteado no Feixe: {g['planos']} planos, {g['gravadas']} amostras")
    for a in avisos:
        rel.avisos.append(f"CQ {a['folha_revisao']} não sorteado: {a['aviso']}")


def _sem_repetidas(cur, rel):
    """Uma pessoa não fica com a mesma célula duas vezes (D-192, como `cargas.atribuir`). A célula da borda está nos
    lotes vizinhos (D-188), e quem tinha as duas folhas no sistema atual ficaria com a mesma carga aberta nas duas.
    Entre as cargas de produção de cada pessoa em passagens abertas, fica uma por atividade e célula: a concluída (já
    feita), senão a do lote onde está o centroide da célula (o dono natural pela regra antiga), senão a mais antiga. As
    outras, ainda não concluídas, são apagadas, antes de ligar as ocorrências às cargas."""
    cur.execute(
        "WITH c AS (SELECT c.id, c.id_atividade, c.geocodigo, c.responsavel, c.concluido, c.id_lote_etapa, "
        "  count(*) OVER (PARTITION BY c.id_atividade, c.geocodigo, c.responsavel) AS k "
        "  FROM mapcartacomp.carga_trabalho c JOIN mapcartacomp.lote_etapa le ON le.id = c.id_lote_etapa "
        "  WHERE c.uf = %s AND c.responsavel IS NOT NULL AND c.geocodigo IS NOT NULL AND c.id_cq_plano IS NULL "
        "  AND le.situacao IN ('pendente', 'em_andamento')), "
        "r AS (SELECT c.id, c.concluido, row_number() OVER (PARTITION BY c.id_atividade, c.geocodigo, c.responsavel "
        "  ORDER BY c.concluido DESC, ST_Intersects(mapcartacomp.f_grade_centroide(c.geocodigo), "
        "  coalesce(l.geom, ST_Multi(ar.geom))) DESC, c.id) AS n "
        "  FROM c JOIN mapcartacomp.lote_etapa le ON le.id = c.id_lote_etapa "
        "  JOIN mapcartacomp.lote l ON l.id = le.id_lote "
        "  LEFT JOIN mapcartctrl.t_articulacao_scn ar ON ar.id_articulacao_scn = l.id_articulacao_scn WHERE c.k > 1) "
        "DELETE FROM mapcartacomp.carga_trabalho d USING r WHERE d.id = r.id AND r.n > 1 AND NOT r.concluido",
        (UF,),
    )
    rel.contagens["cargas repetidas da mesma pessoa apagadas (D-192)"] = cur.rowcount


def _inspecoes(cur, inspecoes, rel):
    """Liga cada ocorrência à carga convertida que contém o ponto (de preferência do mesmo responsável)."""
    n = 0
    for i in inspecoes:
        if i["geom"] is None:
            rel.avisos.append(f"ocorrência {i['id_cq_inspecao']} sem geometria: ignorada")
            continue
        cur.execute(
            "SELECT c.id, le.id_lote, CASE WHEN c.id_cq_plano IS NOT NULL THEN c.id_lote_etapa END "
            "FROM mapcartacomp.carga_trabalho c "
            "JOIN mapcartacomp.lote_etapa le ON le.id = c.id_lote_etapa "
            "WHERE c.uf = %s AND c.geom && %s::geometry AND ST_Intersects(c.geom, %s::geometry) "
            "ORDER BY (c.responsavel = %s) DESC NULLS LAST, (c.id_cq_plano IS NOT NULL) DESC, c.criado_em DESC "
            "LIMIT 1",
            (UF, i["geom"], i["geom"], i["responsavel"]),
        )
        achou = cur.fetchone()
        if achou is None:
            rel.avisos.append(f"ocorrência {i['id_cq_inspecao']} fora de qualquer carga convertida: ignorada")
            continue
        elemento = ELEMENTOS.get((i["elemento"] or "").strip())
        # Passagem e carga avaliada vão explícitas, também no ON CONFLICT: numa segunda rodada a ocorrência pode
        # cair noutra carga (de outro lote), e o gatilho só deriva a passagem quando ela vem nula; mantida a da
        # rodada anterior, ela não seria do lote novo e o gatilho recusaria a linha.
        cur.execute(
            "INSERT INTO mapcartacomp.cq_inspecao (uuid, id_lote, id_carga_trabalho, id_lote_etapa, "
            "id_carga_avaliada, uf, elemento, geom, anotacao, responsavel, criado_em) "
            "VALUES (%s, %s, %s, %s, CASE WHEN %s::integer IS NOT NULL "
            "THEN mapcartacomp.f_carga_avaliada(%s, %s::geometry) END, "
            "%s, %s, %s::geometry, %s, %s, coalesce(%s, now())) "
            "ON CONFLICT (uuid) DO UPDATE SET id_lote = EXCLUDED.id_lote, "
            "id_carga_trabalho = EXCLUDED.id_carga_trabalho, id_lote_etapa = EXCLUDED.id_lote_etapa, "
            "id_carga_avaliada = EXCLUDED.id_carga_avaliada, elemento = EXCLUDED.elemento, "
            "anotacao = EXCLUDED.anotacao",
            (
                uid("cq_inspecao", i["id_cq_inspecao"]),
                achou[1],
                achou[0],
                achou[2],
                achou[2],
                achou[2],
                i["geom"],
                UF,
                elemento,
                i["geom"],
                i["anotacao"],
                i["responsavel"] or "desconhecido",
                i["criado_em"],
            ),  # fmt: skip
        )
        n += 1
    rel.contagens["ocorrências convertidas"] = n


def _equipe_e_calendario(cur, dados, rel):
    n = 0
    for e in dados["equipe"]:
        if e["usuario"] == "DISPONIVEL":  # usuário fictício do sistema atual; disponível agora é responsável nulo
            continue
        cur.execute("SELECT 1 FROM mapcartctrl.t_usuario WHERE nom_contausuario = %s", (e["usuario"],))
        if cur.fetchone() is None:
            rel.avisos.append(f"usuário de equipe {e['usuario']} não existe em mapcartctrl.t_usuario da CCAR")
            continue
        # O subgrupo do sistema atual (GGC-DF, Estagiários) não vem: estagiários são da equipe normal, e quem faz cada
        # etapa o supervisor diz nas sub-equipes (D-194). Quem não é da equipe ele tira à mão.
        cur.execute(
            "INSERT INTO mapcartacomp.usuario_feixe (usuario) VALUES (%s) ON CONFLICT (usuario) DO NOTHING",
            (e["usuario"],),
        )
        n += 1
    rel.contagens["usuários do Feixe"] = n
    _executar_valores(
        cur,
        "INSERT INTO mapcartacomp.calendario (uf, data, dia_util, descricao) VALUES %s ON CONFLICT (uf, data) "
        "DO UPDATE SET dia_util = EXCLUDED.dia_util, descricao = EXCLUDED.descricao RETURNING data",
        [(UF, d["data"], d["dia_util"], d["descricao"]) for d in dados["calendario"]],
    )
    rel.contagens["dias de calendário"] = len(dados["calendario"])


def equipes(cur, cfg: dict, rel: Relatorio) -> None:
    """Sub-equipes e "fora da equipe" do DF (D-194), de um arquivo fora do repositório (tem contas de pessoas).

    `cfg`: {"sub_equipes": [{"nome", "fases": [fase do fluxo_etapa], "pessoas": [conta]}], "fora_da_equipe": [conta]}.
    Cada sub-equipe fica só com as pessoas do arquivo e é ligada às etapas dos fluxos do DF com aquelas fases; as
    etapas das outras fases ficam como estão. Só marca "fora da equipe", nunca desmarca. Idempotente."""
    contas = {c for s in cfg.get("sub_equipes", []) for c in s["pessoas"]} | set(cfg.get("fora_da_equipe", []))
    cur.execute("SELECT nom_contausuario FROM mapcartctrl.t_usuario WHERE nom_contausuario = ANY(%s)", (list(contas),))
    existem = {r[0] for r in cur.fetchall()}
    for c in sorted(contas - existem):
        rel.avisos.append(f"conta {c} do arquivo de equipes não existe em mapcartctrl.t_usuario da CCAR")
    fora = sorted(set(cfg.get("fora_da_equipe", [])) & existem)
    for c in fora:
        cur.execute(
            "INSERT INTO mapcartacomp.usuario_feixe (usuario, fora_da_equipe) VALUES (%s, true) "
            "ON CONFLICT (usuario) DO UPDATE SET fora_da_equipe = true",
            (c,),
        )
    rel.contagens["pessoas fora da equipe"] = len(fora)
    for s in cfg.get("sub_equipes", []):
        cur.execute(
            "INSERT INTO mapcartacomp.sub_equipe (uuid, uf, nome) VALUES (%s, %s, %s) "
            "ON CONFLICT (uf, nome) DO UPDATE SET nome = EXCLUDED.nome RETURNING id",
            (str(uuid.uuid4()), UF, s["nome"]),
        )
        sid = cur.fetchone()[0]
        pessoas = sorted(set(s["pessoas"]) & existem)
        cur.execute(
            "DELETE FROM mapcartacomp.sub_equipe_pessoa WHERE id_sub_equipe = %s AND NOT usuario = ANY(%s)",
            (sid, pessoas),
        )
        for c in pessoas:
            cur.execute(
                "INSERT INTO mapcartacomp.usuario_feixe (usuario) VALUES (%s) ON CONFLICT (usuario) DO NOTHING", (c,)
            )
            cur.execute(
                "INSERT INTO mapcartacomp.sub_equipe_pessoa (id_sub_equipe, usuario) VALUES (%s, %s) "
                "ON CONFLICT DO NOTHING",
                (sid, c),
            )
        cur.execute(
            "UPDATE mapcartacomp.fluxo_etapa fe SET id_sub_equipe = %s FROM mapcartacomp.fluxo f "
            "WHERE f.id = fe.id_fluxo AND f.uf = %s AND fe.fase = ANY(%s)",
            (sid, UF, list(s["fases"])),
        )
        rel.contagens[f"sub-equipe {s['nome']}: pessoas"] = len(pessoas)
        rel.contagens[f"sub-equipe {s['nome']}: etapas"] = cur.rowcount


def converter(
    ggc, ccar, grade: bool = True, limiar: float = LIMIAR_PADRAO, equipes_df: Optional[dict] = None
) -> Relatorio:
    """Faz a conversão na transação aberta de `ccar`, sem confirmar. Quem chama decide entre commit e rollback.

    `grade`: leva as passagens em andamento para a grade estatística (D-158), com o `limiar` de cobertura.
    `equipes_df`: sub-equipes e "fora da equipe" (ver `equipes`); sem ele, ficam como estão."""
    rel = Relatorio()
    dados = extrair(ggc)
    rel.contagens["cargas na origem"] = len(dados["cargas"])
    rel.contagens["amostras na origem"] = len(dados["amostras"])
    rel.contagens["ocorrências na origem"] = len(dados["inspecoes"])
    passagens, amostras_por_carga = classificar(dados, rel)
    carregar(ccar, dados, passagens, amostras_por_carga, rel, grade=grade, limiar=limiar)
    if equipes_df:
        with ccar.cursor() as cur:
            equipes(cur, equipes_df, rel)
    rel.contagens["cargas ignoradas"] = sum(len(v) for v in rel.ignoradas.values())
    return rel


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ggc", help="conexão com o banco da GGC-DF (lê bc100ggcdf_apoio)")
    p.add_argument("ccar", help="conexão com o banco da CCAR (escreve em mapcartacomp, como dono do schema)")
    p.add_argument("--ensaio", action="store_true", help="converte e desfaz tudo no fim")
    p.add_argument("--relatorio", help="arquivo onde gravar o relatório (além de imprimir)")
    p.add_argument(
        "--limiar",
        type=float,
        default=LIMIAR_PADRAO,
        help="fração da célula da grade coberta por cargas antigas concluídas para ela contar como concluída "
        f"(padrão {LIMIAR_PADRAO})",
    )
    p.add_argument("--sem-grade", action="store_true", help="mantém as passagens em andamento nas cargas antigas")
    p.add_argument(
        "--equipes",
        help="JSON com as sub-equipes e quem fica fora da equipe (fora do repositório: tem contas de pessoas)",
    )
    p.add_argument("--so-equipes", action="store_true", help="só aplica --equipes, sem converter nada")
    a = p.parse_args(argv)
    if not 0 < a.limiar <= 1:
        p.error("--limiar fica entre 0 e 1")
    if a.so_equipes and not a.equipes:
        p.error("--so-equipes precisa de --equipes")
    cfg = None
    if a.equipes:
        import json

        with open(a.equipes, encoding="utf-8") as f:
            cfg = json.load(f)
    import psycopg2

    ccar = psycopg2.connect(a.ccar)
    ggc = None if a.so_equipes else psycopg2.connect(a.ggc)
    try:
        if a.so_equipes:
            rel = Relatorio()
            with ccar.cursor() as cur:
                equipes(cur, cfg, rel)
        else:
            rel = converter(ggc, ccar, grade=not a.sem_grade, limiar=a.limiar, equipes_df=cfg)
        if a.ensaio:
            ccar.rollback()
        else:
            ccar.commit()
    finally:
        if ggc is not None:
            ggc.close()
        ccar.close()
    texto = rel.texto() + ("\n(ensaio: nada foi gravado)\n" if a.ensaio else "")
    sys.stdout.write(texto)
    if a.relatorio:
        with open(a.relatorio, "w", encoding="utf-8") as f:
            f.write(texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
