#!/usr/bin/env python3
"""Cronometra a montagem das camadas do Feixe no QGIS, por perfil (operador, avaliador, supervisor), contra o dev.

Uso (Mac, com o QGIS-LTR):
    /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 scripts/dev/medir_camadas.py [vezes] [--perfil o|v|s]

Escolhe na CCAR de dev (com a conversão do DF) três pessoas do DF: O, a com mais cargas de produção em passagens
abertas; V, a com mais amostras de CQ em passagens abertas; S, a mesma de V com o papel de supervisor (os papéis são
cumulativos: S inclui V e O). Para cada uma, prepara um workspace temporário com o pull do escopo dela e mede, pelo
mesmo caminho da barra (`rotas.camadas.montar`):

- montar tudo (o clique no botão de camadas), a primeira vez e as seguintes (mediana);
- montar só o modo de trabalho (a seta do botão: Executar, Avaliar, Supervisionar), do zero;
- trocar o subgrupo ligado da Supervisão e o elemento ativo do CQ;
- recarregar as camadas depois de uma sincronização (todas) e de uma escrita da execução (só as do workspace);

e o tempo dentro de cada etapa (consultas da rota, camadas PostGIS, camadas do workspace, contagens). Também imprime
o tempo de ida e volta de um `SELECT 1`, porque as camadas PostGIS pagam a latência a cada consulta. Só lê o banco.
Nada sai com nome de pessoa: só contagens e tempos.
"""

from __future__ import annotations

import argparse
import cProfile
import io
import os
import pstats
import shutil
import statistics
import sys
import tempfile
import time
import urllib.parse
from collections import defaultdict

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TEMP = tempfile.mkdtemp(prefix="feixe-medir-camadas-")
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = os.path.join(TEMP, "perfil")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = os.path.join(TEMP, "auth")
os.makedirs(os.environ["QGIS_AUTH_DB_DIR_PATH"])
sys.path.insert(0, RAIZ)

_MACOS = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))
_PROJ = os.path.join(os.path.dirname(_MACOS), "Resources", "proj")
if os.path.isdir(_PROJ):
    os.environ.setdefault("PROJ_LIB", _PROJ)
    os.environ.setdefault("PROJ_DATA", _PROJ)

from feixe.core import ambiente, config, db  # noqa: E402
from qgis.core import QgsApplication  # noqa: E402
from scripts.dev.ambiente_dev import carregar as ambiente_dev_dict  # noqa: E402

ABERTAS = "('pendente', 'em_andamento')"
PAPEIS = {"o": ["operador"], "v": ["avaliador", "operador"], "s": ["supervisor", "avaliador", "operador"]}


def credencial_dev():
    with open(os.path.join(RAIZ, ".dev.env"), encoding="utf-8") as f:
        for linha in f:
            if linha.startswith("FEIXE_CCAR="):
                u = urllib.parse.urlparse(linha.split("=", 1)[1].strip().strip("'\""))
                return urllib.parse.unquote(u.username), urllib.parse.unquote(u.password)
    raise SystemExit("FEIXE_CCAR não está no .dev.env")


# --- cronômetros por etapa --------------------------------------------------------------------------------------------
class Etapas:
    """Soma o tempo de funções embrulhadas, por rótulo, enquanto `ativo`."""

    def __init__(self):
        self.t = defaultdict(float)
        self.n = defaultdict(int)

    def embrulhar(self, modulo, nome, rotulo):
        original = getattr(modulo, nome, None)
        if original is None or getattr(original, "_medido", False):
            return

        def medido(*a, **k):
            t0 = time.perf_counter()
            try:
                return original(*a, **k)
            finally:
                self.t[rotulo] += time.perf_counter() - t0
                self.n[rotulo] += 1

        medido._medido = True
        setattr(modulo, nome, medido)

    def zerar(self):
        self.t.clear()
        self.n.clear()

    def texto(self):
        return ", ".join(f"{k} {v:.2f}s/{self.n[k]}" for k, v in sorted(self.t.items(), key=lambda x: -x[1]))


ETAPAS = Etapas()


def instrumentar():
    from feixe.core import camadas
    from feixe.core.dados import grupos
    from feixe.core.dados.local import grupos as lgrupos

    for nome, rotulo in (
        ("_camada", "postgis"), ("_camada_gpkg", "gpkg"), ("_contar", "contar"), ("_juntar_info", "juncao"),
        ("estilos_cargas", "estilo"), ("estilo_minhas", "estilo"), ("estilo_amostras", "estilo"),
        ("estilo_ocorrencias", "estilo"), ("_estilo_minhas_folhas", "estilo"),
    ):  # fmt: skip
        ETAPAS.embrulhar(camadas, nome, rotulo)
    ETAPAS.embrulhar(grupos, "supervisao", "sql_supervisao")
    ETAPAS.embrulhar(grupos, "responsaveis", "sql_responsaveis")
    ETAPAS.embrulhar(lgrupos, "execucao", "sql_execucao")


def cronometrar(fn, vezes):
    tempos = []
    for _ in range(vezes):
        t0 = time.perf_counter()
        fn()
        QgsApplication.processEvents()
        tempos.append(time.perf_counter() - t0)
    return tempos


def fmt(tempos):
    if len(tempos) == 1:
        return f"{tempos[0]:.2f} s"
    return f"{statistics.median(tempos):.2f} s (min {min(tempos):.2f}, max {max(tempos):.2f})"


# --- pessoas e workspaces ---------------------------------------------------------------------------------------------
def escolher_pessoas(amb, usuario, senha):
    with db.transacao(amb, usuario, senha) as ex:
        base = (
            "FROM mapcartacomp.carga_trabalho c JOIN mapcartacomp.lote_etapa le ON le.id = c.id_lote_etapa "
            f"WHERE le.situacao IN {ABERTAS} AND c.uf = 'DF' AND c.responsavel IS NOT NULL "
        )
        mais = "GROUP BY 1 ORDER BY count(*) DESC LIMIT 1"
        o = ex.um(f"SELECT c.responsavel AS r {base} AND c.id_cq_plano IS NULL {mais}")
        v = ex.um(f"SELECT c.responsavel AS r {base} AND c.id_cq_plano IS NOT NULL {mais}")
        if not o or not v:
            raise SystemExit("a CCAR de dev não tem cargas do DF em passagens abertas: rode a conversão (migrar_df)")
        return {"o": o["r"], "v": v["r"], "s": v["r"]}


def workspace(amb, usuario, senha, pessoa, rotulo):
    from feixe.sync import pull
    from feixe.sync.workspace import Workspace

    ws = Workspace.abrir(amb.nome, pessoa, "DF", raiz=os.path.join(TEMP, f"ws-{rotulo}"))
    with db.transacao(amb, usuario, senha) as rx:
        rx.executar("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        r = pull.puxar(ws, rx, usuario=pessoa)
    return ws, r


def contexto(amb, usuario, senha, ws, eu):
    from feixe.core import camadas
    from feixe.server.api import Contexto

    ctx = Contexto(
        transacao=lambda: db.transacao(amb, usuario, senha),
        consultar=lambda sql, p=None: db.consultar(amb, sql, p),
        workspace=lambda: ws,
        online=lambda: True,
        eu_guardado=lambda: eu,
        qgis=lambda nome, *args: {"montar_camadas": lambda *a: camadas.montar(amb, config.authcfg_id(amb), *a)}[nome](
            *args
        ),
    )
    ctx._eu = eu
    return ctx


def resumo_escopo(ws):
    with ws.leitura() as ex:
        q = (
            "SELECT count(*) AS n, sum(CASE WHEN id_cq_plano IS NULL THEN 0 ELSE 1 END) AS cq, "
            "count(DISTINCT id_atividade) AS atividades FROM carga_trabalho c "
            f"JOIN lote_etapa le ON le.id = c.id_lote_etapa WHERE le.situacao IN {ABERTAS} AND c.responsavel = ?"
        )
        r = ex.um(q, (ws.usuario,))
    return f"{r['n']} cargas abertas ({r['cq'] or 0} de CQ), {r['atividades']} atividades"


# --- medição ----------------------------------------------------------------------------------------------------------
def medir_perfil(amb, usuario, senha, chave, pessoa, vezes, perfil_dir):
    from feixe.core import camadas
    from feixe.server.rotas import camadas as rotas_camadas
    from qgis.core import QgsProject

    print(f"\n== {chave.upper()} ({', '.join(PAPEIS[chave])})")
    t0 = time.perf_counter()
    ws, r = workspace(amb, usuario, senha, pessoa, chave)
    print(f"workspace: pull em {time.perf_counter() - t0:.1f} s; {resumo_escopo(ws)}")
    eu = {"conta": pessoa, "uf": "DF", "papeis": PAPEIS[chave], "perfis": []}
    ctx = contexto(amb, usuario, senha, ws, eu)
    projeto = QgsProject.instance()
    projeto.clear()
    try:
        ETAPAS.zerar()
        prof = cProfile.Profile()
        prof.enable()
        primeira = cronometrar(lambda: rotas_camadas.montar(ctx), 1)
        prof.disable()
        etapas_primeira = ETAPAS.texto()
        ETAPAS.zerar()
        seguintes = cronometrar(lambda: rotas_camadas.montar(ctx), vezes)
        etapas_seguintes = ETAPAS.texto()
        grupo = projeto.layerTreeRoot().findGroup(camadas.GRUPO)
        n_camadas = len(grupo.findLayers()) if grupo is not None else 0
        print(f"montar tudo, 1ª vez: {fmt(primeira)}  [{etapas_primeira}]")
        print(f"montar tudo, de novo: {fmt(seguintes)}  [{etapas_seguintes}] ; {n_camadas} camadas na árvore")

        # Montar só um modo, do zero (a seta do botão de camadas). Antes do PR não existe: monta tudo.
        por_modo = "modo" in rotas_camadas.montar.__code__.co_varnames
        for modo in ("execucao", "cq", "supervisao"):
            if modo == "cq" and chave == "o" or modo == "supervisao" and chave != "s":
                continue

            def so_modo(modo=modo):
                projeto.clear()
                if por_modo:
                    rotas_camadas.montar(ctx, modo=modo)
                else:
                    rotas_camadas.montar(ctx)
                    camadas.modo(modo)

            ETAPAS.zerar()
            t = cronometrar(so_modo, vezes)
            grupo = projeto.layerTreeRoot().findGroup(camadas.GRUPO)
            n_camadas = len(grupo.findLayers()) if grupo is not None else 0
            print(f"só o modo {modo}, do zero: {fmt(t)}  [{ETAPAS.texto()}] ; {n_camadas} camadas na árvore")

        projeto.clear()
        rotas_camadas.montar(ctx)
        ETAPAS.zerar()
        t = cronometrar(lambda: camadas.recarregar_cargas(), vezes)
        print(f"recarregar depois da sincronização: {fmt(t)}")
        t = cronometrar(lambda: camadas.recarregar_cargas(so_workspace=True), vezes)
        print(f"recarregar depois de uma escrita da execução: {fmt(t)}")

        if chave == "s":
            sup = projeto.layerTreeRoot().findGroup(camadas.GRUPO).findGroup(camadas.SUPERVISAO)
            subs = list(sup.children()) if sup is not None else []
            if len(subs) > 1:
                # Como na árvore: liga um subgrupo e desliga os outros. Depois do D-197 o plugin enche o ligado na
                # hora (o sinal da árvore chama `acompanhar_supervisao`); aqui a chamada é direta.
                acompanhar = getattr(camadas, "acompanhar_supervisao", None)

                def trocar():
                    for s in subs[1:] + subs[:1]:
                        s.setItemVisibilityChecked(True)
                        if acompanhar is not None:
                            acompanhar(amb, config.authcfg_id(amb))
                        else:
                            for o in subs:
                                o.setItemVisibilityChecked(o is s)
                        QgsApplication.processEvents()

                t = cronometrar(trocar, 1)
                print(f"supervisão: {len(subs)} subgrupos; ligar cada um em sequência: {fmt(t)}")
        if chave in ("v", "s"):
            elementos = camadas.elementos_cq()
            if len(elementos) > 1:
                t = cronometrar(lambda: [camadas.ativar_elemento(e["id_atividade"]) for e in elementos], 1)
                print(f"CQ: {len(elementos)} elementos; ativar cada um em sequência: {fmt(t)}")

        s = io.StringIO()
        pstats.Stats(prof, stream=s).sort_stats("cumulative").print_stats(30)
        with open(os.path.join(perfil_dir, f"perfil-{chave}.txt"), "w", encoding="utf-8") as f:
            f.write(s.getvalue())
    finally:
        projeto.clear()
        ws.fechar()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("vezes", nargs="?", type=int, default=3)
    p.add_argument("--perfil", choices=["o", "v", "s"], action="append")
    p.add_argument("--saida", default=os.path.join(RAIZ, "apoio", "medidas"), help="pasta dos perfis do cProfile")
    a = p.parse_args()
    os.makedirs(a.saida, exist_ok=True)
    QgsApplication.setPrefixPath(_MACOS, True)
    app = QgsApplication([], False)
    app.initQgis()
    try:
        if not QgsApplication.authManager().setMasterPassword("feixe-medir", True):
            raise SystemExit("não foi possível iniciar o Authentication Manager temporário")
        amb = ambiente.de_dict(ambiente_dev_dict())
        usuario, senha = credencial_dev()
        config.salvar_credenciais(amb, usuario, senha)
        instrumentar()
        for rotulo in ("conexão nova e SELECT 1", "SELECT 1 de novo"):
            t0 = time.perf_counter()
            with db.transacao(amb, usuario, senha) as ex:
                ex.um("SELECT 1 AS x")
            print(f"{rotulo}: {(time.perf_counter() - t0) * 1000:.0f} ms")
        pessoas = escolher_pessoas(amb, usuario, senha)
        for chave in a.perfil or ["o", "v", "s"]:
            medir_perfil(amb, usuario, senha, chave, pessoas[chave], a.vezes, a.saida)
    finally:
        app.exitQgis()
        shutil.rmtree(TEMP, ignore_errors=True)


if __name__ == "__main__":
    main()
