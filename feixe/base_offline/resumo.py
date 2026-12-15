"""O resumo do fim do Devolver: o que voltou ao banco, por folha, em português simples.

Duas fontes: o que a base devolveu (por camada, guardado no `pacote.json` em `resumo_base`, porque a base não sabe de
folha) e o `sync_log` do workspace da pasta desde que a base foi gravada (o push das cargas: concluídas, amostras
avaliadas, ocorrências, e o que foi recusado ou perdeu para uma mudança mais nova no banco), agrupado pela folha que
o push anotou em cada linha (`detalhe.ref.folha`).

Puro Python, para testar.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Optional

from .devolucao import ResumoBase, detalhe

SEM_FOLHA = ""


def _n(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def _lista(itens: List[str]) -> str:
    if not itens:
        return ""
    return itens[0] if len(itens) == 1 else ", ".join(itens[:-1]) + " e " + itens[-1]


@dataclass
class Folha:
    nome: str
    concluidas: int = 0
    desfeitas: int = 0
    avaliadas: int = 0
    ocorrencias: int = 0
    tratadas: int = 0
    outras: int = 0  # outras alterações aplicadas (a fila, a ciência)
    recusas: Dict[str, int] = field(default_factory=dict)  # motivo -> quantas
    perdidas: int = 0  # conflito perdido: ficou a versão do banco, mais nova

    @property
    def vazia(self) -> bool:
        return not (self.concluidas or self.desfeitas or self.avaliadas or self.ocorrencias or self.tratadas
                    or self.outras or self.recusas or self.perdidas)  # fmt: skip


def _verdade(v: Any) -> bool:
    return v not in (None, 0, False, "0", "false", "")


def por_folha(linhas: Iterable[Dict[str, Any]]) -> List[Folha]:
    """As linhas do `sync_log` local (do push das cargas) agrupadas por folha, na ordem em que aparecem."""
    folhas: Dict[str, Folha] = {}
    for r in linhas:
        resultado = r.get("resultado")
        tabela = r.get("tabela") or ""
        if tabela.startswith("base:") or resultado not in ("aplicado", "conflito_vencido", "recusado",
                                                           "conflito_perdido"):  # fmt: skip
            continue
        d = r["detalhe"] if isinstance(r.get("detalhe"), dict) else detalhe(r.get("detalhe"))
        if d.get("repetido") or d.get("sem_efeito"):
            continue  # já estava na CCAR (enviado de outro computador), ou não mudou nada lá
        nome = str((d.get("ref") or {}).get("folha") or SEM_FOLHA)
        f = folhas.setdefault(nome, Folha(nome))
        if resultado == "recusado":
            motivo = str(d.get("motivo") or "o banco não aceitou").strip()
            f.recusas[motivo] = f.recusas.get(motivo, 0) + 1
            continue
        if resultado == "conflito_perdido":
            f.perdidas += 1
            continue
        valores = (d.get("local") or {}).get("valores") or {}
        op = r.get("operacao")
        if tabela == "carga_trabalho" and "concluido" in valores:
            if _verdade(valores.get("concluido")):
                f.concluidas += 1
            else:
                f.desfeitas += 1
        elif tabela == "cq_amostra" and "status" in valores:
            f.avaliadas += 1
        elif tabela == "cq_inspecao" and op == "insert":
            f.ocorrencias += 1
        elif tabela == "cq_inspecao" and _verdade(valores.get("tratado")):
            f.tratadas += 1
        else:
            f.outras += 1
    return [f for f in folhas.values() if not f.vazia]


def frase_folha(f: Folha) -> List[str]:
    """As frases de uma folha: o que foi e, em seguida, o que não ficou."""
    rotulo = f"Folha {f.nome}" if f.nome else "Sem folha"
    feito = []
    if f.concluidas:
        feito.append(_n(f.concluidas, "carga concluída", "cargas concluídas"))
    if f.desfeitas:
        feito.append(_n(f.desfeitas, "conclusão desfeita", "conclusões desfeitas"))
    if f.avaliadas:
        feito.append(_n(f.avaliadas, "amostra avaliada", "amostras avaliadas"))
    if f.ocorrencias:
        feito.append(_n(f.ocorrencias, "ocorrência anotada", "ocorrências anotadas"))
    if f.tratadas:
        feito.append(_n(f.tratadas, "ocorrência tratada", "ocorrências tratadas"))
    if f.outras and not feito:
        feito.append(_n(f.outras, "alteração", "alterações"))
    saida = [f"{rotulo}: {_lista(feito)}."] if feito else []
    for motivo, n in f.recusas.items():
        nao = "não ficou" if n == 1 else "não ficaram"
        saida.append(f"{rotulo}: {_n(n, 'alteração', 'alterações')} {nao}: {motivo}.")
    if f.perdidas:
        saida.append(
            f"{rotulo}: {_n(f.perdidas, 'alteração', 'alterações')} "
            f"{'mudou' if f.perdidas == 1 else 'mudaram'} também no banco depois, e ficou a versão mais nova, a do "
            "banco."
        )
    return saida


def frases_base(camadas: Iterable[ResumoBase], folhas: Optional[List[str]] = None) -> List[str]:
    """O que a base devolveu, numa frase por camada que mudou, e o que ficou como estava no banco."""
    saida = []
    for c in camadas:
        partes = []
        if c.novas:
            partes.append(_n(c.novas, "nova", "novas"))
        if c.alteradas:
            partes.append(_n(c.alteradas, "alterada", "alteradas"))
        if c.apagadas:
            partes.append(_n(c.apagadas, "apagada", "apagadas"))
        if partes:
            saida.append(f"{c.camada}: {_lista(partes)}.")
        if c.ja_no_banco == 1:
            saida.append(f"{c.camada}: 1 feição nova já estava no banco, igual, e não foi de novo.")
        elif c.ja_no_banco:
            saida.append(f"{c.camada}: {c.ja_no_banco} feições novas já estavam no banco, iguais, e não foram de "
                         "novo.")  # fmt: skip
        if c.do_banco == 1:
            saida.append(f"{c.camada}: 1 feição ficou como estava no banco (você escolheu a versão do banco).")
        elif c.do_banco:
            saida.append(f"{c.camada}: {c.do_banco} feições ficaram como estavam no banco (você escolheu a versão "
                         "do banco).")  # fmt: skip
        if c.desfeitas:
            saida.append(f"{c.camada}: {_n(c.desfeitas, 'alteração desfeita', 'alterações desfeitas')} porque o "
                         "banco não aceitava.")  # fmt: skip
    if not saida:
        saida.append("Nenhuma alteração na base.")
    return saida


def base_de_json(itens: Optional[List[Dict[str, Any]]]) -> List[ResumoBase]:
    saida = []
    for i in itens or []:
        campos = {k: v for k, v in i.items() if k in ResumoBase.__dataclass_fields__}
        saida.append(ResumoBase(**campos))
    return saida


def base_para_json(camadas: Iterable[ResumoBase]) -> List[Dict[str, Any]]:
    return [asdict(c) for c in camadas]


@dataclass
class Resumo:
    titulo: str
    base: List[str]
    folhas: List[str]
    pendentes: List[str]


def montar(base: Iterable[ResumoBase], linhas: Iterable[Dict[str, Any]], pendentes: int = 0,
           folhas_base: Optional[List[str]] = None) -> Resumo:  # fmt: skip
    """O resumo inteiro: título, a base (por camada), as cargas (por folha) e o que falta enviar."""
    fs = por_folha(linhas)
    frases = [x for f in fs for x in frase_folha(f)]
    if not frases:
        frases = ["Nenhuma alteração nas cargas."]
    falta = []
    if pendentes:
        falta.append(
            f"{_n(pendentes, 'alteração das cargas ainda não foi', 'alterações das cargas ainda não foram')} ao "
            "banco. O Feixe tenta de novo sozinho enquanto este projeto estiver aberto."
        )
    titulo = "O trabalho offline voltou ao banco." if not pendentes else "A base voltou ao banco; faltam cargas."
    rotulo_base = list(frases_base(base))
    if folhas_base:
        rotulo_base.insert(0, f"Folhas levadas: {_lista(list(folhas_base))}.")
    return Resumo(titulo, rotulo_base, frases, falta)


def texto(r: Resumo) -> str:
    """O resumo em texto corrido (barra de mensagens, log)."""
    partes = [r.titulo, "Base:"] + [f"- {x}" for x in r.base] + ["Cargas:"] + [f"- {x}" for x in r.folhas]
    partes += r.pendentes
    return "\n".join(partes)
