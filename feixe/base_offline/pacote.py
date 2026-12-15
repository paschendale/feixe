"""O GeoPackage do pacote: as camadas copiadas (escritas pelo QGIS) e as tabelas do Feixe, lidas e escritas aqui pelo
sqlite3.

Tabelas do Feixe dentro do pacote (o QGIS não as mostra: não estão no `gpkg_contents`):

- `feixe_pacote`: chave e valor (ambiente, conta, projeto, área, folhas, quando levou);
- `feixe_camada`: uma linha por camada levada, com a fonte original, a tabela no banco, a chave, as colunas
  comparadas e a conexão (sem senha);
- `feixe_retrato`: por feição copiada, o `fid` no pacote, a chave de origem e os dois hashes (`diferencas`);
- `feixe_escolha`: a escolha da pessoa num conflito ou numa recusa (`minha`, `outra`, `descartar`), que sobrevive
  ao "Agora não".

As linhas das camadas só são lidas aqui; quem escreve nelas é o QGIS (cópia e edição). Puro Python.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import sqlite3
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from ..sync.geometria import wkb_do_blob
from . import valores
from .diferencas import Retratada

_DDL = [
    "CREATE TABLE IF NOT EXISTS feixe_pacote (chave TEXT PRIMARY KEY, valor TEXT)",
    "CREATE TABLE IF NOT EXISTS feixe_camada (layer_id TEXT PRIMARY KEY, dados TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS feixe_retrato (tabela TEXT NOT NULL, fid INTEGER NOT NULL, chave TEXT NOT NULL, "
    "hash_pacote TEXT NOT NULL, hash_banco TEXT NOT NULL, PRIMARY KEY (tabela, fid))",
    "CREATE TABLE IF NOT EXISTS feixe_escolha (tabela TEXT NOT NULL, fid INTEGER NOT NULL, escolha TEXT NOT NULL, "
    "PRIMARY KEY (tabela, fid))",
]


@dataclass
class CamadaPacote:
    """Uma camada do projeto que foi para o pacote."""

    layer_id: str
    nome: str
    tabela: str  # nome da camada dentro do GeoPackage
    provider: str  # da fonte original (postgres)
    fonte: str  # a fonte original, como o QGIS a guarda (sem senha quando há authcfg)
    editavel: bool  # só leitura: copiada com o filtro, nunca volta
    esquema: str = ""
    tabela_banco: str = ""
    chave: str = ""  # coluna da chave primária no banco
    coluna_geom: str = ""
    colunas: List[str] = field(default_factory=list)  # comparadas e devolvidas, na ordem do hash
    conexao: Dict[str, Any] = field(default_factory=dict)  # host, porta, banco, usuário, authcfg, service, sslmode
    somente_leitura: bool = False  # a camada já era só leitura no projeto: continua assim na volta

    @property
    def nome_banco(self) -> str:
        return f"{self.esquema}.{self.tabela_banco}"

    def para_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def de_json(cls, texto: str) -> CamadaPacote:
        d = json.loads(texto)
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@contextlib.contextmanager
def abrir(gpkg: str, escrita: bool = False) -> Iterator[sqlite3.Connection]:
    """Conexão curta ao pacote (o QGIS também o tem aberto pelo OGR)."""
    uri = f"file:{gpkg}?mode={'rw' if escrita else 'ro'}"
    conn = sqlite3.connect(uri, uri=True, timeout=30)
    try:
        conn.row_factory = sqlite3.Row
        yield conn
        if escrita:
            conn.commit()
    finally:
        conn.close()


def preparar(gpkg: str, info: Dict[str, Any]) -> None:
    """Cria as tabelas do Feixe no pacote recém-criado e grava o que é dele."""
    with abrir(gpkg, escrita=True) as conn:
        for ddl in _DDL:
            conn.execute(ddl)
        info = dict(info, levado_em=info.get("levado_em") or dt.datetime.now(dt.timezone.utc).isoformat())
        conn.executemany(
            "INSERT OR REPLACE INTO feixe_pacote (chave, valor) VALUES (?, ?)",
            [(k, json.dumps(v, ensure_ascii=False)) for k, v in info.items()],
        )


def info(gpkg: str) -> Dict[str, Any]:
    with abrir(gpkg) as conn:
        return {r["chave"]: json.loads(r["valor"]) for r in conn.execute("SELECT chave, valor FROM feixe_pacote")}


def gravar_camada(gpkg: str, camada: CamadaPacote) -> None:
    with abrir(gpkg, escrita=True) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO feixe_camada (layer_id, dados) VALUES (?, ?)", (camada.layer_id, camada.para_json())
        )


def camadas(gpkg: str) -> List[CamadaPacote]:
    with abrir(gpkg) as conn:
        return [CamadaPacote.de_json(r["dados"]) for r in conn.execute("SELECT dados FROM feixe_camada ORDER BY rowid")]


# --- linhas das camadas ---------------------------------------------------------------------------------------------
def _ident(nome: str) -> str:
    return '"' + nome.replace('"', '""') + '"'


def estrutura(conn: sqlite3.Connection, tabela: str) -> Tuple[str, Optional[str], List[str]]:
    """(coluna fid, coluna da geometria ou None, demais colunas na ordem da tabela)."""
    cols = list(conn.execute(f"PRAGMA table_info({_ident(tabela)})"))
    fid = next((c["name"] for c in cols if c["pk"]), "fid")
    g = conn.execute(
        "SELECT column_name FROM gpkg_geometry_columns WHERE lower(table_name) = lower(?)", (tabela,)
    ).fetchone()
    geom = g["column_name"] if g else None
    outras = [c["name"] for c in cols if c["name"] not in (fid, geom)]
    return fid, geom, outras


def _wkb(blob: Any) -> Optional[bytes]:
    if blob is None:
        return None
    b = bytes(blob)
    if b[:2] != b"GP" or b[3] & 0b00010000:  # vazia
        return None
    return wkb_do_blob(b)


def linhas(
    gpkg: str, camada: CamadaPacote, fids: Optional[Iterable[int]] = None
) -> Iterator[Tuple[int, Dict, Optional[bytes]]]:
    """(fid, {coluna: valor} das colunas da camada, WKB) de cada linha do pacote, ou só das `fids` dadas."""
    with abrir(gpkg) as conn:
        fid, geom, outras = estrutura(conn, camada.tabela)
        cols = [c for c in camada.colunas if c in outras]
        sel = ", ".join([_ident(fid)] + [_ident(c) for c in cols] + ([_ident(geom)] if geom else []))
        sql = f"SELECT {sel} FROM {_ident(camada.tabela)}"
        lista = None if fids is None else sorted({int(f) for f in fids})
        lotes: Sequence = [None] if lista is None else [lista[i : i + 500] for i in range(0, len(lista), 500)]
        for lote in lotes:
            if lote is None:
                cur = conn.execute(sql)
            elif not lote:
                continue
            else:
                cur = conn.execute(f"{sql} WHERE {_ident(fid)} IN ({','.join('?' * len(lote))})", lote)
            for r in cur:
                vals = {c: r[c] for c in cols}
                yield int(r[fid]), vals, _wkb(r[geom]) if geom else None


def hash_pacote(camada: CamadaPacote, vals: Dict, wkb: Optional[bytes]) -> str:
    return valores.hash_linha([vals.get(c) for c in camada.colunas], wkb)


def hashes(gpkg: str, camada: CamadaPacote) -> Dict[int, str]:
    """fid -> hash atual de cada linha do pacote."""
    return {fid: hash_pacote(camada, vals, wkb) for fid, vals, wkb in linhas(gpkg, camada)}


def chaves(gpkg: str, camada: CamadaPacote) -> Dict[int, Optional[str]]:
    """fid -> chave de origem como ficou no pacote (logo depois da cópia, a do banco)."""
    return {fid: valores.chave_texto(vals.get(camada.chave)) for fid, vals, _ in linhas(gpkg, camada)}


# --- retrato e escolhas ---------------------------------------------------------------------------------------------
def gravar_retrato(gpkg: str, tabela: str, itens: Iterable[Tuple[int, str, str, str]]) -> None:
    """(fid, chave, hash do pacote, hash do banco) de cada feição copiada."""
    with abrir(gpkg, escrita=True) as conn:
        conn.execute("DELETE FROM feixe_retrato WHERE tabela = ?", (tabela,))
        conn.executemany(
            "INSERT INTO feixe_retrato (tabela, fid, chave, hash_pacote, hash_banco) VALUES (?, ?, ?, ?, ?)",
            [(tabela, fid, chave, hp, hb) for fid, chave, hp, hb in itens],
        )


def retrato(gpkg: str, tabela: str) -> Dict[int, Retratada]:
    with abrir(gpkg) as conn:
        return {
            int(r["fid"]): Retratada(r["chave"], r["hash_pacote"], r["hash_banco"])
            for r in conn.execute(
                "SELECT fid, chave, hash_pacote, hash_banco FROM feixe_retrato WHERE tabela = ?", (tabela,)
            )  # fmt: skip
        }


def escolhas(gpkg: str, tabela: str) -> Dict[int, str]:
    with abrir(gpkg) as conn:
        return {
            int(r["fid"]): r["escolha"]
            for r in conn.execute("SELECT fid, escolha FROM feixe_escolha WHERE tabela = ?", (tabela,))
        }


def escolher(gpkg: str, tabela: str, fid: int, escolha: Optional[str]) -> None:
    with abrir(gpkg, escrita=True) as conn:
        if escolha is None:
            conn.execute("DELETE FROM feixe_escolha WHERE tabela = ? AND fid = ?", (tabela, fid))
        else:
            conn.execute(
                "INSERT OR REPLACE INTO feixe_escolha (tabela, fid, escolha) VALUES (?, ?, ?)", (tabela, fid, escolha)
            )


def limpar_escolhas(gpkg: str, tabela: str) -> None:
    """Depois de gravar: as escolhas já foram usadas (o retrato novo não tem mais conflito)."""
    with abrir(gpkg, escrita=True) as conn:
        conn.execute("DELETE FROM feixe_escolha WHERE tabela = ?", (tabela,))


def marcar_info(gpkg: str, chave: str, valor: Any) -> None:
    with abrir(gpkg, escrita=True) as conn:
        conn.execute("INSERT OR REPLACE INTO feixe_pacote (chave, valor) VALUES (?, ?)",
                     (chave, json.dumps(valor, ensure_ascii=False)))  # fmt: skip
