#!/usr/bin/env python3
"""Mede o tempo de cada etapa do "Enviar edições" de uma pasta do trabalho com uma única edição.

Monta, contra o banco de dev, a pasta do trabalho com as camadas da base da folha 2530 inteira (todas as tabelas do
`bc100ggcdf_base` que têm dados), altera um atributo de uma feição e envia, com os diálogos respondidos por roteiro
(`comum.Roteiro`). Cada etapa é cronometrada por fora (`time.perf_counter`, tempo inclusivo), sem mexer no plugin.
Também mede o que roda com a pasta aberta: a contagem da barra (`_contar`) e o teste de segundo plano
(`verificar_fundo`). Tudo o que o envio grava na base é desfeito no fim (`comum.Limpeza`).

Uso:
    FEIXE_SENHA_TESTE=... /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 scripts/dev/base_offline/medir_envio.py

Variáveis: `FEIXE_MEDIR_INDICE` (o grupo de contas da bateria; padrão 1, o do cenário hidrografia: não rode junto
com ele), `FEIXE_MEDIR_PERFIL=1` (grava um cProfile do envio em `$FEIXE_BATERIA_SAIDA/medir_envio.prof`).
"""

from __future__ import annotations

import cProfile
import functools
import os
import sys
import time
from typing import Dict, List, Tuple

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

from scripts.dev.base_offline import comum as c  # noqa: E402

ESQUEMA = "bc100ggcdf_base"
FOLHA_2530 = (-46.5, -20.0, -46.0, -19.5)
TRECHO = "hid_trecho_drenagem_l"

_TEMPOS: Dict[str, List[float]] = {}


def _cronometrar(dono, nome: str, rotulo: str) -> None:
    """Troca `dono.nome` por uma versão que soma o tempo em `_TEMPOS[rotulo]`."""
    orig = getattr(dono, nome, None)
    if orig is None:
        return
    if isinstance(dono, type) and isinstance(dono.__dict__.get(nome), staticmethod):
        orig = dono.__dict__[nome].__func__

        @functools.wraps(orig)
        def est(*a, **k):
            t = time.perf_counter()
            try:
                return orig(*a, **k)
            finally:
                _TEMPOS.setdefault(rotulo, []).append(time.perf_counter() - t)

        setattr(dono, nome, staticmethod(est))
        return

    @functools.wraps(orig)
    def f(*a, **k):
        t = time.perf_counter()
        try:
            return orig(*a, **k)
        finally:
            _TEMPOS.setdefault(rotulo, []).append(time.perf_counter() - t)

    setattr(dono, nome, f)


def _instrumentar() -> None:
    from feixe.base_offline import banco, controle, devolucao, fim, resumo
    from feixe.base_offline import pacote as pac

    B, P = controle.BaseOffline, controle._PassosDevolver
    for dono, nome, rotulo in [
        (B, "devolver", "total (clique até o resumo)"),
        (P, "consultar_marca", "consultar a marca"),
        (P, "gravar_base", "gravar a base (diálogo + envio)"),
        (B, "_ensaiar", "análise e ensaio (abrir o diálogo)"),
        (B, "_analisar", "  análise (pacote x retrato x banco)"),
        (B, "_dialogo_devolver", "  montar o diálogo"),
        (B, "_gravar", "gravar no banco (botão verde)"),
        (B, "_atualizar_retrato", "  retrato novo"),
        (B, "_registrar", "  sync_log"),
        (P, "travar_camadas", "travar as camadas"),
        (P, "sincronizar", "sincronizar as cargas"),
        (P, "pendentes", "contar a outbox"),
        (B, "_copiar_registros", "copiar registros"),
        (B, "_resumo", "resumo"),
        (B, "_contar", "contar (barra)"),
        (B, "verificar_fundo", "teste de segundo plano"),
        (pac, "hashes", "  pac.hashes"),
        (pac, "retrato", "  pac.retrato"),
        (banco, "ler", "  banco.ler"),
        (banco, "conectar", "  banco.conectar"),
        (banco, "devolver", "  banco.devolver"),
        (devolucao, "registros", "  devolucao.registros"),
        (resumo, "montar", "  resumo.montar"),
    ]:
        _cronometrar(dono, nome, rotulo)
    # Progresso novo (se existe): o tempo em cada thread de trabalho.
    try:
        from feixe.base_offline import progresso
    except ImportError:  # a versão de antes da janela de progresso
        progresso = None
    if progresso is not None:
        _cronometrar(progresso, "em_thread", "  em thread (progresso.em_thread)")

    orig_comecar, orig_acabar = fim.FimDoEnvio.comecar, fim.FimDoEnvio._acabar

    def comecar(self):
        self._t0 = time.perf_counter()
        return orig_comecar(self)

    def acabar(self):
        _TEMPOS.setdefault("fim do envio (abrir original, renomear, Lixeira)", []).append(
            time.perf_counter() - getattr(self, "_t0", time.perf_counter())
        )
        return orig_acabar(self)

    fim.FimDoEnvio.comecar, fim.FimDoEnvio._acabar = comecar, acabar


def _tabelas() -> List[str]:
    linhas = c.consultar_admin(
        "SELECT c.relname AS t FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace JOIN geometry_columns g "
        "ON g.f_table_schema = n.nspname AND g.f_table_name = c.relname WHERE n.nspname = %s AND c.relkind = 'r' "
        "AND c.reltuples > 0 ORDER BY c.relname",
        (ESQUEMA,),
    )
    return [r["t"] for r in linhas]


def _levar(p, tabelas) -> Tuple[str, Dict[str, int]]:
    """A pasta do trabalho com a folha inteira, sem a fila (direto no `levar_para`)."""
    from feixe.base_offline import pastas
    from feixe.base_offline import projeto as prj
    from qgis.core import QgsGeometry, QgsProject, QgsRectangle

    base = p.base
    x0, y0, x1, y1 = FOLHA_2530
    area_ = QgsGeometry.fromRect(QgsRectangle(x0 - 0.05, y0 - 0.05, x1 + 0.05, y1 + 0.05))
    cbs = prj.camadas_de_banco()
    conexoes = [dict(cb.conexao, _senha=prj.senha_da_fonte(cb.camada)) for cb in cbs if cb.editavel]
    params = base._params(conexoes, perguntar=False)
    for cb in cbs:
        cb.feicoes = prj.contar(cb.camada, area_)
    proj = QgsProject.instance()
    inv = pastas.inventariar(proj, proj.absolutePath())

    class Prog:
        def fase(self, *_a):
            return True

        def valor(self, *_a):
            return True

    folhas = [{"folha": "2530", "geoms": []}]
    pasta = base.levar_para(p.pendrive(), inv, cbs, area_, params, "medição", folhas, Prog())
    return pasta, {cb.camada.name(): cb.feicoes for cb in cbs}


def main() -> int:
    bat = c.Bateria("medir_envio", indice=int(os.environ.get("FEIXE_MEDIR_INDICE", "1")))
    tabelas = _tabelas()
    bat.limpeza(lotes=[], tabelas_base=[(ESQUEMA, t, "") for t in tabelas])
    linhas_saida: List[str] = []
    try:
        p = bat.pessoa(bat.operadores[0])
        p.entrar()
        p.sincronizar()
        p.projeto_base([(ESQUEMA, t) for t in tabelas])
        t = time.perf_counter()
        rot = c.Roteiro(bat.anon, bat.pasta_capturas, "levar")
        desfazer = rot.instalar()
        try:
            pasta, feicoes = _levar(p, tabelas)
        finally:
            desfazer()
        levar_s = time.perf_counter() - t
        total = sum(feicoes.values())
        print(f"pasta levada em {levar_s:.2f} s: {total} feições em {len(feicoes)} camadas", flush=True)

        camada = p.camada(TRECHO)
        chave = next(iter(sorted(c.chaves_na_camada(camada))))
        campo = "nome" if camada.fields().indexOf("nome") >= 0 else "observacao"
        c.editar(camada, alterar={chave: {campo: "medição"}})

        _instrumentar()
        # O que roda com a pasta aberta, antes do envio.
        p.base.atualizar()
        from feixe.base_offline import pacote as pac

        levadas = pac.camadas(p.base.gpkg_ativo())
        p.base._fundo = p.base._params([cc.conexao for cc in levadas if cc.editavel], perguntar=False) or {}
        p.base.verificar_fundo()
        perfil = cProfile.Profile() if os.environ.get("FEIXE_MEDIR_PERFIL") else None
        if perfil:
            perfil.enable()
        s = p.devolver("medir", [c.DEVOLVER])
        if perfil:
            perfil.disable()
            destino = os.path.join(c.SAIDA, "medir_envio.prof")
            os.makedirs(c.SAIDA, exist_ok=True)
            perfil.dump_stats(destino)
            print(f"cProfile: {destino}")
        print("erro:", s.erro, "| enviada:", bool(s.enviada), "| diálogos:", [v["dialogo"] for v in s.vistos])
        linhas_saida.append(f"| {'etapa':<52} | {'vezes':>5} | {'total (s)':>9} |")
        linhas_saida.append(f"|{'-' * 54}|{'-' * 7}|{'-' * 11}|")
        for rotulo, ts in _TEMPOS.items():
            linhas_saida.append(f"| {rotulo:<52} | {len(ts):>5} | {sum(ts):>9.3f} |")
        print("\n".join(linhas_saida), flush=True)
    finally:
        rel = bat.encerrar()
    return 0 if rel.get("ok") else 1


if __name__ == "__main__":
    codigo = 1
    try:
        codigo = main()
    finally:
        c.encerrar_qgis(codigo)
