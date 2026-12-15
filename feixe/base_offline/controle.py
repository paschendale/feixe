"""Liga a base offline à barra e ao plugin: Trabalhar offline, Devolver, a volta ao abrir o projeto e o teste em
segundo plano que mostra o Devolver.

Estados da barra (`BarraFeixe.mostrar_base`): `online` (botão Trabalhar offline), `offline` (etiqueta laranja com as
folhas e as alterações, sem Devolver), `pronto` (o banco de todas as camadas responde: aparece Devolver). O teste roda
junto com a sincronização das cargas, na thread do `Trabalhador`; a base só volta com o clique, porque pode ter
conflito. Quando o banco responde, o ensaio também roda ali (sem gravar nada) e a etiqueta já conta o que o banco não
aceita.

O resto roda na thread principal.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import threading
import time
from typing import Dict, List, Optional, Tuple

from qgis.core import Qgis, QgsCoordinateTransform, QgsGeometry, QgsProject, QgsRectangle
from qgis.PyQt.QtCore import QObject, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication, QFileDialog, QMessageBox, QProgressDialog

from ..core import camadas as feixe_camadas
from ..core import log
from ..core.dados.local import base as lbase
from ..core.dados.local import grupos as lgrupos
from . import banco, dialogos, registro, textos
from . import diferencas as dif
from . import pacote as pac
from . import projeto as prj


class _Sinais(QObject):
    estado = pyqtSignal(dict)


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
        g = (prop or {}).get("gpkg")
        return g if g and os.path.isfile(g) else None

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
        cbs = prj.camadas_de_banco()
        if not cbs:
            self._avisar("Este projeto não tem camadas de banco para levar.", Qgis.Info)
            return
        abertas = prj.em_edicao([cb.camada for cb in cbs])
        if abertas:
            self._avisar(f"Salve as edições antes de trabalhar offline: {', '.join(abertas)}.", Qgis.Warning, 12)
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
        finally:
            QApplication.restoreOverrideCursor()
        grupos: Dict[str, List[Tuple[str, str, int]]] = {}
        for cb in cbs:
            obs = "editar" if cb.editavel else cb.motivo
            grupos.setdefault(f"{cb.conexao.get('dbname')} · {cb.chave_conexao}", []).append(
                (cb.camada.name(), obs, cb.feicoes or 0)
            )
        outras = [c for c in QgsProject.instance().mapLayers().values() if c.id() not in {cb.camada.id() for cb in cbs}]
        fora = (
            f"Ficam como estão: {len(outras)} camadas que não são de banco (arquivos, imagens e as do Feixe)."
            if outras
            else ""
        )
        pasta = registro.pasta(self.amb.nome, self._usuario())
        total = sum(cb.feicoes or 0 for cb in cbs)
        rodape = f"{total:,} feições".replace(",", ".") + f" · {pasta}"
        dlg = dialogos.DialogoLevar(
            self.janela, atividade, [f["folha"] for f in folhas], list(grupos.items()), fora, rodape
        )
        if not dlg.exec_():
            return
        if not self._salvar_projeto():
            return
        self._levar(cbs, area_, params, atividade, folhas, pasta)

    def _levar(self, cbs, area_, params, atividade, folhas, pasta) -> None:
        os.makedirs(pasta, exist_ok=True)
        gpkg = prj.nome_do_pacote(QgsProject.instance().fileName(), pasta)
        total = sum(cb.feicoes or 0 for cb in cbs) or 1
        prog = QProgressDialog("Levando a base para o pacote…", "Cancelar", 0, total, self.janela)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(300)
        feitas = [0]

        def andar():
            feitas[0] += 200
            prog.setValue(min(feitas[0], total))
            QApplication.processEvents()
            return not prog.wasCanceled()

        trocadas: List[Tuple[object, pac.CamadaPacote]] = []
        levadas: List[pac.CamadaPacote] = []
        try:
            usadas: set = set()
            tabelas = []
            for cb in cbs:
                tabela = prj.nome_tabela(cb.camada, usadas)
                prj.copiar(cb.camada, area_, gpkg, tabela, andar)
                tabelas.append(tabela)
            pac.preparar(gpkg, {"ambiente": self.amb.nome, "usuario": self._usuario(), "atividade": atividade,
                                "folhas": [f["folha"] for f in folhas],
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
            for c in levadas:
                camada = self._camada(c)
                if camada is None or not prj.para_o_pacote(camada, gpkg, c):
                    raise RuntimeError(f"a camada {c.nome} não abriu do pacote")
                trocadas.append((camada, c))
        except Exception as e:  # noqa: BLE001
            prog.close()
            for camada, c in trocadas:
                prj.para_o_banco(camada, c)
            with_erro = isinstance(e, InterruptedError)
            if not with_erro:
                log.erro(f"base offline: levar: {e}")
                self._avisar(f"Não deu para trabalhar offline: {e}. O projeto ficou como estava.", Qgis.Critical, 0)
            return
        prog.close()
        prj.gravar_propriedade(gpkg, levadas, {"folhas": len(folhas)})
        registro.anotar(self.amb.nome, self._usuario(), QgsProject.instance().fileName(), gpkg,
                        {"levado_em": dt.datetime.now(dt.timezone.utc).isoformat(),
                         "atividade": atividade})  # fmt: skip
        self._marcar(levadas)
        self._salvar_projeto()
        self._fundo = {}
        self.atualizar()
        self._avisar(f"Base offline: {len(levadas)} camadas no pacote. Edite como sempre; o Devolver aparece quando "
                     "o banco responder.", Qgis.Success, 10)  # fmt: skip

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
        registro.esquecer(self.amb.nome, self._usuario(), QgsProject.instance().fileName())
        self.indicadores.limpar()
        self._salvar_projeto()
        self._fundo = {}
        self.atualizar()

    # --- abrir o projeto --------------------------------------------------------------------------------------------
    def projeto_aberto(self, *_) -> None:
        self.indicadores.limpar()
        self._fundo = {}
        prop = prj.ler_propriedade()
        if prop:
            gpkg = prop.get("gpkg")
            if gpkg and os.path.isfile(gpkg):
                self._marcar(pac.camadas(gpkg))
            else:
                self._sem_pacote(prop)
            self.atualizar()
            return
        item = registro.do_projeto(self.amb.nome, self._usuario(), QgsProject.instance().fileName())
        self.atualizar()
        if not item:
            return
        r = QMessageBox.question(
            self.janela, "Feixe",
            "Este projeto tem alterações offline que ainda não voltaram ao banco. Voltar ao trabalho offline, com "
            "elas?", QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        )  # fmt: skip
        if r == QMessageBox.Yes:
            self._retomar(item["gpkg"])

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
        """Projeto salvo offline aberto onde o pacote não está: as camadas voltam ao banco, sem as alterações."""
        for item in prop.get("camadas") or []:
            camada = QgsProject.instance().mapLayer(item.get("layer_id"))
            if camada is not None:
                c = pac.CamadaPacote(layer_id=camada.id(), nome=camada.name(), tabela=item.get("tabela", ""),
                                     provider=item.get("provider", "postgres"), fonte=item.get("fonte", ""),
                                     editavel=False)  # fmt: skip
                prj.para_o_banco(camada, c)
        prj.apagar_propriedade()
        self._avisar("Este projeto foi salvo offline em outro computador, e o pacote com as alterações não está aqui. "
                     "As camadas voltaram a ler o banco; as alterações continuam no outro computador.",
                     Qgis.Warning, 0)  # fmt: skip

    def encerrar(self) -> None:
        self.indicadores.limpar()
