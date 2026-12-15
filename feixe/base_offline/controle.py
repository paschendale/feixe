"""Liga a base offline à barra e ao plugin: Trabalhar offline, Devolver, a volta ao abrir o projeto e o teste em
segundo plano que mostra o Devolver.

Estados da barra (`BarraFeixe.mostrar_base`): `online` (botão Trabalhar offline), `offline` (etiqueta laranja com as
folhas e as alterações, sem Devolver), `pronto` (o banco de todas as camadas responde: aparece Devolver). O teste roda
junto com a sincronização das cargas, na thread do `Trabalhador`; a base só volta com o clique, porque pode ter
conflito. Quando o banco responde, o ensaio também roda ali (sem gravar nada) e a etiqueta já conta o que o banco não
aceita.

Pasta portátil: o Trabalhar offline monta uma pasta escolhida pela pessoa (`portatil`), com a cópia do projeto, os
insumos de arquivo (`pastas`), o workspace do Feixe e o pacote da base; o projeto aberto passa a ser a cópia, com a
conta e o workspace da pasta (`plugin.usar_pacote`). Abrir a cópia em qualquer computador valida o `pacote.json` e
faz o mesmo; fechar o projeto ou abrir outro volta à conta e ao workspace da máquina (`plugin.largar_pacote`).

O resto roda na thread principal.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import shutil
import socket
import sqlite3
import threading
import time
import uuid as uuidmod
from typing import Dict, List, Optional, Tuple

from qgis.core import Qgis, QgsCoordinateTransform, QgsGeometry, QgsProject, QgsRectangle
from qgis.PyQt.QtCore import QObject, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication, QFileDialog, QMessageBox, QProgressDialog

from ..core import camadas as feixe_camadas
from ..core import log
from ..core.dados.local import base as lbase
from ..core.dados.local import grupos as lgrupos
from ..core.versao import versao_plugin
from ..sync import esquema
from . import banco, dialogos, pastas, portatil, registro, textos
from . import diferencas as dif
from . import pacote as pac
from . import projeto as prj


class _Sinais(QObject):
    estado = pyqtSignal(dict)


class _ProgressoQt:
    """O QProgressDialog do Trabalhar offline, por fases (insumos, cargas, base), de 0 a 1000 (os bytes dos insumos
    passam do inteiro de 32 bits do Qt)."""

    def __init__(self, janela):
        self.d = QProgressDialog("Montando a pasta do trabalho offline…", "Cancelar", 0, 1000, janela)
        self.d.setWindowModality(Qt.WindowModal)
        self.d.setMinimumDuration(300)
        self.total = 1

    def fase(self, texto: str, total: int) -> bool:
        self.total = max(1, int(total))
        self.d.setLabelText(texto)
        self.d.setValue(0)
        QApplication.processEvents()
        return not self.d.wasCanceled()

    def valor(self, feito: int) -> bool:
        self.d.setValue(int(1000 * min(feito, self.total) / self.total))
        QApplication.processEvents()
        return not self.d.wasCanceled()

    def fechar(self) -> None:
        self.d.close()


def _travado(ws):
    """A trava do workspace (a mesma das transações do plugin), para a cópia não pegar o meio de uma escrita."""
    trava = getattr(ws, "_trava", None)
    return trava if trava is not None else contextlib.nullcontext()


def _mesmo_arquivo(a: Optional[str], b: Optional[str]) -> bool:
    if not a or not b:
        return False
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


class BaseOffline:
    def __init__(self, plugin, icone):
        self.p = plugin
        self.iface = plugin.iface
        self.amb = plugin.amb
        self.indicadores = prj.Indicadores(self.iface, icone)
        self.sinais = _Sinais()
        self.sinais.estado.connect(self._aplicar_estado, Qt.QueuedConnection)
        self._trava = threading.Lock()
        self._fundo: Dict[str, Dict] = {}  # chave da conexão -> params sem perguntar (para o teste em segundo plano)
        self._estado = {"gpkg": None, "alteracoes": 0, "folhas": 0, "recusas": 0, "pronto": False}
        QgsProject.instance().cleared.connect(self.projeto_fechado)

    # --- utilidades -------------------------------------------------------------------------------------------------
    @property
    def janela(self):
        return self.iface.mainWindow()

    def _avisar(self, texto: str, nivel=Qgis.Info, segundos: int = 8) -> None:
        self.iface.messageBar().pushMessage("Feixe", texto, nivel, segundos)

    def _usuario(self) -> str:
        return self.p.conta_efetiva() or "sem_conta"

    def gpkg_ativo(self) -> Optional[str]:
        prop = prj.ler_propriedade()
        g = self._resolver((prop or {}).get("gpkg"))
        return g if g and os.path.isfile(g) else None

    @staticmethod
    def _resolver(caminho: Optional[str]) -> Optional[str]:
        """O caminho do pacote na propriedade do projeto: relativo à pasta do projeto (pasta portátil) ou absoluto
        (pacote antigo, em ~/.feixe)."""
        if not caminho:
            return None
        if os.path.isabs(caminho):
            return caminho
        return os.path.normpath(os.path.join(QgsProject.instance().absolutePath() or "", caminho))

    def _camada(self, c: pac.CamadaPacote):
        return QgsProject.instance().mapLayer(c.layer_id)

    def _params(self, conexoes: List[Dict], perguntar: bool = True) -> Optional[Dict[str, Dict]]:
        # Conta efetiva (a do pacote portátil aberto, senão a da máquina). Perguntando (Devolver, na thread principal),
        # a senha da conta do pacote que falta é pedida pelo diálogo do Feixe; em segundo plano, nunca.
        cred = self.p.credenciais_efetivas(pedir=perguntar)
        saida = {}
        for c in conexoes:
            chave = prj.chave_conexao(c)
            if chave in saida:
                continue
            p = prj.params_conexao(c, self.amb, cred, perguntar=perguntar, senha_fonte=c.get("_senha", ""))
            if p is None:
                return None
            saida[chave] = p
        return saida

    def _salvar_projeto(self) -> bool:
        proj = QgsProject.instance()
        if not proj.fileName():
            caminho, _ = QFileDialog.getSaveFileName(self.janela, "Salvar o projeto antes de trabalhar offline", "",
                                                     "Projetos QGIS (*.qgz)")  # fmt: skip
            if not caminho:
                return False
            if not caminho.lower().endswith((".qgz", ".qgs")):
                caminho += ".qgz"
            proj.setFileName(caminho)
        if not proj.write():
            self._avisar(f"Não consegui salvar o projeto: {proj.error()}", Qgis.Warning, 0)
            return False
        return True

    # --- estado e barra ---------------------------------------------------------------------------------------------
    def mostrar(self) -> None:
        barra = self.p.barra
        if barra is None:
            return
        e = self._estado
        if not e["gpkg"]:
            barra.mostrar_base("online", "")
            return
        barra.mostrar_base("pronto" if e["pronto"] else "offline",
                           textos.etiqueta_offline(e["folhas"], e["alteracoes"], e["recusas"]))  # fmt: skip

    def _aplicar_estado(self, novo: dict) -> None:
        if novo.get("gpkg") != self._estado.get("gpkg") and novo.get("gpkg") is not None:
            return  # resposta de um pacote que já voltou
        self._estado.update(novo)
        self.mostrar()

    def _contar(self, gpkg: str) -> Tuple[int, int]:
        """(alterações da pessoa, folhas) sem o banco: o pacote contra o retrato."""
        total = 0
        for c in pac.camadas(gpkg):
            if not c.editavel:
                continue
            retrato = pac.retrato(gpkg, c.tabela)
            d = dif.comparar(retrato, pac.hashes(gpkg, c), {r.chave: r.hash_banco for r in retrato.values()})
            total += d.alteracoes
        return total, len(pac.info(gpkg).get("folhas") or [])

    def atualizar(self) -> None:
        """Relê o pacote ativo (thread principal) e mostra na barra."""
        gpkg = self.gpkg_ativo()
        if not gpkg:
            self._estado = {"gpkg": None, "alteracoes": 0, "folhas": 0, "recusas": 0, "pronto": False}
            self.mostrar()
            return
        alteracoes, folhas = self._contar(gpkg)
        self._estado.update(gpkg=gpkg, alteracoes=alteracoes, folhas=folhas)
        if not self._fundo:
            conexoes = [c.conexao for c in pac.camadas(gpkg) if c.editavel]
            self._fundo = self._params(conexoes, perguntar=False) or {}
        self.mostrar()

    def verificar_fundo(self) -> None:
        """Na thread do `Trabalhador`: o banco de todas as camadas responde? Se sim, o ensaio, sem gravar."""
        gpkg = self._estado.get("gpkg")
        if not gpkg or not self._trava.acquire(blocking=False):
            return
        try:
            params = dict(self._fundo)
            pronto = bool(params) and all(banco.alcancavel(p) for p in params.values())
            novo = {"gpkg": gpkg, "pronto": pronto}
            try:
                novo["alteracoes"], novo["folhas"] = self._contar(gpkg)
                if pronto and all(p.get("password") for p in params.values()):
                    novo["recusas"] = len(self._ensaiar(gpkg, params)[1])
            except Exception as e:  # noqa: BLE001
                log.erro(f"base offline: teste em segundo plano: {e}")
            self.sinais.estado.emit(novo)
        finally:
            self._trava.release()

    # --- análise e ensaio -------------------------------------------------------------------------------------------
    def _analisar(self, gpkg: str, conns: Dict[str, object]):
        """[(camada, retrato, diferenças, escolhas, linhas do banco dos conflitos)] das camadas editáveis."""
        saida = []
        for c in pac.camadas(gpkg):
            if not c.editavel:
                continue
            retrato = pac.retrato(gpkg, c.tabela)
            cur = conns[prj.chave_conexao(c.conexao)].cursor()
            linhas_b = banco.ler(cur, c, [r.chave for r in retrato.values()])
            conns[prj.chave_conexao(c.conexao)].rollback()
            hb = {k: banco.hash_banco(c, v) for k, v in linhas_b.items()}
            d = dif.comparar(retrato, pac.hashes(gpkg, c), hb)
            saida.append((c, retrato, d, pac.escolhas(gpkg, c.tabela), linhas_b))
        return saida

    def _planos(self, gpkg: str, analise) -> Dict[str, List[banco.Plano]]:
        planos: Dict[str, List[banco.Plano]] = {}
        for c, retrato, d, esc, _ in analise:
            ops = d.operacoes(esc)
            fids = [o.fid for o in ops if o.tipo != dif.APAGAR]
            linhas = {fid: (vals, wkb) for fid, vals, wkb in pac.linhas(gpkg, c, fids)}
            conflitos = [cf.fid for cf in d.conflitos if esc.get(cf.fid) == dif.MINHA]
            planos.setdefault(prj.chave_conexao(c.conexao), []).append(banco.Plano(c, ops, retrato, linhas, conflitos))
        return planos

    def _ensaiar(self, gpkg: str, params: Dict[str, Dict]):
        conns = {k: banco.conectar(p, timeout=5) for k, p in params.items()}
        try:
            analise = self._analisar(gpkg, conns)
            recusas: List[banco.Recusa] = []
            for chave, planos in self._planos(gpkg, analise).items():
                recusas += banco.devolver(conns[chave], planos, gravar=False).recusas
            return analise, recusas
        finally:
            for conn in conns.values():
                conn.close()

    # --- Trabalhar offline ------------------------------------------------------------------------------------------
    def _sincronizar_antes(self) -> None:
        """Traz da CCAR a fila de agora (uma folha atribuída há pouco ainda não chegou ao workspace) e deixa o Feixe
        montar as camadas de uma atividade nova. Sem rede, segue com o que já está no computador."""
        if self.p.credenciais_efetivas() is None or self.p.motivo_bloqueio():
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for _ in range(40):  # a rodada de segundo plano pode estar no meio: espera ela, até uns 20 s
                if self.p.sinc.sincronizar().get("estado") != "em_andamento":
                    break
                time.sleep(0.5)
                QApplication.processEvents()
            QApplication.processEvents()  # o resultado volta à barra e às camadas pela fila de eventos
        except Exception as e:  # noqa: BLE001
            log.erro(f"base offline: sincronizar antes de levar: {e}")
        finally:
            QApplication.restoreOverrideCursor()

    def _area_da_fila(self) -> Tuple[Optional[Tuple[str, List[Dict], bool]], str]:
        """((atividade, folhas, cq), "") ou (None, o que a pessoa precisa fazer)."""
        ws = self.p.workspace()
        if ws is None:
            return None, "Conecte ao Feixe primeiro: a área do Trabalhar offline são as folhas da sua fila."
        modo = feixe_camadas.modo_atual()
        if modo == "cq":
            e = feixe_camadas.ativa_cq()
            if e is not None:
                # O CQ de um tema se faz junto: a área são as amostras da pessoa em todos os elementos do tema ativo.
                do_tema = [x["id_atividade"] for x in feixe_camadas.elementos_cq() if x["tema"] == e["tema"]]
                with ws.leitura() as ex:
                    folhas = lbase.folhas_da_fila(ex, do_tema or [e["id_atividade"]], True)
                if folhas:
                    return (f"CQ · {e['tema']}", folhas, True), ""
            return None, textos.sem_amostras(f"CQ · {e['tema']}" if e else None)
        ativa = feixe_camadas.ativa() if modo == "execucao" else None
        with ws.leitura() as ex:
            if ativa is not None:
                folhas = lbase.folhas_da_fila(ex, ativa["atividades"], False)
                if folhas:
                    return (ativa["rotulo"], folhas, False), ""
            grupos = lgrupos.execucao(ex)
            com_folhas = [g for g in grupos if lbase.folhas_da_fila(ex, g["atividades"], False)]
        na_arvore = {s["chave"] for s in feixe_camadas.subgrupos_execucao()}
        outras = [(g["rotulo"], g["chave"] in na_arvore) for g in com_folhas]
        return None, textos.sem_folhas(ativa["rotulo"] if ativa else None, outras, modo == "execucao")

    def trabalhar_offline(self) -> None:
        if self.gpkg_ativo():
            self.atualizar()
            return
        if self.p.pacote_ativo() is not None:
            self._avisar("Este projeto já é a cópia de um trabalho offline. Para levar de novo, abra o projeto "
                         "original.", Qgis.Info, 10)  # fmt: skip
            return
        cbs = prj.camadas_de_banco()
        if not cbs:
            self._avisar("Este projeto não tem camadas de banco para levar.", Qgis.Info)
            return
        abertas = prj.em_edicao([cb.camada for cb in cbs])
        if abertas:
            self._avisar(f"Salve as edições antes de trabalhar offline: {', '.join(abertas)}.", Qgis.Warning, 12)
            return
        proj = QgsProject.instance()
        if not proj.fileName() and not self._salvar_projeto():  # os insumos são relativos à pasta do projeto
            return
        self._sincronizar_antes()
        fila, motivo = self._area_da_fila()
        if fila is None:
            self._avisar(motivo, Qgis.Warning, 0)
            return
        atividade, folhas, _cq = fila
        area_ = prj.area(folhas)
        if area_ is None:
            self._avisar(
                "As folhas da sua fila estão sem geometria no Feixe. Sincronize e tente de novo.", Qgis.Warning
            )
            return
        conexoes = []
        for cb in cbs:
            if cb.editavel:
                conexoes.append(dict(cb.conexao, _senha=prj.senha_da_fonte(cb.camada)))
        params = self._params(conexoes)
        if params is None:
            return
        for chave, p in params.items():
            if not banco.alcancavel(p, timeout=5):
                self._avisar(f"O banco {chave} não responde: sem ele não dá para levar a base.", Qgis.Warning, 12)
                return

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for cb in cbs:
                cb.feicoes = prj.contar(cb.camada, area_)
            inv = pastas.inventariar(proj, proj.absolutePath())
        finally:
            QApplication.restoreOverrideCursor()
        grupos: Dict[str, List[Tuple[str, str, int]]] = {}
        for cb in cbs:
            obs = "editar" if cb.editavel else cb.motivo
            grupos.setdefault(f"{cb.conexao.get('dbname')} · {cb.chave_conexao}", []).append(
                (cb.camada.name(), obs, cb.feicoes or 0)
            )
        total = sum(cb.feicoes or 0 for cb in cbs)
        extra = self._espaco_extra(total)
        fora = textos.ficam_de_fora([f.nome for f in inv.servicos], [f.nome for f in inv.faltando],
                                    [f.nome for f in inv.memoria])  # fmt: skip
        sugestao = os.path.dirname(proj.absolutePath()) or proj.absolutePath()
        dlg = dialogos.DialogoLevar(
            self.janela, atividade, [f["folha"] for f in folhas], list(grupos.items()), fora,
            f"{total:,} feições na área".replace(",", "."), destino=sugestao,
            insumos=textos.insumos(len(inv.arquivos), inv.tamanho),
            verificar=lambda d: pastas.verificar_destino(d, inv, extra),
        )  # fmt: skip
        if not dlg.exec_():
            return
        if not self._salvar_projeto():
            return
        inv = pastas.inventariar(proj, proj.absolutePath())  # de novo: o projeto acabou de ser salvo
        motivo = pastas.verificar_destino(dlg.destino, inv, extra)
        if motivo:
            self._avisar(motivo, Qgis.Warning, 0)
            return
        self._levar(cbs, area_, params, atividade, folhas, dlg.destino, inv)

    def _espaco_extra(self, feicoes: int) -> int:
        """Bytes além dos insumos: o workspace, a base (uma estimativa por feição) e o projeto."""
        ws = self.p.workspace()
        tam = 0
        for sufixo in ("", "-wal"):
            with contextlib.suppress(OSError):
                tam += os.path.getsize(ws.caminho + sufixo)
        return tam + feicoes * 2048 + 4 * 1024 * 1024

    def _levar(self, cbs, area_, params, atividade, folhas, destino, inv) -> None:
        prog = _ProgressoQt(self.janela)
        try:
            self.levar_para(destino, inv, cbs, area_, params, atividade, folhas, prog)
        except InterruptedError:
            self._avisar("Trabalhar offline cancelado. O projeto ficou como estava.", Qgis.Info, 8)
        except Exception as e:  # noqa: BLE001
            log.erro(f"base offline: levar: {e}")
            self._avisar(f"Não deu para trabalhar offline: {e}. O projeto ficou como estava.", Qgis.Critical, 0)
        finally:
            prog.fechar()

    def levar_para(self, destino, inv, cbs, area_, params, atividade, folhas, prog) -> str:
        """Monta a pasta portátil em `destino` e passa a sessão para ela (a cópia do projeto, a conta e o workspace
        da pasta). `prog`: `fase(texto, total)` e `valor(feito)`, que devolvem False para cancelar. Volta o caminho
        da pasta. Cancelado ou com erro, a sessão volta ao projeto original como estava, a pasta pela metade é
        apagada e o erro sobe (`InterruptedError` no cancelamento)."""
        proj = QgsProject.instance()
        original = proj.fileName()
        conta = self._usuario()
        ws = self.p.workspace()
        pasta = portatil.nome_pasta(destino, original)
        c = portatil.caminhos(pasta)
        mexeu = False
        try:
            os.makedirs(c.feixe)
            if not prog.fase("Copiando os insumos do projeto…", inv.tamanho):
                raise InterruptedError("cancelado")
            novas = pastas.copiar(inv, pasta, lambda feito, _t, _d: prog.valor(feito))
            if not prog.fase("Copiando as suas cargas…", 1):
                raise InterruptedError("cancelado")
            uid, maquina = str(uuidmod.uuid4()), socket.gethostname()
            meta = {portatil.META_UUID: uid, portatil.META_MAQUINA: maquina,
                    portatil.META_COPIADO: portatil.agora_iso()}  # fmt: skip
            with _travado(ws):
                pendentes = portatil.copiar_workspace(ws.conn, c.workspace, meta)
            levadas = self._criar_base(c.base, cbs, area_, params, atividade, folhas, prog, uid)
            mexeu = True  # daqui em diante o projeto aberto muda: desfazer é reabrir o original
            for lc in levadas:
                camada = self._camada(lc)
                if camada is None or not prj.para_o_pacote(camada, c.base, lc):
                    raise RuntimeError(f"a camada {lc.nome} não abriu do pacote")
            falhas = pastas.repontar(proj, novas)
            ws_maquina = ws.caminho
            self.p.usar_pacote(c.workspace, conta)
            prj.repontar_workspace(ws_maquina, c.workspace)  # se a remontagem do grupo Feixe não rodou
            prj.gravar_propriedade(portatil.relativo(c.base, pasta), levadas, {"folhas": len(folhas), "pacote": uid})
            copia = os.path.join(pasta, os.path.splitext(os.path.basename(original))[0] + ".qgz")
            if not pastas.gravar_copia(proj, copia):
                raise RuntimeError(f"não consegui gravar a cópia do projeto: {proj.error()}")
            dados = portatil.novo(
                conta, self.amb.nome, versao_plugin(), esquema.VERSAO, original, os.path.basename(copia), maquina,
                extra={"atividade": atividade, "folhas": [f["folha"] for f in folhas]}, uuid=uid,
            )  # fmt: skip
            portatil.gravar(pasta, dados)
        except BaseException:
            self._desfazer_levar(original, pasta, mexeu)
            raise
        registro.anotar_pasta(self.amb.nome, conta, uid, pasta, original,
                              {"copia": copia, "levado_em": dados["criado_em"], "atividade": atividade,
                               "folhas": len(folhas), "maquina": maquina})  # fmt: skip
        self._marcar(levadas)
        self._fundo = {}
        self.atualizar()
        texto = textos.levado(pasta, len(levadas))
        if pendentes:
            texto += " " + textos.pendentes_no_levar(pendentes)
        if falhas:
            texto += f" Não abriram da cópia e continuam lendo o original: {', '.join(n for _l, n in falhas)}."
        self._avisar(texto, Qgis.Warning if falhas else Qgis.Success, 0 if (falhas or pendentes) else 15)
        return pasta

    def _desfazer_levar(self, original: str, pasta: str, mexeu: bool) -> None:
        """A sessão volta ao projeto original (reaberto do disco, onde ficou salvo antes de começar; o `cleared`
        devolve a conta e o workspace da máquina) e a pasta pela metade é apagada."""
        if mexeu:
            try:
                QgsProject.instance().read(original)
            except Exception as e:  # noqa: BLE001
                log.erro(f"base offline: reabrir o original: {e}")
        if self.p.pacote_ativo() is not None:
            with contextlib.suppress(Exception):
                self.p.largar_pacote()
        shutil.rmtree(pasta, ignore_errors=True)
        if os.path.exists(pasta):
            log.erro(f"base offline: a pasta pela metade ficou em {pasta}")

    def _criar_base(self, gpkg, cbs, area_, params, atividade, folhas, prog, uid) -> List[pac.CamadaPacote]:
        """O pacote da base em `gpkg`: as camadas de banco recortadas pela área, o manifesto e o retrato. Não troca a
        fonte das camadas."""
        total = sum(cb.feicoes or 0 for cb in cbs) or 1
        if not prog.fase("Levando a base para o pacote…", total):
            raise InterruptedError("cancelado")
        feitas = [0]

        def andar():
            feitas[0] += 200
            return prog.valor(feitas[0])

        levadas: List[pac.CamadaPacote] = []
        usadas: set = set()
        tabelas = []
        for cb in cbs:
            tabela = prj.nome_tabela(cb.camada, usadas)
            prj.copiar(cb.camada, area_, gpkg, tabela, andar)
            tabelas.append(tabela)
        if not os.path.exists(gpkg):
            sqlite3.connect(gpkg).close()
        pac.preparar(gpkg, {"ambiente": self.amb.nome, "usuario": self._usuario(), "atividade": atividade,
                            "folhas": [f["folha"] for f in folhas], "pacote": uid,
                            "projeto": QgsProject.instance().fileName()})  # fmt: skip
        conns = {k: banco.conectar(p) for k, p in params.items()}
        try:
            for cb, tabela in zip(cbs, tabelas):
                c = prj.descrever(cb, tabela)
                if cb.editavel:
                    conn = conns[cb.chave_conexao]
                    cur = conn.cursor()
                    c = prj.descrever(cb, tabela, list(banco.tipos(cur, c).colunas))
                    hp = pac.hashes(gpkg, c)
                    chaves = pac.chaves(gpkg, c)
                    hb = banco.hashes(cur, c, [k for k in chaves.values() if k is not None])
                    conn.rollback()
                    pac.gravar_retrato(gpkg, tabela, [(fid, k, hp[fid], hb.get(k, ""))
                                                      for fid, k in chaves.items() if k is not None])  # fmt: skip
                pac.gravar_camada(gpkg, c)
                levadas.append(c)
        finally:
            for conn in conns.values():
                conn.close()
        return levadas

    def _marcar(self, levadas: List[pac.CamadaPacote]) -> None:
        self.indicadores.marcar([c.layer_id for c in levadas],
                                "No pacote offline do Feixe: as edições ficam no computador até devolver.")  # fmt: skip

    # --- Devolver ---------------------------------------------------------------------------------------------------
    def _ver_no_mapa(self, c: pac.CamadaPacote, fid: Optional[int], wkb_banco: Optional[bytes] = None) -> None:
        camada = self._camada(c)
        if camada is None:
            return
        geoms = []
        if fid is not None:
            f = camada.getFeature(fid)
            if f.isValid() and f.hasGeometry():
                geoms.append(f.geometry())
        if wkb_banco:
            g = QgsGeometry()
            g.fromWkb(wkb_banco)
            geoms.append(g)
        if not geoms:
            return
        canvas = self.iface.mapCanvas()
        tr = QgsCoordinateTransform(camada.crs(), canvas.mapSettings().destinationCrs(), QgsProject.instance())
        caixa = QgsRectangle(geoms[0].boundingBox())
        for g in geoms[1:]:
            caixa.combineExtentWith(g.boundingBox())
        caixa = tr.transformBoundingBox(caixa)
        caixa.scale(3)
        canvas.setExtent(caixa)
        canvas.refresh()
        canvas.flashGeometries(geoms, camada.crs())

    def devolver(self) -> None:
        gpkg = self.gpkg_ativo()
        if not gpkg:
            return
        levadas = pac.camadas(gpkg)
        abertas = prj.em_edicao([x for x in (self._camada(c) for c in levadas) if x is not None])
        if abertas:
            self._avisar(f"Salve as edições antes de devolver: {', '.join(abertas)}.", Qgis.Warning, 12)
            return
        params = self._params([c.conexao for c in levadas if c.editavel])
        if params is None:
            return
        while True:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                analise, recusas = self._ensaiar(gpkg, params)
            except Exception as e:  # noqa: BLE001
                QApplication.restoreOverrideCursor()
                self._avisar(f"O banco não respondeu: {e}", Qgis.Warning, 12)
                return
            QApplication.restoreOverrideCursor()
            acao = self._dialogo_devolver(gpkg, levadas, analise, recusas)
            if acao == dialogos.DialogoDevolver.ESCOLHER:
                self._escolher(gpkg, analise)
                continue
            if acao == dialogos.DialogoDevolver.RECUSAS:
                if self._recusas(gpkg, analise, recusas):
                    return  # foi corrigir no mapa
                continue
            if acao == dialogos.DialogoDevolver.MAPA:
                self._selecionar_alteracoes(analise)
                return
            if acao != dialogos.DialogoDevolver.DEVOLVER:
                return
            if self._gravar(gpkg, levadas, params, analise):
                return

    def _dialogo_devolver(self, gpkg, levadas, analise, recusas) -> Optional[str]:
        linhas = []
        tot = [0, 0, 0, 0]
        conflitos = pendentes = 0
        por = {c.tabela: (d, esc) for c, _r, d, esc, _l in analise}
        for c in levadas:
            if not c.editavel:
                linhas.append((c.nome, "–", "–", "–", "só leitura"))
                continue
            d, esc = por[c.tabela]
            linha = (c.nome, str(len(d.novas)), str(len(d.alteradas)), str(len(d.apagadas)),
                     textos.no_banco(d.mudaram_no_banco, len(d.conflitos)))  # fmt: skip
            linhas.append(linha)
            tot[0] += len(d.novas)
            tot[1] += len(d.alteradas)
            tot[2] += len(d.apagadas)
            conflitos += len(d.conflitos)
            pendentes += len(d.pendentes(esc))
        esc_por = {c.tabela: esc for c, _r, _d, esc, _l in analise}
        abertas = [r for r in recusas if esc_por.get(r.tabela, {}).get(r.fid) != dif.DESCARTAR]
        total = sum(d.alteracoes for _c, _r, d, _e, _l in analise)
        info = pac.info(gpkg)
        levado = (info.get("levado_em") or "")[:16].replace("T", " ")
        dlg = dialogos.DialogoDevolver(
            self.janela, "Devolver a base ao banco", f"Levada em {levado} (UTC) · grava com o seu login", linhas,
            (tot[0], tot[1], tot[2], total), conflitos, pendentes, len(recusas), len(abertas),
            textos.botao_devolver(total),
        )  # fmt: skip
        return dlg.acao if dlg.exec_() else None

    def _escolher(self, gpkg, analise) -> None:
        itens, chaves = [], []
        for c, _r, d, esc, linhas_b in analise:
            camada = self._camada(c)
            for cf in d.conflitos:
                minha = None
                if cf.minha != dif.APAGADA and camada is not None:
                    f = camada.getFeature(cf.fid)
                    minha = QgsGeometry(f.geometry()) if f.isValid() and f.hasGeometry() else QgsGeometry()
                outra = None
                wkb = (linhas_b.get(cf.chave) or (None, None))[1]
                if cf.outra != dif.APAGADA:
                    outra = QgsGeometry()
                    if wkb:
                        outra.fromWkb(wkb)
                itens.append({
                    "pergunta": textos.pergunta_conflito(cf, c.nome), "minha": minha, "outra": outra,
                    "rotulo_minha": textos.minha_rotulo(cf), "rotulo_outra": textos.outra_rotulo(cf),
                    "escolha": esc.get(cf.fid),
                    "ver_no_mapa": lambda c=c, fid=cf.fid, wkb=wkb: self._ver_no_mapa(c, fid, wkb),
                })  # fmt: skip
                chaves.append((c.tabela, cf.fid))
        if not itens:
            return
        escolhas = dialogos.escolher(self.janela, itens)
        for i, e in (escolhas or {}).items():
            pac.escolher(gpkg, chaves[i][0], chaves[i][1], e)

    def _recusas(self, gpkg, analise, recusas) -> bool:
        por = {c.tabela: (c, esc) for c, _r, _d, esc, _l in analise}
        itens = []
        for r in recusas:
            c, esc = por[r.tabela]
            itens.append({"frase": textos.frase_recusa(r.operacao, c.nome, r.mensagem, r.dica),
                          "desfeita": esc.get(r.fid) == dif.DESCARTAR,
                          "ver_no_mapa": lambda _=False, c=c, fid=r.fid: self._ver_no_mapa(c, fid)})  # fmt: skip
        dlg = dialogos.DialogoRecusas(self.janela, itens)
        dlg.exec_()
        for i, r in enumerate(recusas):
            pac.escolher(gpkg, r.tabela, r.fid, dif.DESCARTAR if dlg.desfazer.get(i) else None)
        if dlg.corrigir is not None:
            r = recusas[dlg.corrigir]
            c = por[r.tabela][0]
            camada = self._camada(c)
            if camada is not None:
                self.iface.setActiveLayer(camada)
                camada.selectByIds([r.fid])
                self._ver_no_mapa(c, r.fid)
            return True
        return False

    def _selecionar_alteracoes(self, analise) -> None:
        for c, _r, d, _e, _l in analise:
            camada = self._camada(c)
            if camada is not None:
                camada.selectByIds(d.novas + [f for f, _ in d.alteradas] + [cf.fid for cf in d.conflitos])
        self._avisar("As feições novas, alteradas e em conflito estão selecionadas nas camadas do pacote.")

    def _gravar(self, gpkg, levadas, params, analise) -> bool:
        conns = {k: banco.conectar(p) for k, p in params.items()}
        resultados: List[banco.Resultado] = []
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            for chave, planos in self._planos(gpkg, analise).items():
                r = banco.devolver(conns[chave], planos, gravar=True)
                resultados.append(r)
                if not r.gravado:
                    break
        except Exception as e:  # noqa: BLE001
            self._avisar(
                f"Não deu para devolver: {e}. Nada foi gravado; o pacote continua como está.", Qgis.Critical, 0
            )
            return True
        finally:
            QApplication.restoreOverrideCursor()
            for conn in conns.values():
                conn.close()
        falhou = next((r for r in resultados if not r.gravado), None)
        if falhou is not None:
            if falhou.mudaram:
                QMessageBox.information(self.janela, "Feixe",
                                        "Alguém mudou feições suas no banco agora. Escolha a versão.")  # fmt: skip
            return False  # volta ao diálogo, com os conflitos ou as recusas novas
        self._registrar(analise, resultados)
        total = sum(r.total for r in resultados)
        n_camadas = sum(1 for _c, _r, d, _e, _l in analise if d.alteracoes)
        self._fechar(gpkg, levadas)
        self._avisar(textos.devolvido(total, n_camadas), Qgis.Success, 12)
        return True

    def _registrar(self, analise, resultados) -> None:
        """Uma linha por camada no sync_log do workspace: o que voltou e as escolhas (a versão que não ficou)."""
        ws = self.p.workspace()
        if ws is None:
            return
        aplicadas: Dict[str, Dict[str, int]] = {}
        for r in resultados:
            for t, cont in r.aplicadas.items():
                aplicadas.setdefault(t, {}).update(cont)
        try:
            with ws.transacao() as ex:
                for c, _r, d, esc, _l in analise:
                    if not d.alteracoes:
                        continue
                    detalhe = {
                        "camada": c.nome, "tabela_banco": c.nome_banco, "aplicadas": aplicadas.get(c.tabela, {}),
                        "conflitos": [{"chave": cf.chave, "minha": cf.minha, "outra": cf.outra,
                                       "ficou": esc.get(cf.fid)} for cf in d.conflitos],
                        "descartadas": [fid for fid, e in esc.items() if e == dif.DESCARTAR],
                    }  # fmt: skip
                    ex.registrar_log(f"base:{c.nome_banco}", None, "devolver", "base_devolvida", detalhe)
        except Exception as e:  # noqa: BLE001
            log.erro(f"base offline: sync_log: {e}")

    def _fechar(self, gpkg: str, levadas: List[pac.CamadaPacote]) -> None:
        for c in levadas:
            camada = self._camada(c)
            if camada is not None:
                prj.para_o_banco(camada, c)
        try:
            with pac.abrir(gpkg, escrita=True) as conn:
                conn.execute("INSERT OR REPLACE INTO feixe_pacote (chave, valor) VALUES ('devolvido_em', ?)",
                             (json.dumps(dt.datetime.now(dt.timezone.utc).isoformat()),))  # fmt: skip
        except Exception as e:  # noqa: BLE001
            log.erro(f"base offline: marcar devolvido: {e}")
        prj.apagar_propriedade()
        pasta = portatil.pasta_do_projeto(QgsProject.instance().fileName()) if self.p.pacote_ativo() else None
        if pasta is not None:
            # Pasta portátil: a pasta fica marcada como devolvida (abrir de novo não a trata mais como offline). A conta
            # e o workspace dela continuam valendo até o projeto fechar: a outbox dela ainda sincroniza daqui.
            try:
                dados = portatil.marcar(pasta, estado=portatil.DEVOLVIDO, devolvido_em=portatil.agora_iso())
                registro.esquecer_pasta(self.amb.nome, self._usuario(), dados["uuid"])
            except Exception as e:  # noqa: BLE001
                log.erro(f"base offline: marcar a pasta devolvida: {e}")
        else:
            registro.esquecer(self.amb.nome, self._usuario(), QgsProject.instance().fileName())
        self.indicadores.limpar()
        self._salvar_projeto()
        self._fundo = {}
        self.atualizar()

    # --- abrir e fechar o projeto -----------------------------------------------------------------------------------
    def projeto_aberto(self, *_) -> None:
        self.indicadores.limpar()
        self._fundo = {}
        arquivo = QgsProject.instance().fileName()
        pasta = portatil.pasta_do_projeto(arquivo)
        if pasta is not None:
            self._abrir_pasta(pasta)
            self.atualizar()
            return
        self._largar()  # projeto que não é de uma pasta portátil: a conta e o workspace da máquina
        prop = prj.ler_propriedade()
        if prop:
            gpkg = self.gpkg_ativo()
            if gpkg:
                self._marcar(pac.camadas(gpkg))
            else:
                self._sem_pacote(prop)
            self.atualizar()
            return
        self.atualizar()
        self._avisar_pastas_fora(arquivo)
        item = registro.do_projeto(self.amb.nome, self._usuario(), arquivo)
        if not item:
            return
        r = QMessageBox.question(
            self.janela, "Feixe",
            "Este projeto tem alterações offline que ainda não voltaram ao banco. Voltar ao trabalho offline, com "
            "elas?", QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        )  # fmt: skip
        if r == QMessageBox.Yes:
            self._retomar(item["gpkg"])

    def projeto_fechado(self, *_) -> None:
        """Projeto fechado (ou outro abrindo): volta a conta e o workspace da máquina."""
        self.indicadores.limpar()
        self._fundo = {}
        self._largar()

    def _largar(self) -> None:
        if self.p.pacote_ativo() is None:
            return
        try:
            self.p.largar_pacote()
        except Exception as e:  # noqa: BLE001
            log.erro(f"base offline: largar o pacote: {e}")

    def _abrir_pasta(self, pasta: str) -> None:
        """O projeto aberto é a cópia de uma pasta portátil: valida o `pacote.json` e passa a valer a conta e o
        workspace da pasta (sem senha: nada aqui fala com o banco). O workspace da pasta nunca é recriado: versão que
        não abre é recusada com a explicação."""
        try:
            dados = portatil.ler(pasta)
        except portatil.PacoteInvalido as e:
            self._largar()
            self._avisar(f"Este projeto é de um trabalho offline, mas {e}.", Qgis.Critical, 0)
            return
        c = portatil.caminhos(pasta)
        resultado, msg = portatil.validar(dados, self.amb.nome, portatil.meta_workspace(c.workspace), esquema.VERSAO,
                                          esquema.MIGRACOES)  # fmt: skip
        if resultado != portatil.OK:
            self._largar()
            if resultado == portatil.JA_DEVOLVIDO:
                remontar = getattr(self.p, "_remontar_grupo", None)  # o grupo Feixe da cópia lê o workspace da pasta
                if remontar is not None:
                    with contextlib.suppress(Exception):
                        remontar()
            self._avisar(msg, Qgis.Warning if resultado == portatil.JA_DEVOLVIDO else Qgis.Critical, 0)
            return
        conta = dados["conta"]
        ativo = self.p.pacote_ativo()
        if ativo is None or not _mesmo_arquivo(ativo.workspace, c.workspace):
            try:
                self.p.usar_pacote(c.workspace, conta)
            except Exception as e:  # noqa: BLE001
                log.erro(f"base offline: abrir a pasta {pasta}: {e}")
                self._avisar(f"Não consegui abrir as cargas deste trabalho offline: {e}", Qgis.Critical, 0)
                return
            maquina = self.p.conta.maquina(self.amb)
            if not maquina or maquina[0] != conta:
                self._avisar(textos.conta_do_pacote(conta), Qgis.Info, 8)
        gpkg = self.gpkg_ativo()
        if gpkg:
            self._marcar(pac.camadas(gpkg))

    def _avisar_pastas_fora(self, arquivo: str) -> None:
        """O projeto de origem tem pastas portáteis que ainda não voltaram: aviso na barra de mensagens, sem travar
        nada, com Abrir o trabalho offline se a pasta mais recente está acessível. Pasta já devolvida (em outro
        computador) sai do registro."""
        if not arquivo:
            return
        restantes = []
        for item in registro.pastas_do_projeto(self.amb.nome, self._usuario(), arquivo):
            dados = None
            with contextlib.suppress(portatil.PacoteInvalido):
                if os.path.isfile(portatil.caminhos(item["pasta"]).json):
                    dados = portatil.ler(item["pasta"])
            if dados is not None and dados.get("uuid") != item["uuid"]:
                dados = None  # outra pasta no mesmo lugar
            if dados is not None and dados.get("estado") == portatil.DEVOLVIDO:
                registro.esquecer_pasta(self.amb.nome, self._usuario(), item["uuid"])
                continue
            restantes.append((item, dados is not None))
        if not restantes:
            return
        nomes = [os.path.basename(i["pasta"]) for i, _ in restantes]
        texto = textos.pastas_fora(nomes, portatil.quando(restantes[0][0].get("levado_em")))
        copia = next((i.get("copia") for i, ok in restantes if ok and os.path.isfile(i.get("copia") or "")), None)
        barra = self.iface.messageBar()
        if copia is None or not hasattr(barra, "createMessage"):
            barra.pushMessage("Feixe", texto, Qgis.Warning, 0)
            return
        from qgis.PyQt.QtWidgets import QPushButton

        w = barra.createMessage("Feixe", texto)
        b = QPushButton(textos.ABRIR_OFFLINE)
        b.clicked.connect(lambda _=False, c=copia: self.iface.addProject(c))
        w.layout().addWidget(b)
        barra.pushWidget(w, Qgis.Warning, 0)

    def _retomar(self, gpkg: str) -> None:
        levadas = pac.camadas(gpkg)
        for c in levadas:
            camada = self._camada(c)
            if camada is not None and not prj.no_pacote(camada, gpkg):
                prj.para_o_pacote(camada, gpkg, c)
        prj.gravar_propriedade(gpkg, levadas, {"folhas": len(pac.info(gpkg).get("folhas") or [])})
        self._marcar(levadas)
        self._salvar_projeto()
        self.atualizar()

    def _sem_pacote(self, prop: Dict) -> None:
        """Projeto salvo offline aberto onde o pacote não está: as camadas voltam ao banco, sem as alterações. Pacote
        antigo (em ~/.feixe de outro computador), ou a cópia de uma pasta portátil sem a pasta feixe ao lado."""
        portatil_ = not os.path.isabs(prop.get("gpkg") or "")
        for item in prop.get("camadas") or []:
            camada = QgsProject.instance().mapLayer(item.get("layer_id"))
            if camada is not None:
                c = pac.CamadaPacote(layer_id=camada.id(), nome=camada.name(), tabela=item.get("tabela", ""),
                                     provider=item.get("provider", "postgres"), fonte=item.get("fonte", ""),
                                     editavel=False)  # fmt: skip
                prj.para_o_banco(camada, c)
        prj.apagar_propriedade()
        if portatil_:
            self._avisar("Este projeto é a cópia de um trabalho offline, e a pasta feixe, com as alterações, não está "
                         "ao lado dele. As camadas voltaram a ler o banco. Abra o projeto de dentro da pasta inteira.",
                         Qgis.Warning, 0)  # fmt: skip
            return
        self._avisar("Este projeto foi salvo offline em outro computador, e o pacote com as alterações não está aqui. "
                     "As camadas voltaram a ler o banco; as alterações continuam no outro computador.",
                     Qgis.Warning, 0)  # fmt: skip

    def encerrar(self) -> None:
        with contextlib.suppress(TypeError, RuntimeError):
            QgsProject.instance().cleared.disconnect(self.projeto_fechado)
        self.indicadores.limpar()
