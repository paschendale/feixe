"""Os insumos de arquivo do projeto na pasta portátil do Trabalhar offline: inventariar, copiar e repontar.

A pasta portátil leva tudo o que o projeto lê do disco, sem recortar nada: os arquivos de dentro da pasta do projeto
mantêm a estrutura relativa; os de fora vão para `externos/<pasta de origem>/<arquivo>`. Cada arquivo físico é copiado
uma vez, com os que acompanham o formato (`.dbf`, `.shx`, `.prj`, `.cpg`, `.qix`... do shapefile; `.aux.xml`, `.ovr`,
mundo do raster; `.csvt` do CSV). GeoPackage e SQLite vão pela API de backup do sqlite3: a cópia é consistente mesmo
com o QGIS segurando o arquivo aberto em WAL.

Ficam fora, cada um numa lista do inventário: camadas de banco (o pacote da base cuida delas), serviços (WMS, XYZ,
WFS...: ficam como estão), camadas de memória (o QGIS não as grava: avisar), camadas do grupo Feixe (o workspace, que
tem passo próprio) e arquivos que não estão no disco.

Depois da cópia, `repontar` troca a fonte de cada camada com `setDataSource` (id, nome, estilo, formulário, filtro e
`layername` ficam) e `gravar_copia` grava o projeto na pasta com caminhos relativos.

O inventário e a cópia são puro Python (e o QGIS só para ler as camadas); os caminhos aceitam o módulo de caminhos
(`os.path`, `ntpath`) para que as regras do Windows (unidades, barras invertidas, UNC) sejam testadas em qualquer
sistema.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import sqlite3
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

PASTA_EXTERNOS = "externos"
CABECALHO_SQLITE = b"SQLite format 3\x00"
BLOCO = 8 * 1024 * 1024
LIMITE_FAT32 = 4 * 1024**3 - 1
MAX_PATH_WINDOWS = 259
MARGEM_ESPACO = 64 * 1024 * 1024  # folga além do que vai ser copiado

# Provedores que nunca são arquivo: o banco (pacote da base) e os serviços (ficam como estão).
PROVEDORES_BANCO = {"postgres", "postgresraster", "mssql", "oracle", "hana", "db2"}
PROVEDORES_SERVICO = {"wms", "wfs", "wcs", "arcgismapserver", "arcgisfeatureserver", "WFS", "vectortile", "oapif"}

# Arquivos que acompanham o principal, por extensão do principal. `{stem}` = nome sem extensão, `{nome}` = nome todo.
_ACOMPANHANTES = {
    ".shp": ["{stem}.shx", "{stem}.dbf", "{stem}.prj", "{stem}.cpg", "{stem}.qix", "{stem}.sbn", "{stem}.sbx",
             "{stem}.fix", "{stem}.atx", "{stem}.ain", "{stem}.aih", "{stem}.ixs", "{stem}.mxs", "{stem}.xml",
             "{nome}.xml"],
    ".dbf": ["{stem}.cpg", "{nome}.xml"],
    ".csv": ["{stem}.csvt", "{stem}.prj"],
    ".txt": ["{stem}.csvt", "{stem}.prj"],
    ".tsv": ["{stem}.csvt", "{stem}.prj"],
    ".tab": ["{stem}.dat", "{stem}.id", "{stem}.map", "{stem}.ind", "{stem}.cpg"],
    ".mif": ["{stem}.mid"],
    ".tif": ["{stem}.tfw", "{stem}.tifw", "{stem}.wld", "{nome}.ovr", "{nome}.msk", "{stem}.prj"],
    ".tiff": ["{stem}.tfw", "{stem}.tiffw", "{stem}.wld", "{nome}.ovr", "{nome}.msk", "{stem}.prj"],
    ".jpg": ["{stem}.jgw", "{stem}.jpgw", "{stem}.wld", "{nome}.ovr", "{stem}.prj"],
    ".jpeg": ["{stem}.jgw", "{stem}.jpegw", "{stem}.wld", "{nome}.ovr", "{stem}.prj"],
    ".png": ["{stem}.pgw", "{stem}.pngw", "{stem}.wld", "{nome}.ovr", "{stem}.prj"],
    ".jp2": ["{stem}.j2w", "{stem}.wld", "{nome}.ovr", "{stem}.prj"],
    ".ecw": ["{stem}.eww", "{nome}.ovr", "{stem}.prj"],
    ".img": ["{stem}.rrd", "{stem}.ige", "{nome}.ovr"],
    ".asc": ["{stem}.prj", "{nome}.ovr"],
}  # fmt: skip
# Para qualquer arquivo: metadados e estilo padrão do QGIS e o .aux.xml do GDAL.
_ACOMPANHANTES_SEMPRE = ["{nome}.aux.xml", "{stem}.qmd", "{nome}.qmd", "{stem}.qml"]

Progresso = Callable[[int, int, str], bool]  # (bytes copiados, total, o que está copiando) -> False cancela


# --- o inventário ---------------------------------------------------------------------------------------------------
@dataclass
class Arquivo:
    """Um arquivo (ou pasta de dados, como o `.gdb`) que vai para a pasta portátil, uma vez só."""

    origem: str  # caminho absoluto no disco
    destino: str  # relativo à pasta portátil, com "/"
    tamanho: int
    sqlite: bool = False  # GeoPackage, SpatiaLite, MBTiles: copiado pela API de backup
    pasta: bool = False  # dataset que é uma pasta inteira (FileGDB)


@dataclass
class CamadaArquivo:
    """Uma camada que lê arquivo: a fonte original e o arquivo principal (os acompanhantes estão no inventário)."""

    layer_id: str
    nome: str
    provider: str
    fonte: str
    partes: Dict[str, Any]  # a fonte decodificada pelo provedor
    principal: str  # chave do arquivo principal em `Inventario.arquivos`
    arquivos: List[str] = field(default_factory=list)  # chaves de todos os arquivos da camada


@dataclass
class Fora:
    """Uma camada que não vai para a pasta portátil, e por quê."""

    layer_id: str
    nome: str
    provider: str
    motivo: str
    caminho: str = ""


@dataclass
class Inventario:
    pasta_projeto: str
    camadas: List[CamadaArquivo] = field(default_factory=list)
    arquivos: Dict[str, Arquivo] = field(default_factory=dict)  # chave: caminho normalizado
    banco: List[Fora] = field(default_factory=list)
    servicos: List[Fora] = field(default_factory=list)
    memoria: List[Fora] = field(default_factory=list)
    feixe: List[Fora] = field(default_factory=list)
    faltando: List[Fora] = field(default_factory=list)
    excluidas: List[Fora] = field(default_factory=list)
    outras: List[Fora] = field(default_factory=list)  # camadas sem arquivo (virtual, anotação...): ficam como estão
    avisos: List[str] = field(default_factory=list)

    @property
    def tamanho(self) -> int:
        return sum(a.tamanho for a in self.arquivos.values())

    @property
    def maior_arquivo(self) -> int:
        return max((a.tamanho for a in self.arquivos.values() if not a.pasta), default=0)

    def destinos(self) -> List[str]:
        return sorted(a.destino for a in self.arquivos.values())


# --- caminhos (puros, com o módulo de caminhos do sistema alvo) -----------------------------------------------------
def chave(caminho: str, mod=os.path) -> str:
    """Chave de um arquivo para não copiar duas vezes: absoluto, normalizado e, no Windows, sem caixa."""
    return mod.normcase(mod.normpath(caminho))


def relativo_dentro(caminho: str, pasta: str, mod=os.path) -> Optional[str]:
    """O caminho relativo de `caminho` dentro de `pasta`, com "/", ou None se estiver fora (outra unidade no Windows,
    outro compartilhamento, ou acima da pasta)."""
    if not pasta:
        return None
    try:
        rel = mod.relpath(mod.normpath(caminho), mod.normpath(pasta))
    except ValueError:  # unidades diferentes no Windows: caminho relativo não cruza unidade
        return None
    if mod.isabs(rel) or rel == mod.pardir or rel.startswith(mod.pardir + mod.sep) or rel == mod.curdir:
        return None
    return rel.replace(mod.sep, "/")


_PROIBIDOS = '<>:"/\\|?*'


def nome_seguro(nome: str) -> str:
    """Um nome de pasta que vale no Windows (sem `<>:"/\\|?*`, sem ponto ou espaço no fim). Espaço e parênteses
    ficam."""
    saida = "".join("_" if (c in _PROIBIDOS or ord(c) < 32) else c for c in nome).rstrip(" .")
    return saida or "origem"


def nome_da_origem(pasta: str, mod=os.path) -> str:
    """O nome da pasta de origem de um arquivo de fora: o último nome da pasta; na raiz de uma unidade,
    `unidade_C`; na raiz de um compartilhamento, o nome dele."""
    pasta = mod.normpath(pasta)
    base = mod.basename(pasta.rstrip("\\/"))
    if not base:
        unidade, _ = mod.splitdrive(pasta)
        unidade = unidade.rstrip(":\\/")
        if unidade.startswith(("\\\\", "//")):
            base = unidade.replace("\\", "/").rstrip("/").split("/")[-1]
        else:
            base = f"unidade_{unidade}" if unidade else "raiz"
    elif base.endswith(":"):  # "C:" sem barra
        base = f"unidade_{base[:-1]}"
    return nome_seguro(base)


def acompanhantes(caminho: str, existentes: Optional[Iterable[str]] = None, mod=os.path) -> List[str]:
    """Os arquivos que acompanham `caminho` e existem ao lado dele, com o nome como está no disco (a caixa pode
    diferir: `X.SHP` com `x.dbf`). `existentes` são os nomes da pasta (para teste); senão a pasta é listada."""
    pasta, nome = mod.split(caminho)
    stem, ext = mod.splitext(nome)
    if existentes is None:
        try:
            existentes = os.listdir(pasta or ".")
        except OSError:
            return []
    por_caixa = {}
    for n in existentes:
        por_caixa.setdefault(n.casefold(), n)
    modelos = _ACOMPANHANTES.get(ext.lower(), []) + _ACOMPANHANTES_SEMPRE
    saida, vistos = [], {nome.casefold()}
    for m in modelos:
        alvo = m.format(stem=stem, nome=nome).casefold()
        if alvo in por_caixa and alvo not in vistos:
            vistos.add(alvo)
            saida.append(mod.join(pasta, por_caixa[alvo]))
    return saida


class Destinos:
    """Distribui os destinos relativos sem colisão: os de dentro da pasta do projeto com a mesma estrutura; os de
    fora em `externos/<pasta de origem>/`, uma subpasta por pasta de origem (com `_2`, `_3`... se o nome repetir)."""

    def __init__(self, pasta_projeto: str, mod=os.path):
        self.pasta_projeto = pasta_projeto
        self.mod = mod
        self._usados: Dict[str, str] = {}  # destino casefold -> chave da origem
        self._origens: Dict[str, str] = {}  # chave da pasta de origem -> subpasta em externos
        self._nomes: set = set()

    def de(self, origem: str) -> str:
        mod = self.mod
        k = chave(origem, mod)
        rel = relativo_dentro(origem, self.pasta_projeto, mod)
        if rel is None:
            pasta, nome = mod.split(mod.normpath(origem))
            kp = chave(pasta, mod)
            sub = self._origens.get(kp)
            if sub is None:
                base = nome_da_origem(pasta, mod)
                sub, i = base, 2
                while sub.casefold() in self._nomes:
                    sub, i = f"{base}_{i}", i + 1
                self._nomes.add(sub.casefold())
                self._origens[kp] = sub
            rel = f"{PASTA_EXTERNOS}/{sub}/{nome}"
        dono = self._usados.get(rel.casefold())
        if dono is not None and dono != k:  # um arquivo de dentro do projeto já em externos/...: desvia
            base, ext = os.path.splitext(rel)
            i = 2
            while f"{base}_{i}{ext}".casefold() in self._usados:
                i += 1
            rel = f"{base}_{i}{ext}"
        self._usados[rel.casefold()] = k
        return rel


def e_sqlite(caminho: str) -> bool:
    try:
        with open(caminho, "rb") as f:
            return f.read(16) == CABECALHO_SQLITE
    except OSError:
        return False


def _tamanho(caminho: str) -> int:
    if os.path.isdir(caminho):
        total = 0
        for raiz, _, nomes in os.walk(caminho):
            for n in nomes:
                with contextlib.suppress(OSError):
                    total += os.path.getsize(os.path.join(raiz, n))
        return total
    total = os.path.getsize(caminho)
    wal = caminho + "-wal"
    if os.path.exists(wal):  # o que está no WAL entra na cópia pelo backup
        total += os.path.getsize(wal)
    return total


def caminho_da_fonte(provider: str, fonte: str, partes: Dict[str, Any]) -> str:
    """O caminho no disco de uma fonte decodificada, ou "" se não for arquivo local."""
    caminho = partes.get("path") if isinstance(partes, dict) else None
    if caminho is None or not isinstance(caminho, str):
        caminho = ""
    if not caminho and provider == "delimitedtext":  # "./x.csv?type=csv..." (só no arquivo do projeto)
        caminho = fonte.split("?", 1)[0]
        if caminho.startswith("file:"):
            caminho = urllib.request.url2pathname(caminho[5:].lstrip("/") if os.name == "nt" else caminho[5:])
    if caminho.lower().startswith(("http://", "https://", "ftp://", "/vsicurl", "/vsis3", "/vsigs", "/vsiaz")):
        return ""
    return caminho


# --- inventariar (lê as camadas do QGIS) ----------------------------------------------------------------------------
def inventariar(projeto, pasta_projeto: str, excluir: Iterable[str] = ()) -> Inventario:
    """O inventário dos insumos de arquivo do `projeto` (QgsProject). `pasta_projeto` é a pasta do arquivo do
    projeto (a base dos caminhos relativos). `excluir`: ids de camadas que outro passo trata (o pacote da base, se o
    projeto já estiver offline), listadas em `excluidas`."""
    from qgis.core import QgsProviderRegistry

    registro = QgsProviderRegistry.instance()
    inv = Inventario(pasta_projeto=os.path.normpath(os.path.abspath(pasta_projeto)))
    destinos = Destinos(inv.pasta_projeto)
    excluir = set(excluir)
    raiz = projeto.layerTreeRoot()
    ordem = [no.layerId() for no in raiz.findLayers()]
    camadas = projeto.mapLayers()
    ids = [i for i in ordem if i in camadas] + sorted(i for i in camadas if i not in set(ordem))
    for lid in ids:
        camada = camadas[lid]
        provider = camada.providerType() or ""
        fonte = camada.source()
        nome = camada.name()
        no = raiz.findLayer(lid)
        if lid in excluir:
            inv.excluidas.append(Fora(lid, nome, provider, "tratada em outro passo"))
            continue
        if (no is not None and _no_grupo_feixe(no)) or camada.customProperty("feixe/papel"):
            inv.feixe.append(Fora(lid, nome, provider, "camada do Feixe (workspace)"))
            continue
        if provider == "memory":
            inv.memoria.append(Fora(lid, nome, provider, "camada de memória: o QGIS não grava o conteúdo no projeto"))
            continue
        if provider in PROVEDORES_BANCO:
            inv.banco.append(Fora(lid, nome, provider, "camada de banco: vai pelo pacote da base"))
            continue
        if provider in PROVEDORES_SERVICO:
            inv.servicos.append(Fora(lid, nome, provider, "serviço: fica como está"))
            continue
        try:
            partes = dict(registro.decodeUri(provider, fonte)) if provider else {}
        except Exception:  # noqa: BLE001 - provedor sem decodeUri
            partes = {}
        caminho = caminho_da_fonte(provider, fonte, partes)
        if not caminho:
            inv.outras.append(Fora(lid, nome, provider, "sem arquivo local: fica como está"))
            continue
        caminho = os.path.normpath(os.path.abspath(caminho))
        if not os.path.exists(caminho):
            inv.faltando.append(Fora(lid, nome, provider, "o arquivo não está no disco", caminho))
            continue
        chaves = []
        for arq in [caminho] + ([] if os.path.isdir(caminho) else acompanhantes(caminho)):
            k = chave(arq)
            if k not in inv.arquivos:
                pasta = os.path.isdir(arq)
                inv.arquivos[k] = Arquivo(
                    origem=arq, destino=destinos.de(arq), tamanho=_tamanho(arq),
                    sqlite=(not pasta) and e_sqlite(arq), pasta=pasta,
                )  # fmt: skip
            chaves.append(k)
        inv.camadas.append(CamadaArquivo(lid, nome, provider, fonte, partes, chaves[0], chaves))
        if caminho.lower().endswith(".vrt"):
            inv.avisos.append(f"{nome}: o VRT pode apontar para arquivos que não foram copiados")
    for f in inv.memoria:
        inv.avisos.append(f"{f.nome}: camada de memória, o conteúdo não vai na cópia do projeto")
    return inv


def _no_grupo_feixe(no) -> bool:
    from .projeto import _do_feixe

    return _do_feixe(no)


# --- destino: rede, espaço, sistema de arquivos ---------------------------------------------------------------------
def caminho_de_rede(caminho: str) -> bool:
    """True para caminho de rede: UNC (`\\\\servidor\\pasta`, `//servidor/pasta`, `\\\\?\\UNC\\...`) e, no Windows,
    unidade mapeada da rede (GetDriveTypeW == DRIVE_REMOTE). Pendrive e disco externo valem."""
    c = caminho.replace("/", "\\")
    if c.startswith("\\\\?\\") or c.startswith("\\\\.\\"):
        resto = c[4:]
        return resto.upper().startswith("UNC\\")
    if c.startswith("\\\\"):
        return True
    if os.name != "nt":
        return False
    return _tipo_da_unidade(caminho) == 4  # DRIVE_REMOTE


def _tipo_da_unidade(caminho: str) -> int:
    try:
        import ctypes

        unidade = os.path.splitdrive(os.path.abspath(caminho))[0]
        if not unidade:
            return 0
        return int(ctypes.windll.kernel32.GetDriveTypeW(unidade + "\\"))
    except Exception:  # noqa: BLE001
        return 0


def pendrive() -> Optional[str]:
    """A raiz de um pendrive ou disco removível montado agora (o primeiro, em ordem de nome), ou None. Windows: unidade
    com GetDriveTypeW == DRIVE_REMOVABLE; macOS: volume em /Volumes que não é o disco de inicialização; Linux: o que
    estiver montado em /media ou /run/media. Só volumes em que dá para gravar."""
    try:
        candidatos = _removiveis_windows() if os.name == "nt" else _removiveis_unix()
    except Exception:  # noqa: BLE001
        return None
    for c in candidatos:
        if os.access(c, os.W_OK):
            return c
    return None


def _removiveis_windows() -> List[str]:
    import ctypes

    mascara = int(ctypes.windll.kernel32.GetLogicalDrives())
    saida = []
    for i in range(26):
        if not mascara & (1 << i):
            continue
        raiz = f"{chr(ord('A') + i)}:\\"
        if int(ctypes.windll.kernel32.GetDriveTypeW(raiz)) == 2:  # DRIVE_REMOVABLE
            saida.append(raiz)
    return saida


def _removiveis_unix(bases: Optional[List[str]] = None) -> List[str]:
    import sys

    if bases is None and sys.platform == "darwin":
        bases = ["/Volumes"]
    elif bases is None:
        usuario = os.environ.get("USER") or ""
        bases = [os.path.join("/media", usuario), "/media", os.path.join("/run/media", usuario)]
    raiz_dev = os.stat("/").st_dev
    de_rede = _montagens_de_rede()
    saida = []
    for base in bases:
        try:
            nomes = sorted(os.listdir(base))
        except OSError:
            continue
        for nome in nomes:
            c = os.path.join(base, nome)
            if nome.startswith(".") or c in saida or c in de_rede or not os.path.ismount(c):
                continue
            with contextlib.suppress(OSError):
                if os.stat(c).st_dev != raiz_dev:  # o disco de inicialização aparece em /Volumes como um link para /
                    saida.append(c)
    return saida


_FS_DE_REDE = ("smbfs", "afpfs", "nfs", "webdav", "cifs", "smb3", "sshfs", "fuse.sshfs")


def _montagens_de_rede() -> set:
    """Os pontos de montagem de compartilhamentos de rede (saída do `mount`), que não contam como pendrive."""
    import subprocess

    try:
        saida = subprocess.run(["mount"], capture_output=True, text=True, timeout=5).stdout
    except Exception:  # noqa: BLE001
        return set()
    pontos = set()
    for linha in saida.splitlines():
        # macOS: "//u@srv/x on /Volumes/x (smbfs, ...)"; Linux: "srv:/x on /media/x type nfs (...)"
        _, sep, resto = linha.partition(" on ")
        if not sep:
            continue
        ponto, _, tipo = resto.rpartition(" (") if " type " not in resto else resto.partition(" type ")
        if any(t in tipo.lower() for t in _FS_DE_REDE):
            pontos.add(ponto.strip())
    return pontos


def _existente(caminho: str) -> str:
    """O primeiro ancestral de `caminho` que existe (a pasta escolhida pode ainda não existir)."""
    c = os.path.abspath(caminho)
    while not os.path.exists(c):
        pai = os.path.dirname(c)
        if pai == c:
            break
        c = pai
    return c


def espaco_livre(destino: str) -> int:
    return shutil.disk_usage(_existente(destino)).free


def sistema_de_arquivos(destino: str) -> str:
    """O sistema de arquivos do destino no Windows (`NTFS`, `FAT32`, `exFAT`), "" fora do Windows ou se não souber."""
    if os.name != "nt":
        return ""
    try:
        import ctypes

        unidade = os.path.splitdrive(os.path.abspath(destino))[0]
        if not unidade:
            return ""
        nome = ctypes.create_unicode_buffer(64)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(unidade + "\\"), None, 0, None, None, None, nome, len(nome)
        )
        return nome.value if ok else ""
    except Exception:  # noqa: BLE001
        return ""


def verificar_destino(destino: str, inv: Optional[Inventario] = None, extra: int = 0) -> Optional[str]:
    """Por que a pasta não serve, em texto para a pessoa, ou None se serve. `extra`: bytes além dos insumos
    (workspace, pacote da base, o projeto)."""
    if caminho_de_rede(destino):
        return "Escolha uma pasta deste computador ou um pendrive (não uma pasta de rede)."
    precisa = (inv.tamanho if inv is not None else 0) + extra + MARGEM_ESPACO
    try:
        livre = espaco_livre(destino)
    except OSError:
        return "Não deu para ver o espaço livre nesta pasta. Escolha outra."
    if livre < precisa:
        return f"Falta espaço: precisa de {_mb(precisa)}, tem {_mb(livre)}. Escolha outro lugar ou libere espaço."
    if inv is not None and inv.maior_arquivo > LIMITE_FAT32 and sistema_de_arquivos(destino).upper() == "FAT32":
        # FAT32 não guarda arquivos de mais de 4 GB; NTFS e exFAT guardam.
        return (
            "Este pendrive não aceita arquivos tão grandes (mais de 4 GB). Use outro pendrive ou uma pasta do "
            "computador."
        )
    if inv is not None and os.name == "nt":
        base = len(os.path.abspath(destino)) + 1
        longos = [a.destino for a in inv.arquivos.values() if base + len(a.destino) > MAX_PATH_WINDOWS]
        if longos:
            return "Escolha uma pasta mais curta, como a raiz do pendrive (os nomes ficariam longos demais)."
    return None


def _mb(n: int) -> str:
    if n >= 1024**3:
        return f"{n / 1024**3:.1f} GB".replace(".", ",")
    return f"{max(1, round(n / 1024**2))} MB"


# --- copiar ---------------------------------------------------------------------------------------------------------
class _Contador:
    def __init__(self, total: int, progresso: Optional[Progresso]):
        self.total, self.feito, self.progresso = total, 0, progresso

    def andar(self, n: int, descricao: str) -> None:
        self.feito += n
        if self.progresso is not None and self.progresso(self.feito, self.total, descricao) is False:
            raise InterruptedError("cancelado")


def copiar(inv: Inventario, destino: str, progresso: Optional[Progresso] = None,
           sobrescrever: bool = False) -> Dict[str, str]:  # fmt: skip
    """Copia cada arquivo do inventário uma vez para `destino` e volta {layer_id: nova fonte} (absoluta; o projeto
    grava relativa). Arquivo que já existe no destino é erro (`FileExistsError`), salvo `sobrescrever`.
    `progresso(feito, total, descricao)` devolvendo False cancela (`InterruptedError`); o arquivo pela metade é
    apagado, os já copiados ficam (a pasta é do Trabalhar offline, que a apaga se quiser)."""
    destino = os.path.abspath(destino)
    alvos = {k: os.path.join(destino, *a.destino.split("/")) for k, a in inv.arquivos.items()}
    if not sobrescrever:
        existentes = [alvos[k] for k in alvos if os.path.lexists(alvos[k])]
        if existentes:
            raise FileExistsError(f"já existe um arquivo com esse nome: {existentes[0]}")
    for k, a in inv.arquivos.items():
        if os.path.exists(alvos[k]) and _mesmo_arquivo(a.origem, alvos[k]):
            raise ValueError(f"escolha outra pasta: a escolhida já tem os arquivos do projeto ({a.origem})")
    cont = _Contador(inv.tamanho, progresso)
    for k, a in inv.arquivos.items():
        alvo = alvos[k]
        os.makedirs(os.path.dirname(alvo), exist_ok=True)
        if a.pasta:
            _copiar_pasta(a.origem, alvo, cont, a.destino, sobrescrever)
        elif a.sqlite:
            _copiar_sqlite(a.origem, alvo, cont, a.destino, a.tamanho)
        else:
            _copiar_arquivo(a.origem, alvo, cont, a.destino)
    return novas_fontes(inv, destino)


def novas_fontes(inv: Inventario, destino: str) -> Dict[str, str]:
    """{layer_id: fonte apontando para a cópia em `destino`}, pelo encodeUri do provedor (layername, subset e
    opções ficam)."""
    from qgis.core import QgsProviderRegistry

    registro = QgsProviderRegistry.instance()
    destino = os.path.abspath(destino)
    saida = {}
    for c in inv.camadas:
        a = inv.arquivos[c.principal]
        novo = os.path.join(destino, *a.destino.split("/"))
        saida[c.layer_id] = _trocar_caminho(registro, c, a.origem, novo)
    return saida


def _trocar_caminho(registro, c: CamadaArquivo, velho: str, novo: str) -> str:
    """A fonte com o caminho trocado. Pelo encodeUri; se ele perder alguma parte da fonte (provedor que não decodifica
    tudo), troca o caminho no texto da fonte."""
    partes = dict(c.partes)
    if "path" in partes:
        partes["path"] = novo
        try:
            fonte = registro.encodeUri(c.provider, partes)
            de_volta = dict(registro.decodeUri(c.provider, fonte))
            iguais = all(_igual(de_volta.get(k), v) for k, v in partes.items() if k != "path")
            if fonte and iguais and _mesmo_caminho(de_volta.get("path") or "", novo):
                return fonte
        except Exception:  # noqa: BLE001
            pass
    return _substituir_no_texto(c.fonte, velho, novo, c.provider)


def _igual(a, b) -> bool:
    vazio = (None, "", [])
    if a in vazio and b in vazio:
        return True
    return str(a) == str(b)


def _mesmo_caminho(a: str, b: str) -> bool:
    return chave(a) == chave(b)


def _substituir_no_texto(fonte: str, velho: str, novo: str, provider: str) -> str:
    if provider == "delimitedtext":
        resto = fonte.split("?", 1)[1] if "?" in fonte else ""
        url = "file:" + urllib.request.pathname2url(novo)
        if not url.startswith("file:///"):
            url = "file:///" + url[5:].lstrip("/")
        return url + ("?" + resto if resto else "")
    for candidato in (velho, velho.replace("\\", "/")):
        if candidato in fonte:
            return fonte.replace(candidato, novo, 1)
    return novo


def _mesmo_arquivo(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _copiar_arquivo(origem: str, alvo: str, cont: _Contador, descricao: str) -> None:
    parcial = alvo + ".parcial"
    try:
        with open(origem, "rb") as src, open(parcial, "wb") as dst:
            while True:
                bloco = src.read(BLOCO)
                if not bloco:
                    break
                dst.write(bloco)
                cont.andar(len(bloco), descricao)
        shutil.copystat(origem, parcial)
        os.replace(parcial, alvo)
    except BaseException:
        _apagar(parcial)
        raise


def _copiar_sqlite(origem: str, alvo: str, cont: _Contador, descricao: str, tamanho: int) -> None:
    """Pela API de backup: lê um retrato consistente do banco (com o WAL) mesmo com o QGIS escrevendo nele. A cópia
    fica em modo de diário comum (um arquivo só, sem -wal/-shm na pasta)."""
    parcial = alvo + ".parcial"
    _apagar(parcial)
    src = _abrir_leitura(origem)
    feito = [0]
    try:
        dst = sqlite3.connect(parcial)
        try:

            def passo(_status, restantes, total):
                agora = int(tamanho * (total - restantes) / total) if total else tamanho
                cont.andar(agora - feito[0], descricao)
                feito[0] = agora

            src.backup(dst, pages=1024, progress=passo)
            dst.execute("PRAGMA journal_mode=DELETE")
            dst.commit()
        finally:
            dst.close()
        if feito[0] < tamanho:
            cont.andar(tamanho - feito[0], descricao)
        os.replace(parcial, alvo)
    except BaseException:
        for sufixo in ("", "-journal", "-wal", "-shm"):
            _apagar(parcial + sufixo)
        raise
    finally:
        src.close()


def _abrir_leitura(caminho: str) -> sqlite3.Connection:
    """Só leitura quando dá (pendrive protegido, arquivo de outra pessoa); senão a conexão comum, que não escreve nada
    no backup."""
    url = "file:" + urllib.request.pathname2url(os.path.abspath(caminho)) + "?mode=ro"
    try:
        con = sqlite3.connect(url, uri=True)
        con.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return con
    except sqlite3.Error:
        return sqlite3.connect(caminho)


def _copiar_pasta(origem: str, alvo: str, cont: _Contador, descricao: str, sobrescrever: bool) -> None:
    for raiz, _, nomes in os.walk(origem):
        rel = os.path.relpath(raiz, origem)
        pasta = os.path.normpath(os.path.join(alvo, rel))
        os.makedirs(pasta, exist_ok=True)
        for n in nomes:
            _copiar_arquivo(os.path.join(raiz, n), os.path.join(pasta, n), cont, descricao)


def _apagar(caminho: str) -> None:
    with contextlib.suppress(OSError):
        os.remove(caminho)


# --- repontar e gravar a cópia (thread principal) -------------------------------------------------------------------
def repontar(projeto, novas: Dict[str, str]) -> List[Tuple[str, str]]:
    """Cada camada passa a ler a cópia. Ficam o id, o nome, o estilo, os rótulos, o formulário e o filtro. Volta
    [(layer_id, nome)] das que ficaram inválidas (a fonte delas volta à original)."""
    from qgis.core import QgsDataProvider

    falhas = []
    for lid, fonte in novas.items():
        camada = projeto.mapLayer(lid)
        if camada is None:
            continue
        velha, provider = camada.source(), camada.providerType()
        filtro = camada.subsetString() if hasattr(camada, "subsetString") else ""
        opcoes = QgsDataProvider.ProviderOptions()
        opcoes.transformContext = projeto.transformContext()
        camada.setDataSource(fonte, camada.name(), provider, opcoes)
        if camada.isValid() and filtro and hasattr(camada, "setSubsetString") and camada.subsetString() != filtro:
            camada.setSubsetString(filtro)
        if not camada.isValid():
            camada.setDataSource(velha, camada.name(), provider, opcoes)
            falhas.append((lid, camada.name()))
    return falhas


def caminhos_relativos(projeto) -> None:
    """O projeto passa a gravar caminhos relativos. Na 3.22 é a entrada `Paths/Absolute` (a mesma da caixa
    Propriedades > Geral); da 3.36 em diante, `setFilePathStorage`, que lê e grava a mesma entrada."""
    try:
        from qgis.core import Qgis

        relativo = Qgis.FilePathType.Relative
    except (ImportError, AttributeError):
        relativo = None
    if relativo is not None and hasattr(projeto, "setFilePathStorage"):
        projeto.setFilePathStorage(relativo)
    projeto.writeEntry("Paths", "/Absolute", False)


def gravar_copia(projeto, caminho: str) -> bool:
    """Grava o projeto em `caminho` (`.qgz` ou `.qgs`) com caminhos relativos. Daqui em diante o projeto aberto é a
    cópia (o arquivo original fica como estava no disco)."""
    caminhos_relativos(projeto)
    return bool(projeto.write(caminho))
