"""Os pacotes que ainda não voltaram ao banco, por projeto, num JSON ao lado deles em `~/.feixe/<ambiente>/<conta>/`.

É a rede de segurança para quem fecha o QGIS sem salvar o projeto, ou abre uma cópia antiga dele: o projeto volta a
apontar para o banco, mas o pacote com as alterações continua aqui, e o Feixe oferece voltar ao trabalho offline ou
devolver. A propriedade do Feixe no projeto é a outra metade (`projeto.PROPRIEDADE`).

Puro Python.
"""

from __future__ import annotations

import json
import os
import re
import threading
from typing import Dict, Optional

from ..sync.workspace import raiz_padrao

_TRAVA = threading.Lock()


def _seguro(nome: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", nome or "").strip(".") or "_"


def pasta(ambiente: str, usuario: str, raiz: Optional[str] = None) -> str:
    """Onde ficam os pacotes desta conta neste ambiente (nunca na pasta do projeto)."""
    return os.path.join(raiz or raiz_padrao(), _seguro(ambiente), _seguro(usuario), "pacotes")


def _arquivo(ambiente: str, usuario: str, raiz: Optional[str] = None) -> str:
    return os.path.join(pasta(ambiente, usuario, raiz), "registro.json")


def _chave(projeto: str) -> str:
    return os.path.normcase(os.path.abspath(projeto))


def ler(ambiente: str, usuario: str, raiz: Optional[str] = None) -> Dict[str, Dict]:
    caminho = _arquivo(ambiente, usuario, raiz)
    try:
        with open(caminho, encoding="utf-8") as f:
            dados = json.load(f)
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def _gravar(ambiente: str, usuario: str, dados: Dict[str, Dict], raiz: Optional[str] = None) -> None:
    caminho = _arquivo(ambiente, usuario, raiz)
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    os.replace(tmp, caminho)


def anotar(ambiente: str, usuario: str, projeto: str, gpkg: str, info: Optional[Dict] = None,
           raiz: Optional[str] = None) -> None:  # fmt: skip
    """O projeto tem um pacote fora do banco."""
    with _TRAVA:
        dados = ler(ambiente, usuario, raiz)
        dados[_chave(projeto)] = dict(info or {}, projeto=projeto, gpkg=gpkg)
        _gravar(ambiente, usuario, dados, raiz)


def esquecer(ambiente: str, usuario: str, projeto: str, raiz: Optional[str] = None) -> None:
    """O pacote do projeto voltou (ou foi abandonado)."""
    with _TRAVA:
        dados = ler(ambiente, usuario, raiz)
        if dados.pop(_chave(projeto), None) is not None:
            _gravar(ambiente, usuario, dados, raiz)


def do_projeto(ambiente: str, usuario: str, projeto: str, raiz: Optional[str] = None) -> Optional[Dict]:
    """O pacote não devolvido deste projeto, se o arquivo dele ainda existe."""
    if not projeto:
        return None
    item = ler(ambiente, usuario, raiz).get(_chave(projeto))
    if item and os.path.isfile(item.get("gpkg") or ""):
        return item
    return None
