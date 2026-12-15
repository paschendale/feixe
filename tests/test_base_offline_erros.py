"""Base offline: os erros técnicos traduzidos numa frase curta (sem QGIS)."""

import errno
import socket
import sqlite3

from feixe.base_offline import erros


class _ErroPg(Exception):
    def __init__(self, texto, pgcode=None):
        super().__init__(texto)
        self.pgcode = pgcode


def test_senha_errada():
    e = erros.traduzir(_ErroPg('FATAL:  password authentication failed for user "u_1"'))
    assert e == erros.Erro("senha", "Senha incorreta.", 'FATAL:  password authentication failed for user "u_1"')
    assert erros.traduzir(_ErroPg("FATAL:  autenticação do tipo senha falhou para o usuário")).tipo == erros.SENHA
    assert erros.traduzir(_ErroPg("qualquer", pgcode="28P01")).tipo == erros.SENHA
    assert erros.traduzir("fe_sendauth: no password supplied").tipo == erros.SENHA


def test_sem_rede():
    texto = 'could not connect to server: Connection refused\n\tIs the server running on host "x"?'
    e = erros.traduzir(_ErroPg(texto))
    assert (e.tipo, e.frase, e.detalhe) == (erros.REDE, "Sem rede do IBGE. Nada foi enviado.", texto.strip())
    assert erros.traduzir(_ErroPg("timeout expired")).tipo == erros.REDE
    assert erros.traduzir(socket.timeout("timed out")).tipo == erros.REDE
    assert erros.traduzir(OSError(errno.ENETUNREACH, "Network is unreachable")).tipo == erros.REDE
    # senha errada num servidor que responde não é falta de rede
    assert erros.traduzir('connection to server at "x", port 5432 failed: FATAL:  password authentication '
                          "failed").tipo == erros.SENHA  # fmt: skip


def test_sem_espaco():
    assert erros.traduzir(OSError(errno.ENOSPC, "No space left on device")).tipo == erros.ESPACO
    assert erros.traduzir(sqlite3.OperationalError("database or disk is full")).frase == "Sem espaço no disco."


def test_outro():
    e = erros.traduzir(RuntimeError("a camada x não abriu na cópia"))
    assert (e.tipo, e.frase, e.detalhe) == (erros.OUTRO, "Não deu certo.", "a camada x não abriu na cópia")
    assert erros.traduzir(ValueError()).detalhe == "ValueError"
    assert erros.traduzir(None) == erros.Erro(erros.OUTRO, "Não deu certo.", "")
