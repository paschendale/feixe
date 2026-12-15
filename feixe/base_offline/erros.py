"""Erros técnicos (psycopg2, OGR, sistema de arquivos) traduzidos numa frase curta para a tela.

A tela mostra só a `frase`; o texto original (`detalhe`) vai para o log e para o botão "Detalhes". Os casos que a
pessoa resolve sozinha têm frase própria: senha errada, sem rede, sem espaço. O resto vira "Não deu certo.".

Puro Python, para os testes rodarem sem o QGIS.
"""

from __future__ import annotations

import errno
import socket
from typing import NamedTuple, Union

SENHA = "senha"
REDE = "rede"
ESPACO = "espaco"
OUTRO = "outro"

FRASES = {
    SENHA: "Senha incorreta.",
    REDE: "Sem rede do IBGE. Nada foi enviado.",
    ESPACO: "Sem espaço no disco.",
    OUTRO: "Não deu certo.",
}


class Erro(NamedTuple):
    tipo: str  # SENHA, REDE, ESPACO ou OUTRO
    frase: str  # a frase curta da tela
    detalhe: str  # o texto técnico original (log e "Detalhes")


# Textos do libpq em inglês e em português (o servidor e o cliente podem estar em qualquer um dos dois).
_SENHA = (
    "password authentication failed",
    "no password supplied",
    "fe_sendauth: no password",
    "autenticação do tipo senha falhou",
    "autenticacao do tipo senha falhou",
    "nenhuma senha",
    "falta a senha",
)
_REDE = (
    "could not connect to server",
    "connection to server at",
    "connection refused",
    "connection timed out",
    "timeout expired",
    "timed out",
    "could not translate host name",
    "name or service not known",
    "nodename nor servname",
    "no route to host",
    "network is unreachable",
    "server closed the connection unexpectedly",
    "connection reset",
    "connection not open",
    "ssl syscall error",
    "não foi possível conectar",
    "nao foi possivel conectar",
    "não pôde conectar",
    "conexão recusada",
    "tempo esgotado",
    "não foi possível traduzir",
)
_ESPACO = (
    "no space left on device",
    "database or disk is full",
    "not enough space on the disk",
    "disk full",
    "não há espaço",
    "espaço insuficiente",
)
_PGCODE_SENHA = {"28P01"}  # invalid_password
_ERRNO_ESPACO = {errno.ENOSPC, getattr(errno, "EDQUOT", -1)}
_WINERROR_ESPACO = {39, 112}  # ERROR_HANDLE_DISK_FULL, ERROR_DISK_FULL
_ERRNO_REDE = {
    errno.ECONNREFUSED, errno.ECONNRESET, errno.ETIMEDOUT, errno.EHOSTUNREACH, errno.ENETUNREACH,
    errno.ENETDOWN, errno.ECONNABORTED,
}  # fmt: skip


def _detalhe(exc: Union[BaseException, str, None]) -> str:
    if exc is None:
        return ""
    if isinstance(exc, str):
        return exc.strip()
    texto = str(exc).strip()
    return texto or type(exc).__name__


def _tipo(exc: Union[BaseException, str, None], texto: str) -> str:
    if isinstance(exc, BaseException):
        if getattr(exc, "pgcode", None) in _PGCODE_SENHA:
            return SENHA
        if isinstance(exc, OSError):
            if getattr(exc, "winerror", None) in _WINERROR_ESPACO or exc.errno in _ERRNO_ESPACO:
                return ESPACO
            if exc.errno in _ERRNO_REDE:
                return REDE
        if isinstance(exc, (socket.timeout, socket.gaierror, ConnectionError, TimeoutError)):
            return REDE
    baixo = texto.lower()
    if any(t in baixo for t in _SENHA):
        return SENHA
    if any(t in baixo for t in _ESPACO):
        return ESPACO
    if any(t in baixo for t in _REDE):
        return REDE
    return OUTRO


def traduzir(exc: Union[BaseException, str, None]) -> Erro:
    """O `Erro` de uma exceção (ou do texto de uma, já guardado como string)."""
    detalhe = _detalhe(exc)
    tipo = _tipo(exc, detalhe)
    return Erro(tipo, FRASES[tipo], detalhe)
