"""Troca da pasta do plugin pela de uma versão nova (D-178), sem QGIS: conferir o zip e trocar com volta atrás.

Quem chama (`ui.atualizar`) baixa o zip, descarrega o Feixe do QGIS, chama `trocar` e carrega o Feixe de novo, tudo na
mesma sessão. Aqui só o que mexe em arquivo:

- `conferir(dados, versao)`: o zip é do Feixe (tudo dentro de `feixe/`, nada fora dela), traz `feixe/metadata.txt`
  na versão anunciada pelo manifesto e não tem caminho perigoso;
- `trocar(pasta, dados)`: extrai numa pasta temporária ao lado, renomeia a atual para `.feixe-antiga-<n>`, põe a nova
  no lugar e apaga a antiga. Se a troca falhar no meio, devolve a antiga ao lugar e levanta o erro.
"""

from __future__ import annotations

import configparser
import io
import os
import shutil
import tempfile
import time
import zipfile

PASTA_ZIP = "feixe/"


class ZipInvalido(Exception):
    pass


def conferir(dados: bytes, versao: str) -> None:
    try:
        zf = zipfile.ZipFile(io.BytesIO(dados))
    except zipfile.BadZipFile as e:
        raise ZipInvalido(f"o arquivo baixado não é um zip ({e})") from None
    nomes = zf.namelist()
    for n in nomes:
        if not n.startswith(PASTA_ZIP) or ".." in n.split("/") or n.startswith("/") or "\\" in n:
            raise ZipInvalido(f"o zip tem um caminho fora da pasta do Feixe: {n}")
    if PASTA_ZIP + "metadata.txt" not in nomes:
        raise ZipInvalido("o zip não tem feixe/metadata.txt")
    cfg = configparser.ConfigParser()
    cfg.read_string(zf.read(PASTA_ZIP + "metadata.txt").decode("utf-8"))
    achada = cfg.get("general", "version", fallback="")
    if achada != versao:
        raise ZipInvalido(f"o zip é da versão {achada or '?'}, e não da {versao}")


def trocar(pasta: str, dados: bytes) -> None:
    """Troca `pasta` (…/plugins/feixe) pelo conteúdo do zip. O Feixe já tem de estar descarregado."""
    pai = os.path.dirname(os.path.abspath(pasta))
    tmp = tempfile.mkdtemp(prefix=".feixe-nova-", dir=pai)
    antiga = os.path.join(pai, f".feixe-antiga-{int(time.time())}")
    try:
        zipfile.ZipFile(io.BytesIO(dados)).extractall(tmp)
        nova = os.path.join(tmp, "feixe")
        os.rename(pasta, antiga)
        try:
            os.rename(nova, pasta)
        except Exception:
            os.rename(antiga, pasta)  # volta a antiga: o Feixe continua como estava
            raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    shutil.rmtree(antiga, ignore_errors=True)


def limpar_sobras(pasta: str) -> None:
    """Apaga `.feixe-antiga-*` e `.feixe-nova-*` que ficaram de uma troca interrompida (o Windows às vezes segura um
    arquivo e o rmtree não apaga tudo na hora)."""
    pai = os.path.dirname(os.path.abspath(pasta))
    try:
        nomes = os.listdir(pai)
    except OSError:
        return
    for nome in nomes:
        if nome.startswith((".feixe-antiga-", ".feixe-nova-")):
            shutil.rmtree(os.path.join(pai, nome), ignore_errors=True)
