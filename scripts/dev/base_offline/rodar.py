#!/usr/bin/env python3
"""Roda os cenários da bateria da base offline e escreve a tabela consolidada.

Uso:
    /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 scripts/dev/base_offline/rodar.py [cenario ...]

Sem argumentos, roda todos, um depois do outro, cada um num processo próprio (o QgsProject e a credencial do Feixe
são únicos por processo). Com nomes (nome_local, hidrografia, ade, posicgeo, duas_maquinas), só esses. A saída vai
para `$FEIXE_BATERIA_SAIDA` (padrão: `$TMPDIR/feixe-bateria`): `resultados/<cenario>.json|md`,
`capturas/<cenario>/` e `resultados/consolidado.md`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

AQUI = os.path.dirname(os.path.abspath(__file__))
# duas_maquinas usa as contas do nome_local (índice 0): roda depois dele, nunca ao mesmo tempo.
CENARIOS = ("nome_local", "hidrografia", "ade", "posicgeo", "duas_maquinas")
SAIDA = os.environ.get("FEIXE_BATERIA_SAIDA") or os.path.join(
    os.environ.get("TMPDIR", tempfile.gettempdir()), "feixe-bateria"
)


def consolidar(nomes):
    """Junta os json dos cenários em `resultados/consolidado.md` (a tabela e a limpeza de cada um)."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(AQUI))))
    from scripts.dev.base_offline.comum import tabela_md

    linhas, limpezas = [], []
    for nome in nomes:
        caminho = os.path.join(SAIDA, "resultados", f"{nome}.json")
        if not os.path.isfile(caminho):
            limpezas.append(f"- {nome}: sem resultados")
            continue
        with open(caminho, encoding="utf-8") as f:
            d = json.load(f)
        linhas += d["linhas"]
        lim = d.get("limpeza") or {}
        limpezas.append(f"- {nome}: banco como antes: {'sim' if lim.get('ok') else 'NÃO'}"
                        + (f" ({'; '.join(lim['diferencas'])})" if lim.get("diferencas") else ""))  # fmt: skip
    destino = os.path.join(SAIDA, "resultados", "consolidado.md")
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    with open(destino, "w", encoding="utf-8") as f:
        f.write(tabela_md(linhas, "Base offline · bateria de ponta a ponta"))
        f.write("\n## Limpeza\n\n" + "\n".join(limpezas) + "\n")
    return destino, linhas


def main():
    nomes = sys.argv[1:] or list(CENARIOS)
    for nome in nomes:
        if nome not in CENARIOS:
            raise SystemExit(f"cenário desconhecido: {nome} (use {', '.join(CENARIOS)})")
    codigo = 0
    for nome in nomes:
        script = os.path.join(AQUI, f"cenario_{nome}.py")
        if not os.path.isfile(script):
            print(f"{nome}: cenário ainda não existe, pulado")
            continue
        print(f"=== {nome} ===", flush=True)
        r = subprocess.run([sys.executable, script], env=dict(os.environ, FEIXE_BATERIA_SAIDA=SAIDA))
        codigo = codigo or r.returncode
    destino, linhas = consolidar(nomes)
    falhas = sum(1 for x in linhas if x["ok"] is False)
    print(f"\n{len(linhas)} passos, {falhas} falhas: {destino}")
    sys.exit(codigo)


if __name__ == "__main__":
    main()
