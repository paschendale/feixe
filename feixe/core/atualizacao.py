"""Aviso de atualização e versão obrigatória (D-163), sem QGIS.

Cada release publica no GitHub Pages um manifesto por canal, ao lado do `plugins.xml` e do `plugins-hml.xml`:
`atualizacao.json` (versões finais) e `atualizacao-hml.json` (com as rc). Ele traz a versão mais recente, a versão
mínima (a da última tag marcada com `Obrigatória: sim`), as notas e o link do zip. O plugin lê o manifesto do seu
canal ao abrir e de tempos em tempos junto com a sincronização, e guarda o último lido: sem rede, vale o guardado, e
sem nada guardado nada bloqueia.

- abaixo da mínima: `obrigatoria`. O Feixe bloqueia tudo, menos atualizar; a outbox fica guardada no GPKG e quem
  envia é a versão nova;
- entre a mínima e a mais recente: `disponivel`, só um aviso;
- na mais recente (ou acima, num build local): `em_dia`;
- sem manifesto válido: `desconhecido`.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional, Tuple

_VERSAO = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?$")

EM_DIA = "em_dia"
DISPONIVEL = "disponivel"
OBRIGATORIA = "obrigatoria"
DESCONHECIDO = "desconhecido"


def chave(versao: Optional[str]) -> Optional[Tuple[int, int, int, int, int]]:
    """Chave de ordenação: 0.1.0-rc.1 < 0.1.0-rc.2 < 0.1.0 < 0.1.1. None se a versão não segue o padrão."""
    m = _VERSAO.match((versao or "").strip())
    if not m:
        return None
    a, b, c, rc = m.groups()
    return int(a), int(b), int(c), 0 if rc else 1, int(rc or 0)


def canal(versao: str) -> str:
    """O canal da versão instalada: as rc são da homologação, as finais da produção."""
    return "hml" if "-rc." in (versao or "") else "estavel"


def arquivo(canal_: str) -> str:
    return "atualizacao-hml.json" if canal_ == "hml" else "atualizacao.json"


def url_manifesto(homepage: str, versao: str) -> str:
    return homepage.rstrip("/") + "/" + arquivo(canal(versao))


def ler_manifesto(texto: Optional[str]) -> Optional[Dict[str, Any]]:
    """O manifesto lido do Pages ou do cache. None se não é um manifesto válido (texto vazio, HTML de erro do proxy,
    versão fora do padrão)."""
    if not texto:
        return None
    try:
        m = json.loads(texto)
    except (TypeError, ValueError):
        return None
    if not isinstance(m, dict) or chave(m.get("versao")) is None:
        return None
    if m.get("minima") is not None and chave(m["minima"]) is None:
        return None
    return m


def situacao(atual: str, manifesto: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """O que o Feixe faz com a versão instalada diante do manifesto."""
    base = {"estado": DESCONHECIDO, "atual": atual, "mais_recente": None, "minima": None, "notas": "", "zip": None}
    k_atual = chave(atual)
    if manifesto is None or k_atual is None:
        return base
    base.update(
        mais_recente=manifesto["versao"],
        minima=manifesto.get("minima"),
        notas=manifesto.get("notas") or "",
        zip=manifesto.get("zip"),
    )
    minima = chave(manifesto.get("minima"))
    if minima is not None and k_atual < minima:
        base["estado"] = OBRIGATORIA
    elif k_atual < chave(manifesto["versao"]):
        base["estado"] = DISPONIVEL
    else:
        base["estado"] = EM_DIA
    return base


def texto_aviso(sit: Dict[str, Any]) -> Optional[str]:
    """A frase da barra de mensagens do QGIS e do painel. None quando não há o que avisar."""
    if sit.get("estado") == OBRIGATORIA:
        return (
            f"Esta versão do Feixe ({sit['atual']}) não pode mais ser usada: atualize para a {sit['mais_recente']}. "
            "O que você fez e ainda não foi enviado fica guardado e vai pela versão nova."
        )
    if sit.get("estado") == DISPONIVEL:
        return f"Há uma versão nova do Feixe ({sit['mais_recente']}). Você está na {sit['atual']}."
    return None
