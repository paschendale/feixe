"""O que mudou desde a saída, numa camada do pacote: compara o pacote e o banco com o retrato.

O retrato é tirado ao levar: para cada feição copiada, o `fid` dela no GeoPackage, a chave de origem e dois hashes
(o da linha no pacote e o da linha no banco, `valores.hash_linha`). Na volta:

- no pacote: `fid` do retrato com hash diferente é **alterada**; `fid` do retrato que sumiu é **apagada**; `fid` que
  não está no retrato é **nova** (mesmo que traga uma chave, como uma feição copiada e colada: vai sem ela);
- no banco: chave do retrato com hash diferente mudou; chave que sumiu foi apagada por outra pessoa;
- os dois lados mexeram na mesma feição: **conflito**, que a pessoa resolve escolhendo a versão inteira (`minha` ou
  `outra`), nunca mesclando. Apagada dos dois lados não é conflito: não há nada a fazer.

Uma escolha `descartar` (a recusa do banco que a pessoa preferiu desfazer) tira a feição da volta: fica a versão do
banco. Puro Python.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Tuple

ALTERADA = "alterada"
APAGADA = "apagada"
NOVA = "nova"

MINHA = "minha"
OUTRA = "outra"
DESCARTAR = "descartar"

# Operações no banco
INSERIR = "inserir"  # feição nova: vai sem a chave, o banco dá uma
REINSERIR = "reinserir"  # a outra pessoa apagou e a pessoa ficou com a dela: volta com a mesma chave
ATUALIZAR = "atualizar"
APAGAR = "apagar"


@dataclass(frozen=True)
class Retratada:
    chave: str
    hash_pacote: str
    hash_banco: str


@dataclass(frozen=True)
class Conflito:
    fid: int
    chave: str
    minha: str  # alterada ou apagada
    outra: str  # alterada ou apagada


@dataclass(frozen=True)
class Operacao:
    tipo: str
    fid: int
    chave: Optional[str]  # None no inserir


@dataclass
class Diferencas:
    novas: List[int] = field(default_factory=list)
    alteradas: List[Tuple[int, str]] = field(default_factory=list)  # (fid, chave)
    apagadas: List[Tuple[int, str]] = field(default_factory=list)
    conflitos: List[Conflito] = field(default_factory=list)
    mudaram_no_banco: int = 0  # só do outro lado, sem choque: a camada relê na volta

    @property
    def alteracoes(self) -> int:
        """O que a pessoa fez (o número da barra): novas, alteradas e apagadas, conflitos incluídos."""
        return len(self.novas) + len(self.alteradas) + len(self.apagadas) + len(self.conflitos)

    def pendentes(self, escolhas: Mapping[int, str]) -> List[Conflito]:
        """Conflitos ainda sem escolha."""
        return [c for c in self.conflitos if escolhas.get(c.fid) not in (MINHA, OUTRA)]

    def operacoes(self, escolhas: Optional[Mapping[int, str]] = None) -> List[Operacao]:
        """O que vai ao banco, na ordem: apagar, atualizar, reinserir, inserir. Conflito sem escolha fica de fora (o
        Devolver só grava sem pendência); `outra` e `descartar` também ficam de fora."""
        escolhas = escolhas or {}
        apagar: List[Operacao] = []
        atualizar: List[Operacao] = []
        reinserir: List[Operacao] = []
        inserir: List[Operacao] = []
        for fid, chave in self.apagadas:
            if escolhas.get(fid) != DESCARTAR:
                apagar.append(Operacao(APAGAR, fid, chave))
        for fid, chave in self.alteradas:
            if escolhas.get(fid) != DESCARTAR:
                atualizar.append(Operacao(ATUALIZAR, fid, chave))
        for fid in self.novas:
            if escolhas.get(fid) != DESCARTAR:
                inserir.append(Operacao(INSERIR, fid, None))
        for c in self.conflitos:
            if escolhas.get(c.fid) != MINHA:
                continue
            if c.minha == APAGADA:
                apagar.append(Operacao(APAGAR, c.fid, c.chave))
            elif c.outra == APAGADA:
                reinserir.append(Operacao(REINSERIR, c.fid, c.chave))
            else:
                atualizar.append(Operacao(ATUALIZAR, c.fid, c.chave))
        return apagar + atualizar + reinserir + inserir


def comparar(
    retrato: Mapping[int, Retratada],
    pacote: Mapping[int, str],
    banco: Mapping[str, str],
) -> Diferencas:
    """`retrato`: fid -> Retratada; `pacote`: fid -> hash atual de cada linha do pacote; `banco`: chave -> hash atual
    das linhas do retrato que ainda existem no banco."""
    d = Diferencas()
    for fid in sorted(pacote):
        if fid not in retrato:
            d.novas.append(fid)
    for fid in sorted(retrato):
        r = retrato[fid]
        minha: Optional[str] = None
        if fid not in pacote:
            minha = APAGADA
        elif pacote[fid] != r.hash_pacote:
            minha = ALTERADA
        outra: Optional[str] = None
        if r.chave not in banco:
            outra = APAGADA
        elif banco[r.chave] != r.hash_banco:
            outra = ALTERADA
        if minha and outra:
            if minha == APAGADA and outra == APAGADA:
                continue
            d.conflitos.append(Conflito(fid, r.chave, minha, outra))
        elif minha == APAGADA:
            d.apagadas.append((fid, r.chave))
        elif minha == ALTERADA:
            d.alteradas.append((fid, r.chave))
        elif outra:
            d.mudaram_no_banco += 1
    return d


def resumo(por_camada: Dict[str, Diferencas]) -> Dict[str, int]:
    """Totais para a barra e o diálogo."""
    return {
        "alteracoes": sum(d.alteracoes for d in por_camada.values()),
        "camadas": sum(1 for d in por_camada.values() if d.alteracoes),
        "conflitos": sum(len(d.conflitos) for d in por_camada.values()),
    }
