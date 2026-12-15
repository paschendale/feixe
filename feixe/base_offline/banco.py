"""O lado do banco: ler as linhas do retrato e o ensaio/gravação do Devolver, pelo psycopg2, com o login da pessoa.

**Ensaio e gravação são o mesmo caminho.** Tudo numa transação por banco, com um `SAVEPOINT` por feição: a recusa de
um gatilho (as regras de edição do SGBC, como "não pode excluir esse dado... localidade validada no BNGB") desfaz só
aquela feição e é anotada (camada, feição, operação, mensagem e HINT do banco); as outras seguem. No fim, o ensaio
desfaz tudo; a gravação só confirma sem nenhuma recusa, e senão também desfaz: nada fica pela metade.

Na gravação, as linhas que a pessoa mexeu são lidas com `FOR UPDATE` e conferidas de novo com o retrato: se alguém
mudou uma delas depois do ensaio, nada é gravado e o Devolver mostra o conflito novo.

Feição nova que já está no banco, igual (mesma geometria, `ST_Equals`, e os mesmos valores nas colunas que ela traz),
não vai de novo: é o reenvio de uma devolução que caiu depois do commit, ou a cópia velha de uma pasta. Fica com a
chave da que já está lá (`Resultado.novas_chaves`) e é contada em `Resultado.ja_no_banco`. Só para camadas com
geometria: sem ela, atributos iguais não bastam para dizer que é a mesma feição.

`antes_do_commit(cur, resultado)`: chamado na gravação logo antes do commit, na mesma transação (a marca de devolvido no
`sync_log`, quando o banco da base é o do Feixe). Se levantar exceção, nada é gravado e ela sobe.

INSERT leva só as colunas preenchidas (o banco preenche o resto: a chave serial, `id_usuario`, `dt_atualizacao`, pelos
defaults e gatilhos); UPDATE leva só as colunas que diferem da linha atual do banco. Cada valor vai com o tipo da
coluna (`%s::tipo`), porque o GeoPackage guarda data como texto e booleano como inteiro.

psycopg2 importado na hora do uso (o CI roda sem ele).
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from . import valores
from .diferencas import APAGAR, ATUALIZAR, INSERIR, REINSERIR, Operacao, Retratada
from .pacote import CamadaPacote

Linha = Tuple[Dict[str, Any], Optional[bytes]]  # ({coluna: valor}, WKB)


def _ident(nome: str) -> str:
    return '"' + nome.replace('"', '""') + '"'


def _tabela(camada: CamadaPacote) -> str:
    return f"{_ident(camada.esquema)}.{_ident(camada.tabela_banco)}"


def conectar(params: Mapping[str, Any], timeout: int = 10):
    """`params`: host, port, dbname, user, password, sslmode, service (os vazios ficam de fora)."""
    import psycopg2

    kw = {k: v for k, v in params.items() if v not in (None, "")}
    kw.setdefault("connect_timeout", timeout)
    kw.setdefault("application_name", "feixe-base-offline")
    return psycopg2.connect(**kw)


_SO_SENHA = ("password authentication failed", "no password supplied", "autenticação do tipo senha falhou",
             "nenhuma senha")  # fmt: skip


def alcancavel(params: Mapping[str, Any], timeout: int = 3) -> bool:
    """O banco responde? Recusar a senha (ou pedir uma) também é responder: a senha é perguntada no Devolver."""
    try:
        conn = conectar(params, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        texto = str(e).lower()
        return any(t in texto for t in _SO_SENHA)
    with contextlib.suppress(Exception):
        conn.close()
    return True


@dataclass
class Tipos:
    colunas: Dict[str, str]  # coluna -> format_type
    srid: int


def tipos(cur, camada: CamadaPacote) -> Tipos:
    cur.execute(
        "SELECT a.attname, format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
        "WHERE a.attrelid = (quote_ident(%s) || '.' || quote_ident(%s))::regclass AND a.attnum > 0 "
        "AND NOT a.attisdropped",
        (camada.esquema, camada.tabela_banco),
    )
    cols = dict(cur.fetchall())
    srid = 0
    if camada.coluna_geom:
        # O SRID vem do tipo da coluna (`geometry(MultiLineString,4674)`), sem consultar o `geometry_columns`, que é
        # lento num banco com muitas tabelas. Coluna sem SRID no tipo (restrição antiga): o `Find_SRID` de sempre.
        srid = srid_do_tipo(cols.get(camada.coluna_geom))
        if not srid:
            cur.execute("SELECT Find_SRID(%s, %s, %s)", (camada.esquema, camada.tabela_banco, camada.coluna_geom))
            srid = int(cur.fetchone()[0] or 0)
    return Tipos(cols, srid)


_SRID_DO_TIPO = re.compile(r"^(?:geometry|geography)\([^,()]+,\s*(\d+)\)$", re.IGNORECASE)


def srid_do_tipo(tipo: Optional[str]) -> int:
    """O SRID escrito no tipo da coluna (`format_type`), ou 0."""
    m = _SRID_DO_TIPO.match((tipo or "").strip())
    return int(m.group(1)) if m else 0


def tipo_chave(cur, camada: CamadaPacote) -> Optional[str]:
    """O tipo da coluna da chave no banco (`format_type`), ou None se ela não está lá."""
    cur.execute(
        "SELECT format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
        "WHERE a.attrelid = (quote_ident(%s) || '.' || quote_ident(%s))::regclass AND a.attname = %s "
        "AND a.attnum > 0 AND NOT a.attisdropped",
        (camada.esquema, camada.tabela_banco, camada.chave),
    )
    r = cur.fetchone()
    return r[0] if r else None


def _onde_chave(camada: CamadaPacote, tipo: Optional[str], varias: bool) -> str:
    """O filtro pela chave (com `%s` para uma chave ou, `varias`, para a lista delas, em texto). Com o tipo da coluna,
    a chave do retrato é convertida para ele e o índice da chave primária é usado; comparar a coluna convertida para
    texto lia a tabela inteira a cada consulta (e, com a lista, comparava cada linha com cada chave)."""
    col = _ident(camada.chave)
    if tipo:
        return f"{col} = ANY(%s::{tipo}[])" if varias else f"{col} = %s::{tipo}"
    return f"{col}::text = ANY(%s)" if varias else f"{col}::text = %s"


def ler(cur, camada: CamadaPacote, chaves: Iterable[str], travar: bool = False,
        tipo: Optional[str] = None) -> Dict[str, Linha]:  # fmt: skip
    """chave -> linha atual no banco, das chaves dadas que ainda existem. `tipo`: o da coluna da chave
    (`tipo_chave`), se já se sabe."""
    lista = sorted({c for c in chaves if c is not None})
    if not lista:
        return {}
    cols = list(camada.colunas)
    sel = ", ".join([f"{_ident(camada.chave)}::text"] + [_ident(c) for c in cols])
    if camada.coluna_geom:
        sel += f", ST_AsBinary({_ident(camada.coluna_geom)})"
    onde = _onde_chave(camada, tipo or tipo_chave(cur, camada), varias=True)
    saida: Dict[str, Linha] = {}
    for i in range(0, len(lista), 2000):
        lote = lista[i : i + 2000]
        cur.execute(
            f"SELECT {sel} FROM {_tabela(camada)} WHERE {onde}" + (" FOR UPDATE" if travar else ""),
            (lote,),
        )
        for r in cur.fetchall():
            vals = dict(zip(cols, r[1 : 1 + len(cols)]))
            wkb = bytes(r[1 + len(cols)]) if camada.coluna_geom and r[1 + len(cols)] is not None else None
            saida[r[0]] = (vals, wkb)
    return saida


def hash_banco(camada: CamadaPacote, linha: Linha) -> str:
    vals, wkb = linha
    return valores.hash_linha([vals.get(c) for c in camada.colunas], wkb)


def hashes(cur, camada: CamadaPacote, chaves: Iterable[str]) -> Dict[str, str]:
    return {k: hash_banco(camada, linha) for k, linha in ler(cur, camada, chaves).items()}


# --- devolver -------------------------------------------------------------------------------------------------------
@dataclass
class Plano:
    """O que vai de uma camada: as operações e as linhas do pacote que elas usam."""

    camada: CamadaPacote
    operacoes: List[Operacao]
    retrato: Mapping[int, Retratada]
    pacote: Mapping[int, Linha]  # fid -> linha no pacote, das operações que não são apagar
    conflitos: Iterable[int] = ()  # fids de conflito com escolha "minha": gravam sem conferir de novo


@dataclass
class Recusa:
    tabela: str  # camada no pacote
    fid: int
    chave: Optional[str]
    operacao: str
    mensagem: str
    dica: str = ""


@dataclass
class Resultado:
    gravado: bool = False
    aplicadas: Dict[str, Dict[str, int]] = field(default_factory=dict)  # tabela -> {operacao: n}
    recusas: List[Recusa] = field(default_factory=list)
    mudaram: List[Tuple[str, int]] = field(default_factory=list)  # (tabela, fid): conflito novo na gravação
    novas_chaves: Dict[Tuple[str, int], str] = field(default_factory=dict)  # (tabela, fid) -> chave dada pelo banco
    ja_no_banco: Dict[str, int] = field(default_factory=dict)  # tabela -> feições novas que já estavam lá, iguais

    @property
    def total(self) -> int:
        return sum(sum(c.values()) for c in self.aplicadas.values())


def _valor_sql(tipo: str) -> str:
    return f"%s::{tipo}"


def _geom_sql(srid: int) -> str:
    return f"ST_SetSRID(ST_GeomFromWKB(%s), {int(srid)})" if srid else "ST_GeomFromWKB(%s)"


def _param(v: Any) -> Any:
    if isinstance(v, (bytes, bytearray, memoryview)):
        import psycopg2

        return psycopg2.Binary(bytes(v))
    return v


def _inserir(cur, camada: CamadaPacote, t: Tipos, linha: Linha, com_chave: Optional[str]) -> Optional[str]:
    vals, wkb = linha
    cols, marcas, params = [], [], []
    for c in camada.colunas:
        if c not in t.colunas:
            continue
        if c == camada.chave:
            if com_chave is None:
                continue
            cols.append(c)
            marcas.append(_valor_sql(t.colunas[c]))
            params.append(com_chave)
            continue
        v = vals.get(c)
        if v is None:
            continue  # o banco preenche (default ou gatilho)
        cols.append(c)
        marcas.append(_valor_sql(t.colunas[c]))
        params.append(_param(v))
    if camada.coluna_geom and wkb is not None:
        cols.append(camada.coluna_geom)
        marcas.append(_geom_sql(t.srid))
        params.append(_param(wkb))
    if cols:
        sql = (f"INSERT INTO {_tabela(camada)} ({', '.join(_ident(c) for c in cols)}) VALUES ({', '.join(marcas)}) "
               f"RETURNING {_ident(camada.chave)}::text")  # fmt: skip
    else:
        sql = f"INSERT INTO {_tabela(camada)} DEFAULT VALUES RETURNING {_ident(camada.chave)}::text"
    cur.execute(sql, params)
    r = cur.fetchone()
    return r[0] if r else None


def _atualizar(cur, camada: CamadaPacote, t: Tipos, chave: str, linha: Linha, atual: Linha) -> bool:
    vals, wkb = linha
    vals_b, wkb_b = atual
    sets, params = [], []
    for c in camada.colunas:
        if c == camada.chave or c not in t.colunas:
            continue
        if not valores.iguais(vals.get(c), vals_b.get(c)):
            sets.append(f"{_ident(c)} = {_valor_sql(t.colunas[c])}")
            params.append(_param(vals.get(c)))
    if camada.coluna_geom and (wkb or b"") != (wkb_b or b""):
        sets.append(f"{_ident(camada.coluna_geom)} = " + (_geom_sql(t.srid) if wkb is not None else "NULL"))
        if wkb is not None:
            params.append(_param(wkb))
    if not sets:
        return False
    params.append(chave)
    onde = _onde_chave(camada, t.colunas.get(camada.chave), varias=False)
    cur.execute(f"UPDATE {_tabela(camada)} SET {', '.join(sets)} WHERE {onde}", params)
    return True


def igual_no_banco(cur, camada: CamadaPacote, t: Tipos, linha: Linha) -> Optional[str]:
    """A chave de uma linha do banco igual à feição nova (mesma geometria e os mesmos valores nas colunas que a nova
    traz preenchidas, fora a chave), ou None. Sem geometria, sempre None."""
    vals, wkb = linha
    if not camada.coluna_geom or wkb is None:
        return None
    cols = [c for c in camada.colunas if c != camada.chave and c in t.colunas and vals.get(c) is not None]
    sel = ", ".join([f"{_ident(camada.chave)}::text"] + [_ident(c) for c in cols])
    g = _ident(camada.coluna_geom)
    cur.execute(
        f"SELECT {sel} FROM {_tabela(camada)} WHERE {g} && {_geom_sql(t.srid)} AND ST_Equals({g}, {_geom_sql(t.srid)}) "
        "LIMIT 50",
        (_param(wkb), _param(wkb)),
    )
    for r in cur.fetchall():
        if all(valores.iguais(vals.get(c), v) for c, v in zip(cols, r[1:])):
            return r[0]
    return None


def _apagar(cur, camada: CamadaPacote, chave: str, t: Optional[Tipos] = None) -> None:
    onde = _onde_chave(camada, t.colunas.get(camada.chave) if t is not None else None, varias=False)
    cur.execute(f"DELETE FROM {_tabela(camada)} WHERE {onde}", (chave,))


def devolver(conn, planos: List[Plano], gravar: bool,
             antes_do_commit: Optional[Callable[[Any, Resultado], None]] = None) -> Resultado:  # fmt: skip
    """Ensaio (`gravar` falso) ou gravação das operações, numa transação só neste banco."""
    import psycopg2

    res = Resultado()
    cur = conn.cursor()
    try:
        cur.execute("SET LOCAL lock_timeout = '15s'")
        for plano in planos:
            camada = plano.camada
            contagem = res.aplicadas.setdefault(camada.tabela, {})
            if not plano.operacoes:
                continue  # camada sem nada a enviar: nem tipos nem leitura no banco
            t = tipos(cur, camada)
            conflitos = set(plano.conflitos)
            chaves = [op.chave for op in plano.operacoes if op.chave is not None]
            atuais = ler(cur, camada, chaves, travar=gravar, tipo=t.colunas.get(camada.chave))
            for op in plano.operacoes:
                if gravar and op.chave is not None and op.fid not in conflitos and op.tipo != REINSERIR:
                    r = plano.retrato.get(op.fid)
                    atual = atuais.get(op.chave)
                    visto = hash_banco(camada, atual) if atual is not None else None
                    if r is not None and visto != r.hash_banco:
                        res.mudaram.append((camada.tabela, op.fid))
                        continue
                cur.execute("SAVEPOINT feixe_op")
                try:
                    feito = True
                    if op.tipo == APAGAR:
                        _apagar(cur, camada, op.chave, t)
                    elif op.tipo == ATUALIZAR:
                        atual = atuais.get(op.chave)
                        if atual is None:  # sumiu do banco (só num conflito escolhido): volta com a mesma chave
                            _inserir(cur, camada, t, plano.pacote[op.fid], op.chave)
                        else:
                            feito = _atualizar(cur, camada, t, op.chave, plano.pacote[op.fid], atual)
                    elif op.tipo in (INSERIR, REINSERIR):
                        ja = igual_no_banco(cur, camada, t, plano.pacote[op.fid]) if op.tipo == INSERIR else None
                        if ja is not None:
                            res.ja_no_banco[camada.tabela] = res.ja_no_banco.get(camada.tabela, 0) + 1
                            feito = False
                            nova = ja
                        else:
                            nova = _inserir(
                                cur, camada, t, plano.pacote[op.fid], op.chave if op.tipo == REINSERIR else None
                            )
                        if nova is not None:
                            res.novas_chaves[(camada.tabela, op.fid)] = nova
                    cur.execute("RELEASE SAVEPOINT feixe_op")
                    if feito:
                        contagem[op.tipo] = contagem.get(op.tipo, 0) + 1
                except psycopg2.Error as e:
                    cur.execute("ROLLBACK TO SAVEPOINT feixe_op")
                    diag = getattr(e, "diag", None)
                    mensagem = (getattr(diag, "message_primary", None) or str(e)).strip()
                    dica = (getattr(diag, "message_hint", None) or "").strip()
                    res.recusas.append(Recusa(camada.tabela, op.fid, op.chave, op.tipo, mensagem, dica))
        if gravar and not res.recusas and not res.mudaram:
            if antes_do_commit is not None:
                antes_do_commit(cur, res)
            conn.commit()
            res.gravado = True
        else:
            conn.rollback()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
    return res
