"""A marca de "este trabalho offline já voltou" no banco do Feixe, para a base de uma pasta nunca voltar duas vezes.

Uma linha no `mapcartacomp.sync_log` (sem DDL: a tabela não tem CHECK em `operacao` nem `resultado`, tem índice por
`uuid`, e o papel de atualização já insere nela), com `tabela = 'pacote_offline'`, `uuid` = o uuid do pacote,
`operacao = 'devolver'` e, no `detalhe`, a devolução (`devolucao`: um id por tentativa de Devolver da cópia, gravado no
`pacote.json` antes do commit), o computador, a hora e as contagens. Não tem `detalhe.itens`: o push não a confunde
com um envio da outbox.

Antes de qualquer Devolver o Feixe consulta a marca (`consultar`). Achou com a mesma `devolucao` do `pacote.json`:
é esta cópia, que caiu depois do commit da base (QGIS fechado, rede), e a base não vai de novo. Achou com outra: é uma
cópia velha da pasta, já devolvida por outra cópia, e é recusada.

Na gravação, `travar_e_conferir` pega uma trava consultiva pela transação (`pg_advisory_xact_lock`), confere de novo
e só então a marca é gravada: duas cópias devolvendo ao mesmo tempo não passam as duas. Quando o banco da base é o
banco do Feixe (homologação, dev), tudo vai na mesma transação da base; senão, numa transação do banco do Feixe aberta
antes e confirmada logo depois do commit da base.

Funciona no PostgreSQL 9.6. Puro Python: recebe o cursor do psycopg2.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

ESQUEMA = "mapcartacomp"
TABELA = "pacote_offline"
OPERACAO = "devolver"

SQL_CONSULTAR = (
    f"SELECT em, detalhe FROM {ESQUEMA}.sync_log WHERE uuid = %s::uuid AND tabela = '{TABELA}' "
    f"AND operacao = '{OPERACAO}' ORDER BY id LIMIT 1"
)
SQL_TRAVAR = "SELECT pg_advisory_xact_lock(hashtext(%s))"
SQL_GRAVAR = (
    f"INSERT INTO {ESQUEMA}.sync_log (uf, tabela, uuid, operacao, resultado, detalhe) "
    f"VALUES (%s, '{TABELA}', %s::uuid, '{OPERACAO}', 'aplicado', %s::jsonb)"
)


@dataclass
class Marca:
    em: Optional[str]  # ISO, UTC
    detalhe: Dict[str, Any] = field(default_factory=dict)

    @property
    def devolucao(self) -> Optional[str]:
        return self.detalhe.get("devolucao")

    @property
    def maquina(self) -> str:
        return str(self.detalhe.get("maquina") or "")


class JaDevolvido(Exception):
    """Outra cópia da pasta já devolveu este trabalho offline."""

    def __init__(self, marca: Marca):
        super().__init__(f"o trabalho offline já voltou ao banco em {marca.em} ({marca.maquina})")
        self.marca = marca


def _iso(v: Any) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, dt.datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=dt.timezone.utc)
        return v.astimezone(dt.timezone.utc).isoformat()
    return str(v)


def consultar(cur, uuid: str) -> Optional[Marca]:
    """A marca deste pacote, ou None se ele ainda não voltou."""
    cur.execute(SQL_CONSULTAR, (uuid,))
    r = cur.fetchone()
    if r is None:
        return None
    detalhe = r[1]
    if isinstance(detalhe, str):
        detalhe = json.loads(detalhe)
    return Marca(_iso(r[0]), dict(detalhe or {}))


def travar_e_conferir(cur, uuid: str, devolucao: str) -> Optional[Marca]:
    """Dentro da transação que vai gravar: trava pelo uuid do pacote (até o fim da transação) e confere de novo. Marca
    de outra devolução: `JaDevolvido`. Marca desta mesma devolução: volta a marca (a base já está no banco)."""
    cur.execute(SQL_TRAVAR, (f"feixe.pacote_offline.{uuid}",))
    m = consultar(cur, uuid)
    if m is not None and m.devolucao != devolucao:
        raise JaDevolvido(m)
    return m


def uf_valida(uf: Optional[str]) -> Optional[str]:
    """A UF como a coluna aceita (duas maiúsculas) ou None."""
    u = (uf or "").strip().upper()
    return u if len(u) == 2 and u.isalpha() and u.isascii() else None


def gravar(cur, uuid: str, uf: Optional[str], detalhe: Dict[str, Any]) -> None:
    cur.execute(SQL_GRAVAR, (uf_valida(uf), uuid, json.dumps(detalhe, ensure_ascii=False, default=str)))
