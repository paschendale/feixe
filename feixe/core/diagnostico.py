"""Caixa-preta do Feixe: o que fica gravado na estação para entender uma queda do QGIS depois que ela acontece.

Tudo fica numa pasta da conta do Windows (`~/.feixe/diagnostico`), fora do workspace e do banco, porque uma queda mata
o processo antes de qualquer envio:

- `feixe.log`: o log do Feixe (o mesmo da aba "Feixe" do QGIS), gravado linha a linha, rotativo e sem senha, token ou
  dados de conexão.
- `falha-<pid>.txt`: a pilha de todas as threads no instante da queda, escrita pelo `faulthandler` do Python. Ele fica
  ligado até o processo acabar, porque a queda pode vir depois de o Feixe sair (o QGIS fechando).
- `sessao-<pid>.json`: a sessão aberta, com a fase (`aberto` ou `descarregado`) e o último passo do fechamento. Uma
  sessão que não chegou a `descarregado`, ou cujo arquivo de falha tem uma falha fatal, caiu.
- `sessao-<pid>.trava`: fica travado enquanto o QGIS daquela sessão está aberto; outro QGIS aberto ao mesmo tempo não
  confunde a sessão viva com uma que caiu.

Na abertura seguinte, `ligar` recolhe as sessões que caíram (o plugin avisa) e guarda as últimas pilhas;
`exportar` junta tudo num zip para levar ao suporte. Nada sai da estação sozinho.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import faulthandler
import glob
import json
import logging
import logging.handlers
import os
import platform
import re
import sys
import threading
import traceback
import zipfile
from typing import Dict, List, Optional

ARQUIVO_LOG = "feixe.log"
TAMANHO_LOG = 1024 * 1024  # bytes por arquivo do log
COPIAS_LOG = 3  # feixe.log.1 a .3
MAX_FALHAS = 5  # pilhas de quedas anteriores guardadas
_ATRIBUTO_SYS = "_feixe_caixa_preta"  # sobrevive à recarga do plugin (Atualizar sem reiniciar, D-178)

# O que sai do texto antes de gravar: senha e token em qualquer forma, URI de conexão e os campos de uma conninfo.
_REDACOES = [
    (
        re.compile(r"(?i)\b(password|senha|passwd|pwd|token|secret)(\s*[=:]\s*)('[^']*'|\"[^\"]*\"|[^\s,;&]+)"),
        r"\1\2***",
    ),
    (re.compile(r"(?i)\bpostgres(?:ql)?://\S+"), "postgresql://***"),
    (re.compile(r"(?i)\b(host|hostaddr|port|dbname|user|sslmode)=('[^']*'|[^\s,;&]+)"), r"\1=***"),
]
# Falha fatal no arquivo do faulthandler. No Windows ele também escreve "code 0x..." para exceções que alguém trata
# depois; essas não contam.
_FATAL = re.compile(r"Fatal Python error|Windows fatal exception: (?!code)|Segmentation fault|Bus error|Aborted")


def pasta_padrao() -> str:
    return os.path.join(os.path.expanduser("~"), ".feixe", "diagnostico")


def redigir(texto: str) -> str:
    for padrao, troca in _REDACOES:
        texto = padrao.sub(troca, texto)
    return texto


class _Redacao(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redigir(record.getMessage())
        record.args = None
        return True


def _travar(f) -> bool:
    """Trava o arquivo aberto, sem esperar. False se outro processo já o travou."""
    try:
        f.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _ler(caminho: str) -> str:
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _apagar(caminho: str) -> None:
    with contextlib.suppress(OSError):
        os.remove(caminho)


def _agora() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def contexto(versao: str) -> Dict[str, str]:
    """Versões e sistema, para o log e o zip. Nada da conta nem do banco."""
    c = {
        "feixe": versao,
        "python": platform.python_version(),
        "sistema": platform.platform(),
    }
    try:
        from qgis.core import Qgis

        c["qgis"] = Qgis.QGIS_VERSION
    except ImportError:
        pass
    return c


class CaixaPreta:
    def __init__(self, versao: str, pasta: Optional[str] = None, pid: Optional[int] = None):
        self.versao = versao
        self.pasta = pasta or pasta_padrao()
        self.pid = pid if pid is not None else os.getpid()
        self._handler: Optional[logging.Handler] = None
        self._nivel_antigo: Optional[int] = None
        self._excepthook = None
        self._threading_excepthook = None
        self._sessao: Dict = {}

    # --- caminhos ------------------------------------------------------------------------------
    def _p(self, nome: str) -> str:
        return os.path.join(self.pasta, nome)

    def _arq_sessao(self, pid: int) -> str:
        return self._p(f"sessao-{pid}.json")

    def _arq_trava(self, pid: int) -> str:
        return self._p(f"sessao-{pid}.trava")

    def _arq_falha(self, pid: int) -> str:
        return self._p(f"falha-{pid}.txt")

    # --- ciclo de vida -------------------------------------------------------------------------
    def ligar(self) -> Optional[Dict]:
        """Liga a gravação. Devolve a queda mais recente de uma sessão anterior (None se não houve), para o aviso."""
        os.makedirs(self.pasta, exist_ok=True)
        estado = getattr(sys, _ATRIBUTO_SYS, None)
        quedas: List[Dict] = []
        if estado and estado.get("pasta") == self.pasta and estado.get("pid") == self.pid:
            # O plugin foi recarregado no mesmo QGIS: a trava e o faulthandler continuam os da carga anterior.
            self._sessao = estado.get("sessao") or {}
        else:
            quedas = self._recolher()
            trava = open(self._arq_trava(self.pid), "a+")  # noqa: SIM115 (fica aberta até o processo acabar)
            _travar(trava)
            falhas = open(self._arq_falha(self.pid), "w", encoding="utf-8")  # noqa: SIM115 (idem)
            faulthandler.enable(file=falhas, all_threads=True)
            self._sessao = {"pid": self.pid, "inicio": _agora()}
            setattr(sys, _ATRIBUTO_SYS, {"pasta": self.pasta, "pid": self.pid, "trava": trava, "falhas": falhas,
                                          "sessao": self._sessao})  # fmt: skip
        self._sessao.update({"versao": self.versao, "fase": "aberto", "passo": None})
        self._gravar_sessao()
        self._ligar_log()
        self._ligar_ganchos()
        ctx = contexto(self.versao)
        logging.getLogger("feixe").info("Feixe ligado: " + ", ".join(f"{k} {v}" for k, v in ctx.items()))
        for q in quedas:
            logging.getLogger("feixe").warning(
                f"A sessão de {q['inicio']} (Feixe {q.get('versao')}) terminou em queda; fase {q['fase']}, último "
                f"passo {q.get('passo') or '-'}, pilha em {q.get('arquivo') or '-'}"
            )
        return quedas[-1] if quedas else None

    def passo(self, nome: str) -> None:
        """Um passo do fechamento do plugin: vai para o log e fica na sessão, para saber onde uma queda parou."""
        logging.getLogger("feixe").info(f"Fechando: {nome}")
        self._sessao["passo"] = nome
        self._gravar_sessao()

    def desligar(self) -> None:
        """O plugin saiu inteiro. O faulthandler e a trava ficam até o fim do processo (a queda pode vir depois)."""
        self.passo("fim")
        self._sessao["fase"] = "descarregado"
        self._gravar_sessao()
        self._desligar_ganchos()
        self._desligar_log()

    # --- sessão --------------------------------------------------------------------------------
    def _gravar_sessao(self) -> None:
        try:
            with open(self._arq_sessao(self.pid), "w", encoding="utf-8") as f:
                json.dump(self._sessao, f)
                f.flush()
                os.fsync(f.fileno())
        except OSError:
            pass

    def _recolher(self) -> List[Dict]:
        """As sessões de outros processos que já acabaram: as que caíram viram queda (com a pilha guardada); as
        demais são apagadas. Uma sessão com a trava presa é de outro QGIS ainda aberto e fica como está."""
        quedas = []
        for arq in sorted(glob.glob(self._p("sessao-*.json")), key=os.path.getmtime):
            m = re.search(r"sessao-(\d+)\.json$", arq)
            if not m or int(m.group(1)) == self.pid:
                continue
            pid = int(m.group(1))
            if os.path.exists(self._arq_trava(pid)):
                try:
                    with open(self._arq_trava(pid), "a+") as t:
                        if not _travar(t):
                            continue  # o outro QGIS ainda está aberto
                except OSError:
                    continue
            try:
                sessao = json.loads(_ler(arq) or "{}")
            except ValueError:
                sessao = {}
            texto = _ler(self._arq_falha(pid))
            caiu = sessao.get("fase") != "descarregado" or bool(_FATAL.search(texto))
            if caiu:
                guardada = None
                if texto.strip():
                    quando = dt.datetime.fromtimestamp(os.path.getmtime(self._arq_falha(pid))).strftime("%Y%m%d-%H%M%S")
                    guardada = f"falha-{quando}-{pid}.txt"
                    try:
                        os.replace(self._arq_falha(pid), self._p(guardada))
                    except OSError:
                        guardada = None
                quedas.append({
                    "inicio": sessao.get("inicio", "?"),
                    "versao": sessao.get("versao"),
                    "fase": sessao.get("fase", "?"),
                    "passo": sessao.get("passo"),
                    "arquivo": guardada,
                })  # fmt: skip
            for a in (arq, self._arq_trava(pid), self._arq_falha(pid)):
                _apagar(a)
        guardadas = sorted(glob.glob(self._p("falha-*-*.txt")), key=os.path.getmtime)
        for a in guardadas[:-MAX_FALHAS]:
            _apagar(a)
        return quedas

    # --- log em arquivo ------------------------------------------------------------------------
    def _ligar_log(self) -> None:
        if self._handler is not None:
            return
        h = logging.handlers.RotatingFileHandler(
            self._p(ARQUIVO_LOG), maxBytes=TAMANHO_LOG, backupCount=COPIAS_LOG, encoding="utf-8", delay=True
        )
        h.setLevel(logging.INFO)
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(threadName)s] %(message)s"))
        h.addFilter(_Redacao())
        logger = logging.getLogger("feixe")
        self._nivel_antigo = logger.level
        if logger.level == logging.NOTSET or logger.level > logging.INFO:
            logger.setLevel(logging.INFO)
        logger.addHandler(h)
        self._handler = h

    def _desligar_log(self) -> None:
        if self._handler is None:
            return
        logger = logging.getLogger("feixe")
        logger.removeHandler(self._handler)
        self._handler.close()
        self._handler = None
        if self._nivel_antigo is not None:
            logger.setLevel(self._nivel_antigo)

    # --- exceções não tratadas -----------------------------------------------------------------
    def _registrar_excecao(self, tipo, valor, tb, thread: str = "") -> None:
        """Exceções que passam por código do Feixe vão para o log em arquivo (o QGIS já mostra as suas na tela)."""
        try:
            raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            frames = traceback.extract_tb(tb) if tb is not None else []
            if not any(os.path.abspath(f.filename).startswith(raiz) for f in frames):
                return
            texto = "".join(traceback.format_exception(tipo, valor, tb))
            onde = f" na thread {thread}" if thread else ""
            logging.getLogger("feixe").error(f"Exceção não tratada{onde}:\n{texto}")
        except Exception:  # noqa: BLE001 (o gancho nunca pode falhar)
            pass

    def _ligar_ganchos(self) -> None:
        if self._excepthook is not None:
            return
        anterior = sys.excepthook
        anterior_thread = threading.excepthook

        def gancho(tipo, valor, tb):
            self._registrar_excecao(tipo, valor, tb)
            anterior(tipo, valor, tb)

        def gancho_thread(args):
            nome = args.thread.name if args.thread is not None else ""
            self._registrar_excecao(args.exc_type, args.exc_value, args.exc_traceback, nome)
            anterior_thread(args)

        gancho.anterior = anterior
        gancho_thread.anterior = anterior_thread
        sys.excepthook = gancho
        threading.excepthook = gancho_thread
        self._excepthook, self._threading_excepthook = gancho, gancho_thread

    def _desligar_ganchos(self) -> None:
        if self._excepthook is None:
            return
        if sys.excepthook is self._excepthook:  # alguém trocou depois de nós: não desfaz o dele
            sys.excepthook = self._excepthook.anterior
        if threading.excepthook is self._threading_excepthook:
            threading.excepthook = self._threading_excepthook.anterior
        self._excepthook = self._threading_excepthook = None

    # --- exportar ------------------------------------------------------------------------------
    def exportar(self, destino: str) -> str:
        """O zip para o suporte: logs, pilhas, sessões e as versões. Sem workspace, senha nem dados de conexão."""
        if self._handler is not None:
            self._handler.flush()
        nomes = sorted(
            os.path.basename(a)
            for padrao in (f"{ARQUIVO_LOG}*", "falha-*.txt", "sessao-*.json")
            for a in glob.glob(self._p(padrao))
        )
        ctx = contexto(self.versao)
        ctx["exportado_em"] = _agora()
        with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("contexto.json", json.dumps(ctx, indent=2, ensure_ascii=False))
            for nome in nomes:
                texto = _ler(self._p(nome))
                z.writestr(nome, redigir(texto) if nome.startswith(ARQUIVO_LOG) else texto)
        return destino
