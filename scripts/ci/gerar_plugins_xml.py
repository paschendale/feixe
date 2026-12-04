"""Gera os repositórios de plugins do QGIS e os manifestos de atualização a partir dos releases do GitHub.

plugins.xml traz a versão final mais recente; plugins-hml.xml, a mais recente contando as rc (experimentais). Uma
entrada só por arquivo: o instalador do QGIS deixa a última entrada de mesmo id sobrescrever as outras.

Ao lado, um manifesto por canal (D-163): atualizacao.json (finais) e atualizacao-hml.json (com as rc), com a versão
mais recente, a mínima, as notas e o link do zip. A mínima é a maior versão do canal cuja tag anotada tem a linha
"Obrigatória: sim"; as notas são o resto da mensagem da tag da mais recente.

Uso: python gerar_plugins_xml.py <owner/repo> <pasta_saida>
Lê os releases e as tags pela API (GITHUB_TOKEN opcional), procura o asset feixe-<versao>.zip e escreve os quatro
arquivos.
"""

from __future__ import annotations

import configparser
import json
import os
import re
import sys
import urllib.request
from xml.sax.saxutils import escape

_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def metadata() -> dict:
    cfg = configparser.ConfigParser()
    cfg.read(os.path.join(_RAIZ, "feixe", "metadata.txt"), encoding="utf-8")
    return dict(cfg["general"])


NOME_HOMOLOGACAO = "Feixe - Homologação"
OBRIGATORIA = re.compile(r"^\s*obrigat[óo]ria\s*:\s*sim\s*$", re.IGNORECASE | re.MULTILINE)


def _api(caminho: str):
    req = urllib.request.Request(f"https://api.github.com/{caminho}")
    tok = os.environ.get("GITHUB_TOKEN")
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def releases(repo: str) -> list:
    return _api(f"repos/{repo}/releases?per_page=100")


def mensagem_tag(repo: str, tag: str) -> str:
    """Mensagem da tag anotada ("" para tag leve ou se a API não responder)."""
    try:
        ref = _api(f"repos/{repo}/git/ref/tags/{tag}")["object"]
        if ref.get("type") != "tag":
            return ""
        return _api(f"repos/{repo}/git/tags/{ref['sha']}").get("message") or ""
    except Exception:  # noqa: BLE001
        return ""


def _chave(versao: str) -> tuple:
    a, b, c, rc = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?$", versao).groups()
    return int(a), int(b), int(c), 0 if rc else 1, int(rc or 0)


def mais_recente(itens: list) -> list:
    """Só a versão mais recente do canal. O instalador do QGIS junta as entradas de um repositório com o mesmo id e a
    última da lista sobrescreve as outras: com várias versões, ele oferecia a mais antiga (a última, porque a API do
    GitHub devolve da mais nova para a mais velha) e "reinstalava" a rc.1 em vez de atualizar."""
    return [max(itens, key=lambda vi: _chave(vi[0]))] if itens else []


def manifesto(versoes: list) -> dict:
    """versoes: [{versao, zip, mensagem}] de um canal. Devolve o manifesto (vazio se não há versão)."""
    if not versoes:
        return {}
    ordem = sorted(versoes, key=lambda v: _chave(v["versao"]))
    recente = ordem[-1]
    obrigatorias = [v["versao"] for v in ordem if OBRIGATORIA.search(v.get("mensagem") or "")]
    notas = OBRIGATORIA.sub("", recente.get("mensagem") or "").strip()
    return {
        "versao": recente["versao"],
        "minima": obrigatorias[-1] if obrigatorias else None,
        "notas": notas,
        "zip": recente["zip"],
    }


def entrada(meta: dict, versao: str, url: str, data: str, experimental: bool) -> str:
    # file_name no padrão nome.versão.zip: o instalador do QGIS tira o id do plugin com partition(".")[0], que tem de
    # dar "feixe", a pasta do plugin (com "feixe-0.1.0.zip" o id viraria "feixe-0"). O zip baixado vem de download_url.
    # As rc são da homologação: o mesmo nome que o release.yml grava no metadata.txt delas.
    nome = NOME_HOMOLOGACAO if experimental else meta["name"]
    return f"""  <pyqgis_plugin name="{escape(nome)}" version="{versao}">
    <description>{escape(meta["description"])}</description>
    <about>{escape(meta.get("about", ""))}</about>
    <version>{versao}</version>
    <qgis_minimum_version>{meta["qgisminimumversion"]}</qgis_minimum_version>
    <qgis_maximum_version>{meta.get("qgismaximumversion", "3.99")}</qgis_maximum_version>
    <homepage>{escape(meta.get("homepage", ""))}</homepage>
    <file_name>feixe.{versao}.zip</file_name>
    <icon>{escape(meta.get("icon", ""))}</icon>
    <author_name>{escape(meta["author"])}</author_name>
    <download_url>{escape(url)}</download_url>
    <update_date>{data}</update_date>
    <experimental>{"True" if experimental else "False"}</experimental>
    <deprecated>False</deprecated>
    <tracker>{escape(meta.get("tracker", ""))}</tracker>
    <repository>{escape(meta.get("repository", ""))}</repository>
    <tags>{escape(meta.get("tags", ""))}</tags>
  </pyqgis_plugin>
"""


def versoes_hml_itens(versoes: list) -> list:
    return [(v["versao"], v) for v in versoes]


def baixar(saida: str, itens: list) -> None:
    """baixar-hml.html: um endereço fixo que leva ao zip da versão de testes mais recente, para o manual (instalar
    pelo ZIP quando o repositório não funciona)."""
    if not itens:
        return
    versao, v = itens[0]
    url = escape(v["zip"], {'"': "&quot;"})
    with open(os.path.join(saida, "baixar-hml.html"), "w", encoding="utf-8") as f:
        f.write(
            '<!DOCTYPE html>\n<html lang="pt-BR"><head><meta charset="utf-8">'
            f'<meta http-equiv="refresh" content="0; url={url}"><title>Feixe {versao}</title></head>'
            f'<body><p>Baixando o Feixe {versao}. Se não começar, <a href="{url}">clique aqui</a>.</p></body></html>\n'
        )
    print(f"baixar-hml.html: {versao}")


def main(repo: str, saida: str) -> None:
    meta = metadata()
    estavel, hml = [], []
    versoes_estavel, versoes_hml = [], []
    for rel in releases(repo):
        tag = rel.get("tag_name", "")
        m = re.match(r"^v(\d+\.\d+\.\d+(?:-rc\.\d+)?)$", tag)
        if not m or rel.get("draft"):
            continue
        versao = m.group(1)
        zips = [a for a in rel.get("assets", []) if a["name"] == f"feixe-{versao}.zip"]
        if not zips:
            continue
        exp = "-rc." in versao
        item = entrada(meta, versao, zips[0]["browser_download_url"], rel["published_at"][:10], exp)
        hml.append((versao, item))
        v = {"versao": versao, "zip": zips[0]["browser_download_url"], "mensagem": mensagem_tag(repo, tag)}
        versoes_hml.append(v)
        if not exp:
            estavel.append((versao, item))
            versoes_estavel.append(v)
    os.makedirs(saida, exist_ok=True)
    for nome, itens in (("plugins.xml", estavel), ("plugins-hml.xml", hml)):
        itens = mais_recente(itens)
        with open(os.path.join(saida, nome), "w", encoding="utf-8") as f:
            f.write('<?xml version="1.0"?>\n<plugins>\n' + "".join(i for _, i in itens) + "</plugins>\n")
        print(f"{nome}: {itens[0][0] if itens else 'sem versão'}")
    baixar(saida, mais_recente(versoes_hml_itens(versoes_hml)))
    for nome, versoes in (("atualizacao.json", versoes_estavel), ("atualizacao-hml.json", versoes_hml)):
        m = manifesto(versoes)
        with open(os.path.join(saida, nome), "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False, indent=2)
        print(f"{nome}: {m.get('versao') or 'sem versão'}, mínima {m.get('minima') or 'nenhuma'}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
