"""Toda chamada a uma função importada de outro módulo do plugin (`from .x import f`) passa um número de argumentos
posicionais que a assinatura de `f` aceita, e só palavras-chave que ela conhece.

Pega o caso do "Não conforme": `pedir_observacao(parent)` era chamada com `(parent, atual)` e o erro só aparecia no
QGIS, no clique, porque os testes trocam o diálogo por um lambda. Como em test_metodos_referenciados, é tudo pela
árvore sintática: nada do QGIS é importado.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

RAIZ = pathlib.Path(__file__).resolve().parent.parent / "feixe"
ARQUIVOS = sorted(p for p in RAIZ.rglob("*.py") if "web" not in p.parts)


def _modulo(arquivo: pathlib.Path) -> str:
    partes = list(arquivo.relative_to(RAIZ.parent).with_suffix("").parts)
    return ".".join(partes[:-1] if partes[-1] == "__init__" else partes)


def _funcoes(arquivo: pathlib.Path) -> dict:
    """Funções de nível de módulo: nome -> (máximo de posicionais ou None se *args, palavras-chave aceitas ou None)."""
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    out = {}
    for n in arvore.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = n.args
            posicionais = [x.arg for x in (*a.posonlyargs, *a.args)]
            maximo = None if a.vararg else len(posicionais)
            nomes = None if a.kwarg else {x.arg for x in (*a.args, *a.kwonlyargs)}
            out[n.name] = (maximo, nomes)
    return out


FUNCOES = {_modulo(p): _funcoes(p) for p in ARQUIVOS}


def _resolver(arquivo: pathlib.Path, no: ast.ImportFrom) -> str:
    if not no.level:
        return no.module or ""
    base = _modulo(arquivo).split(".")
    if arquivo.name != "__init__.py":
        base = base[:-1]
    base = base[: len(base) - (no.level - 1)]
    return ".".join(base + ([no.module] if no.module else []))


@pytest.mark.parametrize("arquivo", ARQUIVOS, ids=lambda p: str(p.relative_to(RAIZ)))
def test_chamadas_cabem_na_assinatura(arquivo):
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    importadas = {}
    for n in ast.walk(arvore):
        if isinstance(n, ast.ImportFrom):
            origem = FUNCOES.get(_resolver(arquivo, n))
            for a in n.names if origem else ():
                if a.name in origem:
                    importadas[a.asname or a.name] = (a.name, origem[a.name])
    erros = []
    for n in ast.walk(arvore):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in importadas):
            continue
        if any(isinstance(x, ast.Starred) for x in n.args) or any(k.arg is None for k in n.keywords):
            continue
        nome, (maximo, nomes) = importadas[n.func.id]
        if maximo is not None and len(n.args) > maximo:
            erros.append(f"{nome}: {len(n.args)} posicionais, aceita {maximo} (linha {n.lineno})")
        if nomes is not None:
            erros += [f"{nome}: palavra-chave {k.arg} (linha {n.lineno})" for k in n.keywords if k.arg not in nomes]
    assert not erros, erros
