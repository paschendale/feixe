"""Liga a base offline à barra e ao plugin: Modo Offline, Enviar edições, a volta ao abrir o projeto e o teste em
segundo plano que mostra o Devolver.

Estados da barra (`BarraFeixe.mostrar_base`): `online` (botão Modo Offline), `offline` (etiqueta laranja com as folhas,
as alterações e as cargas concluídas, sem Devolver), `pronto` (o banco de todas as camadas responde: aparece Devolver).
O teste roda junto com a sincronização das cargas, na thread do `Trabalhador`; a base só volta com o clique, porque pode
ter conflito. Quando o banco responde, o ensaio também roda ali (sem gravar nada) e a etiqueta já conta o que o banco
não aceita.

Pasta portátil: o Modo Offline monta uma pasta nova no local escolhido pela pessoa (`portatil`), com a cópia do projeto,
os insumos de arquivo (`pastas`), o workspace do Feixe e o pacote da base; o projeto aberto passa a ser a cópia, com a
conta e o workspace da pasta (`plugin.usar_pacote`). Abrir a cópia em qualquer computador valida o `pacote.json` e faz o
mesmo; fechar o projeto ou abrir outro volta à conta e ao workspace da máquina (`plugin.largar_pacote`).

Devolver da pasta portátil (`devolucao`): a base primeiro, com a conta do pacote e a marca de devolvido no banco do
Feixe (`marca`), depois as cargas da pasta pela sincronização do plugin; gravada a base, as camadas dela na cópia ficam
só para ver, e a pasta fica `devolvida` quando a outbox dela esvazia (no fim do Devolver ou numa sincronização de
segundo plano, `sincronizou`). Aí, o resumo por folha (`resumo`) e o fim do envio (`fim`): o projeto original abre no
lugar da cópia, e a pasta é renomeada para `<Atividade> - Sincronizado - AAAA-MM-DD` e vai para a Lixeira.

O resto roda na thread principal.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import socket
import sqlite3
import threading
import time
import uuid as uuidmod
from typing import Dict, List, Optional, Tuple

from qgis.core import Qgis, QgsCoordinateTransform, QgsGeometry, QgsProject, QgsRectangle
from qgis.PyQt.QtCore import QObject, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication, QFileDialog, QMessageBox, QProgressDialog, QPushButton

from ..core import camadas as feixe_camadas
from ..core import log
from ..core.dados.local import base as lbase
from ..core.dados.local import grupos as lgrupos
from ..core.versao import versao_plugin
from ..sync import esquema
from ..sync import workspace as wsmod
from . import banco, devolucao, dialogos, erros, fim, marca, pastas, portatil, progresso, registro, resumo, textos
from . import diferencas as dif
from . import pacote as pac
from . import projeto as prj

ENVIAR = textos.ENVIAR  # o botão da barra que abre o envio (o mesmo nome nas mensagens)
TITULO_SENHA_LEVAR = f"Feixe: senha para o {textos.LEVAR}"


def perguntar(janela, texto: str, sim: str, nao: str, titulo: str = "Feixe") -> bool:
    """Uma pergunta com dois botões com verbo, em português (nunca o Yes/No do sistema). True se clicou em `sim`."""
    caixa = QMessageBox(QMessageBox.Question, titulo, texto, QMessageBox.NoButton, janela)
    b_sim = caixa.addButton(sim, QMessageBox.AcceptRole)
    b_nao = caixa.addButton(nao, QMessageBox.RejectRole)
    caixa.setDefaultButton(b_sim)
    caixa.setEscapeButton(b_nao)
    caixa.exec_()
    return caixa.clickedButton() is b_sim


def informar(janela, texto: str, botao: str = "Fechar", detalhe: str = "", titulo: str = "Feixe",
             icone=QMessageBox.Information) -> None:  # fmt: skip
    """Uma caixa com uma frase e um botão nomeado; o texto técnico, se houver, só no "Detalhes"."""
    caixa = QMessageBox(icone, titulo, texto, QMessageBox.NoButton, janela)
    caixa.addButton(botao, QMessageBox.AcceptRole)
    if detalhe:
        caixa.setDetailedText(detalhe)
    caixa.exec_()


def copia_velha(quando: str, maquina: str) -> str:
    """A pasta aberta é uma cópia velha: o trabalho já foi enviado de outra cópia. `quando`: " em 14/12/2026 às
    16:05" (`portatil.quando`)."""
    nome = (maquina or "").strip()
    do = f" do computador {nome}" if nome and nome.lower() not in ("computador", "desconhecido") else ""
    return (f"Esta é uma cópia velha da pasta: o trabalho já foi enviado{quando}{do}, e nada desta cópia vai. Abra a "
            "pasta mais nova; se não tiver, avise o supervisor.")  # fmt: skip


VALIDADE_FUNDO_S = 300  # o segundo plano reconta e ensaia de novo um pacote que não mudou depois disto


class Analise(list):
    """A análise do envio: a lista de `_analisar` e, por tabela do pacote, (hashes do pacote por fid, hashes do banco
    por chave) da hora da análise."""

    def __init__(self, *a):
        super().__init__(*a)
        self.hashes: Dict[str, Tuple[Dict[int, str], Dict[str, str]]] = {}


class _Sinais(QObject):
    estado = pyqtSignal(dict)


class _ProgressoQt:
    """O QProgressDialog do Trabalhar offline, por fases (insumos, cargas, base), de 0 a 1000 (os bytes dos insumos
    passam do inteiro de 32 bits do Qt)."""

    def __init__(self, janela):
        self.d = QProgressDialog("Criando a pasta do trabalho…", "Cancelar", 0, 1000, janela)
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


def _fechar_edicao(camada) -> bool:
    """Fecha a edição de uma camada sem alteração pendente (antes de trocar a fonte ou travar a camada). False se ela
    continua em edição (com alteração não salva)."""
    if camada.isEditable() and not camada.isModified():
        camada.rollBack()
    return not camada.isEditable()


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
        self._devolvendo = False
        self._faixa = None  # a faixa "Enviar edições" da barra de mensagens, depois de Corrigir ou Ver no mapa
        self._fim: Optional[fim.FimDoEnvio] = None  # o fim do envio de uma pasta, em andamento
        self.ultimo_fim: Optional[fim.FimDoEnvio] = None  # o último (onde a pasta ficou; para o log e os testes)
        self._prog: progresso.Progresso = progresso.NADA  # a janela de progresso do envio ou do levar em andamento
        self._prog_fim: progresso.Progresso = progresso.NADA  # a do fim do envio (abrir o original)
        self._cache_fundo: Dict[str, tuple] = {}  # o que o segundo plano já contou, por pacote (ver `_impressao`)
        QgsProject.instance().cleared.connect(self.projeto_fechado)

    # --- utilidades -------------------------------------------------------------------------------------------------
    @property
    def janela(self):
        return self.iface.mainWindow()

    def _avisar(self, texto: str, nivel=Qgis.Info, segundos: int = 8, detalhe: str = "", botao=None):
        """Uma frase na barra de mensagens do QGIS. Sucesso e informação somem sozinhos; só o que pede uma ação da
        pessoa fica (`segundos=0`). `detalhe`: o texto técnico, atrás de um botão "Detalhes". `botao`: (texto,
        função), um botão dentro da mensagem. Volta o item da barra quando há botão (para tirar depois)."""
        barra = self.iface.messageBar()
        if (detalhe or botao) and hasattr(barra, "createMessage"):
            w = barra.createMessage("Feixe", texto)
            if botao is not None:
                b = QPushButton(botao[0])
                b.clicked.connect(lambda _=False, f=botao[1]: f())
                w.layout().addWidget(b)
            if detalhe:
                d = QPushButton("Detalhes")
                d.clicked.connect(lambda _=False: informar(self.janela, texto, "Fechar", detalhe,
                                                           icone=QMessageBox.Warning))  # fmt: skip
                w.layout().addWidget(d)
            barra.pushWidget(w, nivel, segundos)
            return w
        barra.pushMessage("Feixe", texto, nivel, segundos)
        return None

    def _avisar_erro(self, texto: str, erro: erros.Erro, onde: str, nivel=Qgis.Warning) -> None:
        """Um erro técnico: a frase na tela, o original no log e no "Detalhes"."""
        log.erro(f"base offline: {onde}: {erro.detalhe}")
        self._avisar(texto, nivel, 0, detalhe=erro.detalhe)

    def _perguntar(self, texto: str, sim: str, nao: str) -> bool:
        return perguntar(self.janela, texto, sim, nao)

    def _salvar_antes(self, camadas) -> bool:
        """Camadas com edição não salva: oferece "Salvar e continuar" (salva pelo QGIS e segue) ou "Cancelar"."""
        pendentes = prj.com_edicao(camadas)
        if not pendentes:
            return True
        nomes = ", ".join(c.name() for c in pendentes)
        self._prog.esconder()
        self._prog_fim.esconder()
        if not self._perguntar(f"Há edições não salvas em {nomes}.", "Salvar e continuar", "Cancelar"):
            return False
        falhas = prj.salvar_edicoes(pendentes)
        if falhas:
            detalhe = "\n".join(f"{n}: {e}" for n, e in falhas)
            log.erro(f"base offline: salvar as edições: {detalhe}")
            self._avisar(f"As edições de {', '.join(n for n, _ in falhas)} não foram salvas. Salve pelo QGIS e tente "
                         "de novo.", Qgis.Warning, 0, detalhe=detalhe)  # fmt: skip
            return False
        return True

    def _pedir_senha_de_novo(self) -> Optional[bool]:
        """A base recusou a senha: numa pasta levada, o diálogo de senha abre de novo com "Senha incorreta.". True se
        veio outra senha (vale tentar de novo), None se a pessoa cancelou, False se não há o que pedir (sem pasta
        levada, ou a senha à mão é a mesma)."""
        pedir = getattr(self.p, "pedir_senha_do_pacote", None)
        if self.p.pacote_ativo() is None or pedir is None:
            return False
        antes = self.p.credenciais_efetivas()
        esquecer = getattr(getattr(self.p, "conta", None), "esquecer_senhas", None)
        if esquecer is not None:
            esquecer()  # a senha guardada nesta sessão está errada: sem ela, o diálogo abre
        try:
            ok = pedir(aviso=erros.FRASES[erros.SENHA])
        except TypeError:  # plugin sem o aviso no diálogo de senha
            ok = pedir()
        if not ok:
            return None
        depois = self.p.credenciais_efetivas()
        return depois is not None and depois != antes

    def _faixa_envio(self, texto: str) -> None:
        """Depois de Corrigir ou Ver no mapa: a faixa fixa com o botão que reabre o envio."""
        self._tirar_faixa()
        self._faixa = self._avisar(texto, Qgis.Info, 0, botao=(ENVIAR, self.devolver))

    def _tirar_faixa(self) -> None:
        w, self._faixa = self._faixa, None
        if w is not None:
            with contextlib.suppress(Exception):  # a pessoa pode ter fechado a faixa
                self.iface.messageBar().popWidget(w)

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

    def _params(self, conexoes: List[Dict], perguntar: bool = True,
                titulo: str = prj.TITULO_SENHA) -> Optional[Dict[str, Dict]]:  # fmt: skip
        # Conta efetiva (a do pacote portátil aberto, senão a da máquina). Perguntando (Devolver, na thread principal),
        # a senha da conta do pacote que falta é pedida pelo diálogo do Feixe; em segundo plano, nunca.
        # Numa pasta portátil a base vai sempre com a conta do pacote (`conta_fixa`), nunca com a da máquina.
        cred = self.p.credenciais_efetivas(pedir=perguntar)
        fixa = self._usuario() if self.p.pacote_ativo() is not None else None
        saida = {}
        for c in conexoes:
            chave = prj.chave_conexao(c)
            if chave in saida:
                continue
            p = prj.params_conexao(c, self.amb, cred, perguntar=perguntar, senha_fonte=c.get("_senha", ""),
                                   conta_fixa=fixa, titulo=titulo)  # fmt: skip
            if p is None:
                return None
            saida[chave] = p
        return saida

    def _salvar_projeto(self) -> bool:
        proj = QgsProject.instance()
        if not proj.fileName():
            caminho, _ = QFileDialog.getSaveFileName(self.janela, f"Salve o projeto antes do {textos.LEVAR}", "",
                                                     "Projetos QGIS (*.qgz)")  # fmt: skip
            if not caminho:
                return False
            if not caminho.lower().endswith((".qgz", ".qgs")):
                caminho += ".qgz"
            proj.setFileName(caminho)
        if not proj.write():
            self._avisar_erro("O projeto não foi salvo.", erros.traduzir(proj.error()), "salvar o projeto")
            return False
        return True

    # --- estado e barra ---------------------------------------------------------------------------------------------
    def mostrar(self) -> None:
        barra = self.p.barra
        if barra is None:
            return
        e = self._estado
        if not e["gpkg"]:
            # O Modo Offline só para quem o supervisor liberou (Equipe); Enviar edições nunca depende disso.
            barra.mostrar_base("online" if self.p.pode_levar() else None, "")
            return
        barra.mostrar_base("pronto" if e["pronto"] else "offline",
                           textos.etiqueta_offline(e["folhas"], e["alteracoes"], e.get("concluidas", 0),
                                                   e["recusas"]))  # fmt: skip

    def _aplicar_estado(self, novo: dict) -> None:
        if novo.get("gpkg") != self._estado.get("gpkg") and novo.get("gpkg") is not None:
            return  # resposta de um pacote que já voltou
        self._estado.update(novo)
        self.mostrar()

    @staticmethod
    def _impressao(gpkg: str) -> tuple:
        """Tamanho e hora do pacote e do `-wal` dele: mudam quando a pessoa salva uma edição (ou o Feixe grava o
        retrato e as escolhas). O segundo plano não reconta nem ensaia de novo um pacote com a mesma impressão."""
        saida = []
        for sufixo in ("", "-wal"):
            try:
                st = os.stat(gpkg + sufixo)
                saida.append((st.st_size, st.st_mtime_ns))
            except OSError:
                saida.append(None)
        return tuple(saida)

    def _guardado(self, tipo: str, gpkg: str, impressao: tuple, calcular):
        """O valor de `calcular()` para o pacote, refeito só se a impressão mudou ou passou `VALIDADE_FUNDO_S`."""
        g = self._cache_fundo.get(f"{tipo}:{gpkg}")
        if g is not None and g[0] == impressao and time.monotonic() - g[1] < VALIDADE_FUNDO_S:
            return g[2]
        valor = calcular()
        self._cache_fundo[f"{tipo}:{gpkg}"] = (impressao, time.monotonic(), valor)
        return valor

    def _contar(self, gpkg: str) -> Tuple[int, int]:
        """(alterações da pessoa, folhas) sem o banco: o pacote contra o retrato."""

        def contar() -> Tuple[int, int]:
            total = 0
            for c in pac.camadas(gpkg):
                if not c.editavel:
                    continue
                retrato = pac.retrato(gpkg, c.tabela)
                d = dif.comparar(retrato, pac.hashes(gpkg, c), {r.chave: r.hash_banco for r in retrato.values()})
                total += d.alteracoes
            return total, len(pac.info(gpkg).get("folhas") or [])

        return self._guardado("contar", gpkg, self._impressao(gpkg), contar)

    def _concluidas(self, gpkg: str) -> int:
        """As cargas que a pessoa concluiu desde que entrou no Modo Offline: no workspace que vale agora (o da pasta),
        as dela concluídas depois da hora em que o pacote da base foi feito (`levado_em`)."""
        try:
            ws = self.p.workspace()
            if ws is None:
                return 0
            desde = pac.info(gpkg).get("levado_em")
            with ws.leitura() as ex:
                return lbase.concluidas_desde(ex, desde)
        except Exception as e:  # noqa: BLE001 - a contagem nunca impede a barra
            log.erro(f"base offline: contar as cargas concluídas: {e}")
            return 0

    def cargas_mudaram(self) -> None:
        """Uma carga foi concluída ou desfeita: só o contador de cargas concluídas da etiqueta, sem reler as camadas."""
        gpkg = self._estado.get("gpkg")
        if not gpkg:
            return
        self._estado["concluidas"] = self._concluidas(gpkg)
        self.mostrar()

    def atualizar(self) -> None:
        """Relê o pacote ativo (thread principal) e mostra na barra."""
        gpkg = self.gpkg_ativo()
        if not gpkg:
            self._estado = {"gpkg": None, "alteracoes": 0, "folhas": 0, "recusas": 0, "pronto": False}
            self.mostrar()
            return
        alteracoes, folhas = self._contar(gpkg)
        self._estado.update(gpkg=gpkg, alteracoes=alteracoes, folhas=folhas, concluidas=self._concluidas(gpkg))
        if not self._fundo:
            conexoes = [c.conexao for c in pac.camadas(gpkg) if c.editavel]
            self._fundo = self._params(conexoes, perguntar=False) or {}
        self.mostrar()

    def verificar_fundo(self) -> None:
        """Na thread do `Trabalhador`: o banco de todas as camadas responde? Se sim, o ensaio, sem gravar. Com um envio
        ou um levar em andamento, fica para a próxima rodada; pacote que não mudou não é recontado nem ensaiado de novo
        antes de `VALIDADE_FUNDO_S`."""
        gpkg = self._estado.get("gpkg")
        if not gpkg or self._prog.ativo or not self._trava.acquire(blocking=False):
            return
        try:
            params = dict(self._fundo)
            pronto = bool(params) and all(banco.alcancavel(p) for p in params.values())
            novo = {"gpkg": gpkg, "pronto": pronto}
            try:
                novo["alteracoes"], novo["folhas"] = self._contar(gpkg)
                if pronto and all(p.get("password") for p in params.values()):
                    novo["recusas"] = self._guardado("recusas", gpkg, self._impressao(gpkg),
                                                     lambda: len(self._ensaiar(gpkg, params)[1]))  # fmt: skip
            except Exception as e:  # noqa: BLE001
                log.erro(f"base offline: teste em segundo plano: {e}")
            self.sinais.estado.emit(novo)
        finally:
            self._trava.release()

    # --- análise e ensaio -------------------------------------------------------------------------------------------
    def _analisar(self, gpkg: str, conns: Dict[str, object]) -> Analise:
        """[(camada, retrato, diferenças, escolhas, linhas do banco dos conflitos)] das camadas editáveis, com os
        hashes de cada lado em `Analise.hashes` (o retrato novo, depois de gravar, sai deles)."""
        saida = Analise()
        for c in pac.camadas(gpkg):
            if not c.editavel:
                continue
            retrato = pac.retrato(gpkg, c.tabela)
            cur = conns[prj.chave_conexao(c.conexao)].cursor()
            linhas_b = banco.ler(cur, c, [r.chave for r in retrato.values()])
            conns[prj.chave_conexao(c.conexao)].rollback()
            hb = {k: banco.hash_banco(c, v) for k, v in linhas_b.items()}
            hp = pac.hashes(gpkg, c)
            d = dif.comparar(retrato, hp, hb)
            saida.append((c, retrato, d, pac.escolhas(gpkg, c.tabela), linhas_b))
            saida.hashes[c.tabela] = (hp, hb)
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
        try:  # numa thread; a rodada de segundo plano pode estar no meio: espera ela, até uns 20 s
            self._prog.rodar(progresso.BUSCANDO_CARGAS, progresso.sincronizar_esperando, self.p.sinc, 20.0)
        except Exception as e:  # noqa: BLE001
            log.erro(f"base offline: sincronizar antes de levar: {e}")

    def _area_da_fila(self) -> Tuple[Optional[Tuple[str, List[Dict], bool]], str]:
        """((atividade, folhas, cq), "") ou (None, o que a pessoa precisa fazer)."""
        ws = self.p.workspace()
        if ws is None:
            return None, f'Clique em "Conectar ao Feixe" e depois em "{textos.LEVAR}".'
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
        """O clique em levar trabalho. A janela de progresso acompanha as etapas longas antes do diálogo de levar
        (buscar as cargas, conferir a rede, contar as feições) e fecha antes dele; a cópia tem a sua
        (`_ProgressoQt`)."""
        if self._prog.ativo:
            return
        self._prog = progresso.Progresso(self.janela)
        try:
            self._trabalhar_offline()
        finally:
            prog, self._prog = self._prog, progresso.NADA
            prog.fechar()

    def _trabalhar_offline(self) -> None:
        if self.gpkg_ativo():
            self.atualizar()
            return
        if self.p.pacote_ativo() is not None:
            self._avisar(f"Este projeto já está no {textos.LEVAR}. Para converter outro trabalho, abra o projeto "
                         "original.", Qgis.Info, 10)  # fmt: skip
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            recusa = self.p.conferir_permissao_levar()  # de novo no banco: o supervisor pode ter tirado há pouco
        finally:
            QApplication.restoreOverrideCursor()
        if recusa:
            self._avisar(recusa, Qgis.Warning, 10)
            return
        cbs = prj.camadas_de_banco()
        if not cbs:
            self._avisar("Este projeto não tem camadas da base para converter.", Qgis.Info)
            return
        if not self._salvar_antes([cb.camada for cb in cbs]):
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
            self._avisar('As folhas da sua fila ainda não chegaram. Clique em "Sincronizar agora" e tente de novo.',
                         Qgis.Warning, 0)  # fmt: skip
            return
        conexoes = []
        for cb in cbs:
            if cb.editavel:
                conexoes.append(dict(cb.conexao, _senha=prj.senha_da_fonte(cb.camada)))
        self._prog.esconder()  # a senha da base, se faltar, é perguntada agora
        params = self._params(conexoes, titulo=TITULO_SENHA_LEVAR)
        if params is None:
            return
        sem_rede = self._prog.rodar(progresso.PREPARANDO, lambda: next(
            (k for k, p in params.items() if not banco.alcancavel(p, timeout=5)), None))  # fmt: skip
        if sem_rede is not None:
            log.erro(f"base offline: levar: {sem_rede} não responde")
            self._avisar("Sem rede do IBGE: não dá para converter agora. Conecte-se e tente de novo.", Qgis.Warning, 0)
            return

        self._prog.passo(progresso.PREPARANDO)  # contar as feições lê as camadas do QGIS: fica na thread principal
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for cb in cbs:
                cb.feicoes = prj.contar(cb.camada, area_)
            inv = pastas.inventariar(proj, proj.absolutePath())
        finally:
            QApplication.restoreOverrideCursor()
        # Por banco só quando há mais de um, e pelo nome dele (sem servidor nem porta); "" = um grupo só, sem título.
        bancos = {cb.conexao.get("dbname") or "" for cb in cbs}
        grupos: Dict[str, List[Tuple[str, str, int]]] = {}
        for cb in cbs:
            obs = "" if cb.editavel else cb.motivo
            grupo = (cb.conexao.get("dbname") or "") if len(bancos) > 1 else ""
            grupos.setdefault(grupo, []).append((cb.camada.name(), obs, cb.feicoes or 0))
        total = sum(cb.feicoes or 0 for cb in cbs)
        extra = self._espaco_extra(total)
        fora = textos.ficam_de_fora([f.nome for f in inv.servicos], [f.nome for f in inv.faltando],
                                    [f.nome for f in inv.memoria])  # fmt: skip
        # A sugestão é o pendrive, se há um; senão a pasta do projeto (o trabalho fica numa pasta nova dentro dela).
        original = proj.fileName()
        sugestao = pastas.pendrive() or proj.absolutePath() or os.path.dirname(original)

        def final(escolhida: str) -> str:
            return portatil.pasta_final(escolhida, original, atividades=[atividade])

        self._prog.fechar()  # o diálogo de levar; a cópia tem a janela dela
        dlg = dialogos.DialogoLevar(
            self.janela, atividade, [f["folha"] for f in folhas], list(grupos.items()), fora,
            f"{total:,} feições na área".replace(",", "."), destino=sugestao,
            insumos=textos.insumos(len(inv.arquivos), inv.tamanho),
            verificar=lambda d: pastas.verificar_destino(final(d), inv, extra), final=final,
        )  # fmt: skip
        if not dlg.exec_():
            return
        if not self._salvar_projeto():
            return
        inv = pastas.inventariar(proj, proj.absolutePath())  # de novo: o projeto acabou de ser salvo
        motivo = pastas.verificar_destino(final(dlg.destino), inv, extra)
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
            self._avisar("Cancelado. Nada mudou.", Qgis.Info, 8)
        except Exception as e:  # noqa: BLE001
            err = erros.traduzir(e)
            if err.tipo == erros.REDE:
                texto = "Sem rede do IBGE: não dá para converter agora. Nada mudou."
            elif err.tipo == erros.OUTRO:
                texto = "Não deu para converter o trabalho. Nada mudou."
            else:
                texto = f"Não deu para converter o trabalho: {err.frase[:1].lower()}{err.frase[1:]} Nada mudou."
            self._avisar_erro(texto, err, "levar", Qgis.Critical)
        finally:
            prog.fechar()

    def levar_para(self, destino, inv, cbs, area_, params, atividade, folhas, prog) -> str:
        """Monta a pasta portátil numa pasta nova `<Atividade> - Offline - AAAA-MM-DD` dentro de `destino` (ver
        `portatil.pasta_final`) e passa a sessão para ela (a cópia do projeto, a conta e o workspace
        da pasta). `prog`: `fase(texto, total)` e `valor(feito)`, que devolvem False para cancelar. Volta o caminho
        da pasta. Cancelado ou com erro, a sessão volta ao projeto original como estava, a pasta pela metade é
        apagada e o erro sobe (`InterruptedError` no cancelamento)."""
        proj = QgsProject.instance()
        original = proj.fileName()
        conta = self._usuario()
        ws = self.p.workspace()
        pasta = portatil.pasta_final(destino, original, atividades=[atividade])
        antes = set(os.listdir(pasta)) if os.path.isdir(pasta) else None  # nova: se der erro, sai inteira
        c = portatil.caminhos(pasta)
        mexeu = False
        try:
            os.makedirs(c.feixe)
            if not prog.fase("Copiando os arquivos do projeto…", inv.tamanho):
                raise InterruptedError("cancelado")
            novas = pastas.copiar(inv, pasta, lambda feito, _t, _d: prog.valor(feito))
            arquivos = portatil.retrato_arquivos(pasta, inv.destinos())  # o fim do envio vê o que mudou na pasta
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
                    raise RuntimeError(f"a camada {lc.nome} não abriu na cópia")
            falhas = pastas.repontar(proj, novas)
            ws_maquina = ws.caminho
            self.p.usar_pacote(c.workspace, conta)
            prj.repontar_workspace(ws_maquina, c.workspace)  # se a remontagem do grupo Feixe não rodou
            prj.gravar_propriedade(portatil.relativo(c.base, pasta), levadas, {"folhas": len(folhas), "pacote": uid})
            copia = os.path.join(pasta, os.path.splitext(os.path.basename(original))[0] + ".qgz")
            if not pastas.gravar_copia(proj, copia):
                raise RuntimeError(f"a cópia do projeto não foi gravada: {proj.error()}")
            dados = portatil.novo(
                conta, self.amb.nome, versao_plugin(), esquema.VERSAO, original, os.path.basename(copia), maquina,
                extra={"atividade": atividade, "folhas": [f["folha"] for f in folhas], "arquivos": arquivos}, uuid=uid,
            )  # fmt: skip
            portatil.gravar(pasta, dados)
        except BaseException:
            self._desfazer_levar(original, pasta, mexeu, antes)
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
            texto += f" Estas camadas ficaram de fora da cópia: {', '.join(n for _l, n in falhas)}."
        self._avisar(texto, Qgis.Warning if falhas else Qgis.Success, 0 if falhas else 10)
        return pasta

    def _desfazer_levar(self, original: str, pasta: str, mexeu: bool, antes: Optional[set] = None) -> None:
        """A sessão volta ao projeto original (reaberto do disco, onde ficou salvo antes de começar; o `cleared`
        devolve a conta e o workspace da máquina) e a pasta pela metade é apagada. `antes`: o que já havia na pasta,
        quando ela é a pasta vazia que a pessoa escolheu; ela fica, só sai o que o Feixe pôs nela."""
        if mexeu:
            try:
                QgsProject.instance().read(original)
            except Exception as e:  # noqa: BLE001
                log.erro(f"base offline: reabrir o original: {e}")
        if self.p.pacote_ativo() is not None:
            with contextlib.suppress(Exception):
                self.p.largar_pacote()
        if antes is None:
            shutil.rmtree(pasta, ignore_errors=True)
            sobrou = os.path.exists(pasta)
        else:
            dentro = os.listdir(pasta) if os.path.isdir(pasta) else []
            novos = [os.path.join(pasta, n) for n in dentro if n not in antes]
            for item in novos:
                if os.path.isdir(item) and not os.path.islink(item):
                    shutil.rmtree(item, ignore_errors=True)
                else:
                    with contextlib.suppress(OSError):
                        os.remove(item)
            sobrou = any(os.path.lexists(i) for i in novos)
        if sobrou:
            log.erro(f"base offline: a pasta pela metade ficou em {pasta}")

    def _criar_base(self, gpkg, cbs, area_, params, atividade, folhas, prog, uid) -> List[pac.CamadaPacote]:
        """O pacote da base em `gpkg`: as camadas de banco recortadas pela área, o manifesto e o retrato. Não troca a
        fonte das camadas."""
        total = sum(cb.feicoes or 0 for cb in cbs) or 1
        if not prog.fase("Copiando as feições…", total):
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
                                f'{textos.LEVAR}: suas edições ficam aqui até você clicar em "{ENVIAR}".')  # fmt: skip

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

    def _pasta_ativa(self) -> Optional[str]:
        """A pasta portátil do projeto aberto, se o pacote dela é o que vale agora."""
        if self.p.pacote_ativo() is None:
            return None
        return portatil.pasta_do_projeto(QgsProject.instance().fileName())

    def devolver(self) -> None:
        """O clique em "Enviar edições": a janela de progresso abre aqui e fecha quando o resumo aparece (ou num erro,
        ou quando a pessoa sai do envio). Um envio por vez."""
        if self._prog.ativo:
            return
        self._prog = progresso.Progresso(self.janela)
        try:
            self._enviar()
        finally:
            prog, self._prog = self._prog, progresso.NADA
            prog.fechar()

    def _enviar(self) -> None:
        self._tirar_faixa()
        pasta = self._pasta_ativa()
        if pasta is not None:
            self._devolver_pasta(pasta)
            return
        gpkg = self.gpkg_ativo()
        if not gpkg:
            return
        levadas = pac.camadas(gpkg)
        if not self._sem_edicao_aberta(levadas):
            return
        params = self._params([c.conexao for c in levadas if c.editavel])
        if params is None:
            return
        uid = pac.info(gpkg).get("pacote")
        try:  # pacote antigo (em ~/.feixe): a marca vale se o banco do Feixe responde, sem barrar se não responde
            cred = self.p.credenciais_efetivas()
            m = self._prog.rodar(progresso.CONFERINDO, self._consultar_marca, uid, cred) if uid else None
        except Exception as e:  # noqa: BLE001
            log.erro(f"base offline: consultar a marca de devolvido: {e}")
            m = None
        if m is not None:  # a base deste pacote já voltou (a queda foi depois do commit): só fecha
            self._fechar(gpkg)
            self._avisar(textos.ja_tinha_voltado(), Qgis.Info, 10)
            return
        resultados = self._ciclo_base(gpkg, levadas, params, uid, str(uuidmod.uuid4()), lambda: None)
        if not resultados:
            return
        _analise, res = resultados
        total = sum(r.total for r in res)
        n_camadas = sum(1 for _c, _r, d, _e, _l in _analise if d.alteracoes)
        self._fechar(gpkg)
        self._avisar(textos.devolvido(total, n_camadas), Qgis.Success, 10)

    def _sem_edicao_aberta(self, levadas: List[pac.CamadaPacote]) -> bool:
        return self._salvar_antes([x for x in (self._camada(c) for c in levadas) if x is not None])

    def _ciclo_base(self, gpkg, levadas, params, uid, id_devolucao, antes_de_gravar):
        """Ensaio, diálogo, escolhas, recusas e gravação da base, até gravar ou a pessoa sair. Volta (análise,
        resultados) se gravou; None se não. `JaDevolvido` sobe da gravação."""
        while True:
            try:
                analise, recusas = self._prog.rodar(progresso.CONFERINDO, self._ensaiar, gpkg, params)
            except Exception as e:  # noqa: BLE001
                self._prog.esconder()
                err = erros.traduzir(e)
                if err.tipo == erros.SENHA:
                    log.erro(f"base offline: ensaio: {err.detalhe}")
                    nova = self._pedir_senha_de_novo()
                    if nova is None:
                        return None
                    if nova:
                        params = self._params([c.conexao for c in levadas if c.editavel])
                        if params is None:
                            return None
                        continue
                self._avisar_erro(err.frase if err.tipo == erros.REDE else f"{err.frase} Nada foi enviado.", err,
                                  "ensaio")  # fmt: skip
                return None
            self._prog.esconder()  # daqui, os diálogos do envio
            acao = self._dialogo_devolver(gpkg, levadas, analise, recusas)
            if acao == dialogos.DialogoDevolver.ESCOLHER:
                self._escolher(gpkg, analise)
                continue
            if acao == dialogos.DialogoDevolver.RECUSAS:
                if self._recusas(gpkg, analise, recusas):
                    return None  # foi corrigir no mapa
                continue
            if acao == dialogos.DialogoDevolver.MAPA:
                self._selecionar_alteracoes(analise)
                self._faixa_envio(f'Suas edições estão selecionadas no mapa. Clique em "{ENVIAR}" para voltar.')
                return None
            if acao != dialogos.DialogoDevolver.DEVOLVER:
                return None
            antes_de_gravar()
            feito = self._gravar(gpkg, params, analise, uid, id_devolucao)
            if feito is True:
                return None  # erro, já avisado
            if feito is False:
                continue  # conflito novo ou recusa: de novo o diálogo
            return analise, feito

    def _dialogo_devolver(self, gpkg, levadas, analise, recusas) -> Optional[str]:
        linhas = []
        tot = [0, 0, 0, 0]
        conflitos = pendentes = 0
        por = {c.tabela: (d, esc) for c, _r, d, esc, _l in analise}
        for c in levadas:
            if not c.editavel:
                linhas.append((c.nome, "–", "–", "–", textos.SO_PARA_VER))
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
        conta = self._usuario() if self.p.pacote_ativo() is not None else None
        quando = portatil.quando(info.get("levado_em"))  # " em 15/12/2026 às 14:04", na hora deste computador
        dlg = dialogos.DialogoDevolver(
            self.janela, textos.TITULO_ENVIO, textos.subtitulo_envio(quando, conta), linhas,
            (tot[0], tot[1], tot[2], total), conflitos, pendentes, len(recusas), len(abertas),
            textos.botao_devolver(total), original=self._original_no_envio(), concluidas=self._concluidas(gpkg),
        )  # fmt: skip
        return dlg.acao if dlg.exec_() else None

    def _original_no_envio(self) -> Optional[str]:
        """O projeto original que o fim do envio abre: o caminho, se está neste computador; "" se não está (abre um em
        branco); None fora de uma pasta do Modo Offline (o projeto aberto já é o original)."""
        pasta = self._pasta_ativa()
        if pasta is None:
            return None
        try:
            original = portatil.ler(pasta).get("projeto_origem") or ""
        except portatil.PacoteInvalido:
            return ""
        return original if os.path.isfile(original) else ""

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
            self._faixa_envio(f'Corrija a feição selecionada, salve e clique em "{ENVIAR}".')
            return True
        return False

    def _selecionar_alteracoes(self, analise) -> None:
        for c, _r, d, _e, _l in analise:
            camada = self._camada(c)
            if camada is not None:
                camada.selectByIds(d.novas + [f for f, _ in d.alteradas] + [cf.fid for cf in d.conflitos])

    # --- gravar, com a marca de devolvido --------------------------------------------------------------------------
    def _conectar_feixe(self, cred: Optional[Tuple[str, str]]):
        """Conexão ao banco do Feixe com a conta efetiva (a do pacote, numa pasta portátil)."""
        from ..core import db

        if cred is None:
            raise RuntimeError("falta a senha")
        return db.conectar(self.amb, cred[0], cred[1])

    def _consultar_marca(self, uid: str, cred) -> Optional[marca.Marca]:
        conn = self._conectar_feixe(cred)
        try:
            cur = conn.cursor()
            m = marca.consultar(cur, uid)
            conn.rollback()
            return m
        finally:
            conn.close()

    def _detalhe_marca(self, id_devolucao: str, resultados: List[banco.Resultado]) -> Dict:
        aplicadas: Dict[str, Dict[str, int]] = {}
        novas: Dict[str, List[str]] = {}
        for r in resultados:
            for t, cont in r.aplicadas.items():
                aplicadas.setdefault(t, {}).update(cont)
            for (t, _fid), k in r.novas_chaves.items():
                novas.setdefault(t, []).append(k)
        return {"devolucao": id_devolucao, "devolvido_em": portatil.agora_iso(), "maquina": socket.gethostname(),
                "aplicadas": aplicadas, "novas_chaves": novas}  # fmt: skip

    def _uf(self) -> Optional[str]:
        ws = self.p.workspace() if self.p.conta_efetiva() else None
        return getattr(ws, "uf", None)

    def _gravar(self, gpkg, params, analise, uid: Optional[str], id_devolucao: str):
        """Grava a base. A marca de devolvido (`marca`) vai na mesma transação quando há um banco só e ele é o do
        Feixe; senão, numa transação do banco do Feixe aberta antes (com a trava e a conferência) e confirmada logo
        depois do commit da base. Volta a lista de resultados se gravou, False para voltar ao diálogo (conflito novo,
        recusa) e True num erro já avisado. `JaDevolvido` sobe. O que fala com os bancos roda numa thread
        (`_gravar_no_banco`), com "Gravando na base…" na tela; os avisos ficam aqui, na thread principal."""
        cred = self.p.credenciais_efetivas() if uid is not None else None
        uf = self._uf() if uid else None
        na_pasta = self.p.pacote_ativo() is not None
        resultados, erro = self._prog.rodar(progresso.GRAVANDO, self._gravar_no_banco, gpkg, params, analise, uid,
                                            id_devolucao, cred, uf, na_pasta)  # fmt: skip
        if erro is not None:
            err = erros.traduzir(erro)
            if any(r.gravado for r in resultados):
                texto = f'Parte foi enviada. Clique em "{ENVIAR}" de novo para terminar.'
            elif err.tipo == erros.REDE:
                texto = err.frase
            elif err.tipo == erros.OUTRO:
                texto = "Não deu para enviar. Nada foi enviado; a pasta continua como está."
            else:
                texto = f"{err.frase} Nada foi enviado."
            self._avisar_erro(texto, err, "enviar", Qgis.Critical)
            return True
        falhou = next((r for r in resultados if not r.gravado), None)
        if falhou is not None:
            if falhou.mudaram:
                self._prog.esconder()
                informar(self.janela, textos.MUDARAM_AGORA, "Continuar")
            return False  # volta ao diálogo, com os conflitos ou as recusas novas
        log.info(f"base offline: base do pacote {uid} gravada (devolução {id_devolucao})")
        self._registrar(analise, resultados)
        return resultados

    def _gravar_no_banco(self, gpkg, params, analise, uid, id_devolucao, cred, uf, na_pasta):
        """O `_gravar` sem tela (numa thread): a base, a marca e o retrato novo. Volta (resultados, erro): `erro` é a
        exceção que parou a gravação (com os resultados até ali), None se não houve. `JaDevolvido` sobe."""
        planos = self._planos(gpkg, analise)
        conexao_de = {prj.chave_conexao(c.conexao): c.conexao for c, _r, _d, _e, _l in analise}
        junto = uid is not None and len(planos) == 1 and all(
            prj.mesmo_banco(conexao_de[k], self.amb) for k in planos
        )  # fmt: skip
        resultados: List[banco.Resultado] = []
        fconn = None
        ja_marcado = False
        conns = {}
        terminou = False
        try:
            if uid is not None and not junto:
                try:
                    fconn = self._conectar_feixe(cred)
                    ja_marcado = marca.travar_e_conferir(fconn.cursor(), uid, id_devolucao) is not None
                except marca.JaDevolvido:
                    raise
                except Exception as e:  # noqa: BLE001 - pacote antigo sem o banco do Feixe: segue sem a marca
                    if na_pasta:
                        raise
                    log.erro(f"base offline: marca de devolvido: {e}")
                    with contextlib.suppress(Exception):
                        fconn.close()
                    fconn = None

            def antes_do_commit(cur, res):
                if marca.travar_e_conferir(cur, uid, id_devolucao) is None:
                    marca.gravar(cur, uid, uf, self._detalhe_marca(id_devolucao, [res]))

            conns = {k: banco.conectar(p) for k, p in params.items()}
            for chave, pl in planos.items():
                r = banco.devolver(conns[chave], pl, gravar=True, antes_do_commit=antes_do_commit if junto else None)
                resultados.append(r)
                if not r.gravado:
                    break
            terminou = True
        except marca.JaDevolvido:
            raise
        except Exception as e:  # noqa: BLE001
            return resultados, e
        finally:
            for conn in conns.values():
                conn.close()
            if fconn is not None and not (terminou and all(r.gravado for r in resultados)):
                with contextlib.suppress(Exception):
                    fconn.rollback()
                with contextlib.suppress(Exception):
                    fconn.close()
                fconn = None
        if any(not r.gravado for r in resultados):
            return resultados, None
        if fconn is not None:  # banco da base não é o do Feixe: a marca logo depois do commit da base
            try:
                if not ja_marcado:
                    marca.gravar(fconn.cursor(), uid, uf, self._detalhe_marca(id_devolucao, resultados))
                fconn.commit()
            except Exception as e:  # noqa: BLE001 - a base já está no banco; o retrato novo e o dedupe seguram
                log.erro(f"base offline: gravar a marca de devolvido: {e}")
            finally:
                with contextlib.suppress(Exception):
                    fconn.close()
        try:
            self._atualizar_retrato(gpkg, analise, resultados, params)
        except Exception as e:  # noqa: BLE001
            log.erro(f"base offline: retrato depois de gravar: {e}")
        return resultados, None

    def _atualizar_retrato(self, gpkg, analise, resultados, params) -> None:
        """O retrato do pacote passa a ser o de agora (as feições novas com a chave que o banco deu): um segundo
        Devolver do mesmo pacote não vê nada a devolver. Os hashes vêm da análise (`Analise.hashes`): o pacote não
        mudou desde ela, e do banco só se relê o que esta gravação mexeu (as chaves das operações e as novas)."""
        novas: Dict[Tuple[str, int], str] = {}
        for r in resultados:
            novas.update(r.novas_chaves)
        hashes = getattr(analise, "hashes", {})
        conns = {}
        try:
            for c, retrato, d, esc, _l in analise:
                chave_con = prj.chave_conexao(c.conexao)
                if chave_con not in conns:
                    conns[chave_con] = banco.conectar(params[chave_con])
                conn = conns[chave_con]
                if c.tabela in hashes:
                    hp, hb_antes = hashes[c.tabela]
                    tocadas = {op.chave for op in d.operacoes(esc) if op.chave is not None}
                else:  # análise sem os hashes: tudo de novo, como antes
                    hp, hb_antes, tocadas = pac.hashes(gpkg, c), {}, None
                chaves = {fid: r.chave for fid, r in retrato.items() if fid in hp}
                chaves.update({fid: k for (t, fid), k in novas.items() if t == c.tabela and fid in hp})
                if tocadas is None:
                    hb = banco.hashes(conn.cursor(), c, list(chaves.values()))
                else:
                    tocadas |= {k for (t, _fid), k in novas.items() if t == c.tabela}
                    tocadas &= set(chaves.values())  # a apagada não fica no retrato: não precisa ser lida
                    hb = {k: v for k, v in hb_antes.items() if k not in tocadas}
                    if tocadas:
                        hb.update(banco.hashes(conn.cursor(), c, sorted(tocadas)))
                conn.rollback()
                pac.gravar_retrato(gpkg, c.tabela, [(fid, k, hp[fid], hb.get(k, "")) for fid, k in chaves.items()])
                pac.limpar_escolhas(gpkg, c.tabela)
        finally:
            for conn in conns.values():
                conn.close()

    @staticmethod
    def resumo_base(analise, resultados) -> List[devolucao.ResumoBase]:
        aplicadas: Dict[str, Dict[str, int]] = {}
        ja: Dict[str, int] = {}
        for r in resultados or []:
            for t, cont in r.aplicadas.items():
                for op, n in cont.items():
                    aplicadas.setdefault(t, {})[op] = aplicadas.get(t, {}).get(op, 0) + n
            for t, n in r.ja_no_banco.items():
                ja[t] = ja.get(t, 0) + n
        saida = []
        for c, _r, d, esc, _l in analise:
            ap = aplicadas.get(c.tabela, {})
            rb = devolucao.ResumoBase(
                c.nome, novas=ap.get(dif.INSERIR, 0), alteradas=ap.get(dif.ATUALIZAR, 0) + ap.get(dif.REINSERIR, 0),
                apagadas=ap.get(dif.APAGAR, 0), ja_no_banco=ja.get(c.tabela, 0),
                do_banco=sum(1 for cf in d.conflitos if esc.get(cf.fid) == dif.OUTRA),
                desfeitas=sum(1 for e in esc.values() if e == dif.DESCARTAR),
            )  # fmt: skip
            if rb.novas or rb.alteradas or rb.apagadas or rb.ja_no_banco or rb.do_banco or rb.desfeitas:
                saida.append(rb)
        return saida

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

    def _fonte_da_volta(self, c: pac.CamadaPacote) -> str:
        """A fonte original acertada para esta máquina (numa pasta portátil, sem `authcfg` de outro computador)."""
        if self.p.pacote_ativo() is None:
            return c.fonte
        conta = self._usuario()
        authcfg = getattr(self.p, "authcfg_efetivo", lambda: "")() or ""
        return prj.fonte_nesta_maquina(c.fonte, conta, authcfg)

    def _voltar_camadas(self, gpkg: Optional[str]) -> None:
        """As camadas do pacote voltam a ler o banco (o projeto aberto continua o mesmo) e a marca de offline sai do
        projeto, que é gravado depois (`_salvar_depois`). Idempotente: no Devolver retomado, o que já voltou fica como
        está. Pacote antigo (em ~/.feixe) e cópia velha de uma pasta; a pasta enviada não passa por aqui (`fim`)."""
        cred = self.p.credenciais_efetivas() if self.p.pacote_ativo() is not None else None
        trocadas = []
        if gpkg and os.path.isfile(gpkg):
            for c in pac.camadas(gpkg):
                camada = self._camada(c)
                if camada is None or not prj.no_pacote(camada, gpkg):
                    continue
                if not _fechar_edicao(camada):
                    log.erro(f"base offline: {camada.name()} continua em edição: fica no pacote")
                    continue
                fonte = self._fonte_da_volta(c)
                if cred is not None:
                    prj.lembrar_senha(fonte, cred[1])
                prj.para_o_banco(camada, c, fonte)
                trocadas.append(camada.id())
            try:
                pac.marcar_info(gpkg, "devolvido_em", portatil.agora_iso())
            except Exception as e:  # noqa: BLE001
                log.erro(f"base offline: marcar devolvido: {e}")
        if prj.ler_propriedade() is not None:
            prj.apagar_propriedade()
            self._salvar_depois(trocadas)
        self.indicadores.limpar()
        self._fundo = {}
        self.atualizar()

    def _salvar_depois(self, trocadas: List[str], ms: int = 200) -> None:
        """Grava o projeto depois que o QGIS processou a troca das fontes (`trocadas`: os ids das camadas), nunca na
        mesma pilha do `setDataSource` (no Windows, `QgsProject.write()` logo depois dele derrubou o QGIS). Outro
        projeto aberto nesse meio tempo, ou uma dessas camadas de novo em edição: não grava."""
        arquivo = QgsProject.instance().fileName()

        def salvar() -> None:
            proj = QgsProject.instance()
            if not arquivo or proj.fileName() != arquivo:
                return
            camadas = [proj.mapLayer(i) for i in trocadas]
            if any(c is not None and c.isEditable() for c in camadas):
                log.erro("base offline: projeto não gravado depois da volta das camadas: camada em edição")
                return
            self._salvar_projeto()

        QTimer.singleShot(ms, salvar)

    def _travar_camadas(self, gpkg: Optional[str]) -> None:
        """A base da pasta já está no banco: as camadas dela na cópia ficam só para ver, sem trocar a fonte nem
        gravar o projeto (o que fosse editado nelas daqui em diante ficaria só na pasta). Idempotente."""
        if not gpkg or not os.path.isfile(gpkg):
            return
        for c in pac.camadas(gpkg):
            camada = self._camada(c)
            if camada is None or not prj.no_pacote(camada, gpkg):
                continue
            if _fechar_edicao(camada):
                camada.setReadOnly(True)

    def _fechar(self, gpkg: str) -> None:
        """Pacote antigo (em ~/.feixe) devolvido: as camadas voltam e ele sai do registro."""
        self._voltar_camadas(gpkg)
        registro.esquecer(self.amb.nome, self._usuario(), QgsProject.instance().fileName())

    # --- Devolver da pasta portátil ---------------------------------------------------------------------------------
    def _devolver_pasta(self, pasta: str) -> None:
        gpkg = self.gpkg_ativo()
        if gpkg and not self._sem_edicao_aberta(pac.camadas(gpkg)):
            return
        while True:
            cred = self.p.credenciais_efetivas(pedir=True)  # a conta do pacote, nunca a da máquina
            if cred is None:
                return
            passos = _PassosDevolver(self, pasta, gpkg, cred)
            self._devolvendo = True  # a sincronização do meio do Devolver não fecha a pasta por conta própria
            try:
                d = devolucao.devolver_pasta(pasta, passos)
            finally:
                self._devolvendo = False
            if d.tipo == devolucao.SEM_BANCO and erros.traduzir(d.erro).tipo == erros.SENHA:
                log.erro(f"base offline: consultar a marca de devolvido: {d.erro}")
                self._prog.esconder()
                nova = self._pedir_senha_de_novo()
                if nova is None:
                    return
                if nova:
                    continue
            break
        self._mostrar_desfecho(pasta, d)

    def _mostrar_desfecho(self, pasta: str, d: devolucao.Desfecho) -> None:
        if d.tipo == devolucao.JA_DEVOLVIDO:
            dados = portatil.ler(pasta)
            if dados.get("copia_antiga"):
                self._avisar(textos.JA_VOLTOU, Qgis.Info, 8)
                return
            registro.esquecer_pasta(self.amb.nome, dados.get("conta") or self._usuario(), dados["uuid"])
            self._agendar_fim(pasta)  # tudo já está no banco: falta só o fim do envio
            return
        if d.tipo == devolucao.SEM_BANCO:
            err = erros.traduzir(d.erro)
            if err.tipo == erros.REDE:
                texto = textos.sem_banco_feixe()
            elif err.tipo == erros.OUTRO:
                texto = "Não deu certo. Nada foi enviado."
            else:
                texto = f"{err.frase} Nada foi enviado."
            self._avisar_erro(texto, err, "consultar a marca de devolvido")
            return
        if d.tipo == devolucao.BASE_PENDENTE:
            return
        dados = portatil.ler(pasta)
        if d.tipo == devolucao.COPIA_ANTIGA:
            log.erro(f"base offline: pacote {dados.get('uuid')} já devolvido por outra cópia: {d.marca}")
            registro.esquecer_pasta(self.amb.nome, self._usuario(), dados["uuid"])
            self._avisar(copia_velha(portatil.quando(d.marca.em), d.marca.maquina), Qgis.Warning, 0)
            return
        self._prog.passo(progresso.TERMINANDO)
        self._copiar_registros(pasta)
        if d.tipo == devolucao.DEVOLVIDO:
            registro.esquecer_pasta(self.amb.nome, self._usuario(), dados["uuid"])
        if d.marca is not None and d.base is None:
            self._avisar(textos.ja_tinha_voltado(), Qgis.Info, 10)
        r = self._resumo(pasta, d.pendentes)
        log.info(f"base offline: devolver {dados.get('uuid')}: {resumo.texto(r)}")
        self._prog.fechar()  # o resumo é o fim do que a janela de progresso acompanha
        if d.tipo != devolucao.DEVOLVIDO:
            dialogos.DialogoResumo(self.janela, r.titulo, r.base, r.folhas, r.pendentes).exec_()
            return
        # Primeiro o resumo, ainda na cópia (ele lê o workspace da pasta); ao fechá-lo, o fim do envio.
        dialogos.DialogoResumo(self.janela, r.titulo, r.base, r.folhas, r.pendentes, self._botao_fim(dados)).exec_()
        self._agendar_fim(pasta)

    def _botao_fim(self, dados: Dict) -> str:
        """O botão do resumo antes do fim do envio: diz o que acontece ao fechar."""
        original = dados.get("projeto_origem") or ""
        return textos.ABRIR_ORIGINAL if original and os.path.isfile(original) else "Fechar"

    def _agendar_fim(self, pasta: str, r: Optional[resumo.Resumo] = None) -> None:
        """O fim do envio (`fim`), fora da pilha de quem chamou (o sinal de projeto aberto, a sincronização, o
        clique): abrir outro projeto ali dentro seria reentrante. `r`: o resumo, mostrado antes. Um por vez."""
        if self._fim is not None:
            return
        f = fim.FimDoEnvio(self, pasta, self._informar_fim, self._fim_acabou)
        self._fim = self.ultimo_fim = f
        if r is None:  # sem resumo antes: a janela de progresso já, sem buraco desde o clique
            self._progresso_fim()

        def comecar() -> None:
            if r is not None:
                try:
                    dados = portatil.ler(pasta)
                    dialogos.DialogoResumo(self.janela, r.titulo, r.base, r.folhas, r.pendentes,
                                           self._botao_fim(dados)).exec_()  # fmt: skip
                except Exception as e:  # noqa: BLE001
                    log.erro(f"base offline: resumo do envio: {e}")
            self._progresso_fim()
            try:
                f.comecar()
            except Exception as e:  # noqa: BLE001
                log.erro(f"base offline: fim do envio: {e}")
                self._fim_acabou()

        QTimer.singleShot(0, comecar)

    def _progresso_fim(self) -> None:
        """A janela do fim do envio ("Abrindo o projeto original…"), até o desfecho aparecer."""
        if not self._prog_fim.ativo:
            self._prog_fim = progresso.Progresso(self.janela)
        self._prog_fim.passo(progresso.ABRINDO_ORIGINAL)

    def _fechar_progresso_fim(self) -> None:
        prog, self._prog_fim = self._prog_fim, progresso.NADA
        prog.fechar()

    def _informar_fim(self, texto: str) -> None:
        self._fechar_progresso_fim()
        informar(self.janela, texto, "Fechar", titulo=textos.TITULO_FIM)

    def _fim_acabou(self) -> None:
        self._fechar_progresso_fim()
        self._fim = None

    def _resumo(self, pasta: str, pendentes: int) -> resumo.Resumo:
        dados = portatil.ler(pasta)
        linhas = []
        ws = self.p.workspace()
        if ws is not None and dados.get("base_gravada_em"):
            with contextlib.suppress(Exception):
                linhas = devolucao.registros(ws.caminho, _iso_log(dados["base_gravada_em"]))
        return resumo.montar(resumo.base_de_json(dados.get("resumo_base")), linhas, pendentes,
                             dados.get("folhas"))  # fmt: skip

    def _copiar_registros(self, pasta: str) -> None:
        """As recusas e os conflitos da pasta também no workspace desta conta em ~/.feixe (se existe aqui)."""
        try:
            ws = self.p.workspace()
            conta = self._usuario()
            destino = self.p.workspace_da_maquina(conta)
            desde = portatil.meta_workspace(ws.caminho).get(portatil.META_COPIADO)
            n = devolucao.copiar_registros(ws.caminho, destino, _iso_log(desde) if desde else None, conta,
                                           self.amb.nome)  # fmt: skip
            if n:
                log.info(f"base offline: {n} registros de recusa e conflito copiados para {destino}")
        except Exception as e:  # noqa: BLE001
            log.erro(f"base offline: copiar os registros da pasta: {e}")

    def sincronizou(self, est: Dict) -> None:
        """Depois de cada sincronização (thread principal): numa pasta com a base já devolvida, a outbox que esvaziou
        fecha o Devolver."""
        pasta = self._pasta_ativa()
        if pasta is None or est.get("pendentes") or self._devolvendo or self._fim is not None:
            return
        self._conferir_devolvendo(pasta)

    def _conferir_devolvendo(self, pasta: str, ao_abrir: bool = False) -> None:
        """Pasta `devolvendo` com a base no banco: a outbox vazia a deixa devolvida, e vem o resumo e o fim do envio
        (agendado: aqui pode ser o sinal de projeto aberto ou o fim de uma sincronização)."""
        try:
            dados = portatil.ler(pasta)
        except portatil.PacoteInvalido:
            return
        if dados.get("estado") != portatil.DEVOLVENDO or not devolucao.base_gravada(dados):
            return
        passos = _PassosDevolver(self, pasta, None, None)
        d = devolucao.terminar(pasta, passos, sincronizar=False)
        if d.tipo == devolucao.FALTA_CARGAS:
            if ao_abrir:
                self._avisar(textos.falta_cargas_ao_abrir(d.pendentes), Qgis.Info, 10)
            return
        self._copiar_registros(pasta)
        registro.esquecer_pasta(self.amb.nome, self._usuario(), dados["uuid"])
        r = self._resumo(pasta, 0)
        log.info(f"base offline: pasta {dados.get('uuid')} devolvida: {resumo.texto(r)}")
        self._agendar_fim(pasta, r)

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
        if self._perguntar(f"Este projeto tem edições do {textos.LEVAR}, ainda não enviadas.", "Continuar editando",
                           "Agora não"):  # fmt: skip
            self._retomar(item["gpkg"])

    def projeto_fechado(self, *_) -> None:
        """Projeto fechado (ou outro abrindo): volta a conta e o workspace da máquina."""
        self._tirar_faixa()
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
            self._avisar_erro(f"Esta pasta do trabalho está com problema: {e}.", erros.traduzir(e.detalhe or str(e)),
                              f"abrir a pasta {pasta}", Qgis.Critical)  # fmt: skip
            return
        c = portatil.caminhos(pasta)
        resultado, msg = portatil.validar(dados, self.amb.nome, portatil.meta_workspace(c.workspace), esquema.VERSAO,
                                          esquema.MIGRACOES)  # fmt: skip
        if resultado == portatil.JA_DEVOLVIDO and not dados.get("copia_antiga"):
            # Esta pasta já foi enviada: falta só o fim do envio (o original no lugar da cópia; a pasta para a
            # Lixeira), que a queda do QGIS ou uma versão anterior do Feixe não deixou acontecer.
            self._largar()
            registro.esquecer_pasta(self.amb.nome, dados.get("conta") or self._usuario(), dados["uuid"])
            self._agendar_fim(pasta)
            return
        if resultado != portatil.OK:
            self._largar()
            if resultado == portatil.JA_DEVOLVIDO:
                remontar = getattr(self.p, "_remontar_grupo", None)  # o grupo Feixe da cópia lê o workspace da pasta
                if remontar is not None:
                    with contextlib.suppress(Exception):
                        remontar()
            if resultado == portatil.JA_DEVOLVIDO:
                self._avisar(msg, Qgis.Warning, 10)
            else:
                self._avisar(msg, Qgis.Critical, 0)
            return
        conta = dados["conta"]
        ativo = self.p.pacote_ativo()
        if ativo is None or not _mesmo_arquivo(ativo.workspace, c.workspace):
            try:
                self.p.usar_pacote(c.workspace, conta)
            except Exception as e:  # noqa: BLE001
                self._avisar_erro("As cargas desta pasta não abriram. Copie a pasta inteira de novo.",
                                  erros.traduzir(e), f"abrir a pasta {pasta}", Qgis.Critical)  # fmt: skip
                return
            maquina = self.p.conta.maquina(self.amb)
            if not maquina or maquina[0] != conta:
                self._avisar(textos.conta_do_pacote(conta), Qgis.Info, 8)
        gpkg = self.gpkg_ativo()
        if gpkg:
            self._marcar(pac.camadas(gpkg))
        if dados.get("estado") == portatil.DEVOLVENDO and devolucao.base_gravada(dados):
            try:  # o Devolver parou depois da base: o que falta são as cargas, que a sincronização leva
                self._travar_camadas(gpkg)
                self._conferir_devolvendo(pasta, ao_abrir=True)
            except Exception as e:  # noqa: BLE001
                log.erro(f"base offline: conferir a pasta devolvendo: {e}")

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
            barra.pushMessage("Feixe", texto, Qgis.Warning, 10)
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
            self._avisar("Falta parte da pasta do trabalho: as edições não estão aqui. Copie a pasta inteira e abra o "
                         "projeto de dentro dela.", Qgis.Warning, 0)  # fmt: skip
            return
        self._avisar("As edições deste projeto estão em outro computador. Envie de lá.", Qgis.Warning, 0)

    def encerrar(self) -> None:
        self._tirar_faixa()
        with contextlib.suppress(TypeError, RuntimeError):
            QgsProject.instance().cleared.disconnect(self.projeto_fechado)
        self.indicadores.limpar()


def _iso_log(iso: Optional[str]) -> Optional[str]:
    """Uma hora ISO no formato das linhas do `sync_log` do workspace (para comparar como texto)."""
    if not iso:
        return None
    return wsmod.iso_exato(wsmod.de_iso(iso))


class _PassosDevolver(devolucao.Passos):
    """O Devolver de uma pasta portátil com o QGIS, o banco e a sincronização de verdade (ver `devolucao`)."""

    def __init__(self, base: BaseOffline, pasta: str, gpkg: Optional[str], cred: Optional[Tuple[str, str]]):
        self.b = base
        self.p = base.p
        self.pasta = pasta
        self.gpkg = gpkg
        self.cred = cred

    def consultar_marca(self, uuid: str) -> Optional[marca.Marca]:
        return self.b._prog.rodar(progresso.CONFERINDO, self.b._consultar_marca, uuid, self.cred)

    def gravar_base(self, uuid: str, devolucao_: str, antes_de_gravar):
        gpkg = self.gpkg
        if not gpkg:  # nada da base nesta cópia (sem camadas levadas): só a marca, para outra cópia não voltar
            self.b._prog.passo(progresso.GRAVANDO)
            conn = self.b._conectar_feixe(self.cred)
            try:
                cur = conn.cursor()
                ja = marca.travar_e_conferir(cur, uuid, devolucao_)
                antes_de_gravar()
                if ja is None:
                    marca.gravar(cur, uuid, self.b._uf(), self.b._detalhe_marca(devolucao_, []))
                conn.commit()
            finally:
                conn.close()
            return True
        levadas = pac.camadas(gpkg)
        self.b._prog.esconder()  # a senha da base, se faltar, é perguntada agora
        params = self.b._params([c.conexao for c in levadas if c.editavel])
        if params is None:
            return None
        r = self.b._ciclo_base(gpkg, levadas, params, uuid, devolucao_, antes_de_gravar)
        if not r:
            return None
        analise, resultados = r
        portatil.marcar(self.pasta, resumo_base=resumo.base_para_json(BaseOffline.resumo_base(analise, resultados)))
        return resultados or True  # gravou (nada a mudar na base também conta)

    def travar_camadas(self) -> None:
        self.b._travar_camadas(self.gpkg or self.b.gpkg_ativo())

    def voltar_camadas(self) -> None:
        self.b._voltar_camadas(self.gpkg or self.b.gpkg_ativo())

    def sincronizar(self) -> Optional[Dict]:
        if self.p.motivo_bloqueio():
            return None
        try:  # numa thread; a rodada de segundo plano pode estar no meio: espera ela, até uns 30 s
            return self.b._prog.rodar(progresso.ENVIANDO_CARGAS, progresso.sincronizar_esperando, self.p.sinc)
        except Exception as e:  # noqa: BLE001
            log.erro(f"base offline: sincronizar as cargas da pasta: {e}")
            return None

    def pendentes(self) -> int:
        ws = self.p.workspace()
        with ws.leitura() as ex:
            return int(ex.um("SELECT count(*) AS n FROM outbox")["n"])

    def estado_no_workspace(self, estado: str) -> None:
        ws = self.p.workspace()
        with ws.transacao() as ex:
            ex.definir_meta(devolucao.META_ESTADO, estado)
