"""Forma canônica dos valores de uma linha, o hash dela e a comparação de um campo entre o pacote e o banco.

O retrato guarda dois hashes por feição, cada um calculado sempre pelo mesmo caminho: o do pacote, pelos valores que
o sqlite3 lê do GeoPackage, e o do banco, pelos que o psycopg2 lê do PostgreSQL. Assim uma feição que ninguém mexeu
tem o mesmo hash na saída e na volta, sem depender de como o QGIS converteu os tipos ao copiar (data com
microssegundos, `real`, `char` com espaços).

Só a comparação de um campo entre os dois lados (`iguais`), usada para montar o UPDATE de uma feição que a pessoa
alterou, cruza os caminhos; ela é tolerante, e errar para "diferente" só manda ao banco um campo a mais.

Puro Python, sem QGIS e sem psycopg2.
"""

from __future__ import annotations

import datetime as dt
import decimal
import hashlib
import json
import math
import re
import uuid
from typing import Any, Optional, Sequence

_DATA_HORA = re.compile(r"^\d{4}[-/]\d{2}[-/]\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$")


def _utc_ingenuo(v: dt.datetime) -> dt.datetime:
    if v.tzinfo is not None:
        v = v.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return v.replace(microsecond=(v.microsecond // 1000) * 1000)  # o GeoPackage guarda milissegundos


def canonico(v: Any) -> Any:
    """Um valor que o `json.dumps` escreve sempre igual, para o hash."""
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, (float, decimal.Decimal)):
        f = float(v)
        if math.isnan(f):
            return "NaN"
        return format(f, ".9g")
    if isinstance(v, dt.datetime):
        return _utc_ingenuo(v).isoformat(timespec="milliseconds")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v).hex()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (list, tuple)):
        return [canonico(x) for x in v]
    if isinstance(v, dict):
        return {str(k): canonico(x) for k, x in sorted(v.items())}
    return str(v).rstrip(" ")  # char(n) vem com espaços à direita


def hash_linha(valores: Sequence[Any], wkb: Optional[bytes]) -> str:
    """Hash dos atributos (na ordem dada) e da geometria (WKB) de uma linha."""
    h = hashlib.sha1()
    h.update(json.dumps([canonico(v) for v in valores], ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    h.update(b"|")
    if wkb is not None:
        h.update(bytes(wkb))
    return h.hexdigest()


def chave_texto(v: Any) -> Optional[str]:
    """A chave de origem como texto (o retrato guarda texto, para inteiro, uuid ou texto)."""
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _data_hora(texto: str) -> Optional[dt.datetime]:
    t = texto.strip().replace("/", "-")
    if not _DATA_HORA.match(t):
        return None
    t = t.replace(" ", "T", 1)
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    m = re.match(r"^(.*T\d{2}:\d{2}(?::\d{2})?)(\.\d+)?(.*)$", t)
    if m and m.group(2):  # o fromisoformat do 3.9 só aceita 3 ou 6 casas
        t = m.group(1) + (m.group(2) + "000000")[:7] + m.group(3)
    try:
        return dt.datetime.fromisoformat(t)
    except ValueError:
        return None


def iguais(pacote: Any, banco: Any) -> bool:
    """O valor do campo no pacote (sqlite3) é o mesmo que o do banco (psycopg2)?"""
    if pacote is None or banco is None:
        return pacote is None and banco is None
    if isinstance(banco, bool):
        if isinstance(pacote, (int, float)):
            return bool(pacote) == banco
        if isinstance(pacote, str):
            return pacote.strip().lower() in ("1", "true", "t", "sim") if banco else pacote.strip().lower() in (
                "0", "false", "f", "nao", "não")  # fmt: skip
        return pacote == banco
    if isinstance(banco, dt.datetime):
        p = _data_hora(pacote) if isinstance(pacote, str) else pacote
        if not isinstance(p, dt.datetime):
            return False
        return _utc_ingenuo(p) == _utc_ingenuo(banco)
    if isinstance(banco, dt.date):
        if isinstance(pacote, str):
            return pacote.strip()[:10] == banco.isoformat()
        return pacote == banco
    if isinstance(banco, (int, float, decimal.Decimal)) and not isinstance(pacote, str):
        try:
            return math.isclose(float(pacote), float(banco), rel_tol=1e-6, abs_tol=1e-9)
        except (TypeError, ValueError):
            return False
    if isinstance(banco, (int, float, decimal.Decimal)) and isinstance(pacote, str):
        try:
            return math.isclose(float(pacote), float(banco), rel_tol=1e-6, abs_tol=1e-9)
        except ValueError:
            return False
    if isinstance(banco, (bytes, bytearray, memoryview)):
        return bytes(banco) == (bytes(pacote) if isinstance(pacote, (bytes, bytearray, memoryview)) else pacote)
    if isinstance(banco, (dict, list)):
        if isinstance(pacote, str):
            try:
                return json.loads(pacote) == banco
            except ValueError:
                return False
        return pacote == banco
    return canonico(pacote) == canonico(banco)
