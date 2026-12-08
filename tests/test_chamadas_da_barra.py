"""Toda chamada, no plugin, de uma função da barra (`ui/barra.py`) cabe na assinatura dela.

A barra importa Qt e não roda fora do QGIS, então a conferência é pela árvore do código. Pega o caso do Não conforme:
o plugin passava a observação atual a `pedir_observacao`, que só aceitava `parent`, e o clique dava "Erro Python"
antes de avaliar (a ocorrência ficava, a amostra continuava pendente e voltava em Próxima amostra).
"""

from __future__ import annotations

import ast
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parent.parent / "feixe"


def _assinaturas():
    arvore = ast.parse((RAIZ / "ui" / "barra.py").read_text(encoding="utf-8"))
    return {n.name: n.args for n in arvore.body if isinstance(n, ast.FunctionDef)}


def _cabe(args: ast.arguments, chamada: ast.Call) -> bool:
    posicionais = [a.arg for a in args.posonlyargs + args.args]
    if len(chamada.args) > len(posicionais) and args.vararg is None:
        return False
    nomes = set(posicionais[len(chamada.args) :]) | {a.arg for a in args.kwonlyargs}
    return all(k.arg is None or k.arg in nomes or args.kwarg is not None for k in chamada.keywords)


def test_plugin_chama_as_funcoes_da_barra_com_os_argumentos_que_elas_aceitam():
    assinaturas = _assinaturas()
    arvore = ast.parse((RAIZ / "plugin.py").read_text(encoding="utf-8"))
    importadas = {
        a.asname or a.name
        for n in ast.walk(arvore)
        if isinstance(n, ast.ImportFrom) and n.module == "ui.barra" and n.level == 1
        for a in n.names
        if a.name in assinaturas
    }
    assert {"pedir_observacao", "pedir_anotacao"} <= importadas
    erradas = [
        f"{n.func.id} (linha {n.lineno})"
        for n in ast.walk(arvore)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in importadas
        if not _cabe(assinaturas[n.func.id], n)
    ]
    assert not erradas, erradas


def test_nao_conforme_mostra_a_observacao_atual_no_dialogo():
    """A observação atual (trocar a avaliação vale com a passagem aberta) chega ao diálogo como texto inicial."""
    args = _assinaturas()["pedir_observacao"]
    assert [a.arg for a in args.args] == ["parent", "atual"]
    arvore = ast.parse((RAIZ / "ui" / "barra.py").read_text(encoding="utf-8"))
    func = next(n for n in arvore.body if isinstance(n, ast.FunctionDef) and n.name == "pedir_observacao")
    get_text = next(n for n in ast.walk(func) if isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "getText")
    assert isinstance(get_text.args[-1], ast.Name) and get_text.args[-1].id == "atual"
