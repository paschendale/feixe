"""Arnês da bateria de ponta a ponta da base offline (Modo Offline e Devolver) contra o banco de dev.

Cada cenário (`cenario_<tema>.py`) monta a folha como o supervisor faria, pelas funções do próprio Feixe, e vive o
trabalho de pessoas reais de teste: sincronizar, montar as camadas, escolher o modo e a atividade, Modo Offline,
editar no pacote e Devolver, com os diálogos respondidos por roteiro. Tudo o que é escrito no banco é desfeito no fim
(`Limpeza`), conferindo as contagens.

Uso típico num cenário::

    from scripts.dev.base_offline import comum as c

    def rodar():
        bat = c.Bateria("nome_local", indice=0)          # perfil do QGIS, ambiente, contas do cenário
        lim = bat.limpeza(lotes=[1647], tabelas_base=[("bc100ggcdf_base", "lml_nome_local_p", "")])
        try:
            sup = bat.supervisor()
            ...
            p = bat.pessoa(bat.operadores[0])           # "Pessoa 1"
            p.entrar(); p.sincronizar(); p.montar(); p.modo_execucao(16)
            p.projeto_base([("bc100ggcdf_base", "lml_nome_local_p")])
            s = p.trabalhar_offline("01-levar")          # Saida: mensagens, diálogos vistos, gpkg, área
            ...
        finally:
            bat.encerrar()                               # limpeza conferida + resultados em json e md
        return bat.res.linhas

Nunca escreve conta, nome de pessoa, host ou senha em arquivo do repositório nem nas capturas: as contas são escolhidas
em tempo de execução e aparecem como "Pessoa N" (`Anonimizador`).

Roda com o Python do QGIS-LTR (`/Applications/QGIS-LTR.app/Contents/MacOS/bin/python3`), sem janela.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
import shutil
import sys
import tempfile
import traceback
import urllib.parse
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TEMP = tempfile.mkdtemp(prefix="feixe-bateria-")
LIXEIRA = os.path.join(TEMP, "lixeira")  # a Lixeira de mentira do fim do envio (`Roteiro`)
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.path.join(TEMP, "perfil")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = os.path.join(TEMP, "auth")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.makedirs(os.environ["QGIS_AUTH_DB_DIR_PATH"], exist_ok=True)
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

_MACOS = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))
_PROJ = os.path.join(os.path.dirname(_MACOS), "Resources", "proj")
if os.path.isdir(_PROJ):
    os.environ.setdefault("PROJ_LIB", _PROJ)
    os.environ.setdefault("PROJ_DATA", _PROJ)

import psycopg2  # noqa: E402
from qgis.core import (  # noqa: E402
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsDataSourceUri,
    QgsFeature,
    QgsFillSymbol,
    QgsGeometry,
    QgsLineSymbol,
    QgsMapRendererParallelJob,
    QgsMapSettings,
    QgsMarkerSymbol,
    QgsPalLayerSettings,
    QgsProject,
    QgsRectangle,
    QgsSingleSymbolRenderer,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtCore import QFile, QSize  # noqa: E402
from qgis.PyQt.QtGui import QColor, QFont, QIcon, QImage, QPainter  # noqa: E402
from qgis.PyQt.QtWidgets import (  # noqa: E402
    QAbstractButton,
    QApplication,
    QFileDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QWidget,
)
from scripts.dev.ambiente_dev import carregar as _ambiente_dev_dict  # noqa: E402
from scripts.dev.ambiente_dev import url_dev as _url_dev  # noqa: E402

S = "mapcartacomp"
UF = "DF"
PROJETO = 5


def _senha_teste() -> str:
    """A senha das contas de teste do dev: da variável FEIXE_SENHA_TESTE ou da linha de mesmo nome no `.dev.env`."""
    if os.environ.get("FEIXE_SENHA_TESTE"):
        return os.environ["FEIXE_SENHA_TESTE"]
    with contextlib.suppress(OSError), open(os.path.join(RAIZ, ".dev.env"), encoding="utf-8") as f:
        for linha in f:
            if linha.startswith("FEIXE_SENHA_TESTE="):
                return linha.split("=", 1)[1].strip().strip("'\"")
    raise SystemExit("defina FEIXE_SENHA_TESTE (a senha das contas de teste do dev)")


CENARIOS = ("nome_local", "hidrografia", "ade", "posicgeo")  # o índice de cada um separa as contas
SAIDA = os.environ.get("FEIXE_BATERIA_SAIDA") or os.path.join(
    os.environ.get("TMPDIR", tempfile.gettempdir()), "feixe-bateria"
)
PORTA_FECHADA = 1  # "banco fora do ar": nada escuta nela
VIEW_CCAR = "mapcartctrl.v_edgv_categoria_classe"

OK, FALHA, BLOQUEADO, NA = True, False, "bloqueado", "n/a"

_APP: Optional[QgsApplication] = None


# =====================================================================================================================
# Ambiente
# =====================================================================================================================
def iniciar_qgis() -> QgsApplication:
    """QgsApplication com GUI (offscreen) e Authentication Manager temporário. Idempotente."""
    global _APP
    if _APP is not None:
        return _APP
    QgsApplication.setPrefixPath(_MACOS, True)
    _APP = QgsApplication([], True)
    _APP.initQgis()
    _APP.setStyle("Fusion")
    # Sem tela, a fonte do sistema do macOS some com o espaço depois de vírgula e ponto nas capturas.
    _APP.setFont(QFont("Helvetica Neue", _APP.font().pointSize()))
    if not QgsApplication.authManager().setMasterPassword("feixe-bateria", True):
        raise SystemExit("não foi possível iniciar o Authentication Manager temporário")
    # As pessoas de teste não têm a permissão do Modo Offline no dev: a chave local (no perfil temporário) a dispensa,
    # como numa máquina de teste, sem mexer no banco.
    from feixe.core import recursos
    from qgis.core import QgsSettings

    QgsSettings().setValue(recursos.CHAVE_LOCAL_BASE_OFFLINE, True)
    # O workspace, o registro e tudo o que seria de ~/.feixe ficam no temporário, na raiz da "máquina" ativa
    # (`Maquina`), nunca no ~/.feixe de verdade.
    from feixe.base_offline import registro
    from feixe.sync import workspace as wsmod

    registro.raiz_padrao = raiz_maquina
    wsmod.raiz_padrao = raiz_maquina
    return _APP


_RAIZ_MAQUINA = [os.path.join(TEMP, "feixe")]


def raiz_maquina() -> str:
    """A raiz `~/.feixe` da máquina ativa (no temporário)."""
    return _RAIZ_MAQUINA[0]


def encerrar_qgis(codigo: int = 0) -> None:
    """Apaga o temporário e sai do processo. Não chama `exitQgis`: no headless ele derruba o processo (SIGSEGV) depois
    que camadas e diálogos foram usados, e o código de saída se perderia."""
    QgsProject.instance().clear()
    shutil.rmtree(TEMP, ignore_errors=True)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(codigo)


def ambiente_dev():
    """O `Ambiente` de dev do plugin (banco 9.6 da GGC, como a homologação)."""
    from feixe.core import ambiente

    return ambiente.de_dict(_ambiente_dev_dict())


def url_admin() -> str:
    """A URL do usuário administrador do dev (do `.dev.env`, fora do repositório)."""
    url = _url_dev()
    if not url:
        raise SystemExit("FEIXE_GGC não está no ambiente nem no .dev.env")
    return url


def credencial_admin() -> Tuple[str, str]:
    u = urllib.parse.urlparse(url_admin())
    return urllib.parse.unquote(u.username or ""), urllib.parse.unquote(u.password or "")


def conectar_admin():
    """psycopg2 como o administrador do dev (para conferir e desfazer, nunca para o cenário em si)."""
    return psycopg2.connect(url_admin(), connect_timeout=8)


def consultar_admin(sql: str, params: Any = None) -> List[Dict]:
    conn = conectar_admin()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        cols = [d[0] for d in cur.description] if cur.description else []
        linhas = [dict(zip(cols, r)) for r in cur.fetchall()] if cols else []
        conn.rollback()
        return linhas
    finally:
        conn.close()


def ccar_aplicado() -> bool:
    """O kit `ccar` (a view de categorias das classes que os gatilhos do SGBC leem) já está no dev?"""
    return consultar_admin("SELECT to_regclass(%s) IS NOT NULL AS ok", (VIEW_CCAR,))[0]["ok"]


def bloqueado_ccar(texto: Any) -> bool:
    """O erro é o da view do kit `ccar` que falta no dev?"""
    return "v_edgv_categoria_classe" in str(texto or "")


def bloqueio_dev(texto: Any) -> Optional[str]:
    """O motivo, quando o erro vem de algo que falta no banco de dev (e não do Feixe): o kit `ccar` ou a role
    `role_bngb_atua` que o gatilho do SGBC consulta com pg_has_role. None quando não é isso."""
    t = str(texto or "")
    if "v_edgv_categoria_classe" in t:
        return "bloqueado: ccar (a view mapcartctrl.v_edgv_categoria_classe falta no dev)"
    if 'role "role_bngb_atua" does not exist' in t:
        return "bloqueado: o dev não tem a role role_bngb_atua (o gatilho do SGBC a consulta com pg_has_role)"
    m = re.search(r'relation "((?:bngb|bngb_interface|bc100ggcdf_hist)[a-z_]*\.[a-z0-9_]+)" does not exist', t)
    if m:
        return f"bloqueado: o dev não tem a tabela {m.group(1)}, que os gatilhos do SGBC usam"
    return None


def migracoes_pendentes() -> List[str]:
    """As migrações de `feixe/db/ccar` que o banco de dev ainda não tem (o código deste branch pode depender delas)."""
    versao = consultar_admin(f"SELECT coalesce(max(versao), 0) AS v FROM {S}.schema_version")[0]["v"]
    pasta = os.path.join(RAIZ, "feixe", "db", "ccar")
    return sorted(f for f in os.listdir(pasta) if f.endswith(".sql") and f[:3].isdigit() and int(f[:3]) > versao)


# =====================================================================================================================
# Contas
# =====================================================================================================================
_SQL_CONTAS = (
    "SELECT u.nom_contausuario AS conta, u.cod_usuario, u.nom_usuario::text AS nome FROM mapcartctrl.t_usuario u "
    "JOIN mapcartctrl.t_prd_perfil_usuarioprojeto p ON p.cd_usuario = u.cod_usuario AND p.cd_projeto = %s "
    "AND p.cd_perfil = %s JOIN pg_roles r ON r.rolname = u.nom_contausuario "
    "JOIN pg_auth_members m ON m.member = r.oid "
    "JOIN pg_roles g ON g.oid = m.roleid AND g.rolname = 'feixe_dev_usuarios' "
    "LEFT JOIN mapcartacomp.usuario_feixe f ON f.usuario = u.nom_contausuario "
    "WHERE upper(trim(u.dsc_lotacao)) = %s AND u.ind_contaativa AND NOT coalesce(u.ind_contasistema, false) "
    "AND NOT coalesce(f.fora_da_equipe, false) ORDER BY u.nom_contausuario"
)


def todas_as_contas(perfil: str) -> List[Dict]:
    """As contas de teste com o perfil (C, I, O, S, V) no projeto 5, lotação DF, na equipe, em ordem fixa."""
    return consultar_admin(_SQL_CONTAS, (PROJETO, perfil, UF))


def contas(perfil: str, indice: int, total: int = len(CENARIOS)) -> List[str]:
    """As contas do perfil que cabem ao cenário de índice `indice`: as posições indice, indice+total, ... da lista
    ordenada. Determinístico e disjunto entre cenários (rodam em paralelo sem usar a mesma pessoa)."""
    return [r["conta"] for r in todas_as_contas(perfil)][indice::total]


def cod_usuario(conta: str) -> Optional[int]:
    r = consultar_admin("SELECT cod_usuario FROM mapcartctrl.t_usuario WHERE nom_contausuario = %s", (conta,))
    return r[0]["cod_usuario"] if r else None


class Maquina:
    """Um computador da pessoa: o disco dele (`disco`, no temporário), a raiz ~/.feixe nele e a conta configurada no
    Feixe dele (no Authentication Manager), ou nenhuma. Só uma ativa por vez no processo: `ativar` troca a raiz, deixa
    no Authentication Manager só a credencial desta máquina (as das outras saem, como se estivessem em outro
    computador; voltam com o mesmo id quando a máquina delas é ativada de novo) e esconde o disco das outras (renomeado
    até elas voltarem): um arquivo de A, como o projeto original, não existe em B."""

    _todas: List[Maquina] = []

    def __init__(self, nome: str, conta: Optional[str] = None, senha: Optional[str] = None):
        self.nome = nome
        self.disco = os.path.join(TEMP, "maquinas", nome)
        self.raiz = os.path.join(self.disco, ".feixe")
        self.conta, self.senha = conta, senha
        self.cid: Optional[str] = None
        Maquina._todas.append(self)

    def ativar(self, amb) -> None:
        from feixe.core import config
        from qgis.core import QgsAuthMethodConfig, QgsSettings

        am = QgsApplication.authManager()
        for m in Maquina._todas:
            if m is self:
                continue
            if m.cid and m.cid in am.configIds():
                am.removeAuthenticationConfig(m.cid)
            if os.path.isdir(m.disco):
                os.rename(m.disco, m.disco + ".oculto")
        if os.path.isdir(self.disco + ".oculto"):
            os.rename(self.disco + ".oculto", self.disco)
        _RAIZ_MAQUINA[0] = self.raiz
        os.makedirs(self.raiz, exist_ok=True)
        if not self.conta:
            QgsSettings().remove(config._chave(amb))
            return
        if self.cid and self.cid not in am.configIds():
            cfg = QgsAuthMethodConfig("Basic")
            cfg.setId(self.cid)
            cfg.setName(f"Feixe ({amb.rotulo})")
            cfg.setConfig("username", self.conta)
            cfg.setConfig("password", self.senha or _senha_teste())
            cfg.setConfig("realm", amb.descricao_banco)
            if not am.storeAuthenticationConfig(cfg) or cfg.id() != self.cid:
                raise RuntimeError(f"a credencial da máquina {self.nome} não voltou com o mesmo id")
        QgsSettings().setValue(config._chave(amb), self.cid or "")
        self.cid = config.salvar_credenciais(amb, self.conta, self.senha or _senha_teste())


class Anonimizador:
    """Troca contas, nomes de pessoas e caminhos locais por rótulos neutros ("Pessoa 1") em textos e capturas."""

    def __init__(self):
        self.trocas: Dict[str, str] = {}
        self._com_host = False

    def registrar(self, conta: str, rotulo: str) -> None:
        self.trocas[conta] = rotulo
        r = consultar_admin(
            "SELECT nom_usuario::text AS nome, cod_usuario::text AS cod FROM mapcartctrl.t_usuario "
            "WHERE nom_contausuario = %s",
            (conta,),
        )
        if r and r[0]["nome"]:
            self.trocas[r[0]["nome"]] = rotulo
            for parte in r[0]["nome"].split():
                if len(parte) > 3:
                    self.trocas.setdefault(parte, rotulo)

    def _trocar_host(self) -> None:
        """O endereço do banco de dev também sai das capturas: o diálogo do Modo Offline mostra host:porta."""
        self._com_host = True
        amb = ambiente_dev()
        self.trocas[f"{amb.host}:{amb.porta}"] = "servidor:5432"
        self.trocas[str(amb.host)] = "servidor"
        # O nome deste computador aparece na marca de devolvido ("no computador ...") e no pacote.json.
        import socket

        self.trocas[socket.gethostname()] = "computador"

    def __call__(self, texto: Any) -> str:
        t = "" if texto is None else str(texto)
        t = t.replace(TEMP, "<temp>").replace(os.path.expanduser("~"), "~")
        if not self._com_host:
            self._trocar_host()
        for de, para in sorted(self.trocas.items(), key=lambda x: -len(x[0])):
            t = t.replace(de, para)
        return t


# =====================================================================================================================
# Resultados
# =====================================================================================================================
class Resultados:
    """As linhas `{cenario, atividade, modelo, passo, ok, detalhe, captura}` de um cenário, gravadas em json e md.
    `ok`: True, False, "bloqueado" (o kit ccar falta) ou "n/a" (não se aplica, com o motivo no detalhe)."""

    def __init__(self, cenario: str, anon: Anonimizador):
        self.cenario = cenario
        self.anon = anon
        self.linhas: List[Dict] = []
        self.migracoes: List[str] = []  # as que faltam no dev: erro de coluna ou tabela inexistente vira bloqueado

    def add(self, atividade: Any, modelo: str, passo: str, ok: Any, detalhe: Any = "", captura: Any = None) -> Dict:
        if ok not in (OK, FALHA, BLOQUEADO, NA):
            ok = bool(ok)
        if ok is FALHA and bloqueio_dev(detalhe):
            ok = BLOQUEADO
            detalhe = f"{bloqueio_dev(detalhe)}. {detalhe}"
        elif ok is FALHA and self.migracoes and "does not exist" in str(detalhe):
            ok = BLOQUEADO
            detalhe = f"bloqueado: migrações {', '.join(self.migracoes)} faltam no dev. {detalhe}"
        linha = {"cenario": self.cenario, "atividade": atividade, "modelo": modelo, "passo": passo, "ok": ok,
                 "detalhe": self.anon(detalhe), "captura": captura}  # fmt: skip
        self.linhas.append(linha)
        marca = {True: "ok ", False: "FALHA", BLOQUEADO: "bloq", NA: "n/a"}[ok]
        print(f"  [{marca}] {atividade} · {modelo} · {passo}: {linha['detalhe'][:300]}", flush=True)
        return linha

    @contextlib.contextmanager
    def passo(self, atividade: Any, modelo: str, passo: str):
        """Bloco de um passo: se levantar, vira linha de falha (ou bloqueado: ccar) com o erro, e o cenário segue.
        Dentro, `r["ok"]`, `r["detalhe"]` e `r["captura"]` dizem o resultado (padrão: ok, sem detalhe)."""
        r = {"ok": OK, "detalhe": "", "captura": None}
        try:
            yield r
        except Exception as e:  # noqa: BLE001
            r["ok"] = FALHA  # `add` reclassifica como bloqueado (kit ccar ou migração que falta no dev)
            r["detalhe"] = f"{type(e).__name__}: {e}"
            traceback.print_exc()
        linha = self.add(atividade, modelo, passo, r["ok"], r["detalhe"], r["captura"])
        r["ok"] = linha["ok"]

    def salvar(self, extra: Optional[Dict] = None) -> Tuple[str, str]:
        pasta = os.path.join(SAIDA, "resultados")
        os.makedirs(pasta, exist_ok=True)
        cj = os.path.join(pasta, f"{self.cenario}.json")
        cm = os.path.join(pasta, f"{self.cenario}.md")
        with open(cj, "w", encoding="utf-8") as f:
            json.dump({"cenario": self.cenario, "linhas": self.linhas, **(extra or {})}, f, ensure_ascii=False,
                      indent=1, default=str)  # fmt: skip
        with open(cm, "w", encoding="utf-8") as f:
            f.write(tabela_md(self.linhas, titulo=f"Base offline · {self.cenario}"))
            if extra and extra.get("limpeza"):
                f.write("\n## Limpeza\n\n")
                lim = extra["limpeza"]
                f.write(f"Estado idêntico ao de antes: {'sim' if lim.get('ok') else 'NÃO'}\n\n")
                f.write("| Tabela | Antes | Depois |\n|---|---:|---:|\n")
                for t, (a, d) in sorted((lim.get("contagens") or {}).items()):
                    f.write(f"| {t} | {a} | {d} |\n")
                if lim.get("diferencas"):
                    f.write("\nDiferenças: " + "; ".join(lim["diferencas"]) + "\n")
        return cj, cm


def tabela_md(linhas: List[Dict], titulo: str = "Base offline") -> str:
    marca = {True: "ok", False: "**falha**", BLOQUEADO: "bloqueado: ccar", NA: "n/a"}
    saida = [f"# {titulo}\n", "| Cenário | Atividade | Modelo | Passo | Resultado | Detalhe | Captura |",
             "|---|---|---|---|---|---|---|"]  # fmt: skip
    for r in linhas:
        det = str(r.get("detalhe") or "").replace("|", "/").replace("\n", " ")
        cap = os.path.basename(r["captura"]) if r.get("captura") else ""
        ok = r["ok"] if r["ok"] in (BLOQUEADO, NA) else bool(r["ok"])
        saida.append(f"| {r['cenario']} | {r['atividade']} | {r['modelo']} | {r['passo']} | {marca[ok]} | {det} "
                     f"| {cap} |")  # fmt: skip
    return "\n".join(saida) + "\n"


# =====================================================================================================================
# Limpeza
# =====================================================================================================================
# Tabelas do Feixe que um cenário toca, filtradas pelos lotes dele (e pelas contas, em usuario_feixe). A ordem é a de
# apagar (filhas antes); a de repor é a inversa.
_ESCOPO = (
    ("cq_amostra", "id", "id_carga_trabalho = ANY(%(ct)s) OR id_cq_plano = ANY(%(pl)s)"),
    ("cq_inspecao", "id", "id_lote = ANY(%(lotes)s)"),
    ("carga_trabalho", "id", "id_lote_etapa = ANY(%(le)s)"),
    ("cq_plano", "id", "id_lote_etapa = ANY(%(le)s)"),
    ("fila_folha", "id", "id_lote_etapa = ANY(%(le)s)"),
    ("lote_etapa_hist", "id", "id_lote_etapa = ANY(%(le)s)"),
    ("lote_etapa", "id", "id_lote = ANY(%(lotes)s)"),
    ("lote", "id", "id = ANY(%(lotes)s)"),
    ("usuario_feixe", "usuario", "usuario = ANY(%(contas)s)"),
)


class Limpeza:
    """Retrato do que o cenário pode tocar, antes; no fim, desfaz tudo e confere que o estado voltou a ser o mesmo.

    - Tabelas do Feixe pelos lotes do cenário (`lotes`, mais os criados: `lote_criado`) e pelas contas (`contas`).
    - `sync_log`: as linhas novas das contas do cenário ou dos uuids das linhas do escopo.
    - Base cartográfica: `tabelas_base` [(esquema, tabela, filtro SQL ou "")], linha a linha pela chave `id`.
    - Linhas avulsas (`guardar`, ex.: uma etapa marcada repetível e desmarcada no fim).

    Desfaz como o administrador, com `session_replication_role = replica` (sem gatilhos do SGBC nem do Feixe), linha
    a linha: apaga as novas, repõe as mudadas e as apagadas exatamente como estavam."""

    def __init__(self, lotes: Iterable[int], contas_: Iterable[str],
                 tabelas_base: Iterable[Tuple[str, str, str]] = ()):  # fmt: skip
        self.lotes = sorted({int(x) for x in lotes})
        self.contas = sorted(set(contas_))
        self.tabelas_base = list(tabelas_base)
        self.avulsas: List[Tuple[str, str, Any]] = []  # (tabela qualificada, chave, valor)
        self._antes: Dict[str, Dict[str, str]] = {}
        self._avulsas_antes: Dict[Tuple[str, str, str], Optional[str]] = {}
        self._max_sync = 0
        self.relatorio: Dict[str, Any] = {}

    # --- retrato ----------------------------------------------------------------------------------------------------
    def _ids(self, cur) -> Dict[str, list]:
        lotes = list(self.lotes)
        cur.execute(f"SELECT id FROM {S}.lote_etapa WHERE id_lote = ANY(%s)", (lotes,))
        le = [r[0] for r in cur.fetchall()]
        cur.execute(f"SELECT id FROM {S}.carga_trabalho WHERE id_lote_etapa = ANY(%s)", (le,))
        ct = [r[0] for r in cur.fetchall()]
        cur.execute(f"SELECT id FROM {S}.cq_plano WHERE id_lote_etapa = ANY(%s)", (le,))
        pl = [r[0] for r in cur.fetchall()]
        return {"lotes": lotes, "le": le, "ct": ct, "pl": pl, "contas": list(self.contas)}

    def _retrato(self, cur, ids: Dict[str, list]) -> Dict[str, Dict[str, str]]:
        r: Dict[str, Dict[str, str]] = {}
        for tabela, chave, filtro in _ESCOPO:
            cur.execute(f"SELECT {chave}::text, t::text FROM {S}.{tabela} t WHERE {filtro}", ids)
            r[f"{S}.{tabela}"] = dict(cur.fetchall())
        for esquema, tabela, filtro in self.tabelas_base:
            cur.execute(f"SELECT id::text, t::text FROM {esquema}.{tabela} t" + (f" WHERE {filtro}" if filtro else ""))
            r[f"{esquema}.{tabela}"] = dict(cur.fetchall())
        return r

    def antes(self) -> None:
        conn = conectar_admin()
        try:
            cur = conn.cursor()
            self._antes = self._retrato(cur, self._ids(cur))
            cur.execute(f"SELECT coalesce(max(id), 0) FROM {S}.sync_log")
            self._max_sync = cur.fetchone()[0]
            conn.rollback()
        finally:
            conn.close()

    def lote_criado(self, id_lote: int) -> None:
        """Um lote criado pelo cenário (lote livre): entra no escopo e sai inteiro no fim."""
        if int(id_lote) not in self.lotes:
            self.lotes.append(int(id_lote))

    def guardar(self, tabela: str, chave: str, valor: Any) -> None:
        """Guarda uma linha avulsa (`tabela` qualificada) para repor no fim, antes de mudá-la."""
        conn = conectar_admin()
        try:
            cur = conn.cursor()
            cur.execute(f"SELECT t::text FROM {tabela} t WHERE {chave} = %s", (valor,))
            r = cur.fetchone()
            self._avulsas_antes[(tabela, chave, str(valor))] = r[0] if r else None
            self.avulsas.append((tabela, chave, valor))
            conn.rollback()
        finally:
            conn.close()

    # --- desfazer ---------------------------------------------------------------------------------------------------
    def desfazer(self) -> Dict[str, Any]:
        conn = conectar_admin()
        diferencas: List[str] = []
        try:
            cur = conn.cursor()
            cur.execute("SET session_replication_role = replica")
            ids = self._ids(cur)
            # Os uuids do escopo, para achar no sync_log as linhas que o push gravou.
            uuids: List[str] = []
            for tabela, _chave, filtro in _ESCOPO:
                cur.execute(
                    "SELECT column_name FROM information_schema.columns WHERE table_schema = %s AND table_name = %s "
                    "AND column_name = 'uuid'",
                    (S, tabela),
                )
                if cur.fetchone():
                    cur.execute(f"SELECT uuid::text FROM {S}.{tabela} WHERE {filtro}", ids)
                    uuids += [r[0] for r in cur.fetchall()]
            cur.execute(
                f"DELETE FROM {S}.sync_log WHERE id > %s AND (usuario = ANY(%s) OR uuid::text = ANY(%s))",
                (self._max_sync, list(self.contas), uuids),
            )
            sync_apagadas = cur.rowcount
            agora = self._retrato(cur, ids)
            ordem = [f"{S}.{t}" for t, _c, _f in _ESCOPO] + [f"{e}.{t}" for e, t, _f in self.tabelas_base]
            chaves = {f"{S}.{t}": c for t, c, _f in _ESCOPO}
            for tq in ordem:  # apagar: as novas e as mudadas
                chave = chaves.get(tq, "id")
                antes, atual = self._antes.get(tq, {}), agora.get(tq, {})
                fora = [k for k, v in atual.items() if antes.get(k) != v]
                if fora:
                    cur.execute(f"DELETE FROM {tq} WHERE {chave}::text = ANY(%s)", (fora,))
            for tq in reversed(ordem):  # repor: as mudadas e as apagadas, como estavam
                antes, atual = self._antes.get(tq, {}), agora.get(tq, {})
                for k, v in antes.items():
                    if atual.get(k) != v:
                        cur.execute(f"INSERT INTO {tq} SELECT (%s::{tq}).*", (v,))
            for (tabela, chave, valor), linha in self._avulsas_antes.items():
                cur.execute(f"DELETE FROM {tabela} WHERE {chave}::text = %s", (valor,))
                if linha is not None:
                    cur.execute(f"INSERT INTO {tabela} SELECT (%s::{tabela}).*", (linha,))
            conn.commit()
            # Conferência: o retrato de agora é igual ao de antes, tabela a tabela.
            cur = conn.cursor()
            depois = self._retrato(cur, self._ids(cur))
            contagens = {}
            for tq in ordem:
                a, d = self._antes.get(tq, {}), depois.get(tq, {})
                contagens[tq] = (len(a), len(d))
                if a != d:
                    mudadas = sum(1 for k in set(a) & set(d) if a[k] != d[k])
                    diferencas.append(f"{tq}: {len(set(a) ^ set(d))} chaves e {mudadas} linhas diferentes")
            for (tabela, chave, valor), linha in self._avulsas_antes.items():
                cur.execute(f"SELECT t::text FROM {tabela} t WHERE {chave}::text = %s", (valor,))
                r = cur.fetchone()
                if (r[0] if r else None) != linha:
                    diferencas.append(f"{tabela} {chave}={valor} não voltou")
            cur.execute(
                f"SELECT count(*) FROM {S}.sync_log WHERE id > %s AND usuario = ANY(%s)", (self._max_sync, self.contas)
            )
            sobra_sync = cur.fetchone()[0]
            if sobra_sync:
                diferencas.append(f"sync_log: {sobra_sync} linhas das contas do cenário sobraram")
            conn.rollback()
        except Exception as e:  # noqa: BLE001
            conn.rollback()
            diferencas.append(f"erro ao desfazer: {e}")
            contagens = {}
            sync_apagadas = 0
            traceback.print_exc()
        finally:
            conn.close()
        self.relatorio = {"ok": not diferencas, "contagens": contagens, "diferencas": diferencas,
                          "sync_log_apagadas": sync_apagadas}  # fmt: skip
        return self.relatorio


# =====================================================================================================================
# Supervisor: montar a folha pelas funções do Feixe
# =====================================================================================================================
class Supervisor:
    """O supervisor montando o trabalho pelas funções do próprio Feixe (`fluxos`, `cargas`, `filas`, `lotes`, `cq`),
    numa transação por chamada, como as rotas do painel. Conecta como o administrador do dev."""

    def __init__(self, bat: Bateria):
        self.bat = bat
        self.amb = bat.amb
        self.usuario, self.senha = credencial_admin()

    def tx(self):
        from feixe.core import db

        return db.transacao(self.amb, self.usuario, self.senha, timeout_conexao=8)

    # --- passagens --------------------------------------------------------------------------------------------------
    def passagem_aberta(self, id_lote: int) -> Optional[Dict]:
        with self.tx() as ex:
            return ex.um(
                "SELECT le.id, le.id_fluxo_etapa, le.situacao, le.revisao, fe.nome AS etapa, fe.fase "
                f"FROM {S}.lote_etapa le JOIN {S}.fluxo_etapa fe ON fe.id = le.id_fluxo_etapa WHERE le.id_lote = %s "
                "AND le.situacao IN ('pendente', 'em_andamento')",
                (id_lote,),
            )

    def concluir_aberta(self, id_lote: int, observacao: str = "bateria: concluída para seguir") -> Optional[int]:
        """Conclui (ou pula, se ainda a iniciar e não obrigatória; senão inicia e conclui) a passagem aberta do lote."""
        from feixe.core.dados import fluxos

        p = self.passagem_aberta(id_lote)
        if not p:
            return None
        with self.tx() as ex:
            if p["situacao"] == "pendente":
                try:
                    fluxos.acao(ex, UF, p["id"], "pular", observacao)
                    return p["id"]
                except Exception:  # noqa: BLE001 - obrigatória: inicia e conclui
                    fluxos.acao(ex, UF, p["id"], "iniciar", observacao)
            fluxos.acao(ex, UF, p["id"], "concluir", observacao)
        return p["id"]

    def nova_passagem(self, id_lote: int, id_fluxo_etapa: int, observacao: str = "bateria",
                      expor_ocorrencias: bool = False) -> int:  # fmt: skip
        """`fluxos.nova_passagem` (conclua antes a aberta com `concluir_aberta`). Etapa não repetível já feita:
        marque com `repetivel(id_fluxo_etapa)`, que a limpeza desmarca."""
        from feixe.core.dados import fluxos

        with self.tx() as ex:
            return fluxos.nova_passagem(ex, UF, id_lote, id_fluxo_etapa, observacao, expor_ocorrencias)["id_lote_etapa"]

    def repetivel(self, lim: Limpeza, id_fluxo_etapa: int) -> None:
        lim.guardar(f"{S}.fluxo_etapa", "id", id_fluxo_etapa)
        with self.tx() as ex:
            ex.executar(f"UPDATE {S}.fluxo_etapa SET repetivel = true WHERE id = %s", (id_fluxo_etapa,))

    def acao(self, id_lote_etapa: int, qual: str, observacao: str = "bateria") -> Dict:
        """`fluxos.acao`: iniciar, concluir, pular, reabrir, gcq."""
        from feixe.core.dados import fluxos

        with self.tx() as ex:
            return fluxos.acao(ex, UF, id_lote_etapa, qual, observacao)

    def preparar(self, id_lote_etapa: int) -> Dict:
        """`cargas.preparar`: grade, amostras de CQ, carga da folha da correção de inspeção, ou início direto."""
        from feixe.core.dados import cargas

        with self.tx() as ex:
            return cargas.preparar(ex, UF, [id_lote_etapa])

    def lote_livre(self, lim: Limpeza, id_fluxo: int, nome: str, wkt: str) -> Tuple[int, int]:
        """`lotes.criar_livre` (polígono em 4674): (id_lote, id_lote_etapa da primeira passagem)."""
        from feixe.core.dados import lotes

        with self.tx() as ex:
            r = lotes.criar_livre(ex, UF, id_fluxo, nome, wkt, [PROJETO])
        c = r["criados"][0]
        lim.lote_criado(c["id_lote"])
        return c["id_lote"], c["id_lote_etapa"]

    # --- cargas -----------------------------------------------------------------------------------------------------
    def cargas(self, id_lote_etapa: int) -> List[Dict]:
        """As cargas da passagem: id, uuid, geocodigo, id_atividade, responsavel, concluido, geom (WKB) e o centro."""
        with self.tx() as ex:
            return ex.todos(
                "SELECT id, uuid::text AS uuid, geocodigo, id_atividade, responsavel, concluido, id_cq_plano, "
                "ST_AsBinary(geom) AS wkb, ST_X(ST_Centroid(geom)) AS x, ST_Y(ST_Centroid(geom)) AS y "
                f"FROM {S}.carga_trabalho WHERE id_lote_etapa = %s ORDER BY geocodigo, id",
                (id_lote_etapa,),
            )

    def cargas_com_feicoes(self, id_lote_etapa: int, esquema: str, tabela: str, ids: Sequence[int]) -> Dict[int, int]:
        """{id da feição da base: id da carga da passagem que a contém}."""
        with self.tx() as ex:
            return {
                r["fid"]: r["carga"]
                for r in ex.todos(
                    f"SELECT b.id AS fid, c.id AS carga FROM {esquema}.{tabela} b JOIN {S}.carga_trabalho c "
                    "ON c.id_lote_etapa = %s AND ST_Intersects(c.geom, b.geom) WHERE b.id = ANY(%s) ORDER BY c.id",
                    (id_lote_etapa, list(ids)),
                )
            }

    def pendentes(self, conta: str) -> List[Dict]:
        """O que a conta já tem pendente em passagens abertas (as contas de teste são cópias de pessoas reais e podem
        estar com cargas de outras folhas: isso entra na área do Modo Offline delas e segura a fila)."""
        with self.tx() as ex:
            return ex.todos(
                f"SELECT c.id_atividade, le.id_lote, count(*) AS n FROM {S}.carga_trabalho c JOIN {S}.lote_etapa le "
                "ON le.id = c.id_lote_etapa WHERE c.responsavel = %s AND NOT c.concluido "
                "AND le.situacao IN ('pendente', 'em_andamento') GROUP BY 1, 2 ORDER BY 1, 2",
                (conta,),
            )

    def atribuir(self, conta: Optional[str], ids: Optional[List[int]] = None,
                 lote_etapas: Optional[List[int]] = None) -> Dict:  # fmt: skip
        """`cargas.atribuir` (o Distribuir carga a carga)."""
        from feixe.core.dados import cargas

        with self.tx() as ex:
            return cargas.atribuir(ex, UF, conta, ids=ids, lote_etapas=lote_etapas)

    def distribuir(self, id_lote_etapa: int, conta: str) -> Dict:
        """`filas.distribuir_uma` (o Distribuir da folha: na hora, se a pessoa está livre; senão, na fila)."""
        from feixe.core.dados import filas

        with self.tx() as ex:
            return filas.distribuir_uma(ex, UF, id_lote_etapa, conta)

    def enfileirar(self, id_lote_etapa: int, conta: str, puxar_agora: bool = True) -> Dict:
        """`filas.adicionar`: a folha no fim da fila da pessoa (anda na hora só se ela está sem carga na trilha)."""
        from feixe.core.dados import filas

        with self.tx() as ex:
            return filas.adicionar(ex, UF, conta, id_lote_etapa, puxar_agora)

    def carga_manual(self, id_lote_etapa: int, id_atividade: int, wkt: Optional[str] = None,
                     responsavel: Optional[str] = None) -> int:  # fmt: skip
        """Carga manual como o supervisor insere hoje (revisão, correção topológica): sem `wkt`, a folha inteira (a
        articulação SCN do lote, ou a geometria do lote livre). Volta o id."""
        from feixe.core.dados import novo_uuid

        with self.tx() as ex:
            if wkt:
                geom_sql, params = "ST_Multi(ST_GeomFromText(%s, 4674))", (wkt,)
            else:
                geom_sql = (
                    f"(SELECT ST_Multi(coalesce(l.geom, ar.geom)) FROM {S}.lote_etapa le JOIN {S}.lote l "
                    "ON l.id = le.id_lote LEFT JOIN mapcartctrl.t_articulacao_scn ar "
                    "ON ar.id_articulacao_scn = l.id_articulacao_scn WHERE le.id = %s)"
                )
                params = (id_lote_etapa,)
            return ex.um(
                f"INSERT INTO {S}.carga_trabalho (uuid, id_lote_etapa, id_atividade, responsavel, geom) "
                f"VALUES (%s, %s, %s, %s, {geom_sql}) RETURNING id",
                (novo_uuid(), id_lote_etapa, id_atividade, responsavel) + params,
            )["id"]

    def concluir_cargas(self, ids: List[int]) -> None:
        """Marca cargas como concluídas (o que a pessoa faria pela barra; aqui, para montar a situação)."""
        with self.tx() as ex:
            ex.executar(f"UPDATE {S}.carga_trabalho SET concluido = true WHERE id = ANY(%s)", (list(ids),))

    def ocorrencia(self, id_lote: int, id_lote_etapa_cq: int, x: float, y: float, elemento: str,
                   anotacao: str = "bateria") -> str:  # fmt: skip
        """Uma ocorrência de inspeção na folha (como o avaliador registra), para a correção de inspeção ter o que
        tratar. Volta o uuid."""
        from feixe.core.dados import novo_uuid

        u = novo_uuid()
        with self.tx() as ex:
            ex.executar(
                f"INSERT INTO {S}.cq_inspecao (uuid, id_lote, id_lote_etapa, uf, elemento, geom, anotacao) "
                "VALUES (%s, %s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4674), %s)",
                (u, id_lote, id_lote_etapa_cq, UF, elemento, x, y, anotacao),
            )
        return u

    def amostras(self, id_lote_etapa: int) -> List[Dict]:
        """As amostras de CQ da passagem: carga, atividade, amostra, responsável, geom e centro."""
        with self.tx() as ex:
            return ex.todos(
                "SELECT c.id, c.id_atividade, a.id AS amostra, c.responsavel, ST_AsBinary(c.geom) AS wkb, "
                f"ST_X(ST_Centroid(c.geom)) AS x, ST_Y(ST_Centroid(c.geom)) AS y FROM {S}.carga_trabalho c "
                f"JOIN {S}.cq_amostra a ON a.id_carga_trabalho = c.id WHERE c.id_lote_etapa = %s "
                "ORDER BY c.id_atividade, c.geocodigo",
                (id_lote_etapa,),
            )


# =====================================================================================================================
# Diálogos respondidos por roteiro
# =====================================================================================================================
DEVOLVER, ESCOLHER, RECUSAS, MAPA, AGORA_NAO = "devolver", "escolher", "recusas", "mapa", "agora_nao"


class Roteiro:
    """As respostas da pessoa aos diálogos da base offline, em fila, e o que cada diálogo mostrou (com captura).

    - `levar`: no Modo Offline, True = Converter, False = Cancelar.
    - `devolver`: as escolhas no diálogo Devolver, na ordem em que ele abre: DEVOLVER, ESCOLHER, RECUSAS, MAPA ou
      AGORA_NAO. Acabou a lista: Ainda não.
    - `recusas`: no diálogo das recusas, uma resposta por abertura: ("corrigir", i) ou ("desfazer", [i, ...]) ou
      ("pronto",).
    - `escolher`: nos conflitos, um {índice: "minha" | "outra"} por abertura (faltando: "minha").
    - `pergunta`: as respostas a QMessageBox.question e às perguntas da base levada (`controle.perguntar`: Yes =
      o botão com o verbo, como "Continuar editando" ou "Salvar e continuar"; padrão: Yes).
    - `destino`: no Modo Offline, o local escolhido em "Selecione um local para salvar o projeto offline" (o
      pendrive; a pasta `<Atividade> - Offline - <data>` é criada dentro dele). Sem ele, fica o sugerido pelo diálogo
      (a pasta do projeto). O Converter passa pela conferência do próprio diálogo: local que não serve deixa o
      diálogo aberto com o motivo, e o roteiro responde Cancelar.
    - `senha`: a senha digitada no diálogo "senha da conta do pacote" (testada no banco pelo próprio diálogo). None:
      Cancelar.
    No fim do envio (pasta devolvida), o resumo fecha pelo botão dele e o Feixe abre o projeto original (ou um em
    branco, se ele não está nesta máquina), renomeia a pasta para `<Atividade> - Sincronizado - <data>` e a manda para
    a Lixeira, que aqui é de mentira (`LIXEIRA`: nada vai para a Lixeira do computador). A caixa do desfecho entra
    em `mensagens`.

    `vistos`: [{dialogo, captura, textos}] na ordem; `mensagens`: os QMessageBox.information."""

    def __init__(self, anon: Anonimizador, pasta: str, prefixo: str, levar: bool = True,
                 devolver: Sequence[str] = (), recusas: Sequence[tuple] = (), escolher: Sequence[Dict] = (),
                 pergunta: Sequence[int] = (), destino: Optional[str] = None,
                 senha: Optional[str] = None):  # fmt: skip
        self.anon, self.pasta, self.prefixo = anon, pasta, prefixo
        self.levar = levar
        self.destino = destino
        self.senha = senha
        self.devolver = list(devolver)
        self.recusas = list(recusas)
        self.escolher = list(escolher)
        self.pergunta = list(pergunta)
        self.vistos: List[Dict] = []
        self.mensagens: List[str] = []

    def _ver(self, nome: str, w: QWidget) -> str:
        n = len(self.vistos) + 1
        caminho = os.path.join(self.pasta, f"{self.prefixo}-{n}-{nome}.png")
        textos = capturar_widget(w, caminho, self.anon)
        self.vistos.append({"dialogo": nome, "captura": caminho, "textos": textos})
        return caminho

    def instalar(self):
        """Troca os exec_ dos diálogos e os QMessageBox pelo roteiro; devolve a função que desfaz."""
        from feixe.base_offline import controle, dialogos
        from feixe.ui import barra as ui_barra

        rot = self
        orig = {
            "levar": dialogos.DialogoLevar.exec_, "devolver": dialogos.DialogoDevolver.exec_,
            "recusas": dialogos.DialogoRecusas.exec_, "escolher": dialogos.escolher,
            "resumo": dialogos.DialogoResumo.exec_, "senha": ui_barra.DialogoCredenciais.exec_,
            "question": QMessageBox.question, "information": QMessageBox.information,
            "perguntar": controle.perguntar, "informar": controle.informar,
            "salvar": QFileDialog.getSaveFileName, "pasta": QFileDialog.getExistingDirectory,
            "lixeira": QFile.moveToTrash,
        }  # fmt: skip

        def levar(dlg):
            if rot.destino:  # "Escolher…": a pasta que a pessoa escolheu
                os.makedirs(rot.destino, exist_ok=True)
                dlg._escolher()
            rot._ver("trabalhar-offline", dlg)
            if not rot.levar:
                return 0
            dlg._levar()  # a conferência da pasta do próprio diálogo
            if dlg.result() != 1:
                rot.mensagens.append("o diálogo não aceitou a pasta: " + rot.anon(dlg._erro.text()))
                rot._ver("trabalhar-offline-pasta-recusada", dlg)
                return 0
            return 1

        def pasta(*a, **k):
            return rot.destino or ""

        def resumo(dlg):
            rot._ver("resumo", dlg)
            rot.mensagens.append(f"fechou o resumo em {dlg.fechar.text()}")
            dlg.fechar.click()
            return 1

        def senha(dlg):
            conta = dlg.ed_usuario.text()
            if rot.senha is not None:
                dlg.ed_senha.setText(rot.senha)
            rot._ver("senha", dlg)  # a captura troca a conta por "Pessoa N" no campo: volta a de verdade
            dlg.ed_usuario.setText(conta)
            if rot.senha is None:
                return 0
            dlg._ao_aceitar()  # testa no banco, como o botão Testar
            return 1 if dlg.result() == 1 else 0

        def devolver(dlg):
            rot._ver("devolver", dlg)
            acao = rot.devolver.pop(0) if rot.devolver else AGORA_NAO
            if acao == AGORA_NAO:
                return 0
            # O botão verde só envia quando não falta escolha nem recusa aberta (senão ele escolhe ou resolve).
            if acao == DEVOLVER and dlg.acao_principal != dialogos.DialogoDevolver.DEVOLVER:
                rot.mensagens.append("o botão verde ainda não enviava (escolha ou recusa aberta): respondeu Ainda não")
                return 0
            dlg.acao = acao
            return 1

        def recusas(dlg):
            rot._ver("recusas", dlg)
            r = rot.recusas.pop(0) if rot.recusas else ("pronto",)
            if r[0] == "corrigir":
                dlg.corrigir = r[1]
            elif r[0] == "desfazer":
                for i in r[1]:
                    dlg.desfazer[i] = True
            return 1

        def escolher(parent, itens):
            d = dialogos.DialogoEscolher(parent, itens)
            rot._ver("escolher", d)
            pedido = rot.escolher.pop(0) if rot.escolher else {}
            return {i: pedido.get(i, "minha") for i in range(len(itens))}

        def question(parent, titulo, texto, *a, **k):
            rot.mensagens.append(rot.anon(texto))
            caixa = QMessageBox(QMessageBox.Question, titulo, texto, QMessageBox.Yes | QMessageBox.No)
            rot._ver("pergunta", caixa)
            return rot.pergunta.pop(0) if rot.pergunta else QMessageBox.Yes

        def information(parent, titulo, texto, *a, **k):
            rot.mensagens.append(rot.anon(texto))
            return QMessageBox.Ok

        def perguntar(janela, texto, sim, nao, *a, **k):
            """As perguntas da base levada (botões com verbo): a resposta do roteiro, Yes = `sim`."""
            rot.mensagens.append(rot.anon(texto))
            caixa = QMessageBox(QMessageBox.Question, "Feixe", texto, QMessageBox.NoButton)
            caixa.addButton(sim, QMessageBox.AcceptRole)
            caixa.addButton(nao, QMessageBox.RejectRole)
            rot._ver("pergunta", caixa)
            return (rot.pergunta.pop(0) if rot.pergunta else QMessageBox.Yes) == QMessageBox.Yes

        def informar(janela, texto, *a, **k):
            rot.mensagens.append(rot.anon(texto))

        def salvar(*a, **k):
            rot.mensagens.append("pediu onde salvar o projeto (não devia: o projeto já tem arquivo)")
            return "", ""

        def lixeira(caminho):
            """A Lixeira de mentira: a pasta vai para `LIXEIRA` (com um número, para não misturar duas)."""
            os.makedirs(LIXEIRA, exist_ok=True)
            destino = os.path.join(LIXEIRA, f"{len(os.listdir(LIXEIRA)) + 1:03d}-{os.path.basename(caminho)}")
            shutil.move(caminho, destino)
            rot.mensagens.append(f"a pasta {os.path.basename(caminho)} foi para a Lixeira")
            return True, destino

        dialogos.DialogoLevar.exec_ = levar
        dialogos.DialogoResumo.exec_ = resumo
        ui_barra.DialogoCredenciais.exec_ = senha
        QFileDialog.getExistingDirectory = staticmethod(pasta)
        dialogos.DialogoDevolver.exec_ = devolver
        dialogos.DialogoRecusas.exec_ = recusas
        dialogos.escolher = escolher
        QMessageBox.question = staticmethod(question)
        QMessageBox.information = staticmethod(information)
        controle.perguntar = perguntar
        controle.informar = informar
        QFileDialog.getSaveFileName = staticmethod(salvar)
        QFile.moveToTrash = staticmethod(lixeira)
        assert controle.dialogos is dialogos

        def desfazer():
            dialogos.DialogoLevar.exec_ = orig["levar"]
            dialogos.DialogoResumo.exec_ = orig["resumo"]
            ui_barra.DialogoCredenciais.exec_ = orig["senha"]
            QFileDialog.getExistingDirectory = orig["pasta"]
            dialogos.DialogoDevolver.exec_ = orig["devolver"]
            dialogos.DialogoRecusas.exec_ = orig["recusas"]
            dialogos.escolher = orig["escolher"]
            QMessageBox.question = orig["question"]
            QMessageBox.information = orig["information"]
            controle.perguntar = orig["perguntar"]
            controle.informar = orig["informar"]
            QFileDialog.getSaveFileName = orig["salvar"]
            QFile.moveToTrash = orig["lixeira"]

        return desfazer


# =====================================================================================================================
# Plugin sem janela
# =====================================================================================================================
class _MensagensBarra:
    """A barra de mensagens do QGIS: guarda (título, texto, nível) do que o plugin diria à pessoa."""

    def __init__(self):
        self.mensagens: List[Tuple[str, str, int]] = []

    def pushMessage(self, titulo, texto="", nivel=0, duracao=0, *a):  # noqa: N802 - API do QGIS
        self.mensagens.append((str(titulo), str(texto), int(nivel)))

    def textos(self) -> List[str]:
        return [t for _ti, t, _n in self.mensagens]


class _Canvas:
    """O mapa, sem janela: a extensão pedida, os centros e as piscadas."""

    def __init__(self):
        self.s = QgsMapSettings()
        self.s.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4674"))
        self.s.setOutputSize(QSize(1200, 800))
        self.s.setExtent(QgsRectangle(-60, -30, -59.9, -29.9))
        self.extensoes: List[QgsRectangle] = []
        self.piscadas: List[Any] = []
        self.ferramenta = None

    def mapSettings(self):  # noqa: N802
        return self.s

    def extent(self):
        return self.s.extent()

    def setCenter(self, p):  # noqa: N802
        e = self.s.extent()
        w, h = e.width() / 2, e.height() / 2
        self.s.setExtent(QgsRectangle(p.x() - w, p.y() - h, p.x() + w, p.y() + h))

    def setExtent(self, ret):  # noqa: N802
        self.s.setExtent(ret)
        self.extensoes.append(QgsRectangle(ret))

    def refresh(self):
        pass

    def flashFeatureIds(self, camada, ids):  # noqa: N802
        self.piscadas.append((camada.name(), list(ids)))

    def flashGeometries(self, geoms, crs=None):  # noqa: N802
        self.piscadas.append(("geometrias", len(geoms)))

    def mapTool(self):  # noqa: N802
        return self.ferramenta

    def setMapTool(self, f):  # noqa: N802
        self.ferramenta = f

    def unsetMapTool(self, f):  # noqa: N802
        self.ferramenta = None


class _Iface:
    def __init__(self):
        self.barra = _MensagensBarra()
        self.canvas = _Canvas()
        self.ativa = None
        self.plugin = None  # o FeixePlugin desta iface (para o readProject de `addProject`)
        self.abertos: List[str] = []

    def addProject(self, caminho):  # noqa: N802
        """Abrir um projeto (o botão Abrir o projeto original, ou Abrir o trabalho offline): lê o arquivo e avisa a
        base offline, como o sinal readProject faz no plugin."""
        self.abertos.append(caminho)
        ok = QgsProject.instance().read(caminho)
        if ok and self.plugin is not None and self.plugin.base is not None:
            self.plugin.base.projeto_aberto()
        return ok

    def newProject(self, perguntar=False):  # noqa: N802
        """Um projeto em branco (o fim do envio sem o projeto original nesta máquina)."""
        self.abertos.append("")
        QgsProject.instance().clear()

    def messageBar(self):  # noqa: N802
        return self.barra

    def mapCanvas(self):  # noqa: N802
        return self.canvas

    def mainWindow(self):  # noqa: N802
        return None

    def layerTreeView(self):  # noqa: N802
        return None

    def setActiveLayer(self, camada):  # noqa: N802
        self.ativa = camada

    def activeLayer(self):  # noqa: N802
        return self.ativa


class _Rotulo:
    texto = ""

    def setText(self, t):  # noqa: N802
        self.texto = t


class Saida(dict):
    """O que um Modo Offline ou Devolver produziu: `mensagens` (da barra do QGIS, novas), `vistos` (diálogos),
    `perguntas`, `gpkg` (o pacote ativo depois), `area` (QgsGeometry usada, no Modo Offline), `folhas`, `camadas`
    (do pacote), `erro` (exceção inesperada) e, depois do fim do envio, `enviada` (onde a pasta foi parar) e
    `lixeira`."""

    def __getattr__(self, k):
        return self.get(k)


class Pessoa:
    """Uma pessoa de teste no QGIS: o plugin com iface falsa, o workspace dela (temporário) e o projeto QGIS com as
    camadas da base que ela usa. Só uma pessoa ativa por vez (o QgsProject e a credencial do Feixe são únicos)."""

    def __init__(self, bat: Bateria, conta: str, rotulo: str):
        self.bat = bat
        self.conta = conta
        self.rotulo = rotulo
        self.slug = rotulo.lower().replace(" ", "")
        self.cod_usuario = cod_usuario(conta)
        bat.anon.registrar(conta, rotulo)
        self.maquina: Optional[Maquina] = None
        self.p = None
        self.base = None
        self.camadas_base: Dict[str, QgsVectorLayer] = {}
        self.projeto_arquivo = os.path.join(TEMP, "projetos", f"{bat.cenario}-{self.slug}.qgz")

    # --- sessão -----------------------------------------------------------------------------------------------------
    def entrar(self, senha: Optional[str] = None, maquina: Optional[Maquina] = None) -> Pessoa:
        """Abre "o QGIS" da pessoa: credencial do Feixe, workspace, plugin e a base offline. Projeto vazio.

        Sem `maquina`, o computador de sempre da bateria (raiz `<temp>/feixe`) com a conta da pessoa configurada. Com
        uma `Maquina`, o computador dela: a raiz ~/.feixe e a conta configurada nele (a da pessoa, outra ou nenhuma).
        O workspace da máquina só abre quando a conta configurada é a da pessoa."""
        from feixe.base_offline.controle import BaseOffline
        from feixe.core import config, db
        from feixe.core import conta as contamod
        from feixe.plugin import FeixePlugin
        from feixe.server.api import Contexto
        from feixe.sync.workspace import Workspace
        from feixe.ui.barra import BarraFeixe

        self.bat.sair_todos()
        QgsProject.instance().clear()
        amb = self.bat.amb
        contamod.atual.largar_pacote()
        contamod.atual.esquecer_senhas()
        self.maquina = maquina
        if maquina is None:
            _RAIZ_MAQUINA[0] = os.path.join(TEMP, "feixe")
            config.salvar_credenciais(amb, self.conta, senha or _senha_teste())
        else:
            maquina.ativar(amb)
        db.esquecer()
        if contamod.atual.conta(amb) == self.conta:
            Workspace.abrir(amb.nome, self.conta, UF).fechar()  # na raiz da máquina ativa
        p = FeixePlugin(_Iface())
        p.amb = amb
        p._wse.amb = amb
        p.servidor = True
        p.rotulo_status = _Rotulo()
        p.barra = BarraFeixe(amb, None)
        ctx = Contexto(
            consultar=lambda sql, params=None: db.consultar(amb, sql, params),
            transacao=lambda: db.transacao(amb, timeout_conexao=5),
            workspace=p.workspace, online=lambda: p.sinc.online, eu_guardado=p._eu_guardado,
            publicar=lambda e, d: None, qgis=lambda nome, *a: p.acoes_qgis[nome](*a),
        )  # fmt: skip
        p.ctx = ctx
        p.base = BaseOffline(p, QIcon())
        p.iface.plugin = p
        p._wse.abrir_gravado()
        self.p, self.base = p, p.base
        self.bat.ativa = self
        return self

    @property
    def ws(self):
        """O workspace que vale agora para a pessoa (o da máquina ou o da pasta portátil aberta)."""
        return self.p._ws if self.p is not None else None

    def sair(self) -> None:
        from feixe.core import conta as contamod

        if self.base is not None:
            with contextlib.suppress(Exception):
                self.base.encerrar()
        if self.p is not None:
            with contextlib.suppress(Exception):
                self.p._wse.fechar(checkpoint=True)
            contamod.atual.largar_pacote()
        self.p = self.base = None

    def tx(self):
        """Transação no banco como a pessoa (o login dela)."""
        from feixe.core import db

        return db.transacao(self.bat.amb, self.conta, _senha_teste(), timeout_conexao=5)

    def mensagens(self) -> List[str]:
        return self.p.iface.barra.textos()

    def sincronizar(self) -> Dict:
        """Push e pull do workspace da pessoa (o escopo dela)."""
        return self.p.sinc.sincronizar()

    def eu(self) -> Dict:
        return self.p.ctx.eu()

    def montar(self) -> Dict:
        """O botão Carregar as camadas do Feixe (grupo Feixe, todos os modos que a pessoa tem)."""
        from feixe.server.rotas import camadas as rotas_camadas

        return rotas_camadas.montar(self.p.ctx)

    def modo_execucao(self, id_atividade: Optional[int] = None) -> Optional[Dict]:
        """Modo Executar e, com `id_atividade`, o subgrupo dela como atividade ativa (o botão da atividade)."""
        from feixe.core import camadas

        camadas.modo("execucao")
        if id_atividade is not None:
            camadas.ativar(camadas.chave_da_atividade(id_atividade))
        return camadas.ativa()

    def modo_avaliar(self, id_atividade: Optional[int] = None) -> Optional[Dict]:
        """Modo Avaliar e, com `id_atividade`, o elemento ativo (a atividade de CQ)."""
        from feixe.core import camadas

        camadas.modo("cq")
        if id_atividade is not None:
            camadas.ativar_elemento(id_atividade)
        return camadas.ativa_cq()

    # --- projeto ----------------------------------------------------------------------------------------------------
    def projeto_base(self, tabelas: Iterable[Tuple[str, str]], salvar: bool = True) -> Dict[str, QgsVectorLayer]:
        """Acrescenta ao projeto as camadas da base que a pessoa usa (PostgreSQL, pela conexão do Feixe), num grupo
        "Base", com um estilo próprio (para conferir que volta igual), e salva o projeto num arquivo temporário."""
        from feixe.core import config

        amb = self.bat.amb
        raiz = QgsProject.instance().layerTreeRoot()
        grupo = raiz.findGroup("Base") or raiz.addGroup("Base")
        for esquema, tabela in tabelas:
            geo = consultar_admin(
                "SELECT f_geometry_column AS g, srid, type FROM geometry_columns WHERE f_table_schema = %s "
                "AND f_table_name = %s",
                (esquema, tabela),
            )
            uri = QgsDataSourceUri()
            uri.setConnection(amb.host, str(amb.porta), amb.banco, "", "", QgsDataSourceUri.SslPrefer,
                              config.authcfg_id(amb))  # fmt: skip
            uri.setDataSource(esquema, tabela, geo[0]["g"] if geo else "geom", "", "id")
            if geo:
                uri.setSrid(str(geo[0]["srid"]))
            camada = QgsVectorLayer(uri.uri(False), tabela, "postgres")
            if not camada.isValid():
                raise RuntimeError(f"a camada {esquema}.{tabela} não abriu: {camada.dataProvider().error().message()}")
            estilizar(camada)
            QgsProject.instance().addMapLayer(camada, False)
            grupo.addLayer(camada)
            self.camadas_base[tabela] = camada
        if salvar:
            self.salvar_projeto()
        return self.camadas_base

    def salvar_projeto(self, caminho: Optional[str] = None) -> str:
        caminho = caminho or self.projeto_arquivo
        os.makedirs(os.path.dirname(caminho), exist_ok=True)
        proj = QgsProject.instance()
        proj.setFileName(caminho)
        if not proj.write():
            raise RuntimeError(f"não salvou o projeto: {proj.error()}")
        return caminho

    def reabrir_projeto(self, caminho: Optional[str] = None) -> None:
        """Fecha o projeto (sem salvar) e abre o arquivo de novo, como a pessoa faria (sem `caminho`, o arquivo do
        projeto aberto agora: depois do Modo Offline, a cópia na pasta portátil). Não avisa a base offline: chame
        `projeto_aberto` depois, como o sinal readProject faria no plugin."""
        proj = QgsProject.instance()
        caminho = caminho or proj.fileName() or self.projeto_arquivo
        proj.clear()
        if not proj.read(caminho):
            raise RuntimeError(f"não abriu o projeto: {proj.error()}")
        self.camadas_base = {}
        for c in proj.mapLayers().values():
            if isinstance(c, QgsVectorLayer) and c.customProperty("feixe/papel") is None:
                self.camadas_base.setdefault(c.name(), c)

    def camada(self, nome: str) -> QgsVectorLayer:
        """A camada da base pelo nome (a mesma camada, no banco ou no pacote)."""
        for c in QgsProject.instance().mapLayersByName(nome):
            return c
        raise KeyError(nome)

    # --- Modo Offline e Devolver -------------------------------------------------------------------------------
    def _rodar(self, prefixo: str, fn: Callable[[], None], **roteiro) -> Saida:
        from feixe.base_offline import controle
        from feixe.base_offline import pacote as pac
        from feixe.base_offline import projeto as prj

        rot = Roteiro(self.bat.anon, self.bat.pasta_capturas, prefixo, **roteiro)
        antes = len(self.p.iface.barra.mensagens)
        areas: List[QgsGeometry] = []
        area_orig = prj.area

        def area(folhas):
            g = area_orig(folhas)
            areas.append(g)
            return g

        prj.area = area
        desfazer = rot.instalar()
        erro = None
        fim_antes = self.base.ultimo_fim
        try:
            fn()
            self.esperar_fim()  # com o roteiro ainda valendo: o resumo e a caixa do fim do envio
        except Exception as e:  # noqa: BLE001
            erro = f"{type(e).__name__}: {e}"
            traceback.print_exc()
        finally:
            desfazer()
            prj.area = area_orig
            QApplication.processEvents()
        assert controle.prj is prj
        gpkg = self.base.gpkg_ativo()
        novas = self.p.iface.barra.mensagens[antes:]
        s = Saida(
            mensagens=[self.bat.anon(t) for _ti, t, _n in novas], niveis=[n for _ti, _t, n in novas],
            vistos=rot.vistos, perguntas=rot.mensagens, gpkg=gpkg, area=areas[-1] if areas else None,
            erro=erro, folhas=(pac.info(gpkg).get("folhas") if gpkg else None),
            camadas=(pac.camadas(gpkg) if gpkg else []), pasta=self.base._pasta_ativa(),
            projeto=QgsProject.instance().fileName(), enviada=None, lixeira=False,
        )  # fmt: skip
        f = self.base.ultimo_fim
        if f is not None and f is not fim_antes:  # houve o fim do envio: onde a pasta foi parar
            s["enviada"] = f.onde if not f.lixeira else self._na_lixeira(f.onde)
            s["lixeira"] = f.lixeira
        return s

    @staticmethod
    def _na_lixeira(caminho: str) -> Optional[str]:
        nome = os.path.basename(caminho)
        itens = sorted(n for n in os.listdir(LIXEIRA) if n.split("-", 1)[-1] == nome) if os.path.isdir(LIXEIRA) else []
        return os.path.join(LIXEIRA, itens[-1]) if itens else None

    def esperar_fim(self, segundos: float = 30.0) -> None:
        """Roda o laço de eventos até o fim do envio (agendado por QTimer, com as tentativas de renomear) acabar."""
        import time

        limite = time.monotonic() + segundos
        QApplication.processEvents()
        while self.base._fim is not None and time.monotonic() < limite:
            QApplication.processEvents()
            time.sleep(0.02)
        if self.base._fim is not None:
            raise AssertionError("o fim do envio não terminou")

    def pendrive(self) -> str:
        """A pasta "pendrive" da pessoa (no temporário), onde o Modo Offline salva a pasta portátil."""
        return os.path.join(TEMP, "pendrive", self.bat.cenario, self.slug)

    def trabalhar_offline(self, prefixo: str, levar: bool = True, destino: Optional[str] = None) -> Saida:
        """Clica em Modo Offline; `levar` responde o diálogo e `destino` é a pasta escolhida para salvar o
        trabalho offline (padrão: o pendrive da pessoa). Captura o diálogo em `prefixo`. `Saida.pasta`: a pasta
        portátil criada (a sessão segue na cópia do projeto dentro dela)."""
        return self._rodar(prefixo, self.base.trabalhar_offline, levar=levar, destino=destino or self.pendrive())

    def devolver(self, prefixo: str, respostas: Sequence[str] = (DEVOLVER,), recusas: Sequence[tuple] = (),
                 escolher: Sequence[Dict] = (), senha: Optional[str] = None) -> Saida:  # fmt: skip
        """Clica em Devolver com as respostas do roteiro (ver `Roteiro`). `senha`: a digitada se o Feixe pedir a
        senha da conta do pacote (máquina com outra conta, ou nenhuma). Com tudo enviado, vem o fim do envio: o
        projeto original abre (ou um em branco) e a pasta vai para a Lixeira de mentira; `Saida.enviada` diz onde ela
        ficou (`lixeira`: se foi para a Lixeira)."""
        return self._rodar(prefixo, self.base.devolver, devolver=respostas, recusas=recusas, escolher=escolher,
                           senha=senha)  # fmt: skip

    def recusas(self, prefixo: str) -> List[str]:
        """Abre o Devolver, clica em Ver nas recusas e lê as frases (na ordem do diálogo, que é a dos índices de
        `("corrigir", i)` e `("desfazer", [i])`); sai sem gravar."""
        s = self.devolver(prefixo, [RECUSAS], recusas=[("pronto",)])
        frases: List[str] = []
        for v in s.vistos or []:
            if v["dialogo"] == "recusas":
                frases = [t for t in v["textos"] if t.startswith("Não foi possível")]
        return frases

    def projeto_aberto(self, prefixo: str, pergunta: Sequence[int] = (QMessageBox.Yes,)) -> Saida:
        """O que a base offline faz ao abrir um projeto (o sinal readProject): marca, ou oferece retomar o pacote."""
        return self._rodar(prefixo, self.base.projeto_aberto, pergunta=pergunta)

    def alteracoes(self) -> int:
        """As alterações da pessoa no pacote ativo (contadas contra o retrato, sem o banco)."""
        gpkg = self.base.gpkg_ativo()
        return self.base._contar(gpkg)[0] if gpkg else 0

    def estado_barra(self) -> Dict:
        """O que a barra do Feixe mostra da base offline: botões visíveis e a etiqueta."""
        b = self.p.barra
        return {"trabalhar": b.acao_offline.isVisible(), "devolver": b.acao_devolver.isVisible(),
                "etiqueta": b.etiqueta_base.text() if b.acao_etiqueta_base.isVisible() else ""}  # fmt: skip

    @contextlib.contextmanager
    def conexao_trocada(self, porta: Optional[int] = None, senha: Optional[str] = None):
        """Dentro do bloco, a conexão das camadas da base usa outra porta (banco fora do ar) ou outra senha (senha
        errada), como se o banco caísse ou a senha guardada estivesse errada."""
        from feixe.base_offline import projeto as prj

        orig = prj.params_conexao

        def trocada(*a, **k):
            p = orig(*a, **k)
            if p is not None:
                p = dict(p)
                if porta is not None:
                    p["port"] = porta
                if senha is not None:
                    p["password"] = senha
            return p

        prj.params_conexao = trocada
        fundo = self.base._fundo
        self.base._fundo = {}
        try:
            yield
        finally:
            prj.params_conexao = orig
            self.base._fundo = fundo

    def verificar_fundo(self) -> Dict:
        """O teste de segundo plano (o banco responde? o ensaio), aplicado na hora à barra."""
        self.base.atualizar()
        self.base.verificar_fundo()
        QApplication.processEvents()
        return dict(self.base._estado)


# =====================================================================================================================
# Edição no pacote e conferências
# =====================================================================================================================
def estilizar(camada: QgsVectorLayer) -> None:
    """Um estilo reconhecível (cor e tamanho próprios, rótulo pelo nome quando há) para conferir que ele volta."""
    tipo = camada.geometryType()
    if tipo == 0:
        simbolo = QgsMarkerSymbol.createSimple({"name": "star", "color": "#D81B60", "size": "5"})
    elif tipo == 1:
        simbolo = QgsLineSymbol.createSimple({"color": "#D81B60", "width": "0.8"})
    else:
        simbolo = QgsFillSymbol.createSimple({"color": "216,27,96,60", "outline_color": "#D81B60"})
    camada.setRenderer(QgsSingleSymbolRenderer(simbolo))
    campos = [f.name() for f in camada.fields()]
    rotulo = next((c for c in ("nome", "identificador") if c in campos), None)
    if rotulo:
        s = QgsPalLayerSettings()
        s.fieldName = rotulo
        s.enabled = True
        camada.setLabeling(QgsVectorLayerSimpleLabeling(s))
        camada.setLabelsEnabled(True)


def assinatura_estilo(camada: QgsVectorLayer) -> Dict:
    """O que identifica o estilo da camada (para comparar antes e depois do Devolver)."""
    r = camada.renderer()
    return {"renderer": r.dump() if r else None, "rotulos": camada.labelsEnabled(),
            "campo_rotulo": camada.labeling().settings().fieldName if camada.labeling() else None,
            "nome": camada.name()}  # fmt: skip


def fid_por_chave(camada: QgsVectorLayer, valor: Any, campo: str = "id") -> Optional[int]:
    for f in camada.getFeatures(f'"{campo}" = {int(valor)}'):
        return f.id()
    return None


def _nulo(v: Any) -> bool:
    return v is None or (hasattr(v, "isNull") and v.isNull())


def chaves_na_camada(camada: QgsVectorLayer, campo: str = "id") -> List[int]:
    """As chaves do banco das feições da camada (as novas, ainda sem chave, ficam de fora)."""
    return sorted(int(f[campo]) for f in camada.getFeatures() if not _nulo(f[campo]))


def editar(camada: QgsVectorLayer, alterar: Optional[Dict[int, Dict[str, Any]]] = None,
           mover: Optional[Dict[int, Tuple[float, float]]] = None,
           criar: Sequence[Tuple[Dict[str, Any], QgsGeometry]] = (),
           copiar: Sequence[Tuple[int, float, float]] = (), apagar: Sequence[int] = (),
           salvar: bool = True) -> Dict:  # fmt: skip
    """Edita a camada (no pacote) pela API de edição do QGIS, como a pessoa faria. Chaves são as do banco (campo
    "id"): `alterar` {id: {campo: valor}}, `mover` {id: (dx, dy)}, `criar` [(atributos, geometria)], `copiar`
    [(id, dx, dy)] (copiar e colar: mesmos atributos, nova feição deslocada), `apagar` [id]. `salvar` grava (commit);
    False deixa a edição aberta (para "fechar sem salvar"). Volta {fids de cada operação, erros}."""
    if not camada.isEditable() and not camada.startEditing():
        raise RuntimeError(f"{camada.name()} não entrou em edição")
    campos = camada.fields()
    feito: Dict[str, Any] = {"alteradas": [], "movidas": [], "criadas": 0, "copiadas": 0, "apagadas": []}
    for chave, vals in (alterar or {}).items():
        fid = fid_por_chave(camada, chave)
        for campo, v in vals.items():
            if not camada.changeAttributeValue(fid, campos.indexOf(campo), v):
                raise RuntimeError(f"não alterou {campo} de {chave}")
        feito["alteradas"].append(chave)
    for chave, (dx, dy) in (mover or {}).items():
        fid = fid_por_chave(camada, chave)
        g = QgsGeometry(camada.getFeature(fid).geometry())
        g.translate(dx, dy)
        if not camada.changeGeometry(fid, g):
            raise RuntimeError(f"não moveu {chave}")
        feito["movidas"].append(chave)
    for vals, geom in criar:
        f = QgsFeature(campos)
        for campo, v in vals.items():
            f[campo] = v
        f.setGeometry(geom)
        if not camada.addFeature(f):
            raise RuntimeError("não criou a feição")
        feito["criadas"] += 1
    for chave, dx, dy in copiar:
        orig = camada.getFeature(fid_por_chave(camada, chave))
        f = QgsFeature(campos)
        f.setAttributes(list(orig.attributes()))
        for c in ("feixe_fid",):
            if campos.indexOf(c) >= 0:
                f[c] = None
        g = QgsGeometry(orig.geometry())
        g.translate(dx, dy)
        f.setGeometry(g)
        if not camada.addFeature(f):
            raise RuntimeError("não colou a cópia")
        feito["copiadas"] += 1
    for chave in apagar:
        if not camada.deleteFeature(fid_por_chave(camada, chave)):
            raise RuntimeError(f"não apagou {chave}")
        feito["apagadas"].append(chave)
    if salvar and not camada.commitChanges():
        raise RuntimeError(f"não salvou a edição: {camada.commitErrors()}")
    return feito


def linhas_base(esquema: str, tabela: str, filtro: str = "", params: Any = None) -> List[Dict]:
    """Linhas da tabela da base (sem a geometria; com x, y do centro) como o administrador as vê."""
    return consultar_admin(
        f"SELECT t.*, ST_X(ST_Centroid(t.geom)) AS _x, ST_Y(ST_Centroid(t.geom)) AS _y, NULL AS geom "
        f"FROM {esquema}.{tabela} t" + (f" WHERE {filtro}" if filtro else "") + " ORDER BY id",
        params,
    )


def sync_log_local(pessoa: Pessoa) -> List[Dict]:
    """As linhas "base_devolvida" do sync_log do workspace da pessoa."""
    with pessoa.ws.leitura() as ex:
        return ex.todos("SELECT tabela, operacao, resultado, detalhe FROM sync_log WHERE resultado = 'base_devolvida'")


def sync_log_ccar(conta: str, desde_id: int = 0) -> List[Dict]:
    return consultar_admin(
        f"SELECT id, tabela, operacao, resultado FROM {S}.sync_log WHERE usuario = %s AND id > %s ORDER BY id",
        (conta, desde_id),
    )


def max_sync_log() -> int:
    return consultar_admin(f"SELECT coalesce(max(id), 0) AS m FROM {S}.sync_log")[0]["m"]


def area_esperada(geoms: Iterable[Any]) -> Optional[QgsGeometry]:
    """A área que o Modo Offline deve usar para estas geometrias (QgsGeometry ou WKB, em 4674): a união com 4 km
    em volta, calculada como `base_offline.projeto.area` (em Albers)."""
    from feixe.base_offline import projeto as prj
    from qgis.core import QgsCoordinateTransform

    gs = [_geom(g) for g in geoms]
    if not gs:
        return None
    sirgas = QgsCoordinateReferenceSystem(prj.SIRGAS)
    albers = QgsCoordinateReferenceSystem.fromProj(prj.ALBERS)
    g = QgsGeometry.unaryUnion(gs)
    g.transform(QgsCoordinateTransform(sirgas, albers, QgsProject.instance()))
    g = g.buffer(prj.MARGEM_M, 8)
    g.transform(QgsCoordinateTransform(albers, sirgas, QgsProject.instance()))
    return g


def mesma_area(a: Optional[QgsGeometry], b: Optional[QgsGeometry], tolerancia: float = 0.01) -> Tuple[bool, str]:
    """As duas áreas coincidem (diferença simétrica abaixo de `tolerancia` da maior)? Volta (ok, texto)."""
    if a is None or b is None:
        return False, f"área ausente (usada: {a is not None}, esperada: {b is not None})"
    dif = a.symDifference(b).area()
    maior = max(a.area(), b.area()) or 1
    return dif / maior < tolerancia, f"diferença {100 * dif / maior:.2f}% da área"


def recusas_ccar(saida: Saida) -> bool:
    """O Devolver mostrou recusas por causa da view do kit ccar que falta?"""
    return any(bloqueado_ccar(" ".join(v.get("textos") or [])) for v in saida.vistos or [])


# =====================================================================================================================
# Capturas
# =====================================================================================================================
def capturar_widget(w: QWidget, caminho: str, anon: Anonimizador) -> List[str]:
    """Mostra o widget (offscreen), troca os textos com conta, nome ou caminho por rótulos neutros e salva o PNG.
    Volta os textos visíveis (já anonimizados)."""
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    textos: List[str] = []
    for r in w.findChildren(QLabel):
        r.setText(anon(r.text()))
        textos.append(r.text())
    for b in w.findChildren(QAbstractButton):
        b.setText(anon(b.text()))
        textos.append(b.text())
    for t in w.findChildren(QTableWidget):
        for i in range(t.rowCount()):
            for j in range(t.columnCount()):
                it = t.item(i, j)
                if it is not None:
                    it.setText(anon(it.text()))
                    textos.append(it.text())
    for e in w.findChildren(QLineEdit):  # a conta no diálogo da senha, a pasta escolhida no Modo Offline
        e.setText(anon(e.text()))
        e.setCursorPosition(0)
        if e.echoMode() == QLineEdit.Normal:
            textos.append(e.text())
    if isinstance(w, QMessageBox):
        w.setText(anon(w.text()))
        textos.append(w.text())
    w.adjustSize()
    lay = w.layout()
    if lay is not None and lay.hasHeightForWidth():  # rótulos com quebra de linha: a altura para a largura de agora
        w.resize(w.width(), max(w.height(), lay.totalHeightForWidth(w.width())))
    w.show()
    QApplication.processEvents()
    w.grab().save(caminho)
    w.hide()
    return [t for t in textos if t]


def capturar_mensagem(texto: str, caminho: str, nivel: int = 0, anon: Optional[Anonimizador] = None) -> str:
    """Uma mensagem da barra de mensagens do QGIS em PNG, desenhada com as cores dela (Info, Aviso, Crítico,
    Sucesso). Não é o QgsMessageBar de verdade: o item dele tem altura fixa e, sem tela, corta o texto longo na
    segunda linha; aqui a mensagem aparece inteira."""
    import html

    from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout

    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    texto = anon(texto) if anon else texto
    fundo, borda, letra = {0: ("#E7F5FE", "#BEE7FD", "#0C4D79"), 1: ("#FFC800", "#E0AA00", "#4A3B00"),
                           2: ("#D65253", "#C03B3C", "#FFFFFF"), 3: ("#DCF3D7", "#B5E6AB", "#1E5916")}.get(
        nivel, ("#E7F5FE", "#BEE7FD", "#0C4D79"))  # fmt: skip
    w = QFrame()
    w.setObjectName("mensagem")
    w.setStyleSheet(f"#mensagem {{ background: {fundo}; border: 1px solid {borda}; }} QLabel {{ color: {letra}; }}")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(12, 8, 12, 8)
    rotulo = QLabel(f"<b>Feixe:</b> {html.escape(texto)}")
    rotulo.setWordWrap(True)
    lay.addWidget(rotulo)
    w.setFixedWidth(1100)
    w.resize(1100, max(44, lay.totalHeightForWidth(1100)))
    w.show()
    QApplication.processEvents()
    w.grab().save(caminho)
    w.hide()
    return caminho


def capturar_barra(pessoa: Pessoa, caminho: str) -> str:
    """A barra do Feixe (QToolBar real), com o estado da base offline."""
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    b = pessoa.p.barra
    b.adjustSize()
    b.show()
    QApplication.processEvents()
    b.grab().save(caminho)
    return caminho


def _geom(g: Any) -> QgsGeometry:
    if isinstance(g, QgsGeometry):
        return g
    q = QgsGeometry()
    q.fromWkb(bytes(g))
    return q


def camada_memoria(nome: str, geoms: Iterable[Any], cor: str, contorno: Optional[str] = None,
                   tipo: str = "MultiPolygon", tamanho: float = 3.0) -> QgsVectorLayer:  # fmt: skip
    """Uma camada em memória (EPSG:4674) com as geometrias (QgsGeometry ou WKB), para o mapa das capturas."""
    camada = QgsVectorLayer(f"{tipo}?crs=EPSG:4674", nome, "memory")
    feicoes = []
    for g in geoms:
        f = QgsFeature()
        f.setGeometry(_geom(g))
        feicoes.append(f)
    camada.dataProvider().addFeatures(feicoes)
    if tipo.lower().endswith("point"):
        simbolo = QgsMarkerSymbol.createSimple({"name": "circle", "color": cor, "size": str(tamanho)})
    else:
        simbolo = QgsFillSymbol.createSimple({"color": cor, "outline_color": contorno or cor, "outline_width": "0.4"})
    camada.setRenderer(QgsSingleSymbolRenderer(simbolo))
    return camada


def render_mapa(caminho: str, camadas: Sequence[QgsVectorLayer], extensao: QgsRectangle, titulo: str,
                linhas: Sequence[str] = (), legenda: Sequence[Tuple[str, str]] = ()) -> str:  # fmt: skip
    """Renderiza as camadas (a primeira por cima) em 1200×800 na extensão (EPSG:4674), com um título, linhas de texto
    e uma legenda simples [(cor, texto)] desenhados por cima."""
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    s = QgsMapSettings()
    s.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4674"))
    s.setOutputSize(QSize(1200, 800))
    s.setBackgroundColor(QColor("#F7F7F2"))
    e = QgsRectangle(extensao)
    e.scale(1.15)
    s.setExtent(e)
    s.setLayers(list(camadas))
    job = QgsMapRendererParallelJob(s)
    job.start()
    job.waitForFinished()
    img: QImage = job.renderedImage()
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    altura = 34 + 20 * len(linhas)
    p.fillRect(0, 0, 1200, altura, QColor(255, 255, 255, 225))
    f = QFont()
    f.setPointSize(13)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#1F2328"))
    p.drawText(12, 24, titulo)
    f.setBold(False)
    f.setPointSize(10)
    p.setFont(f)
    for i, t in enumerate(linhas):
        p.drawText(12, 46 + 20 * i, t)
    if legenda:
        y0 = 800 - 12 - 22 * len(legenda)
        p.fillRect(8, y0 - 8, 360, 22 * len(legenda) + 12, QColor(255, 255, 255, 225))
        for i, (cor, texto) in enumerate(legenda):
            p.fillRect(16, y0 + 22 * i, 14, 14, QColor(cor))
            p.setPen(QColor("#1F2328"))
            p.drawText(38, y0 + 22 * i + 12, texto)
    p.end()
    img.save(caminho)
    return caminho


# =====================================================================================================================
# A bateria de um cenário
# =====================================================================================================================
class Bateria:
    """Um cenário em execução: QGIS, ambiente, contas, anonimização, resultados, limpeza e as pessoas.

    `operadores`, `avaliadores`, `supervisores`: as contas de teste do cenário (perfis O, V e S), disjuntas das dos
    outros cenários pelo índice."""

    def __init__(self, cenario: str, indice: Optional[int] = None):
        iniciar_qgis()
        self.cenario = cenario
        self.indice = CENARIOS.index(cenario) if indice is None else indice
        self.amb = ambiente_dev()
        self.anon = Anonimizador()
        self.res = Resultados(cenario, self.anon)
        self.res.migracoes = migracoes_pendentes()
        self.pasta_capturas = os.path.join(SAIDA, "capturas", cenario)
        os.makedirs(self.pasta_capturas, exist_ok=True)
        self.operadores = contas("O", self.indice)
        self.avaliadores = contas("V", self.indice)
        self.supervisores = contas("S", self.indice)
        self.pessoas: List[Pessoa] = []
        self.ativa: Optional[Pessoa] = None
        self.lim: Optional[Limpeza] = None
        self._sup: Optional[Supervisor] = None

    def todas_as_contas(self) -> List[str]:
        return self.operadores + self.avaliadores + self.supervisores

    def limpeza(self, lotes: Iterable[int], tabelas_base: Iterable[Tuple[str, str, str]] = ()) -> Limpeza:
        """Tira o retrato agora (antes de qualquer escrita) e guarda para `encerrar`."""
        self.lim = Limpeza(lotes, self.todas_as_contas(), tabelas_base)
        self.lim.antes()
        return self.lim

    def supervisor(self) -> Supervisor:
        if self._sup is None:
            self._sup = Supervisor(self)
        return self._sup

    def pessoa(self, conta: str, rotulo: Optional[str] = None) -> Pessoa:
        p = Pessoa(self, conta, rotulo or f"Pessoa {len(self.pessoas) + 1}")
        self.pessoas.append(p)
        return p

    def sair_todos(self) -> None:
        for p in self.pessoas:
            p.sair()
        self.ativa = None

    def captura(self, nome: str) -> str:
        return os.path.join(self.pasta_capturas, nome)

    def encerrar(self) -> Dict:
        """Fecha as sessões, desfaz o que o cenário escreveu (conferindo) e grava os resultados."""
        self.sair_todos()
        QgsProject.instance().clear()
        rel = self.lim.desfazer() if self.lim is not None else {"ok": True, "contagens": {}, "diferencas": []}
        self.res.add("limpeza", "-", "banco como antes (contagens e linhas)", rel["ok"],
                     "; ".join(rel["diferencas"]) or "contagens: " + ", ".join(
                         f"{t.split('.')[-1]} {a}→{d}" for t, (a, d) in sorted(rel["contagens"].items())))  # fmt: skip
        cj, cm = self.res.salvar({"limpeza": rel, "quando": dt.datetime.now().isoformat(timespec="seconds")})
        print(f"resultados: {cj} e {cm}", flush=True)
        return rel
