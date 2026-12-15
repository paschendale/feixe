"""A pasta portátil do Modo Offline: o `feixe/pacote.json`, os caminhos dentro da pasta, a cópia do workspace e a
validação ao abrir a pasta em qualquer computador.

Layout da pasta (sempre uma pasta nova `<Atividade> - Offline - <AAAA-MM-DD>[ (N)]/` dentro do local escolhido)::

    <Projeto>.qgz              cópia do projeto, com caminhos relativos
    feixe/pacote.json          o que é a pasta (este módulo)
    feixe/workspace.gpkg       o workspace do Feixe da conta, copiado pela API de backup do sqlite3
    feixe/base_offline.gpkg    o pacote da base (`pacote`)
    insumos/... externos/...   os insumos de arquivo (`pastas`)

O `pacote.json` diz de quem é a pasta (conta, ambiente), com que Feixe e esquema do workspace ela foi feita, de onde
veio (projeto e computador de origem), em que estado está (`offline`, `devolvendo` ou `devolvido`; ver `devolucao`) e
o tamanho e a hora de cada arquivo copiado (`arquivos`), para o fim do envio saber o que foi alterado na pasta.
Ao abrir, a pasta só vale com o mesmo ambiente do build e um esquema que este Feixe abre sem recriar o workspace: o
workspace da pasta tem o trabalho feito offline, e recriá-lo sem o banco o esvaziaria.

Puro Python (sqlite3 e json), para os testes rodarem sem o QGIS.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
import sqlite3
import urllib.request
import uuid as uuidmod
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Tuple

PASTA_FEIXE = "feixe"
ARQUIVO = "pacote.json"
WORKSPACE = "workspace.gpkg"
BASE = "base_offline.gpkg"
FORMATO = 1  # do pacote.json: sobe quando um Feixe mais velho não souber ler o que mudou

OFFLINE = "offline"
DEVOLVENDO = "devolvendo"  # o Devolver começou (`devolucao`): a pasta continua de pé até a base e as cargas voltarem
DEVOLVIDO = "devolvido"

# Resultado de `validar`
OK = "ok"
JA_DEVOLVIDO = "devolvido"
RECUSADO = "recusado"

META_UUID = "pacote.uuid"
META_MAQUINA = "pacote.maquina_origem"
META_COPIADO = "pacote.copiado_em"


class PacoteInvalido(Exception):
    """O `pacote.json` não existe, não é JSON ou não é de uma pasta do Feixe. A mensagem é o motivo para a tela;
    `detalhe`, o caminho e o erro original (log e "Detalhes")."""

    def __init__(self, motivo: str, detalhe: str = ""):
        super().__init__(motivo)
        self.detalhe = detalhe


class Caminhos(NamedTuple):
    pasta: str
    feixe: str
    json: str
    workspace: str
    base: str


def caminhos(pasta: str) -> Caminhos:
    pasta = os.path.abspath(pasta)
    feixe = os.path.join(pasta, PASTA_FEIXE)
    return Caminhos(pasta, feixe, os.path.join(feixe, ARQUIVO), os.path.join(feixe, WORKSPACE),
                    os.path.join(feixe, BASE))  # fmt: skip


def relativo(caminho: str, pasta: str) -> str:
    """`caminho` relativo à `pasta`, com "/" (é o que vai para a propriedade do projeto)."""
    return os.path.relpath(os.path.abspath(caminho), os.path.abspath(pasta)).replace(os.sep, "/")


def pasta_do_projeto(arquivo_projeto: str) -> Optional[str]:
    """A pasta portátil de um projeto: a pasta do arquivo, se há `feixe/pacote.json` ao lado; senão None."""
    if not arquivo_projeto:
        return None
    pasta = os.path.dirname(os.path.abspath(arquivo_projeto))
    return pasta if os.path.isfile(caminhos(pasta).json) else None


# O nome da pasta: `<Atividade> - Offline - AAAA-MM-DD`; enviada, `<Atividade> - Sincronizado - AAAA-MM-DD`.
OFFLINE_NO_NOME = "Offline"
SINCRONIZADO_NO_NOME = "Sincronizado"
_INVALIDOS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def limpar_nome(nome: str) -> str:
    """Um nome que vale como pasta no Windows: os caracteres proibidos (`<>:"/\\|?*`) viram espaço, espaços repetidos
    viram um só, e saem os espaços e pontos das pontas."""
    return re.sub(r"\s+", " ", _INVALIDOS.sub(" ", nome or "")).strip(" .")


def titulo_pasta(atividades: Iterable[str], projeto: str) -> str:
    """O começo do nome da pasta: a atividade, quando é uma só; com mais de uma (ou nenhuma), o nome do projeto QGIS
    (`projeto`: o arquivo ou o nome)."""
    distintas = []
    for a in atividades or []:
        a = limpar_nome(a)
        if a and a not in distintas:
            distintas.append(a)
    if len(distintas) == 1:
        return distintas[0]
    return limpar_nome(os.path.splitext(os.path.basename(projeto or ""))[0]) or "Projeto"


def _livre(pai: str, base: str) -> str:
    """`base`, ou `base (2)`, `base (3)`... o primeiro nome que ainda não existe em `pai`."""
    nome, i = base, 2
    while os.path.lexists(os.path.join(pai, nome)):
        nome, i = f"{base} ({i})", i + 1
    return os.path.join(os.path.abspath(pai), nome)


def nome_pasta(destino: str, projeto: str, data: Optional[dt.date] = None,
               atividades: Optional[Iterable[str]] = None) -> str:  # fmt: skip
    """O caminho de uma pasta nova `<Atividade> - Offline - AAAA-MM-DD` em `destino` (data local), com ` (2)`,
    ` (3)`... se já existir. Mais de uma atividade (ou nenhuma): o nome do projeto no lugar dela (`titulo_pasta`)."""
    dia = (data or dt.date.today()).strftime("%Y-%m-%d")
    return _livre(destino, f"{titulo_pasta(atividades or [], projeto)} - {OFFLINE_NO_NOME} - {dia}")


# Arquivos que o sistema põe sozinho numa pasta: não contam como arquivo alterado nela.
ARQUIVOS_DO_SISTEMA = frozenset({".ds_store", "thumbs.db", "desktop.ini"})


def pasta_final(escolhida: str, projeto: str, data: Optional[dt.date] = None,
                atividades: Optional[Iterable[str]] = None) -> str:  # fmt: skip
    """Onde o trabalho fica, para o local que a pessoa escolheu: sempre uma pasta nova `<Atividade> - Offline -
    AAAA-MM-DD` dentro dele (`nome_pasta`), mesmo vazio, para o nome dizer o que é a pasta. O local que ainda não
    existe é criado junto."""
    return nome_pasta(os.path.abspath(escolhida), projeto, data, atividades)


def agora_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


# --- o fim do envio: o nome da pasta enviada e os arquivos alterados nela -------------------------------------------
_OFFLINE = re.compile(r"^(?P<base>.+) - Offline - \d{4}-\d{2}-\d{2}(?: \(\d+\))?$")
_SINCRONIZADO = re.compile(r" - Sincronizado - \d{4}-\d{2}-\d{2}(?: \(\d+\))?$")
# O padrão de antes (`<Projeto>-levado-AAAA-MM-DD[-N]` → `<Projeto>-sincronizado-AAAA-MM-DD[-N]`), para as pastas
# feitas com ele.
_LEVADO = re.compile(r"^(?P<base>.+)-levado-\d{4}-\d{2}-\d{2}(?:-\d+)?$")
_SINCRONIZADO_ANTIGO = re.compile(r"-sincronizado-\d{4}-\d{2}-\d{2}(?:-\d+)?$")


def raiz(pasta: str) -> bool:
    """True se `pasta` é a raiz de uma unidade ou de um volume (a pessoa escolheu o pendrive vazio inteiro): ela não
    pode ser renomeada nem ir para a Lixeira."""
    pasta = os.path.abspath(pasta)
    return os.path.dirname(pasta) == pasta or os.path.ismount(pasta)


def data_local(iso: Optional[str]) -> dt.date:
    """A data (no horário deste computador) de uma hora ISO; hoje, se não houver."""
    if iso:
        try:
            d = dt.datetime.fromisoformat(iso)
            return (d.astimezone() if d.tzinfo is not None else d).date()
        except ValueError:
            pass
    return dt.date.today()


def nome_sincronizado(pasta: str, data: dt.date) -> str:
    """O caminho novo da pasta enviada, com a data do envio: `<Atividade> - Offline - AAAA-MM-DD[ (N)]` vira
    `<Atividade> - Sincronizado - AAAA-MM-DD`; o padrão antigo `<Projeto>-levado-AAAA-MM-DD[-N]` vira
    `<Projeto>-sincronizado-AAAA-MM-DD`; qualquer outro nome ganha ` - Sincronizado - AAAA-MM-DD` no fim. Se o nome já
    existe, ` (2)`, ` (3)`... (`-2`, `-3`... no padrão antigo). Pasta que já está sincronizada (ou raiz de unidade)
    fica como está."""
    pasta = os.path.abspath(pasta)
    if raiz(pasta):
        return pasta
    pai, nome = os.path.split(pasta)
    if _SINCRONIZADO.search(nome) or _SINCRONIZADO_ANTIGO.search(nome):
        return pasta
    dia = data.strftime("%Y-%m-%d")
    antigo = _LEVADO.match(nome)
    if antigo:
        base = f"{antigo.group('base')}-sincronizado-{dia}"
        novo, i = base, 2
        while os.path.lexists(os.path.join(pai, novo)):
            novo, i = f"{base}-{i}", i + 1
        return os.path.join(pai, novo)
    m = _OFFLINE.match(nome)
    return _livre(pai, f"{m.group('base') if m else nome} - {SINCRONIZADO_NO_NOME} - {dia}")


# Arquivos que o QGIS, o GDAL ou o sistema criam sozinhos ao lado dos dados: não contam como arquivo novo.
_SUFIXOS_AUTOMATICOS = ("-wal", "-shm", "-journal", ".aux.xml", "~", ".lock")
TOLERANCIA_MTIME = 2.0  # segundos: o FAT32 do pendrive guarda a hora de 2 em 2 segundos


def _arquivos_da_pasta(pasta: str):
    """(relativo com "/", caminho) de cada arquivo da pasta, fora a subpasta `feixe/`."""
    for raiz_, pastas_, nomes in os.walk(pasta):
        if os.path.normcase(os.path.abspath(raiz_)) == os.path.normcase(os.path.abspath(pasta)):
            pastas_[:] = [p for p in pastas_ if p.casefold() != PASTA_FEIXE]
        for n in nomes:
            caminho = os.path.join(raiz_, n)
            yield relativo(caminho, pasta), caminho


def retrato_arquivos(pasta: str, destinos: Iterable[str]) -> Dict[str, list]:
    """{relativo: [tamanho, mtime]} dos arquivos copiados para a pasta ao levar (`destinos`, relativos com "/"; uma
    pasta de dados, como o `.gdb`, entra arquivo por arquivo), com o conteúdo resumido no fim para GeoPackage/SQLite
    (`impressao_sqlite`). Vai para o `pacote.json` (`arquivos`), para o fim do envio saber se algum deles foi
    alterado na pasta."""
    saida: Dict[str, list] = {}
    for rel in destinos:
        caminho = os.path.join(pasta, *rel.split("/"))
        itens = [(rel, caminho)]
        if os.path.isdir(caminho):
            itens = [(relativo(os.path.join(r, n), pasta), os.path.join(r, n)) for r, _p, ns in os.walk(caminho)
                     for n in ns]  # fmt: skip
        for r, c in itens:
            with contextlib.suppress(OSError):
                st = os.stat(c)
                saida[r] = [int(st.st_size), round(st.st_mtime, 3)]
                conteudo = impressao_sqlite(c)
                if conteudo is not None:
                    saida[r].append(conteudo)
    return saida


_SQLITE = (".gpkg", ".sqlite", ".db")


def impressao_sqlite(caminho: str) -> Optional[str]:
    """O conteúdo de um GeoPackage/SQLite resumido (tabelas, linhas e o `last_change` do GeoPackage), ou None se não é
    um nem abre. Abrir no QGIS muda a hora e o `-wal` desses arquivos sem mudar dado: para eles vale o conteúdo."""
    if not caminho.lower().endswith(_SQLITE):
        return None
    try:
        conn = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error:
        return None
    try:
        tabelas = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
            "AND name NOT LIKE 'rtree_%' AND name NOT IN ('gpkg_ogr_contents') ORDER BY name")]  # fmt: skip
        partes = []
        for t in tabelas:
            n = conn.execute(f'SELECT count(*) FROM "{t.replace(chr(34), chr(34) * 2)}"').fetchone()[0]
            partes.append(f"{t}={n}")
        if "gpkg_contents" in tabelas:
            partes += [f"{t}@{lc}" for t, lc in conn.execute(
                "SELECT table_name, last_change FROM gpkg_contents ORDER BY table_name")]  # fmt: skip
        return "|".join(partes)
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _ignorado(rel: str, dados: Dict[str, Any]) -> bool:
    nome = rel.rsplit("/", 1)[-1]
    copia = str(dados.get("arquivo") or "")
    if copia and rel.casefold() in (copia.casefold(), copia.casefold() + "~"):
        return True  # a cópia do projeto (e o backup que o QGIS grava ao lado)
    if os.path.splitext(nome)[1].lower() in (".qgz", ".qgs", ".qgd") and "/" not in rel:
        return True  # projetos na raiz da pasta: a cópia, com outro nome ou caixa
    return nome.casefold() in ARQUIVOS_DO_SISTEMA or nome.lower().endswith(_SUFIXOS_AUTOMATICOS)


def arquivos_alterados(pasta: str, dados: Dict[str, Any]) -> List[str]:
    """Os arquivos da pasta (relativos, com "/", em ordem) que foram alterados ou criados depois de levar: essa edição
    só existe na pasta. Não contam a cópia do projeto, a subpasta `feixe/` nem os arquivos que o QGIS e o sistema
    criam sozinhos. Com o retrato do levar (`arquivos` no `pacote.json`): tamanho ou hora diferente, ou arquivo que
    não estava nele. Pasta sem o retrato (feita antes dele): hora posterior ao `criado_em` do pacote (a cópia ao
    levar guarda a hora do original; só os GeoPackage têm a hora da cópia, que vem antes do `criado_em`). Um `-wal`
    com conteúdo conta como alteração do arquivo dele."""
    retrato = dados.get("arquivos")
    criado = None
    if not isinstance(retrato, dict):
        retrato = None
        with contextlib.suppress(TypeError, ValueError):
            c = dt.datetime.fromisoformat(str(dados.get("criado_em")))
            criado = (c if c.tzinfo is not None else c.astimezone()).timestamp()
    saida = set()
    for rel, caminho in _arquivos_da_pasta(pasta):
        try:
            st = os.stat(caminho)
        except OSError:
            continue
        if rel.endswith("-wal"):
            dono = (retrato or {}).get(rel[:-4])
            com_conteudo = isinstance(dono, list) and len(dono) > 2  # o conteúdo do dono já inclui o -wal
            if st.st_size > 0 and not com_conteudo and not _ignorado(rel[:-4], dados):
                saida.add(rel[:-4])
            continue
        if _ignorado(rel, dados):
            continue
        if retrato is not None:
            antes = retrato.get(rel)
            if not antes:
                saida.add(rel)
                continue
            if len(antes) > 2:
                agora = impressao_sqlite(caminho)
                if agora is not None:
                    if agora != antes[2]:
                        saida.add(rel)
                    continue
            try:
                tamanho, mtime = int(antes[0]), float(antes[1])
            except (TypeError, ValueError, IndexError):
                saida.add(rel)
                continue
            if st.st_size != tamanho or abs(st.st_mtime - mtime) > TOLERANCIA_MTIME:
                saida.add(rel)
        elif criado is None or st.st_mtime > criado + TOLERANCIA_MTIME:
            saida.add(rel)
    return sorted(saida)


def vai_para_lixeira(pasta: str, alterados: Iterable[str]) -> bool:
    """A pasta enviada vai para a Lixeira? Só sem arquivos alterados nela (senão a edição deles se perderia) e se não
    for a raiz de uma unidade."""
    return not list(alterados) and not raiz(pasta)


# --- pacote.json ----------------------------------------------------------------------------------------------------
def novo(conta: str, ambiente: str, versao_feixe: str, versao_esquema: int, projeto_origem: str, arquivo: str,
         maquina_origem: str, extra: Optional[Dict[str, Any]] = None,
         uuid: Optional[str] = None) -> Dict[str, Any]:  # fmt: skip
    """O conteúdo de um `pacote.json` novo, em estado `offline`. `arquivo`: o nome da cópia do projeto na pasta."""
    dados = dict(extra or {})
    dados.update(
        formato=FORMATO, uuid=uuid or str(uuidmod.uuid4()), conta=conta, ambiente=ambiente, versao_feixe=versao_feixe,
        versao_esquema=int(versao_esquema), criado_em=agora_iso(), projeto_origem=projeto_origem, arquivo=arquivo,
        maquina_origem=maquina_origem, estado=OFFLINE, devolvido_em=None,
    )  # fmt: skip
    return dados


def gravar(pasta: str, dados: Dict[str, Any]) -> str:
    """Grava o `pacote.json` da pasta (por arquivo temporário: nunca fica pela metade)."""
    c = caminhos(pasta)
    os.makedirs(c.feixe, exist_ok=True)
    tmp = c.json + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    os.replace(tmp, c.json)
    return c.json


def ler(pasta: str) -> Dict[str, Any]:
    c = caminhos(pasta)
    try:
        with open(c.json, encoding="utf-8") as f:
            dados = json.load(f)
    except OSError as e:
        raise PacoteInvalido("o arquivo de controle não abriu", f"{c.json}: {e}") from e
    except ValueError as e:
        raise PacoteInvalido("o arquivo de controle está danificado. Copie a pasta inteira de novo",
                             f"{c.json}: {e}") from e  # fmt: skip
    if not isinstance(dados, dict) or not dados.get("uuid"):
        raise PacoteInvalido('ela não foi criada pelo "Modo Offline"', f"{c.json} sem uuid")
    return dados


def marcar(pasta: str, **campos) -> Dict[str, Any]:
    """Muda campos do `pacote.json` (ex.: `estado=DEVOLVIDO, devolvido_em=...`) e devolve o conteúdo novo."""
    dados = ler(pasta)
    dados.update(campos)
    gravar(pasta, dados)
    return dados


# --- workspace da pasta ---------------------------------------------------------------------------------------------
def _url_ro(caminho: str) -> str:
    return "file:" + urllib.request.pathname2url(os.path.abspath(caminho)) + "?mode=ro"


def meta_workspace(caminho: str) -> Dict[str, str]:
    """O `meta` de um workspace (só leitura), ou {} se ele não existe ou não é workspace."""
    if not os.path.isfile(caminho):
        return {}
    try:
        conn = sqlite3.connect(_url_ro(caminho), uri=True, timeout=10)
        try:
            return {r[0]: r[1] for r in conn.execute("SELECT chave, valor FROM meta")}
        finally:
            conn.close()
    except sqlite3.Error:
        return {}


def versao_workspace(caminho: str) -> Optional[int]:
    v = meta_workspace(caminho).get("versao_esquema")
    try:
        return int(v) if v is not None else None
    except ValueError:
        return None


def copiar_workspace(origem: sqlite3.Connection, destino: str, meta: Dict[str, str]) -> int:
    """Copia o workspace aberto (`origem`, a conexão do plugin; quem chama segura a trava do workspace) para
    `destino` pela API de backup do sqlite3, de uma vez (um retrato só, com o que está no WAL). A cópia fica em modo
    de diário comum (`journal_mode=DELETE`: um arquivo só, que aguenta pendrive), com `meta` gravado. A outbox vai
    como está: cada item tem a sua chave, e o envio repetido não é aplicado de novo. Devolve quantos itens a outbox
    tem."""
    parcial = destino + ".parcial"
    for sufixo in ("", "-journal", "-wal", "-shm"):
        with contextlib.suppress(OSError):
            os.remove(parcial + sufixo)
    try:
        dst = sqlite3.connect(parcial)
        try:
            origem.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")
            dst.executemany("INSERT OR REPLACE INTO meta (chave, valor) VALUES (?, ?)", list(meta.items()))
            dst.commit()
            pendentes = dst.execute("SELECT count(*) FROM outbox").fetchone()[0]
        finally:
            dst.close()
        os.replace(parcial, destino)
    except BaseException:
        for sufixo in ("", "-journal", "-wal", "-shm"):
            with contextlib.suppress(OSError):
                os.remove(parcial + sufixo)
        raise
    return int(pendentes)


# --- validar ao abrir -----------------------------------------------------------------------------------------------
def quando(iso: Optional[str]) -> str:
    if not iso:
        return ""
    try:
        d = dt.datetime.fromisoformat(iso)
    except ValueError:
        return ""
    if d.tzinfo is not None:
        d = d.astimezone()
    return f" em {d.strftime('%d/%m/%Y')} às {d.strftime('%H:%M')}"


def validar(dados: Dict[str, Any], ambiente: str, meta_ws: Dict[str, str], versao_suportada: int,
            migracoes: Iterable[int]) -> Tuple[str, str]:  # fmt: skip
    """(resultado, mensagem para a pessoa) ao abrir uma pasta: `OK` (mensagem vazia), `JA_DEVOLVIDO` (o projeto abre
    ligado ao banco) ou `RECUSADO`. `meta_ws`: o `meta` do workspace da pasta (`meta_workspace`); `migracoes`: as
    versões de esquema que este Feixe sabe migrar (`esquema.MIGRACOES`). Recusa em vez de recriar: o workspace da pasta
    nunca é refeito sem o banco."""
    versao_feixe = str(dados.get("versao_feixe") or "?")
    atualize = (f'Atualize o Feixe para a versão {versao_feixe} (botão "Atualizar o Feixe" na barra) para abrir esta '
                "pasta.")  # fmt: skip
    if int(dados.get("formato") or 0) > FORMATO:
        return RECUSADO, atualize
    if dados.get("ambiente") != ambiente:
        return RECUSADO, (
            f"Esta pasta é de outra versão do Feixe ({nome_ambiente(dados.get('ambiente'))}). Abra num computador com "
            f"o Feixe de {nome_ambiente(dados.get('ambiente'))}."
        )
    estado = dados.get("estado") or OFFLINE
    if estado == DEVOLVIDO:
        return JA_DEVOLVIDO, (
            f"Este trabalho já foi enviado{quando(dados.get('devolvido_em'))}. O que você editar aqui agora vai direto "
            "para a base."
        )
    if estado not in (OFFLINE, DEVOLVENDO):
        return RECUSADO, atualize
    conta = dados.get("conta")
    if not conta:
        return RECUSADO, "Esta pasta está danificada. Copie-a de novo do computador onde foi criada."
    if not meta_ws:
        return RECUSADO, "Faltam as cargas nesta pasta. Copie a pasta inteira de novo, do computador onde foi criada."
    if meta_ws.get("ambiente") != dados.get("ambiente") or meta_ws.get("usuario") != conta:
        return RECUSADO, "Esta pasta tem arquivos de outro trabalho. Copie a pasta de novo, sem misturar com outra."
    try:
        versao = int(meta_ws.get("versao_esquema") or 0)
    except ValueError:
        versao = 0
    if versao > versao_suportada:
        return RECUSADO, atualize
    if versao < versao_suportada:
        faltam = [v for v in range(versao, versao_suportada) if v not in set(migracoes)]
        if faltam:
            # Este Feixe só abriria a pasta refazendo as cargas pela base, o que apagaria o trabalho levado.
            return RECUSADO, (
                f"Esta pasta foi criada com o Feixe {versao_feixe}. Abra num computador com essa versão e envie de lá."
            )
    return OK, ""


_AMBIENTES = {"dev": "desenvolvimento", "hml": "homologação", "homologacao": "homologação", "prod": "produção",
              "producao": "produção"}  # fmt: skip


def nome_ambiente(ambiente: Optional[str]) -> str:
    """O nome do ambiente para a tela ("homologação"), sem o identificador técnico."""
    return _AMBIENTES.get((ambiente or "").strip().lower(), ambiente or "outro ambiente")
