"""Os trabalhos offline que ainda não voltaram ao banco, num JSON em `~/.feixe/<ambiente>/<conta>/pacotes/`.

Dois tipos de entrada no mesmo arquivo:

- **pasta portátil** (chave: o uuid do `pacote.json`): uma por pasta levada deste computador, com o caminho da pasta,
  a cópia do projeto e o projeto de origem. Mais de uma pasta do mesmo projeto convive. Ao abrir o projeto de origem,
  o Feixe avisa das pastas que ainda não voltaram (`pastas_do_projeto`), sem travar nada;
- **pacote antigo** (chave: o caminho do projeto): o formato de antes da pasta portátil, com o pacote em
  `~/.feixe/<ambiente>/<conta>/pacotes/`. É a rede de segurança para quem fecha o QGIS sem salvar o projeto: o pacote
  continua aqui, e o Feixe oferece voltar ao trabalho offline (`do_projeto`).

A propriedade do Feixe no projeto é a outra metade (`projeto.PROPRIEDADE`).

Puro Python.
"""

from __future__ import annotations

import json
import os
import re
import threading
from typing import Dict, List, Optional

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


def _e_pasta(item) -> bool:
    return isinstance(item, dict) and bool(item.get("pasta")) and bool(item.get("uuid"))


def anotar_pasta(ambiente: str, usuario: str, uuid: str, pasta_: str, projeto: str, info: Optional[Dict] = None,
                 raiz: Optional[str] = None) -> None:  # fmt: skip
    """Uma pasta portátil levada deste computador, ainda fora do banco."""
    with _TRAVA:
        dados = ler(ambiente, usuario, raiz)
        dados[uuid] = dict(info or {}, uuid=uuid, pasta=os.path.abspath(pasta_), projeto=projeto)
        _gravar(ambiente, usuario, dados, raiz)


def esquecer_pasta(ambiente: str, usuario: str, uuid: str, raiz: Optional[str] = None) -> None:
    """A pasta voltou ao banco (ou foi abandonada)."""
    with _TRAVA:
        dados = ler(ambiente, usuario, raiz)
        if _e_pasta(dados.get(uuid)):
            dados.pop(uuid)
            _gravar(ambiente, usuario, dados, raiz)


def pastas_do_projeto(ambiente: str, usuario: str, projeto: str, raiz: Optional[str] = None) -> List[Dict]:
    """As pastas portáteis deste projeto que ainda não voltaram, a mais recente primeiro (estejam elas acessíveis ou
    não: um pendrive pode estar fora)."""
    if not projeto:
        return []
    k = _chave(projeto)
    itens = [i for i in ler(ambiente, usuario, raiz).values() if _e_pasta(i) and _chave(i.get("projeto") or "") == k]
    return sorted(itens, key=lambda i: i.get("levado_em") or "", reverse=True)


def anotar(ambiente: str, usuario: str, projeto: str, gpkg: str, info: Optional[Dict] = None,
           raiz: Optional[str] = None) -> None:  # fmt: skip
    """O projeto tem um pacote antigo fora do banco (formato de antes da pasta portátil)."""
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
    """O pacote antigo (de antes da pasta portátil) não devolvido deste projeto, se o arquivo dele ainda existe."""
    if not projeto:
        return None
    item = ler(ambiente, usuario, raiz).get(_chave(projeto))
    if item and not _e_pasta(item) and os.path.isfile(item.get("gpkg") or ""):
        return item
    return None
