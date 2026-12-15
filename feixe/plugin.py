"""Ponto de entrada do plugin: barra do Feixe, servidor local, estado online/offline e ponte com o QGIS."""

from __future__ import annotations

import contextlib
import functools
import os
import threading
import time

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsProject,
    QgsRectangle,
    QgsSettings,
)
from qgis.PyQt.QtCore import QObject, QTimer, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QFileDialog, QLabel, QMessageBox, QPushButton

from .base_offline.devolucao import envio_liberado
from .core import ambiente as ambmod
from .core import atualizacao as at
from .core import camadas, config, contas_dev, db, diagnostico, dispatch, edicao, log, recursos, troca
from .core import conta as contamod
from .core import permissao_offline as permissao
from .core.dados import ErroDados
from .core.dados.local import cargas as lc
from .core.dados.local import cq as lq
from .core.dados.local import grupos as lgrupos
from .core.versao import homepage, raiz_plugin, versao_plugin
from .server.api import Contexto, ErroApi, criar_roteador
from .server.http import ServidorLocal
from .server.rotas import camadas as rotas_camadas
from .server.rotas import cargas as rotas_cargas
from .server.rotas import cq as rotas_cq
from .server.sse import Broker
from .sync.efetivo import WorkspaceEfetivo
from .sync.sincronizar import Sincronizacao, aviso_de_rede, hora_local
from .sync.trabalhador import Trabalhador
from .ui import atualizar as atualizar_ui
from .ui import regras
from .ui.barra import (
    BarraFeixe,
    DialogoCredenciais,
    avisar_troca_de_atividade,
    icone,
    pedir_anotacao,
    pedir_observacao,
)
from .ui.ferramentas import FerramentaFolha, FerramentaPonto, SemSelecao, selecao_wkt


class _Sinais(QObject):
    estado_mudou = pyqtSignal(dict)
    sincronizacao_mudou = pyqtSignal(dict)
    atualizacao_mudou = pyqtSignal(str)
    permissao_levar = pyqtSignal(str, bool)  # (conta, pode levar trabalho) lida do banco numa sincronização


# Releitura do manifesto de atualização junto com a sincronização, no máximo a cada tanto (D-163).
INTERVALO_ATUALIZACAO = 15 * 60


class FeixePlugin:
    def __init__(self, iface):
        self.iface = iface
        self.caixa = None  # caixa-preta (`core.diagnostico`): ligada no initGui, antes de tudo
        self.amb = None
        self.erro_ambiente = None
        try:
            self.amb = ambmod.carregar()
        except ambmod.AmbienteInvalido as e:
            self.erro_ambiente = str(e)
        self.servidor = None
        self.ctx = None
        self.broker = Broker()
        # Ações que as rotas pedem ao QGIS, por nome; cada item da fase B registra as suas. Rodam na thread principal.
        self.acoes_qgis = {
            "montar_camadas": self._montar_no_qgis,
            "focar_carga": self.focar_carga,
            "ferramenta_folhas": self.ligar_ferramenta_folhas,
            "marcar_folhas": self.marcar_folhas,
            "fim_folhas": self.fim_folhas,
            "selecao_cargas": camadas.cargas_selecionadas,
            "cargas_geradas": self.cargas_geradas,
            "selecao_wkt": self.selecao_wkt,
            "cargas_mudaram": self.cargas_mudaram,
            "focar_amostra": self.focar_amostra,
            "focar_ocorrencia": self.focar_ocorrencia,
            "atividades_ativas": camadas.atividades_ativas,
            "atividades_cq_ativas": camadas.atividades_cq_ativas,
        }
        self.barra = None
        self.base = None  # base offline (`recursos.BASE_OFFLINE`)
        self.rotulo_status = None
        self.ferramenta_folha = None
        self.ferramenta_ponto = None  # Registrar ocorrência (D3c)
        # Diálogos mínimos do CQ, trocáveis nos testes (headless não abre diálogo).
        self.pedir_observacao = lambda atual="": pedir_observacao(self.iface.mainWindow(), atual)
        self.pedir_anotacao = lambda elemento="", folha="", elementos=(): pedir_anotacao(
            self.iface.mainWindow(), elemento, folha, elementos
        )
        self.avisar_troca = lambda t: avisar_troca_de_atividade(self.iface.mainWindow(), **t)
        self._redirecionando = False  # o aviso da troca (D-213) está aberto: outra sincronização não abre outro
        self._cq = None  # último estado do CQ visto pela barra (amostras, pendentes, ciência)
        self._malha = None  # {no_feixe, escolhidas} da malha de escolher folhas, enquanto ela está no mapa
        # Cargas puladas, por passagem (id_lote_etapa), na ordem em que foram puladas. Só na memória (D-102): voltam
        # quando o QGIS reabre ou quando acabam as não puladas da folha.
        self.puladas = {}
        self._passagem_atual = (None, None)  # (id_lote_etapa, id_lote) da carga atual
        self._progresso_ativa = {}  # chave do subgrupo -> o último andamento mostrado nele (o botão da atividade)
        self._progresso_cq = {}  # id do elemento -> o andamento dele na folha da amostra atual (D-196)
        self.sinais = _Sinais()
        self.estado = {"online": False, "usuario": None, "detalhe": "não verificado"}
        # Sincronização (C2, C3): push e pull do workspace da conta. A execução lê e grava no workspace, e uma thread
        # de segundo plano (`Trabalhador`) sincroniza depois de cada escrita (com debounce), a cada minuto (o QTimer
        # de rede a acorda) e no primeiro uso. O resultado volta à barra pela thread principal, via sinal, e ao painel
        # pelo SSE.
        # Conta e workspace efetivos (pacote portátil): sem pacote aberto, a conta da máquina e o workspace dela em
        # ~/.feixe, como sempre; com um pacote (`usar_pacote`), a conta dele e o workspace da pasta.
        self.conta = contamod.atual
        self._wse = WorkspaceEfetivo(
            self.amb,
            self.conta,
            usar=lambda ws: self.sinc.usar(ws),
            uf_da_ccar=lambda: (self.ctx.eu() if self.ctx else {}).get("uf"),
        )
        self.sinc = Sincronizacao(
            abrir_workspace=self.workspace,
            remota=lambda: db.transacao(self.amb, timeout_conexao=5),
            alcancavel=lambda: db.alcancavel(self.amb),
            ao_terminar=self._sincronizacao_terminou,
            ao_comecar=lambda est: self.broker.publicar("sincronizacao", est),
            # A outbox de uma pasta portátil só vai depois que a base dela voltou ao banco (Devolver: base primeiro).
            pode_enviar=lambda ws: not getattr(ws, "portatil", False) or envio_liberado(ws.caminho),
        )
        self.trabalhador = Trabalhador(self._sincronizar_fundo)
        self.sincronizacao = {}
        self._rede = None  # última notícia de online/offline já avisada (C4): avisa só na troca
        # Camadas Minhas cargas do workspace com a edição ligada à outbox (C4): id -> (camada, funções ligadas).
        self._edicao = {}
        self._timer = QTimer()
        self._timer.setInterval(60_000)
        self._timer.timeout.connect(self.verificar_rede)
        # Aviso de atualização e versão obrigatória (D-163): vale o último manifesto lido (guardado no QgsSettings),
        # inclusive offline; sem nenhum lido, nada bloqueia.
        self.atualizacao = at.situacao(
            versao_plugin(), at.ler_manifesto(QgsSettings().value(self._chave_manifesto(), "") or "")
        )
        self._atualizacao_lida_em = None
        self._aviso_atualizacao = None  # (estado, versão) já avisado na barra de mensagens
        self._leitura_atualizacao = None

    # --- ciclo de vida -------------------------------------------------------------------------
    def initGui(self):  # noqa: N802
        queda = self._ligar_caixa_preta()
        if self.amb is None:
            log.erro(self.erro_ambiente)
            self.iface.messageBar().pushMessage("Feixe", self.erro_ambiente, Qgis.Critical, 0)
            return
        dispatch.iniciar()
        self.barra = BarraFeixe(self.amb, self.iface.mainWindow())
        self.barra.abrir_painel.connect(self.abrir_painel)
        self.barra.conta.connect(self.pedir_credenciais)
        self.barra.camadas.connect(self.montar_camadas)
        self.barra.modo.connect(self._trocar_modo_pela_barra)
        self.barra.sincronizar.connect(self.sincronizar_agora)
        self.barra.proxima.connect(self.proxima_carga)
        self.barra.pular.connect(self.pular_carga)
        self.barra.concluir.connect(self.concluir_carga)
        self.barra.desfazer.connect(self.desfazer_conclusao)
        self.barra.proxima_amostra.connect(self.proxima_amostra)
        self.barra.conforme.connect(lambda: self.avaliar_amostra(None, 1))
        self.barra.nao_conforme.connect(lambda: self.nao_conforme(None))
        self.barra.ocorrencia.connect(self.ligar_ferramenta_ocorrencia)
        self.barra.ciente.connect(lambda: self.ciente(None))
        self.barra.proxima_ocorrencia.connect(self.proxima_ocorrencia)
        self.barra.tratada.connect(lambda: self.tratar(None, True))
        self.barra.atualizar.connect(self.atualizar_plugin)
        self.barra.atividade.connect(self.escolher_atividade)
        self.barra.listar_atividades.connect(self._listar_atividades)
        self.barra.trocar_atividade.connect(self.abrir_seletor_atividade)
        if recursos.base_offline():
            from .base_offline.controle import BaseOffline

            self.base = BaseOffline(self, icone("offline"))
            self.barra.trabalhar_offline.connect(self.base.trabalhar_offline)
            self.barra.devolver.connect(self.base.devolver)
        self.barra.diagnostico.connect(self.exportar_diagnostico)
        self.iface.addToolBar(self.barra)
        self.barra.show()  # se a pessoa escondeu a barra, abrir o QGIS de novo a traz de volta
        # Atalhos configuráveis em Configurações > Atalhos de teclado (o QGIS aplica o que a pessoa salvou).
        for acao in self.barra.todas_acoes():
            self.iface.registerMainWindowAction(acao, self.barra.ATALHOS.get(acao.objectName()[len("feixe_") :], ""))
            self.iface.addPluginToMenu("&Feixe", acao)
        # Texto do Feixe na barra de status do QGIS (no protótipo: "Feixe · 2534-1 · 35/93" com a carga atual).
        self.rotulo_status = QLabel("Feixe")
        self.iface.statusBarIface().addPermanentWidget(self.rotulo_status, 0)
        self.sinais.estado_mudou.connect(self._aplicar_estado)
        self.sinais.sincronizacao_mudou.connect(self._aplicar_sincronizacao)
        self.sinais.atualizacao_mudou.connect(self._aplicar_atualizacao)
        self.sinais.permissao_levar.connect(self._aplicar_permissao_levar)
        # Edição pela tabela de atributos e pelo formulário (C4): toda camada Minhas cargas do workspace que entra no
        # projeto (ao montar, ou ao abrir um projeto salvo com o grupo Feixe) passa a gravar pela outbox.
        QgsProject.instance().layersAdded.connect(self._ligar_edicao)
        self._ligar_edicao(list(QgsProject.instance().mapLayers().values()))
        # A barra do avaliador acompanha o grupo Controle de qualidade: ligar e desligar na árvore, tirar o grupo ou as
        # camadas, e abrir, criar ou fechar projeto (que não emitem visibilityChanged).
        for sinal in self._sinais_da_barra():
            sinal.connect(self._mostrar_barra_cq_depois)
        self._abrir_workspace_gravado()
        self.iniciar_servidor()
        self._atualizar_cq()  # as ações do CQ na barra, pelo workspace gravado (offline também)
        self._mostrar_atualizacao()  # o manifesto guardado: bloqueia já, antes de qualquer rede
        self.trabalhador.iniciar()
        self.verificar_rede()
        self.verificar_atualizacao()
        self._timer.start()
        # Toda atualização do Feixe recarrega as camadas (D-218): agora, para o projeto já aberto (o QGIS reabriu ou o
        # plugin acabou de ser atualizado), e a cada projeto aberto depois.
        QgsProject.instance().readProject.connect(self._recarregar_depois)
        self._recarregar_depois()
        if self.base is not None:
            # Projeto salvo offline: as camadas voltam marcadas; projeto fechado sem salvar: oferece retomar.
            QgsProject.instance().readProject.connect(self.base.projeto_aberto)
            self.base.projeto_aberto()
        if self._sem_conta():
            QTimer.singleShot(500, self.pedir_credenciais)  # primeiro uso: pede usuário e senha
        troca.limpar_sobras(raiz_plugin())  # pastas de uma atualização interrompida
        if QgsSettings().value(atualizar_ui.CHAVE_REABRIR_PAINEL, False, type=bool):
            # Acabou de atualizar com o painel aberto: o servidor mudou de porta e de token, abre o painel de novo.
            QgsSettings().remove(atualizar_ui.CHAVE_REABRIR_PAINEL)
            QTimer.singleShot(800, self.abrir_painel)
        if queda is not None:
            self._avisar_queda(queda)

    # --- caixa-preta ---------------------------------------------------------------------------
    def _ligar_caixa_preta(self):
        """Liga o registro local de quedas e devolve a queda da sessão anterior, se houve. Nunca impede o plugin de
        carregar: sem a caixa-preta, o Feixe só deixa de registrar."""
        try:
            self.caixa = diagnostico.CaixaPreta(versao_plugin())
            return self.caixa.ligar()
        except Exception as e:  # noqa: BLE001
            self.caixa = None
            log.aviso(f"Registro de diagnóstico desligado: {e}")
            return None

    def _passo(self, nome):
        if self.caixa is not None:
            with contextlib.suppress(Exception):
                self.caixa.passo(nome)

    def _avisar_queda(self, queda):
        """Aviso discreto na abertura seguinte a uma queda, com o atalho para exportar o diagnóstico."""
        passo = queda.get("passo") or "-"
        log.aviso(f"O QGIS fechou com erro da última vez (Feixe {queda.get('versao')}, passo {passo}).")
        barra = self.iface.messageBar()
        msg = barra.createMessage(
            "Feixe", "O QGIS fechou com erro da última vez. O Feixe guardou o que acontecia na hora."
        )
        bt = QPushButton("Exportar diagnóstico")
        bt.clicked.connect(self.exportar_diagnostico)
        msg.layout().addWidget(bt)
        barra.pushWidget(msg, Qgis.Warning, 30)

    def exportar_diagnostico(self):
        if self.caixa is None:
            QMessageBox.warning(
                self.iface.mainWindow(), "Feixe", "O registro de diagnóstico não está ligado nesta estação."
            )
            return
        nome = f"feixe-diagnostico-{time.strftime('%Y%m%d-%H%M%S')}.zip"
        inicial = os.path.join(os.path.expanduser("~"), "Desktop")
        if not os.path.isdir(inicial):
            inicial = os.path.expanduser("~")
        destino, _ = QFileDialog.getSaveFileName(
            self.iface.mainWindow(), "Exportar diagnóstico do Feixe", os.path.join(inicial, nome), "ZIP (*.zip)"
        )
        if not destino:
            return
        try:
            self.caixa.exportar(destino)
        except OSError as e:
            QMessageBox.warning(self.iface.mainWindow(), "Feixe", f"Não foi possível salvar o diagnóstico: {e}")
            return
        self.iface.messageBar().pushMessage("Feixe", f"Diagnóstico salvo em {destino}", Qgis.Success, 8)

    def unload(self):
        self._passo("parar o relógio e a leitura de atualização")
        self._timer.stop()
        if self._leitura_atualizacao is not None:
            self._leitura_atualizacao.wait(3000)  # termina antes de o módulo sair (tempo-limite da rede: 15 s)
        with contextlib.suppress(TypeError):  # o initGui parou antes de ligar (ambiente inválido)
            QgsProject.instance().layersAdded.disconnect(self._ligar_edicao)
        for sinal in self._sinais_da_barra():
            with contextlib.suppress(TypeError):
                sinal.disconnect(self._mostrar_barra_cq_depois)
        with contextlib.suppress(TypeError):
            QgsProject.instance().readProject.disconnect(self._recarregar_depois)
        if self.base is not None:
            self._passo("encerrar a base offline")
            with contextlib.suppress(TypeError):
                QgsProject.instance().readProject.disconnect(self.base.projeto_aberto)
            self.base.encerrar()
            self.base = None
        self._passo("desligar a edição das camadas")
        self._desligar_edicao()
        self._passo("parar a sincronização em segundo plano")
        self.trabalhador.parar()
        self._passo("tirar as ferramentas do mapa")
        self.fim_folhas()
        if self.ferramenta_ponto is not None and self.iface.mapCanvas().mapTool() is self.ferramenta_ponto:
            self.iface.actionPan().trigger()
        if self.servidor:
            self._passo("parar o servidor do painel")
            self.servidor.parar()
            self.servidor = None
        self._passo("fechar as conexões com o banco")
        db.esquecer()  # fecha as conexões guardadas no pool
        self._passo("fechar o workspace")
        # O de um pacote portátil fecha com checkpoint do WAL: a pasta pode ser levada assim que o QGIS fechar.
        self._wse.fechar(checkpoint=self.conta.pacote is not None)
        self.conta.largar_pacote()
        self._passo("tirar a barra e o status")
        if self.barra:
            for acao in self.barra.todas_acoes():
                self.iface.unregisterMainWindowAction(acao)
                self.iface.removePluginMenu("&Feixe", acao)
            self.iface.mainWindow().removeToolBar(self.barra)
            self.barra.deleteLater()
            self.barra = None
        if self.rotulo_status:
            self.iface.statusBarIface().removeWidget(self.rotulo_status)
            self.rotulo_status.deleteLater()
            self.rotulo_status = None
        self._passo("encerrar a fila da thread principal")
        dispatch.encerrar()
        if self.caixa is not None:
            with contextlib.suppress(Exception):
                self.caixa.desligar()
            self.caixa = None

    def _montar_no_qgis(self, eu, responsaveis, supervisao, execucao, gpkg, modos=None, base=None, ligar=True):
        """A montagem pedida pela barra ou pelo painel: o grupo Feixe (todo, ou só os `modos`, D-197) e, junto, as
        ações do CQ e a atividade ativa na barra. Na primeira montagem, a atividade ativa é a da carga atual (D-195)."""
        preferidas = []
        atual = camadas.carga_atual()
        carga = self._ler(lc.uma, None, atual) if atual is not None else None
        if carga is not None:
            preferidas = [g["chave"] for g in execucao if carga.get("id_atividade") in g["atividades"]]
        # O grupo guarda a versão que o montou (D-218). Montando só um modo num grupo de outra versão, não marca: os
        # outros modos continuam velhos, e a recarga (`_recarregar_se_atualizou`) ainda tem de passar.
        marcar = not modos or not camadas.montado_por_outra_versao(versao_plugin())
        authcfg = self.authcfg_efetivo()
        if not authcfg and self.conta.pacote is not None:
            supervisao = None  # pacote de outra conta: sem a Supervisão, como sem a CCAR (ver `authcfg_efetivo`)
        r = camadas.montar(
            self.amb,
            authcfg,
            eu,
            responsaveis,
            supervisao,
            execucao,
            gpkg,
            preferidas,
            modos,
            base,
            ligar,
        )
        if marcar:
            camadas.marcar_versao(versao_plugin())
        if not modos or "execucao" in modos:
            self._progresso_ativa = {}
        if not modos or "cq" in modos:
            self._progresso_cq = {}
        self._atualizar_cq()
        return r

    # --- servidor local ------------------------------------------------------------------------
    def iniciar_servidor(self):
        ctx = Contexto(
            status=self.status_api,
            consultar=self.consultar,
            zoom_para=lambda xmin, ymin, xmax, ymax, srid: dispatch.na_thread_principal(
                self.zoom_para, xmin, ymin, xmax, ymax, srid
            ),
            transacao=lambda: db.transacao(self.amb),
            sincronizar=self.sinc.sincronizar,
            publicar=self.broker.publicar,
            qgis=self.acao_qgis,
            workspace=self.workspace,
            acordar=self.trabalhador.acordar,
            online=lambda: self.sinc.online,
            eu_guardado=self._eu_guardado,
            guardar_eu=self._guardar_eu,
            bloqueio=self.motivo_bloqueio,
            atualizar=lambda: dispatch.na_thread_principal(self.atualizar_plugin),
        )
        self.ctx = ctx
        pasta = os.path.join(raiz_plugin(), "web", "dist")
        self.servidor = ServidorLocal(criar_roteador(ctx), self.broker, pasta).iniciar()
        log.info(f"servidor local em {self.servidor.origem}")

    def abrir_painel(self):
        if self._sem_conta():
            self.pedir_credenciais()
            if self._sem_conta():
                return
        if not self.servidor:
            self.iniciar_servidor()
        QDesktopServices.openUrl(QUrl(self.servidor.url_abertura))

    # --- credenciais ---------------------------------------------------------------------------
    def pedir_credenciais(self):
        """Usuário e senha da máquina (Authentication Manager). Com um pacote portátil aberto, a conta é a dele e não se
        troca: pede só a senha dela, se faltar."""
        if self.conta.pacote is not None:
            if not self.conta.precisa_senha(self.amb):
                barra = self.iface.messageBar()
                msg = barra.createMessage(
                    "Feixe",
                    f"Pasta do Modo Offline de {self.conta.pacote.conta}. Para usar outra conta, feche este projeto.",
                )
                msg.setIcon(icone("offline"))  # o mesmo do Modo Offline: liga o aviso à pasta
                barra.pushWidget(msg, Qgis.Info, 8)
                return
            self.pedir_senha_do_pacote()
            return
        atual = config.credenciais(self.amb)  # a da máquina: é ela que este diálogo troca
        dev = self.amb.nome == "dev"
        dlg = DialogoCredenciais(
            self.amb,
            atual[0] if atual else "",
            testar=lambda u, s: db.testar(self.amb, u, s),
            parent=self.iface.mainWindow(),
            # Só em dev: "Entrar como" com as contas de teste do banco de dev (todas com a mesma senha).
            listar_contas=(lambda u, s: contas_dev.listar(self.amb, u, s)) if dev else None,
            senha_atual=atual[1] if (dev and atual) else "",
        )
        if not dlg.exec_():
            return
        usuario, senha = dlg.valores()
        try:
            config.salvar_credenciais(self.amb, usuario, senha)
            db.esquecer()
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self.iface.mainWindow(), "Feixe", f"Não foi possível guardar a credencial:\n{e}")
            return
        if self.ctx:
            self.ctx.esquecer_eu()
        self._fechar_workspace()  # outra conta, outro workspace
        self.sinc.marcar_rede(True)  # a credencial acabou de ser testada contra a CCAR
        self.trabalhador.acordar(0)
        r = dlg.resultado_teste or {}
        schema = "sim" if r.get("schema_feixe") else "não"
        self._publicar_estado(
            {
                "online": True,
                "usuario": r.get("usuario", usuario),
                "detalhe": f"{r.get('usuario', usuario)}@{r.get('banco', self.amb.banco)} · schema feixe: {schema}",
            }
        )
        self.iface.messageBar().pushMessage("Feixe", f"Conectado como {usuario}.", Qgis.Success, 4)

    # --- banco e rede --------------------------------------------------------------------------
    def consultar(self, sql, params=None):
        return db.consultar(self.amb, sql, params)

    def status_api(self):
        pacote = self.conta.pacote
        return {
            "ambiente": self.amb.nome,
            "rotulo_ambiente": self.amb.rotulo,
            "cor_ambiente": self.amb.cor,
            "banco": self.amb.descricao_banco,
            "credencial": not self._sem_conta(),
            "pacote": {"conta": pacote.conta, "workspace": pacote.workspace} if pacote else None,
            "senha_pendente": self.conta.precisa_senha(self.amb),
            "versao_plugin": versao_plugin(),
            "recursos": recursos.todos(),
            "qgis": Qgis.QGIS_VERSION,
            "clientes_sse": self.broker.conectados,
            **self.estado,
            "sincronizacao": self.sinc.estado(),
            "atualizacao": self.atualizacao,
        }

    # --- workspace e sincronização (C2) ----------------------------------------------------------
    @property
    def _ws(self):
        """O workspace aberto agora (o efetivo), sem abrir nada."""
        return self._wse.atual

    def workspace(self):
        """O workspace da conta efetiva, aberto uma vez (`WorkspaceEfetivo.obter`): o da pasta do pacote portátil
        aberto, senão o da conta da máquina em ~/.feixe. Se o arquivo já existe, abre com a UF gravada nele (sem
        banco: a execução funciona offline); senão, com a UF da lotação no SGBC (precisa da CCAR, uma vez). Lotação
        trocada no SGBC recria o workspace na próxima vez que a identidade vier da CCAR (`_guardar_eu`)."""
        return self._wse.obter()

    def _guardar_eu(self, eu):
        """A identidade veio da CCAR: fica no workspace (meta), para a execução abrir offline com os mesmos papéis.
        UF diferente da do workspace (lotação mudou) reabre, e o workspace é recriado levando a outbox (D-114)."""
        self._wse.guardar_eu(eu)

    def _eu_guardado(self):
        """A identidade guardada no workspace efetivo (sem ir ao banco)."""
        return self._wse.eu_guardado()

    def _abrir_workspace_gravado(self):
        """Ao abrir o QGIS: se a conta já tem workspace, abre com a UF gravada nele, sem ir ao banco, para o estado
        (pendências, última sincronização) aparecer mesmo offline."""
        try:
            self._wse.abrir_gravado()
        except Exception as e:  # noqa: BLE001
            log.erro(f"workspace: {e}")

    def _fechar_workspace(self):
        self._wse.fechar()

    # --- conta efetiva e pacote portátil ---------------------------------------------------------------------------
    def _sem_conta(self) -> bool:
        """Nenhuma conta vale agora: nem pacote aberto, nem usuário e senha configurados na máquina."""
        return self.conta.conta(self.amb) is None

    def conta_efetiva(self):
        """A conta que vale agora (a do pacote aberto, senão a da máquina), ou None. Sem senha e sem banco."""
        return self.conta.conta(self.amb)

    def pacote_ativo(self):
        """O pacote portátil aberto (`core.conta.Pacote`: workspace, conta), ou None."""
        return self.conta.pacote

    def credenciais_efetivas(self, pedir: bool = False):
        """(conta, senha) da conta efetiva para falar com o banco, ou None. `pedir` (só na thread principal, numa ação
        da pessoa que precisa do banco): com um pacote cuja senha falta, abre o diálogo do Feixe para ela."""
        cred = self.conta.credenciais(self.amb)
        if cred is None and pedir and self.conta.pacote is not None and self.pedir_senha_do_pacote():
            cred = self.conta.credenciais(self.amb)
        return cred

    def authcfg_efetivo(self) -> str:
        """O authcfg para as camadas PostGIS que o Feixe monta (Supervisão, camadas base do Feedback do CQ): o do Feixe
        desta máquina, só quando a conta efetiva é a conta configurada nela. Com um pacote portátil de outra conta,
        vazio: essas camadas ficam de fora (a Supervisão como sem a CCAR, o Feedback só com as ocorrências), porque a
        fonte delas iria com a conta da máquina, e a conta do pacote não tem authcfg (a senha fica só na memória, e
        gravá-la na fonte a poria no arquivo do projeto)."""
        cid = config.authcfg_id(self.amb)
        if not cid or self.conta.pacote is None:
            return cid
        maquina = self.conta.maquina(self.amb)
        return cid if maquina and maquina[0] == self.conta.pacote.conta else ""

    def workspace_da_maquina(self, conta: str) -> str:
        """O caminho do workspace de uma conta em ~/.feixe desta máquina (exista ele ou não)."""
        return self._wse.caminho_da_maquina(conta)

    def pedir_senha_do_pacote(self, aviso=None) -> bool:
        """A senha da conta do pacote aberto, pelo diálogo do Feixe com a conta preenchida e fixa; testada no banco e
        guardada só na memória (nem arquivo, nem Authentication Manager) até o QGIS fechar. Na thread principal.
        Devolve se a senha está à mão agora.

        Com `aviso` ("Senha incorreta."), a senha que estava à mão não serviu: o diálogo abre mesmo assim, com o aviso
        em vermelho, e a senha da memória é esquecida se a pessoa cancelar."""
        p = self.conta.pacote
        if p is None:
            return self.conta.credenciais(self.amb) is not None
        if aviso is None and not self.conta.precisa_senha(self.amb):
            return True
        dlg = DialogoCredenciais(
            self.amb,
            p.conta,
            testar=lambda u, s: db.testar(self.amb, u, s),
            parent=self.iface.mainWindow(),
            conta_fixa=True,
            aviso=aviso,
        )
        if not dlg.exec_():
            if aviso is not None:
                self.conta.esquecer_senha(p.conta)
            return False
        _, senha = dlg.valores()
        self.conta.guardar_senha(p.conta, senha)
        db.esquecer()
        if self.ctx:
            self.ctx.esquecer_eu()
        self.sinc.marcar_rede(True)  # a senha acabou de ser testada no banco
        self.trabalhador.acordar(0)
        self._publicar_estado({"online": True})
        return True

    def usar_pacote(self, caminho_workspace: str, conta: str):
        """Passa a valer o pacote portátil: a conta dele e o workspace do arquivo `caminho_workspace` (na pasta do
        pacote), sem mexer na conta configurada na máquina. O workspace atual fecha com checkpoint do WAL; o grupo
        Feixe, se está no projeto, é remontado apontando para o novo; o painel e a barra ficam sabendo. Não pede senha
        (`credenciais_efetivas(pedir=True)` pede quando for preciso falar com o banco). Erro ao abrir (arquivo que não
        é workspace, de outro ambiente ou de outra conta): volta ao que valia e repassa o erro. Na thread principal."""
        ws = self._wse.usar_pacote(caminho_workspace, conta)
        self._workspace_trocou()
        return ws

    def largar_pacote(self):
        """Volta a valer a conta da máquina e o workspace dela em ~/.feixe (o do pacote fecha com checkpoint do WAL,
        e a pasta pode ser levada). Remonta o grupo Feixe e avisa como `usar_pacote`. Na thread principal."""
        if self.conta.pacote is None:
            return self._ws
        ws = self._wse.largar_pacote()
        self._workspace_trocou()
        return ws

    def _workspace_trocou(self):
        """Depois da troca de workspace (e de conta): esquece o que era da outra (conexões, identidade, cargas
        puladas), remonta o grupo Feixe que estiver no projeto com o caminho novo e avisa barra e painel."""
        db.esquecer()
        if self.ctx:
            self.ctx.esquecer_eu()
        self.puladas = {}
        self._passagem_atual = (None, None)
        self._cq = None
        self._remontar_grupo()
        self.sincronizacao = self.sinc.estado()
        self._atualizar_cq()
        self._mostrar_atividade()
        self._publicar_estado({"usuario": self.conta.conta(self.amb)})  # o painel relê status e identidade
        self.broker.publicar("sincronizacao", self.sincronizacao)
        for evento in ("carga", "lote", "cq"):
            self.broker.publicar(evento, {"workspace": True})
        self.trabalhador.acordar(0)

    def _remontar_grupo(self):
        """O grupo Feixe no projeto aponta para o workspace de antes: monta de novo os mesmos modos (sem trocar o modo
        ligado) e o Feedback do CQ, com o workspace efetivo. Sem grupo, ou sem workspace, nada."""
        if self.barra is None or self._ws is None:
            return
        if not QgsProject.instance().layerTreeRoot().findGroup(camadas.GRUPO):
            return
        if not self.servidor:
            self.iniciar_servidor()
        modos = camadas.modos_montados()
        try:
            if modos:
                rotas_camadas.montar(self.ctx, modos=modos, ligar=False)
            self._garantir_feedback()
        except Exception as e:  # noqa: BLE001
            motivo = e.mensagem if isinstance(e, ErroApi) else str(e)
            log.erro(f"remontar o grupo Feixe no workspace novo: {motivo}")
            self.iface.messageBar().pushMessage(
                "Feixe", f"Não foi possível remontar as camadas do Feixe: {motivo}", Qgis.Warning, 8
            )
            return
        camadas.marcar_versao(versao_plugin())
        if self.barra:
            self.barra.mostrar_modo(camadas.modo_atual())

    def sincronizar_agora(self):
        """Botão da barra: a thread de segundo plano sincroniza já; o resultado volta pelo sinal. Com um pacote
        portátil cuja senha falta, pede a senha (só com a CCAR respondendo: offline, nada pede senha)."""
        if self._sem_conta():
            self.pedir_credenciais()
            return
        if self.conta.precisa_senha(self.amb) and self.estado.get("online") and not self.pedir_senha_do_pacote():
            return
        if not self.servidor:
            self.iniciar_servidor()
        self.trabalhador.acordar(0)

    def _sincronizar_fundo(self):
        """Na thread do `Trabalhador`: sem conta configurada, nada a fazer."""
        base = self.base
        if base is not None:
            try:  # a base offline fala com o banco das camadas, não com o do Feixe: testa mesmo sem conta
                base.verificar_fundo()
            except Exception as e:  # noqa: BLE001
                log.erro(f"base offline: {e}")
        if self._sem_conta():
            return {"estado": "sem_conta"}
        if self.conta.precisa_senha(self.amb):
            return {"estado": "sem_senha"}  # pacote portátil: a senha é pedida na thread principal, não aqui
        if self.motivo_bloqueio():
            return {"estado": "bloqueado"}  # a outbox fica no GPKG; quem envia é a versão nova (D-163)
        r = self.sinc.sincronizar()
        if r["estado"] == "erro":
            log.erro(f"sincronizar: {r.get('mensagem')}")
        elif r["estado"] == "ok":
            self._ler_permissao_levar()
        return r

    # --- permissão de levar trabalho (base offline) -----------------------------------------------------------------
    def pode_levar(self) -> bool:
        """Se a barra mostra o Modo Offline: a permissão guardada da conta efetiva (ou a chave local da base offline,
        que a dispensa). Sem banco."""
        return permissao.pode_levar(self.amb.nome, self.conta_efetiva())

    def _ler_permissao_levar(self):
        """Na thread do `Trabalhador`, depois de uma sincronização que chegou à CCAR: relê a permissão do supervisor e a
        guarda no perfil do QGIS (pela thread principal), para a barra decidir sem banco."""
        conta = self.conta_efetiva()
        if self.base is None or not conta or recursos.levar_sem_permissao():
            return
        try:
            with db.transacao(self.amb, timeout_conexao=5) as ex:
                pode = permissao.ler(ex, conta)
        except Exception as e:  # noqa: BLE001 - fica a permissão guardada; a próxima sincronização tenta de novo
            log.erro(f"permissão de levar trabalho: {e}")
            return
        self.sinais.permissao_levar.emit(conta, pode)

    def _aplicar_permissao_levar(self, conta, pode):
        if permissao.guardar(self.amb.nome, conta, pode) and self.base is not None:
            self.base.mostrar()

    def conferir_permissao_levar(self):
        """Ao clicar em Modo Offline (thread principal): confere a permissão de novo no banco. None = pode levar;
        senão, a frase para a pessoa. Levar já exige a rede: sem o banco, não leva."""
        if recursos.levar_sem_permissao():
            return None
        cred = self.credenciais_efetivas()
        if cred is None:
            return 'Clique em "Conectar ao Feixe" e depois em "Modo Offline".'
        try:
            with db.transacao(self.amb, timeout_conexao=5) as ex:
                pode = permissao.ler(ex, cred[0])
        except Exception as e:  # noqa: BLE001
            log.erro(f"permissão de levar trabalho: {e}")
            return "Sem rede do IBGE: não dá para converter agora. Conecte-se e tente de novo."
        self._aplicar_permissao_levar(cred[0], pode)
        return None if pode else permissao.SEM_PERMISSAO

    def _sincronizacao_terminou(self, est):
        """Na thread que sincronizou: o painel fica sabendo pelo SSE e a barra pela thread principal. Se algo mudou
        (o push aplicou, o pull trouxe linhas), as telas recarregam pelos eventos de sempre."""
        self.broker.publicar("sincronizacao", est)
        if est.get("mudou"):
            self.broker.publicar("carga", {"sincronizacao": True})
            self.broker.publicar("lote", {"sincronizacao": True})
            self.broker.publicar("cq", {"sincronizacao": True})
        self.sinais.sincronizacao_mudou.emit(est)

    def _aplicar_sincronizacao(self, est):
        if not est.get("em_andamento"):
            self.verificar_atualizacao()  # com a sincronização, no máximo a cada INTERVALO_ATUALIZACAO
        self.sincronizacao = est
        if est.get("online") is not None:
            self.estado["online"] = est["online"]
        self._publicar_estado({})
        self._avisar_rede(est.get("online"))
        if est.get("mudou"):
            # O push levou e o pull trouxe: as camadas do workspace mostram o que veio da CCAR (outra pessoa, o
            # supervisor, a recusa que desfez o local) e as da supervisão, o que o push gravou lá.
            camadas.recarregar_cargas()
            self._atualizar_cq()
            self._trabalho_chegou()
        for aviso in est.get("avisos") or []:
            self.iface.messageBar().pushMessage("Feixe", aviso, Qgis.Warning, 10)
        if self.base is not None and not est.get("em_andamento"):
            try:  # pasta portátil com a base já devolvida: outbox vazia agora fecha o Devolver
                self.base.sincronizou(est)
            except Exception as e:  # noqa: BLE001
                log.erro(f"base offline: depois da sincronização: {e}")

    def _avisar_rede(self, online):
        """Na troca de online para offline e de volta, um aviso só, na barra de mensagens e no painel (sem repetir a
        cada minuto do QTimer nem a cada sincronização)."""
        if online is None:
            return
        aviso = aviso_de_rede(self._rede, online, self.sincronizacao.get("pendentes") or 0)
        self._rede = online
        if aviso is None:
            return
        self.iface.messageBar().pushMessage("Feixe", aviso, Qgis.Info if online else Qgis.Warning, 6 if online else 12)
        self.broker.publicar("rede", {"online": online, "texto": aviso})

    def verificar_rede(self):
        """Checagem barata (TCP) em thread própria; o resultado volta pela thread principal via sinal."""

        def rodar():
            ok = db.alcancavel(self.amb)
            detalhe = f"{self.amb.descricao_banco} {'responde' if ok else 'não responde'}"
            self.sinc.marcar_rede(ok)
            self.sinais.estado_mudou.emit({"online": ok, "detalhe": detalhe})
            self.sinais.sincronizacao_mudou.emit(self.sinc.estado())
            # O periódico: a cada minuto (e ao abrir o QGIS) a thread de segundo plano sincroniza. Offline, ela só
            # testa a rede e volta; as pendências esperam.
            self.trabalhador.acordar(0)

        threading.Thread(target=rodar, name="feixe-rede", daemon=True).start()

    def _publicar_estado(self, novo: dict):
        self.estado.update(novo)
        if self.barra:
            conta = self.conta.conta(self.amb)
            estado = "sem_conta" if conta is None else ("conectado" if self.estado["online"] else "fora")
            self.barra.mostrar_sincronizacao(self._texto_sincronizacao())
            pendentes = self.sincronizacao.get("pendentes") or 0
            self.barra.mostrar_estado(estado, conta or "", pendentes=pendentes)
        self.broker.publicar("estado", self.estado)

    def _texto_sincronizacao(self) -> str:
        est = self.sincronizacao or {}
        if est.get("em_andamento"):
            return "Sincronizando…"
        hora = hora_local(est.get("ultima_sincronizacao"))
        texto = f"Sincronizado às {hora}" if hora else "Ainda não sincronizado"
        if est.get("ultimo_estado") == "offline":
            texto += " · a última tentativa ficou sem a CCAR"
        elif est.get("ultimo_estado") == "erro":
            texto += f" · a última tentativa falhou: {est.get('mensagem')}"
        return texto

    def _aplicar_estado(self, novo: dict):
        self._publicar_estado(novo)
        self._avisar_rede(novo.get("online"))

    # --- atualização (D-163) ---------------------------------------------------------------------
    def _chave_manifesto(self) -> str:
        return f"feixe/atualizacao/{at.canal(versao_plugin())}"

    def motivo_bloqueio(self):
        """O texto do bloqueio quando a versão instalada está abaixo da mínima; None quando pode trabalhar."""
        return at.texto_aviso(self.atualizacao) if self.atualizacao.get("estado") == at.OBRIGATORIA else None

    def verificar_atualizacao(self, forcar: bool = False):
        """Lê o manifesto do canal no Pages, em thread própria; o resultado volta pela thread principal via sinal. Sem
        rede, nada muda: vale o último lido."""
        agora = time.monotonic()
        lida = self._atualizacao_lida_em
        if not forcar and lida is not None and agora - lida < INTERVALO_ATUALIZACAO:
            return
        self._atualizacao_lida_em = agora
        url = at.url_manifesto(homepage(), versao_plugin())

        def lido(texto):
            if at.ler_manifesto(texto) is not None:
                self.sinais.atualizacao_mudou.emit(texto)

        if self._leitura_atualizacao is not None and self._leitura_atualizacao.isRunning():
            return
        self._leitura_atualizacao = atualizar_ui.Leitura(url, lido)  # referência guardada até terminar
        self._leitura_atualizacao.start()

    def _aplicar_atualizacao(self, texto: str):
        QgsSettings().setValue(self._chave_manifesto(), texto)
        antes = self.atualizacao
        self.atualizacao = at.situacao(versao_plugin(), at.ler_manifesto(texto))
        self._mostrar_atualizacao()
        if self.atualizacao != antes:
            self.broker.publicar("atualizacao", self.atualizacao)
            if antes.get("estado") == at.OBRIGATORIA and not self.motivo_bloqueio():
                self.trabalhador.acordar(0)  # desbloqueou (mínima voltou atrás): a outbox segue

    def _mostrar_atualizacao(self):
        """Barra (botão Atualizar; tudo desabilitado na versão obrigatória) e um aviso na barra de mensagens, uma vez
        por versão."""
        sit = self.atualizacao
        if self.barra:
            self.barra.mostrar_atualizacao(sit.get("estado"), sit.get("mais_recente"))
        aviso = at.texto_aviso(sit)
        chave = (sit.get("estado"), sit.get("mais_recente"))
        if not aviso or chave == self._aviso_atualizacao:
            return
        self._aviso_atualizacao = chave
        obrigatoria = sit.get("estado") == at.OBRIGATORIA
        msg = self.iface.messageBar().createMessage("Feixe", aviso)
        bt = QPushButton("Atualizar agora")
        bt.clicked.connect(self.atualizar_plugin)
        msg.layout().addWidget(bt)
        self.iface.messageBar().pushWidget(msg, Qgis.Critical if obrigatoria else Qgis.Info, 0 if obrigatoria else 20)

    def atualizar_plugin(self):
        """Botão Atualizar (barra, aviso, painel): a atualização descarrega o Feixe antes de trocar a pasta, então roda
        depois de o sinal que pediu terminar, sem referência a este objeto (D-178)."""
        sit = self.atualizacao
        if not sit.get("mais_recente") or sit.get("estado") not in (at.DISPONIVEL, at.OBRIGATORIA):
            self.iface.messageBar().pushMessage("Feixe", "O Feixe já está na versão mais recente.", Qgis.Info, 5)
            return
        instalar = functools.partial(
            atualizar_ui.instalar,
            self.iface,
            sit.get("zip"),
            sit["mais_recente"],
            reabrir_painel=self.broker.conectados > 0,
        )
        QTimer.singleShot(0, instalar)

    # --- barra: próxima carga e concluir carga (B2) ---------------------------------------------
    def _pronto(self) -> bool:
        if self._sem_conta():
            self.pedir_credenciais()
            if self._sem_conta():
                return False
        if not self.servidor:
            self.iniciar_servidor()
        return True

    def _executar(self, fn, *args, falhou=None):
        """Roda uma ação da barra pelo mesmo caminho da API; recusa vira aviso na barra de mensagens (e um item em
        `falhou`, para quem precisa separar "deu errado" de "voltou nada")."""
        try:
            return fn(self.ctx, *args)
        except (ErroApi, ErroDados) as e:
            self.iface.messageBar().pushMessage("Feixe", e.mensagem, Qgis.Warning, 6)
        except Exception as e:  # noqa: BLE001
            log.erro(f"{getattr(fn, '__name__', fn)}: {e}")
            self.iface.messageBar().pushMessage("Feixe", f"Não deu certo: {e}", Qgis.Critical, 8)
        if falhou is not None:
            falhou.append(True)
        return None

    def _para_execucao(self) -> bool:
        """Garante as camadas e o modo executar: quem pede uma carga está executando."""
        if not self._pronto():
            return False
        if not camadas.tem_modo("execucao"):
            return self.montar_camadas("execucao") is not None  # monta só a Execução e liga (D-197)
        if camadas.modo_atual() != "execucao":
            self.trocar_modo("execucao")
        return True

    def _proxima(self, referencia, id_lote=None):
        """Próxima carga, deixando de fora as puladas. Se acabaram as não puladas da folha atual, as puladas dela
        voltam à rotação antes de passar para outra folha."""

        def excluir():
            # As amostras de CQ andam por "Próxima amostra", e a carga da folha na correção de inspeção, por
            # "Próxima ocorrência" (D5): nenhuma das duas por "Próxima carga".
            return [i for ids in self.puladas.values() for i in ids] + self._ler(lgrupos.fora_da_producao, [])

        # Só na atividade ativa (D-195); a folha pedida pela pessoa (ação da camada Meus lotes) vale como escolha.
        ativas = camadas.atividades_ativas() if id_lote is None else None
        le, lote = self._passagem_atual
        if id_lote is None and self.puladas.get(le):
            r = self._executar(rotas_cargas.proxima, referencia, excluir(), lote, ativas)
            if r is None or r["carga"] is not None:
                return r
            self.puladas.pop(le)
        return self._executar(rotas_cargas.proxima, referencia, excluir(), id_lote, ativas)

    def _sem_proxima(self):
        """Acabaram as cargas da atividade ativa e a troca automática não aconteceu (D-213): diz onde ainda há
        trabalho (fora do modo Executar) ou que acabou tudo, e a barra esmaece (D-207)."""
        a = camadas.ativa()
        if a is None:
            self.iface.messageBar().pushMessage("Feixe", "Você não tem carga pendente.", Qgis.Info, 5)
            return
        outras = [o for o in self._atividades() if o["chave"] != a["chave"]]
        self.iface.messageBar().pushMessage(
            "Feixe", regras.mensagem_fim_da_atividade(a["rotulo"], outras), Qgis.Info, 10
        )

    def proxima_carga(self):
        if not self._para_execucao():
            return
        r = self._proxima(camadas.carga_selecionada() or camadas.carga_atual())
        if r is not None and r["carga"] is None:
            self._fim_da_atividade()

    def concluir_carga(self):
        """Conclui a carga selecionada em Minhas cargas (escolha à mão) ou, sem seleção, a carga atual, e passa para a
        próxima, como no protótipo."""
        if not self._pronto():
            return
        id_carga = camadas.carga_selecionada() or camadas.carga_atual()
        if id_carga is None:
            self.iface.messageBar().pushMessage(
                "Feixe", "Nenhuma carga atual: use Próxima carga ou selecione uma em Minhas cargas.", Qgis.Info, 6
            )
            return
        r = self._executar(rotas_cargas.concluir, id_carga)
        if r is None:
            return
        for ids in self.puladas.values():
            if id_carga in ids:
                ids.remove(id_carga)
        p = r["progresso"]
        f = r.get("fila")
        if f:
            self.iface.messageBar().pushMessage(
                "Feixe",
                f"Lote {p['folha_revisao']} concluído. O próximo da sua fila é o {f['folha_revisao']} "
                f"({f['atribuidas']} cargas), já atribuído a você.",
                Qgis.Success,
                8,
            )
        else:
            self.iface.messageBar().pushMessage(
                "Feixe", f"Carga concluída · {p['folha_revisao']} · {p['concluidas']}/{p['total']}", Qgis.Success, 3
            )
        prox = self._proxima(id_carga)
        if prox is not None and prox["carga"] is None:
            camadas.definir_atual(None)  # a concluída não fica como atual: Concluir de novo não teria o que concluir
            if not f:
                self._fim_da_atividade()

    def desfazer_conclusao(self):
        """Desfazer conclusão (barra): a carga concluída selecionada em Minhas cargas ou, sem seleção, a última que
        concluí na atividade ativa e ainda dá para desfazer. Com as regras de sempre (D-94: até 24 horas, etapa
        aberta). Ela volta a pendente e vira a carga atual."""
        if not self._para_execucao():
            return
        falhou = []
        id_carga = camadas.carga_selecionada()
        if id_carga is not None:
            carga = self._executar(rotas_cargas.uma, int(id_carga), falhou=falhou)
            if falhou:
                return
            if carga is None or not carga["concluido"]:
                id_carga = None  # a seleção é de uma pendente: vale a última concluída
        if id_carga is None:
            id_carga = self._executar(rotas_cargas.ultima_desfazivel, camadas.atividades_ativas(), falhou=falhou)
            if falhou:
                return
        if id_carga is None:
            self.iface.messageBar().pushMessage(
                "Feixe",
                "Nada para desfazer: só dá para desfazer conclusões das últimas 24 horas, com a etapa ainda aberta.",
                Qgis.Info,
                6,
            )
            return
        r = self._executar(rotas_cargas.desfazer, int(id_carga))
        if r is None:
            return
        p = r["progresso"]
        self.iface.messageBar().pushMessage(
            "Feixe", f"Conclusão desfeita · {p['folha_revisao']} · {p['concluidas']}/{p['total']}", Qgis.Success, 4
        )
        self.focar_carga(r["carga"], p)

    def pular_carga(self, id_carga=None):
        """Deixa a carga para depois: ela volta no fim da fila da folha (ou quando o QGIS reabre). Só na memória."""
        if not self._para_execucao():
            return
        id_carga = id_carga or camadas.carga_selecionada() or camadas.carga_atual()
        if id_carga is None:
            self.iface.messageBar().pushMessage(
                "Feixe", "Nenhuma carga atual para pular: use Próxima carga.", Qgis.Info, 5
            )
            return
        falhou = []
        carga = self._executar(rotas_cargas.uma, int(id_carga), falhou=falhou)
        if falhou:
            return
        if carga is None or carga["concluido"]:
            self.iface.messageBar().pushMessage("Feixe", "Só dá para pular carga pendente.", Qgis.Info, 5)
            return
        fila = self.puladas.setdefault(carga["id_lote_etapa"], [])
        if carga["id"] not in fila:
            fila.append(carga["id"])
        self._passagem_atual = (carga["id_lote_etapa"], carga["id_lote"])
        r = self._proxima(carga["id"])
        if r is not None and r["carga"] is None:
            fila.remove(carga["id"])
            self.iface.messageBar().pushMessage(
                "Feixe",
                "Esta é a única carga pendente que você tem nesta atividade: não há para onde pular.",
                Qgis.Info,
                5,
            )
        elif r is not None:
            self.iface.messageBar().pushMessage(
                "Feixe", f"Carga pulada: volta depois das outras de {carga['folha_revisao']}.", Qgis.Info, 4
            )

    # --- ações das camadas (formulário, identificar, clique direito) ----------------------------------------------
    def trabalhar_em(self, id_carga):
        if self._para_execucao():
            self._executar(rotas_cargas.focar, int(id_carga))

    def proxima_na_folha(self, id_lote):
        if not self._para_execucao():
            return
        r = self._proxima(camadas.carga_atual(), int(id_lote))
        if r is not None and r["carga"] is None:
            self.iface.messageBar().pushMessage("Feixe", "Você não tem carga pendente neste lote.", Qgis.Info, 5)

    def abrir_folha(self, id_lote):
        """Abre o painel na gaveta da folha (ações de fluxo, histórico, atribuir)."""
        if not self._pronto():
            return
        QDesktopServices.openUrl(QUrl(f"{self.servidor.url_abertura}#/supervisao/folhas/{int(id_lote)}"))

    def focar_carga(self, carga, progresso):
        """Faz dela a carga atual (contorno magenta), o mapa vai até ela, na extensão dela (D-148), e pisca. Vindo do
        painel ("Continuar no QGIS", "Trabalhar nesta"), garante antes o grupo Feixe e o modo Executar (D-151)."""
        if self._ler(lq.amostra_da_carga, None, carga["id"]) is not None:
            # Uma carga de CQ (o painel pede "focar_carga" também para a amostra): vira a amostra atual. Pelo
            # workspace, e não pela camada: sem o grupo carregado, a camada ainda não existe.
            self.focar_amostra(carga, progresso)
            return
        self._para_execucao()
        self._ativar_da_atividade(carga.get("id_atividade"))
        camadas.definir_atual(carga["id"])
        self._passagem_atual = (carga.get("id_lote_etapa"), carga.get("id_lote"))
        self._enquadrar(carga, camadas.camada_com_carga(carga["id"]))
        self.mostrar_progresso(progresso, False)

    def _enquadrar(self, carga, camada):
        """Zoom na extensão da carga (ou da amostra), com uma folga de 10% em volta, e pisca (D-148; antes, no D-102,
        o mapa só centralizava, sem mudar a escala)."""
        canvas = self.iface.mapCanvas()
        destino = canvas.mapSettings().destinationCrs()
        ret = QgsRectangle(carga["xmin"], carga["ymin"], carga["xmax"], carga["ymax"])
        origem = QgsCoordinateReferenceSystem("EPSG:4674")
        if origem != destino:
            ret = QgsCoordinateTransform(origem, destino, QgsProject.instance()).transformBoundingBox(ret)
        ret.scale(1.1)
        canvas.setExtent(ret)
        canvas.refresh()
        if camada is not None:
            f = next(camada.getFeatures(f'"id" = {int(carga["id"])}'), None)
            if f is not None:
                canvas.flashFeatureIds(camada, [f.id()])

    # --- atividade ativa (D-195) ---------------------------------------------------------------------------------
    # Na Execução, um subgrupo ligado por vez: Próxima carga, Pular e Concluir andam só nele, e o botão de texto da
    # barra diz qual é, com o lote e o andamento. Troca pelo seletor da barra, pelo atalho ou ligando outro subgrupo.
    def _atividades(self):
        """Os subgrupos da Execução com o que falta em cada um, do workspace."""
        falta = self._ler(lgrupos.pendentes_por_atividade, {}) or {}
        subs = camadas.subgrupos_execucao()
        return [dict(s, pendentes=lgrupos.somar_pendentes(falta, s["atividades"])) for s in subs]

    def _elementos(self):
        """Os elementos do CQ na árvore com as amostras por avaliar de cada um (D-196)."""
        falta = self._ler(lgrupos.pendentes_por_atividade, {}) or {}
        return [
            dict(e, pendentes={"amostras": (falta.get(e["id_atividade"]) or {}).get("amostras", 0)})
            for e in camadas.elementos_cq()
        ]

    def _mostrar_atividade(self):
        """O botão de texto da barra: a atividade ativa no modo Executar, o elemento ativo no modo Avaliar."""
        if not self.barra:
            return
        if camadas.modo_atual() == "cq":
            self.barra.habilitar_execucao()  # no modo Avaliar o botão é o do elemento; as de carga estão escondidas
            e = camadas.ativa_cq()
            if e is None:
                self.barra.mostrar_atividade(None)
                return
            progresso = self._progresso_cq.get(e["id_atividade"])
            pendentes = None
            if progresso is None:
                pendentes = next((x["pendentes"] for x in self._elementos() if x["chave"] == e["chave"]), None)
            texto = regras.texto_atividade(e["rotulo"], progresso, pendentes)
            self.barra.mostrar_atividade(e["rotulo"], texto, cq=True)
            return
        falta = self._ler(lgrupos.pendentes_por_atividade, {}) or {}
        subs = [
            dict(s, pendentes=lgrupos.somar_pendentes(falta, s["atividades"])) for s in camadas.subgrupos_execucao()
        ]
        a = next((s for s in subs if s["chave"] == camadas.chave_ativa()), None)
        self._habilitar_execucao(a, subs, falta)
        if a is None:
            self.barra.mostrar_atividade(None)
            return
        progresso = self._progresso_ativa.get(a["chave"])
        pendentes = None if progresso is not None else a["pendentes"]
        self.barra.mostrar_atividade(a["rotulo"], regras.texto_atividade(a["rotulo"], progresso, pendentes))

    def _habilitar_execucao(self, a, subs, falta):
        """Terminou o trabalho (D-207): a barra esmaece Próxima, Pular e Concluir sem carga pendente na atividade
        ativa, e o botão da atividade sem nada pendente em nenhuma. Pelo workspace: vale offline, e religa na mesma
        releitura em que a carga chega (concluir, desfazer, sincronização, troca de atividade)."""
        no_ws = sum((f or {}).get("cargas", 0) for f in falta.values())
        h = regras.execucao_habilitada(a, subs, no_ws)
        fim = ""
        if a is not None and not h["cargas"]:
            fim = regras.mensagem_fim_da_atividade(a["rotulo"], [s for s in subs if s is not a])
        self.barra.habilitar_execucao(h["cargas"], h["atividade"], fim)

    def _listar_atividades(self):
        if camadas.modo_atual() == "cq":
            ativo = camadas.elemento_ativo()
            itens = [{"chave": e["chave"], "texto": regras.item_atividade(e["rotulo"], e["pendentes"]),
                      "ativa": e["id_atividade"] == ativo} for e in self._elementos()]  # fmt: skip
        else:
            ativa = camadas.chave_ativa()
            itens = [{"chave": s["chave"], "texto": regras.item_atividade(s["rotulo"], s["pendentes"]),
                      "ativa": s["chave"] == ativa} for s in self._atividades()]  # fmt: skip
        self.barra.preencher_atividades(itens)

    def abrir_seletor_atividade(self):
        """Atalho e menu Complementos: no modo Avaliar, os elementos; senão garante as camadas e o modo Executar. Abre o
        seletor na barra."""
        if camadas.modo_atual() != "cq" and not self._para_execucao():
            return
        self._mostrar_barra_cq()
        self.barra.abrir_seletor()

    def escolher_atividade(self, chave):
        """O seletor da barra: a atividade (ou, no CQ, o elemento: chave `e-<id>`) passa a ser a ativa."""
        if chave.startswith("e-"):
            if not self._para_cq():
                return
            antes = camadas.elemento_ativo()
            camadas.ativar_elemento(int(chave[2:]))
            if camadas.elemento_ativo() != antes:
                self._elemento_mudou()
            elif int(chave[2:]) != antes and camadas.cq_em_edicao():
                self.iface.messageBar().pushMessage(
                    "Feixe", "Salve ou descarte a edição das ocorrências antes de trocar de elemento.", Qgis.Info, 6
                )
            self._mostrar_barra_cq()
            return
        if not self._para_execucao():
            return
        antes = camadas.chave_ativa()
        camadas.ativar(chave)
        if camadas.chave_ativa() != antes:
            self._ativa_mudou()
        self._mostrar_barra_cq()

    def _elemento_mudou(self):
        """Outro elemento no CQ (D-196): a amostra atual de outro elemento deixa de ser a atual (Conforme sem seleção
        não pode avaliar uma amostra que não está à vista), e a barra diz o que fazer."""
        e = camadas.ativa_cq()
        if e is None:
            return
        atual = camadas.amostra_atual()
        carga = self._ler(lc.uma, None, atual) if atual is not None else None
        if carga is not None and carga.get("id_atividade") != e["id_atividade"]:
            camadas.definir_amostra_atual(None)
        n = next((x["pendentes"] for x in self._elementos() if x["chave"] == e["chave"]), None)
        self.iface.messageBar().pushMessage(
            "Feixe", f"Elemento: {e['rotulo']} ({regras.texto_pendentes(n)}). Use Próxima amostra para começar.",
            Qgis.Info, 6,
        )  # fmt: skip

    def _ativa_mudou(self, avisar=True):
        """Outra atividade: a carga atual de outra atividade deixa de ser a atual (Concluir sem seleção não pode
        concluir uma carga que não está à vista), e a barra diz o que fazer (sem `avisar`, quem chama já disse)."""
        a = camadas.ativa()
        if a is None:
            return
        atual = camadas.carga_atual()
        carga = self._ler(lc.uma, None, atual) if atual is not None else None
        if carga is not None and carga.get("id_atividade") not in a["atividades"]:
            camadas.definir_atual(None)
            self._passagem_atual = (None, None)
        if not avisar:
            return
        falta = self._ler(lgrupos.pendentes_por_atividade, {}) or {}
        p = lgrupos.somar_pendentes(falta, a["atividades"])
        proximo = "Próxima ocorrência" if a["correcao"] and not p["cargas"] else "Próxima carga"
        self.iface.messageBar().pushMessage(
            "Feixe", f"Atividade: {a['rotulo']} ({regras.texto_pendentes(p)}). Use {proximo} para começar.",
            Qgis.Info, 6,
        )  # fmt: skip

    def _ativar_da_atividade(self, id_atividade):
        """A carga (ou a ocorrência) que vira a atual leva a atividade dela junto: o subgrupo dela fica o ativo. Uma
        atividade que chegou depois da montagem (a fila passou um lote de outra atividade) remonta as camadas."""
        if id_atividade is None or not camadas.subgrupos_execucao():
            return
        chave = camadas.chave_da_atividade(id_atividade)
        if chave is None and self.montar_camadas("execucao") is not None:
            chave = camadas.chave_da_atividade(id_atividade)
        if chave is not None and chave != camadas.chave_ativa():
            camadas.ativar(chave)
            self._mostrar_atividade()

    # --- troca de atividade quando o trabalho acaba (D-213) --------------------------------------------------------
    # Acabou a atividade ativa e há trabalho em outra: o Feixe leva a pessoa para a outra, com um aviso que para o
    # trabalho e diz para onde ela vai (só a barra mudando, ela podia seguir nas camadas da antiga). Só no modo
    # Executar: no Avaliar a troca espera a volta ao Executar. Sem trabalho em nenhuma, a barra esmaece (D-207).
    def _fim_da_atividade(self):
        """Concluir ou Próxima carga sem carga pendente na atividade ativa."""
        if not self._redirecionar():
            self._sem_proxima()

    def _redirecionar(self) -> bool:
        """Se a atividade ativa não tem mais nada pendente e outra tem, avisa e vai para a outra: liga o subgrupo dela e
        leva o mapa à primeira carga (ou ocorrência, na correção de inspeção). Devolve se trocou."""
        if self._redirecionando or not self.barra or camadas.modo_atual() != "execucao":
            return False
        subs = self._atividades()
        ativa = next((s for s in subs if s["chave"] == camadas.chave_ativa()), None)
        para = regras.atividade_para_redirecionar(ativa, subs)
        if para is None:
            return False
        self._redirecionando = True
        try:
            self.avisar_troca(regras.texto_troca_de_atividade(ativa["rotulo"] if ativa else None, para))
        finally:
            self._redirecionando = False
        if camadas.chave_ativa() != para["chave"]:
            camadas.ativar(para["chave"])
            self._ativa_mudou(avisar=False)
        if para["correcao"] and not para["pendentes"]["cargas"]:
            self.proxima_ocorrencia()
        else:
            self._proxima(None)
        self._mostrar_atividade()
        return True

    def _trabalho_chegou(self):
        """A sincronização mudou o workspace. Carga numa atividade sem subgrupo na Execução: monta a Execução de novo,
        sem trocar o modo, para ela aparecer no seletor; e quem já tinha terminado a atividade ativa vai para a que
        tem trabalho, com o aviso (D-213)."""
        if self._ws is None or not camadas.tem_modo("execucao"):
            return
        grupos = self._ler(lgrupos.execucao, None)
        montadas = [s["chave"] for s in camadas.subgrupos_execucao()]
        if grupos and regras.ha_atividade_nova(montadas, grupos) and not camadas.execucao_em_edicao():
            try:
                r = self._montar_no_qgis(self.ctx.eu(), [], None, grupos, self._ws.caminho, ["execucao"], ligar=False)
                self.broker.publicar("qgis", {"acao": "camadas", **r, "avisos": []})
            except Exception as e:  # noqa: BLE001 - sem a remontagem, a atividade nova aparece na próxima montagem
                log.erro(f"montar a atividade nova: {e}")
        self._redirecionar()
        self._mostrar_atividade()

    def _lotes_da_correcao_ativa(self):
        """Com uma correção de inspeção como atividade ativa, as folhas dela (Próxima ocorrência fica nelas); senão
        None (vale entre todas, e a ocorrência escolhida ativa a correção dela)."""
        a = camadas.ativa()
        if a is None or not a["correcao"]:
            return None
        return self._ler(lgrupos.lotes_da_correcao, [], a["atividades"]) or []

    def cargas_mudaram(self, progresso, so_workspace=False):
        """Uma rota mudou cargas: na execução (`so_workspace`), as camadas do workspace mostram já, online ou offline;
        na supervisão (na CCAR), todas releem."""
        camadas.recarregar_cargas(so_workspace)
        self.mostrar_progresso(progresso)
        self._atualizar_cq()
        if self.base is not None:
            self.base.cargas_mudaram()  # o contador de cargas concluídas do Modo Offline

    # --- CQ: amostras, ocorrências e ciência (D3c) ----------------------------------------------------------------
    # Tudo pelo workspace (D-140), com as funções de `core/dados/local/cq.py` e as rotas de `server/rotas/cq.py`: a
    # barra e as ações das camadas fazem o mesmo que o painel. Cada escrita relê só as camadas do workspace e acorda a
    # sincronização. Na thread principal (a barra, as ações e o `ctx.qgis` chegam todos por ela).
    def _ler(self, fn, padrao=None, *args):
        """Leitura do workspace já aberto (sem abrir nada nem ir à CCAR: serve à barra, a qualquer momento)."""
        if self._ws is None:
            return padrao
        try:
            with self._ws.leitura() as ex:
                return fn(ex, *args)
        except Exception as e:  # noqa: BLE001 - o workspace ainda não preparado não impede a barra
            log.erro(f"{getattr(fn, '__name__', fn)}: {e}")
            return padrao

    def _atualizar_cq(self):
        """A barra mostra as ações do CQ só para quem tem o que fazer; ocorrências para ciência que chegaram (pela
        sincronização) ganham a camada, ligada, e um aviso que diz o que fazer."""
        est = self._ler(lgrupos.estado_cq, {}) or {}
        antes, self._cq = self._cq, est
        self._mostrar_barra_cq()
        if est.get("correcao") and antes is not None and not antes.get("correcao"):
            self.iface.messageBar().pushMessage(
                "Feixe",
                f"Chegou um lote para a correção de inspeção ({est.get('correcao_pendentes') or 0} ocorrências por "
                "tratar). Use Próxima ocorrência na barra do Feixe.",
                Qgis.Info,
                10,
            )
        n = est.get("ciencia") or 0
        if not n:
            return
        chegou = antes is not None and n > (antes.get("ciencia") or 0)
        # Chegou ocorrência, ou o grupo Feixe está no projeto sem o Feedback do CQ (montado antes de haver ocorrência).
        sem_grupo = camadas.camada_ciencia() is None and QgsProject.instance().layerTreeRoot().findGroup(camadas.GRUPO)
        if chegou or sem_grupo:
            self._garantir_feedback()
        if chegou:
            self.iface.messageBar().pushMessage(
                "Feixe",
                f"{'Chegou 1 ocorrência' if n == 1 else f'Há {n} ocorrências'} do CQ numa carga sua, no grupo "
                "Feedback do CQ. Leia no mapa e marque Ciente (barra do Feixe).",
                Qgis.Info,
                10,
            )

    def _garantir_feedback(self):
        """O grupo Feedback do CQ (D-208), fora dos modos: chegaram ocorrências para a minha ciência (pela
        sincronização) ou a pessoa pediu Ciente sem o grupo. Remonta só ele; a camada base vem da CCAR se ela responde
        (sem ela, só as ocorrências, com aviso)."""
        if self._ws is None:
            return None
        base, avisos = (None, [])
        if self.estado.get("online") and self.ctx is not None:
            try:
                base, avisos = rotas_camadas.base_feedback(self.ctx)
            except Exception as e:  # noqa: BLE001 - a base é extra: as ocorrências vêm mesmo assim
                log.erro(f"camadas base do feedback: {e}")
        try:
            r = camadas.montar_feedback(self._ws.caminho, self.amb, self.authcfg_efetivo(), base)
        except Exception as e:  # noqa: BLE001
            log.erro(f"feedback do CQ: {e}")
            return None
        for aviso in avisos + [f"Feedback do CQ: {e}" for e in r.get("erros") or []]:
            self.iface.messageBar().pushMessage("Feixe", aviso, Qgis.Warning, 8)
        return r

    @staticmethod
    def _sinais_da_barra():
        projeto = QgsProject.instance()
        raiz = projeto.layerTreeRoot()
        return [raiz.visibilityChanged, raiz.addedChildren, raiz.removedChildren, projeto.cleared,
                projeto.readProject, projeto.layersRemoved]  # fmt: skip

    def _mostrar_barra_cq_depois(self, *_):
        """Depois que a árvore termina de mudar (a remoção de um grupo emite vários sinais seguidos)."""
        QTimer.singleShot(0, self._mostrar_barra_cq)

    def _mostrar_barra_cq(self, *_):
        """As ações do avaliador aparecem só com o grupo Controle de qualidade ligado (modo Avaliar, D-148): ao trocar
        o modo pela barra e também ao ligar ou desligar o grupo à mão na árvore de camadas."""
        if self.barra:
            if camadas.acompanhar_ativa() == "execucao":
                self._ativa_mudou()  # ligou outro subgrupo da Execução na árvore: é a atividade ativa agora
            self._acompanhar_supervisao()
            camadas.renovar_desatualizadas()  # o que ficou à vista e deixou de reler enquanto estava escondido
            self._mostrar_atividade()
            modo = camadas.modo_atual()
            self.barra.mostrar_cq(self._cq or {}, modo)
            self.barra.mostrar_modo(modo)

    def _acompanhar_supervisao(self):
        """Ligou outro subgrupo da Supervisão na árvore: ele fica o único ligado e, se estava vazio, ganha as camadas
        da CCAR agora (D-197). Sem a CCAR, fica vazio, com o aviso."""
        try:
            rotulo = camadas.acompanhar_supervisao(self.amb, self.authcfg_efetivo())
        except Exception as e:  # noqa: BLE001 - CCAR fora ou credencial: o subgrupo fica vazio, com o aviso
            log.erro(f"supervisão: {e}")
            self.iface.messageBar().pushMessage(
                "Feixe", f"Não foi possível carregar a atividade da supervisão: {e}", Qgis.Warning, 8
            )
            return
        if rotulo:
            self.iface.messageBar().pushMessage("Feixe", f"Supervisão: {rotulo}.", Qgis.Info, 4)

    def _para_cq(self) -> bool:
        """Garante as camadas e o modo avaliar para quem avalia; sem amostras, diz e não segue."""
        if not self._pronto():
            return False
        if not camadas.tem_modo("cq") and self.montar_camadas("cq", avisar_sem_modo=False) is None:
            return False
        if not camadas.camadas_amostras():
            self.iface.messageBar().pushMessage(
                "Feixe", "Você não tem amostras de CQ em passagens abertas.", Qgis.Info, 5
            )
            return False
        if camadas.modo_atual() != "cq":
            self.trocar_modo("cq")
        return True

    @staticmethod
    def _proxima_amostra(ctx, referencia, atividades=None):
        ctx.exigir_pronto()
        with ctx.leitura() as ex:
            r = lq.proxima(ex, referencia, atividades)
            progresso = lc.progresso(ex, r["carga"]["id_lote_etapa"]) if r else None
        if r:
            ctx.qgis("focar_amostra", r["carga"], progresso)
        return {"carga": r["carga"] if r else None, "amostra": r["amostra"] if r else None, "progresso": progresso}

    def proxima_amostra(self):
        if not self._para_cq():
            return None
        ref = camadas.amostra_selecionada() or camadas.amostra_atual()
        r = self._executar(self._proxima_amostra, ref, camadas.atividades_cq_ativas())
        if r is not None and r["carga"] is None:
            fim = self._fim_do_elemento("Nenhuma amostra pendente aqui.")
            self.iface.messageBar().pushMessage("Feixe", fim, Qgis.Info, 8)
        return r

    def _fim_do_elemento(self, texto):
        """Sem amostra por avaliar no elemento ativo: diz em que elementos ainda há, sem trocar sozinho (D-196); sem
        nenhum, o que vem depois (com o supervisor)."""
        e = camadas.ativa_cq()
        outros = [dict(x, pendentes=dict(x["pendentes"], total=x["pendentes"]["amostras"])) for x in self._elementos()
                  if e is None or x["chave"] != e["chave"]]  # fmt: skip
        if e is None or not any(o["pendentes"]["total"] for o in outros):
            return f"{texto} {regras.FIM_DAS_AMOSTRAS}"
        return f"{texto} {regras.mensagem_fim_da_atividade(e['rotulo'], outros, amostras=True)}"

    def _guardar_progresso_cq(self, carga):
        """O andamento do elemento da amostra na folha dela, para o botão do elemento ativo (D-196)."""
        ida, le = carga.get("id_atividade"), carga.get("id_lote_etapa")
        if ida is None or le is None:
            return
        p = self._ler(lq.progresso_elemento, None, le, ida)
        if p is not None:
            self._progresso_cq[ida] = dict(p, amostras=True)
        self._mostrar_atividade()

    def focar_amostra(self, carga, progresso):
        """Faz dela a amostra atual (contorno magenta em Amostras, com o elemento no rótulo), zoom nela e pisca. Vindo
        do painel, garante antes o grupo Feixe e o modo Avaliar (D-151)."""
        self._para_cq()
        camadas.definir_amostra_atual(carga["id"])
        if carga.get("id_atividade") is not None:
            # A amostra leva o elemento dela junto (D-196): antes de procurar a camada, que só mostra o ativo (D-197).
            camadas.ativar_elemento(carga["id_atividade"])
        camada = camadas.camada_com_amostra(carga["id"])
        self._enquadrar(carga, camada)
        self.mostrar_progresso(progresso, True)
        self._guardar_progresso_cq(carga)

    def trabalhar_na_amostra(self, id_carga):
        """Ação da camada Amostras: esta vira a amostra atual."""
        if not self._para_cq():
            return
        r = self._executar(rotas_cargas.uma, int(id_carga))
        if r is not None:
            progresso = self._ler(lc.progresso, None, r["id_lote_etapa"])
            self.focar_amostra(r, progresso)

    @staticmethod
    def _avaliar(ctx, id_carga, status, observacao):
        with ctx.leitura() as ex:
            a = lq.amostra_da_carga(ex, id_carga)
        if a is None:
            raise ErroDados("esta carga não é uma amostra de CQ", 404)
        return rotas_cq.avaliar(ctx, a["id"], status, observacao, camadas.atividades_cq_ativas())

    def avaliar_amostra(self, id_carga=None, status=1, observacao=lq._NADA):
        """Conforme e Não conforme (barra e ação da camada): avalia a amostra atual, ou a selecionada, ou a da ação, e
        já vai para a próxima (D-136); na última, diz que acabou e o que vem depois."""
        if not self._para_cq():
            return None
        id_carga = id_carga or camadas.amostra_selecionada() or camadas.amostra_atual()
        if id_carga is None:
            self.iface.messageBar().pushMessage(
                "Feixe", "Nenhuma amostra atual: use Próxima amostra ou selecione uma em Amostras.", Qgis.Info, 6
            )
            return None
        r = self._executar(self._avaliar, int(id_carga), int(status), observacao)
        if r is None:
            return None
        msg = regras.mensagem_avaliada(r)
        prox = r.get("proxima")
        if not prox and msg.endswith(regras.FIM_DAS_AMOSTRAS):
            # Acabou o elemento ativo, não necessariamente as amostras: diz onde ainda há (D-196).
            msg = self._fim_do_elemento(msg[: -len(regras.FIM_DAS_AMOSTRAS)].rstrip())
        self.iface.messageBar().pushMessage("Feixe", msg, Qgis.Success, 6)
        if r.get("carga"):
            self._guardar_progresso_cq(r["carga"])
        if prox and prox.get("carga"):
            self.focar_amostra(prox["carga"], self._ler(lc.progresso, None, prox["carga"]["id_lote_etapa"]))
        else:
            camadas.definir_amostra_atual(None)
            self.mostrar_progresso(r.get("progresso"), True)
        return r

    def nao_conforme(self, id_carga=None):
        """Não conforme com uma observação curta opcional (diálogo mínimo; cancelar não avalia)."""
        if not self._para_cq():
            return None
        id_carga = id_carga or camadas.amostra_selecionada() or camadas.amostra_atual()
        atual = self._ler(lq.amostra_da_carga, None, int(id_carga)) if id_carga else None
        obs = self.pedir_observacao((atual or {}).get("observacao") or "")
        if obs is None:
            return None
        return self.avaliar_amostra(id_carga, 0, obs)

    def ligar_ferramenta_ocorrencia(self):
        """Barra: liga (ou desliga, se já ligada) a ferramenta de ponto para registrar ocorrências."""
        canvas = self.iface.mapCanvas()
        if self.ferramenta_ponto is not None and canvas.mapTool() is self.ferramenta_ponto:
            self.iface.actionPan().trigger()
            return
        if not self._para_cq():
            if self.barra:
                self.barra.acao_ocorrencia.setChecked(False)
            return
        if self.ferramenta_ponto is None:
            self.ferramenta_ponto = FerramentaPonto(
                canvas, self.ocorrencia_no_ponto, lambda: self.iface.actionPan().trigger()
            )
            if self.barra:
                self.ferramenta_ponto.setAction(self.barra.acao_ocorrencia)
        canvas.setMapTool(self.ferramenta_ponto)
        self.iface.messageBar().pushMessage(
            "Feixe",
            "Clique dentro da amostra para registrar a ocorrência no ponto. Arrastar move o mapa; Esc desliga.",
            Qgis.Info,
            6,
        )

    def ocorrencia_no_ponto(self, x, y):
        """Clique da ferramenta (SIRGAS 2000 geográfico): o ponto vai na amostra atual, se cai nela, ou na amostra sob
        o clique; fora de todas as minhas, recusa com o motivo. A anotação vem de um diálogo mínimo."""
        id_carga = camadas.amostra_no_ponto(x, y)
        if id_carga is None:
            self.iface.messageBar().pushMessage("Feixe", regras.FORA_DAS_AMOSTRAS, Qgis.Warning, 8)
            return None
        a = self._ler(lq.amostra_da_carga, None, id_carga) or {}
        elementos = self._ler(lq.elementos_da_passagem, [], a["id_lote_etapa"]) if a.get("id_lote_etapa") else []
        escolha = self.pedir_anotacao(a.get("elemento") or "", a.get("folha_revisao") or "", elementos)
        if escolha is None:
            return None
        elemento, anotacao = escolha
        r = self._executar(rotas_cq.registrar_ocorrencia, x, y, id_carga, anotacao or None, elemento or None)
        if r is None:
            return None
        camadas.definir_amostra_atual(id_carga)
        self.iface.messageBar().pushMessage("Feixe", regras.mensagem_ocorrencia(r), Qgis.Success, 6)
        return r

    @staticmethod
    def _ciente(ctx, uuid):
        return rotas_cq.ciente(ctx, uuid)

    def ciente(self, uuid=None):
        """Ciente (barra e ação da camada) na ocorrência selecionada em Ocorrências para ciência. Sem seleção, não dá
        ciência às cegas: seleciona e mostra a primeira, para a pessoa ler e confirmar."""
        if not self._pronto():
            return None
        if not recursos.ciencia():  # desligada (D-218): o atalho e a ação da camada não fazem nada
            self.iface.messageBar().pushMessage("Feixe", "A ciência de erros está desligada.", Qgis.Info, 5)
            return None
        uuid = uuid or camadas.ocorrencia_selecionada("ocorrencias_ciencia")
        if uuid is None:
            if camadas.camada_ciencia() is None:
                self._garantir_feedback()  # Ciente sem o grupo Feedback do CQ no projeto: ele vem agora
            camada = camadas.camada_ciencia()
            f = next(camada.getFeatures(), None) if camada is not None else None
            if f is None:
                self.iface.messageBar().pushMessage(
                    "Feixe", "Nenhuma ocorrência esperando a sua ciência.", Qgis.Info, 5
                )
                return None
            camada.selectByIds([f.id()])
            p = f.geometry().asPoint()
            self._enquadrar({"id": f["id"] or 0, "xmin": p.x(), "ymin": p.y(), "xmax": p.x(), "ymax": p.y()}, None)
            self.iface.mapCanvas().flashFeatureIds(camada, [f.id()])
            anotacao = f["anotacao"] if f["anotacao"] not in (None, "") else "(sem anotação)"
            self.iface.messageBar().pushMessage(
                "Feixe",
                f"Ocorrência de {f['elemento']}: {anotacao}. Leia no mapa e clique Ciente de novo para registrar.",
                Qgis.Info,
                10,
            )
            return None
        r = self._executar(self._ciente, str(uuid))
        if r is None:
            return None
        restantes = (self._cq or {}).get("ciencia") or 0
        if not camadas.camadas_do_papel("ocorrencias_cientes"):
            self._garantir_feedback()  # a primeira ciência: a camada Com ciência só nasce com alguma
        self.iface.messageBar().pushMessage(
            "Feixe", regras.mensagem_ciente(r["ocorrencia"], restantes), Qgis.Success, 6
        )
        return r

    # --- correção de inspeção (D5) --------------------------------------------------------------------------------
    # Pelo workspace, como o CQ (D-140): quem está com a folha na correção varre as ocorrências da folha (todas as
    # revisões) e marca cada uma como tratada; a carga da folha conclui com a última e a folha vai para o supervisor.
    def _para_correcao(self) -> bool:
        """Garante as camadas da correção e o modo executar; sem folha na correção, diz e não segue."""
        if not self._pronto():
            return False
        papeis = ("correcao_pendentes", "correcao_tratadas")
        precisa = not camadas.camadas_do_papel(*papeis) and (self._cq or {}).get("correcao")
        if precisa and self.montar_camadas("execucao") is None:
            return False
        if camadas.modo_atual() not in (None, "execucao"):
            self.trocar_modo("execucao")
        if not (self._ler(lgrupos.estado_cq, {}) or {}).get("correcao"):
            self.iface.messageBar().pushMessage(
                "Feixe", "Você não está com nenhum lote na correção de inspeção.", Qgis.Info, 5
            )
            return False
        return True

    def proxima_ocorrencia(self):
        if not self._para_correcao():
            return None
        ref = camadas.ocorrencia_selecionada("correcao_pendentes") or camadas.ocorrencia_atual()
        r = self._executar(rotas_cq.proxima_ocorrencia, ref, None, self._lotes_da_correcao_ativa())
        if r is not None and r["ocorrencia"] is None:
            self.iface.messageBar().pushMessage(
                "Feixe", f"Nenhuma ocorrência por tratar. {regras.FIM_DA_CORRECAO}", Qgis.Info, 8
            )
        return r

    def focar_ocorrencia(self, o, progresso, avisar=True):
        """Faz dela a ocorrência atual (pino maior em Ocorrências pendentes), sem mudar a escala, pisca e diz o que
        corrigir ali. Vindo do painel, garante antes o grupo Feixe e o modo Executar (D-151)."""
        self._para_correcao()
        self._ativar_da_atividade(self._ler(lgrupos.atividade_da_correcao, None, o["id_lote"]))
        camadas.definir_ocorrencia_atual(o["uuid"])
        x, y = o["x"], o["y"]
        self._enquadrar({"id": 0, "xmin": x, "ymin": y, "xmax": x, "ymax": y}, None)
        camada = camadas.camada_com_ocorrencia(o["uuid"])
        if camada is not None:
            f = next(camada.getFeatures(f"\"uuid\" = '{o['uuid']}'"), None)
            if f is not None:
                self.iface.mapCanvas().flashFeatureIds(camada, [f.id()])
        self.mostrar_progresso(progresso, False)
        if avisar:
            self.iface.messageBar().pushMessage("Feixe", regras.mensagem_ocorrencia_atual(o, progresso), Qgis.Info, 8)

    def trabalhar_na_ocorrencia(self, uuid):
        """Ação da camada Ocorrências pendentes: esta vira a ocorrência atual."""
        if not self._para_correcao():
            return
        with contextlib.suppress(Exception):
            o = self._ler(lq.ocorrencia, None, str(uuid))
            if o is not None:
                self.focar_ocorrencia(o, self._ler(lq.progresso_correcao, None, o["id_lote"]))

    def tratar(self, uuid=None, tratado=True):
        """Tratada (barra e ação da camada) na ocorrência atual ou na selecionada; Desfazer tratada (ação da camada
        Ocorrências tratadas). Marcar já leva à próxima (D-136); a última diz que a folha terminou e quem decide."""
        if not self._para_correcao():
            return None
        uuid = uuid or camadas.ocorrencia_selecionada("correcao_pendentes") or camadas.ocorrencia_atual()
        if uuid is None:
            self.iface.messageBar().pushMessage(
                "Feixe", "Nenhuma ocorrência atual: use Próxima ocorrência ou selecione uma em Ocorrências pendentes.",
                Qgis.Info, 6,
            )  # fmt: skip
            return None
        r = self._executar(rotas_cq.tratar, str(uuid), bool(tratado))
        if r is None:
            return None
        self.iface.messageBar().pushMessage("Feixe", regras.mensagem_tratada(r), Qgis.Success, 8)
        prox = r.get("proxima")
        lotes = self._lotes_da_correcao_ativa()
        if prox and lotes is not None and prox["id_lote"] not in lotes:
            prox = None  # a próxima é de outra correção: fica na atividade ativa (D-195)
        if tratado and prox:
            self.focar_ocorrencia(prox, self._ler(lq.progresso_correcao, None, prox["id_lote"]), False)
        else:
            if tratado:
                camadas.definir_ocorrencia_atual(None)
            self.mostrar_progresso(r.get("progresso"), False)
        return r

    # --- edição pela tabela de atributos e pelo formulário (C4) ---------------------------------------------------
    def _ligar_edicao(self, novas):
        for camada in novas:
            if not camadas.editavel_pelo_feixe(camada) or camada.id() in self._edicao:
                continue
            ligada = lambda *_, c=camada: self._antes_de_gravar(c)  # noqa: E731 - com ou sem o stopEditing do sinal
            # Fora da edição a camada volta a acompanhar o workspace (em edição, as recargas passam por ela).
            parou = lambda: QTimer.singleShot(0, lambda: camadas.recarregar_cargas(so_workspace=True))  # noqa: E731
            camada.beforeCommitChanges.connect(ligada)
            camada.editingStopped.connect(parou)
            id_camada = camada.id()
            camada.willBeDeleted.connect(lambda i=id_camada: self._edicao.pop(i, None))
            self._edicao[id_camada] = (camada, ligada, parou)

    def _desligar_edicao(self):
        for camada, ligada, parou in list(self._edicao.values()):
            with contextlib.suppress(TypeError, RuntimeError):  # a camada já foi apagada
                camada.beforeCommitChanges.disconnect(ligada)
                camada.editingStopped.disconnect(parou)
        self._edicao.clear()

    def _antes_de_gravar(self, camada):
        """O QGIS vai gravar a edição de Minhas cargas: a mudança sai do buffer (o OGR não grava nada) e vai pelo
        caminho da barra, com as regras e a outbox (`core/edicao.py`)."""
        if camadas.papel(camada) == "ocorrencias":
            self._antes_de_gravar_ocorrencias(camada)
            return
        desejadas, outras = edicao.ler(camada)
        if not edicao.esvaziar(camada):
            log.erro("edição de Minhas cargas: o buffer não esvaziou; o workspace vai recusar a gravação do OGR")
        if outras:
            self.iface.messageBar().pushMessage(
                "Feixe",
                "Em Minhas cargas só a situação (Concluída) muda pelo QGIS; as outras mudanças foram desfeitas.",
                Qgis.Info,
                8,
            )
        r = None
        if desejadas and self._pronto():
            r = self._executar(rotas_cargas.editar, desejadas)
        if r is not None:
            feito, avisos = rotas_cargas.mensagens_edicao(r)
            if feito:
                self.iface.messageBar().pushMessage("Feixe", " ".join(feito), Qgis.Success, 5)
            for aviso in avisos:
                self.iface.messageBar().pushMessage("Feixe", aviso, Qgis.Warning, 10)
        # Depois do commit (a camada ainda está no meio dele): as camadas do workspace mostram o que ficou valendo.
        QTimer.singleShot(0, lambda: self._depois_de_gravar(camada, r))

    @staticmethod
    def _editar_ocorrencia(ctx, uuid, anotacao):
        """Sem tocar no QGIS: a camada está no meio do commit (quem chama recarrega depois)."""
        ctx.exigir_pronto()
        with ctx.local() as ex:
            r = lq.editar(ex, uuid, anotacao)
        ctx.publicar("cq", {"ocorrencia": uuid})
        return r

    @staticmethod
    def _apagar_ocorrencia(ctx, uuid):
        """Como o DELETE da rota (`lq.apagar`: só a própria, com a passagem de CQ aberta), sem tocar no QGIS."""
        ctx.exigir_pronto()
        with ctx.local() as ex:
            r = lq.apagar(ex, uuid)
        ctx.publicar("cq", {"ocorrencia": uuid, "apagada": True})
        return r

    def _antes_de_gravar_ocorrencias(self, camada):
        """Ocorrências do avaliador (D3c): pelo QGIS mudam a anotação (`lq.editar`) e a ocorrência apagada
        (`lq.apagar`), só na própria e com a passagem de CQ aberta; o resto sai do buffer com aviso. A recusa de uma
        (de outra pessoa, etapa encerrada) vira aviso e a ocorrência volta à camada na recarga."""
        desejadas, outras = edicao.ler(camada, "anotacao", "uuid", edicao.texto, apagar=True)
        apagar = edicao.apagadas(camada, "uuid")
        for uuid in apagar:
            desejadas.pop(uuid, None)  # anotação de uma que vai ser apagada não importa
        if not edicao.esvaziar(camada):
            log.erro("edição de ocorrências: o buffer não esvaziou; o workspace vai recusar a gravação do OGR")
        if outras:
            self.iface.messageBar().pushMessage(
                "Feixe",
                "Nas ocorrências só a anotação muda pelo QGIS, e a ocorrência pode ser apagada; as outras mudanças "
                "foram desfeitas. Para um ponto novo, use Registrar ocorrência na barra do Feixe.",
                Qgis.Info,
                8,
            )
        feitas = apagadas = 0
        if (desejadas or apagar) and self._pronto():
            for uuid in apagar:
                if self._executar(self._apagar_ocorrencia, uuid) is not None:
                    apagadas += 1
            for uuid, anotacao in desejadas.items():
                if self._executar(self._editar_ocorrencia, uuid, anotacao) is not None:
                    feitas += 1
        textos = []
        if apagadas:
            textos.append("Ocorrência apagada." if apagadas == 1 else f"{apagadas} ocorrências apagadas.")
        if feitas:
            textos.append("Anotação gravada." if feitas == 1 else f"{feitas} anotações gravadas.")
        if textos:
            self.iface.messageBar().pushMessage("Feixe", " ".join(textos), Qgis.Success, 4)
        QTimer.singleShot(0, lambda: self._depois_de_gravar(camada, None))

    def _depois_de_gravar(self, camada, r):
        camadas.recarregar_cargas(so_workspace=True)
        if camada.isEditable():
            # "Salvar edição" sem sair da edição: o buffer está vazio e a camada pode reler a situação; a junção (a
            # folha e o progresso) acerta quando a edição termina.
            camada.dataProvider().reloadData()
            camada.triggerRepaint()
        if r and r.get("progresso"):
            self.mostrar_progresso(r["progresso"])

    def mostrar_progresso(self, progresso, cq=None):
        """Barra de status: "Feixe · 2534-1 · 35/93" nas cargas, "Feixe · CQ 2534-1 · 7/20 amostras" no CQ (sem
        `cq`, pela fase da passagem) e "Feixe · Correção 2534-3 · 12/40 tratadas" na correção (`regras.texto_status`
        pelo andamento)."""
        if self.rotulo_status and progresso:
            if cq is None:
                cq = bool(self._ler(lgrupos.e_cq, False, progresso.get("id_lote_etapa")))
            self.rotulo_status.setText(regras.texto_status(progresso, cq))
            if not cq and camadas.chave_ativa():
                self._progresso_ativa[camadas.chave_ativa()] = progresso
                self._mostrar_atividade()

    # --- ferramentas de mapa do supervisor (B3, B4) ---------------------------------------------
    def ligar_ferramenta_folhas(self, folhas, no_feixe, escolhidas):
        """Carrega a malha de folhas 1:100.000 com o estado de cada uma e liga a ferramenta de escolher no mapa."""
        canvas = self.iface.mapCanvas()
        vazio = not any(c.isValid() for c in QgsProject.instance().mapLayers().values())
        self._malha = {"no_feixe": no_feixe, "escolhidas": set(escolhidas)}
        malha = camadas.mostrar_malha(folhas, no_feixe, escolhidas)
        if vazio:  # projeto em branco: mostrar o país, senão a malha cai fora da tela
            canvas.setDestinationCrs(malha.crs())
            canvas.setExtent(malha.extent())
            canvas.refresh()
        if self.ferramenta_folha is None:
            self.ferramenta_folha = FerramentaFolha(canvas, self._folha_clicada, self._retangulo_folhas)
        canvas.setMapTool(self.ferramenta_folha)
        self.iface.mainWindow().activateWindow()
        self.iface.messageBar().pushMessage(
            "Feixe",
            "Clique numa folha para escolher ou tirar; Ctrl ou Shift e arraste para escolher as folhas de um "
            "retângulo. Arrastar sem tecla move o mapa.",
            Qgis.Info,
            8,
        )

    def marcar_folhas(self, no_feixe, escolhidas):
        self._malha = {"no_feixe": no_feixe, "escolhidas": set(escolhidas)}
        camadas.marcar_malha(no_feixe, escolhidas)

    def fim_folhas(self):
        camadas.remover_malha()
        self._malha = None
        canvas = self.iface.mapCanvas()
        if self.ferramenta_folha is not None and canvas.mapTool() is self.ferramenta_folha:
            self.iface.actionPan().trigger()

    def _mudar_escolhidas(self, adicionar, tirar):
        """Muda a malha na hora (sem esperar o painel) e manda a mudança para o painel, que guarda a lista."""
        if self._malha is not None:
            self._malha["escolhidas"] |= {f["id"] for f in adicionar}
            self._malha["escolhidas"] -= set(tirar)
            camadas.marcar_malha(self._malha["no_feixe"], sorted(self._malha["escolhidas"]))
        self.broker.publicar("qgis", {"acao": "folhas", "adicionar": adicionar, "tirar": tirar})

    @staticmethod
    def _so_id(f):
        return {"id": f["id"], "cd_mi": f["cd_mi"], "nm_carta": f["nm_carta"]}

    def _folha_clicada(self, x, y):
        from qgis.core import QgsGeometry, QgsPointXY

        achadas = camadas.folhas_da_malha(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        if not achadas:
            self.iface.messageBar().pushMessage("Feixe", "Nenhuma folha 1:100.000 neste ponto.", Qgis.Info, 3)
            return
        f = achadas[0]
        if f["estado"] == camadas.ESCOLHIDA:
            self._mudar_escolhidas([], [f["id"]])
        elif f["estado"] == camadas.NO_FEIXE:
            self.iface.messageBar().pushMessage("Feixe", f"A folha {f['cd_mi']} já está {f['rotulo']}.", Qgis.Info, 4)
        else:
            self._mudar_escolhidas([self._so_id(f)], [])

    def _retangulo_folhas(self, retangulo):
        from qgis.core import QgsGeometry

        tocadas = camadas.folhas_da_malha(QgsGeometry.fromRect(retangulo), so_cobertas=True)
        novas = [self._so_id(f) for f in tocadas if f["estado"] == camadas.LIVRE]
        ja = [f["cd_mi"] for f in tocadas if f["estado"] == camadas.NO_FEIXE]
        if novas:
            self._mudar_escolhidas(novas, [])
        partes = [f"{len(novas)} folha(s) escolhida(s)"] + ([f"{len(ja)} já no Feixe, deixadas de fora"] if ja else [])
        self.iface.messageBar().pushMessage("Feixe", "; ".join(partes) + ".", Qgis.Info, 4)

    def cargas_geradas(self):
        camadas.recarregar_cargas()

    def selecao_wkt(self):
        try:
            return selecao_wkt(self.iface.activeLayer())
        except SemSelecao as e:
            raise ErroApi(400, str(e)) from None

    # --- QGIS ----------------------------------------------------------------------------------
    def montar_camadas(self, modo=None, avisar_sem_modo=True):
        """Botão da barra: o mesmo caminho da rota POST /api/camadas/montar. `modo` (a seta do botão, ou uma ação que
        precisa dele) monta só o subgrupo daquele modo e o liga (D-197); sem `modo`, monta os três."""
        if self._sem_conta():
            self.pedir_credenciais()
            if self._sem_conta():
                return
        if not self.servidor:
            self.iniciar_servidor()
        try:
            r = rotas_camadas.montar(self.ctx, modo)
        except ErroApi as e:
            self.iface.messageBar().pushMessage("Feixe", e.mensagem, Qgis.Warning, 6)
            return
        except Exception as e:  # noqa: BLE001
            log.erro(f"montar camadas: {e}")
            self.iface.messageBar().pushMessage("Feixe", f"Não foi possível montar as camadas: {e}", Qgis.Critical, 8)
            return
        if self.barra:
            self.barra.mostrar_modo(r.get("modo"))
        for aviso in r.get("avisos") or []:
            self.iface.messageBar().pushMessage("Feixe", aviso, Qgis.Warning, 10)
        dicas = getattr(self.iface, "actionMapTips", lambda: None)()
        if dicas is not None and not dicas.isChecked():
            dicas.trigger()  # as camadas do Feixe têm dica ao passar o mouse (D-102)
        if r.get("sem_modo"):
            if avisar_sem_modo:
                self.iface.messageBar().pushMessage("Feixe", r["sem_modo"].capitalize() + ".", Qgis.Info, 5)
        else:
            self.iface.messageBar().pushMessage(
                "Feixe", regras.texto_camadas(r.get("modos") or [], modo), Qgis.Success, 4
            )
        return r

    def _recarregar_depois(self, *_):
        """Depois que o projeto termina de abrir e a barra de mensagens já aparece."""
        QTimer.singleShot(1500, self._recarregar_se_atualizou)

    def _recarregar_se_atualizou(self):
        """Toda atualização do Feixe recarrega as camadas (D-218): o grupo Feixe montado por outra versão (ou antes da
        marca de versão) é remontado sozinho, com os mesmos modos e o mesmo modo ligado, para filtros, estilos e
        formulários novos valerem sem a pessoa precisar clicar em Camadas. Sem usuário e senha, ou com a versão
        bloqueada (obrigatória), não faz nada: a recarga fica para quando der."""
        if self.barra is None or not camadas.montado_por_outra_versao(versao_plugin()):
            return None
        if self.motivo_bloqueio() or self._sem_conta():
            return None
        if not self.servidor:
            self.iniciar_servidor()
        modos = camadas.modos_montados()
        r = {}
        try:
            if modos:
                r = rotas_camadas.montar(self.ctx, modos=modos, ligar=False)
            self._garantir_feedback()  # o Feedback do CQ não é modo: remontado à parte (sai se não há o que mostrar)
        except Exception as e:  # noqa: BLE001
            motivo = e.mensagem if isinstance(e, ErroApi) else str(e)
            log.erro(f"recarregar camadas depois de atualizar: {motivo}")
            self.iface.messageBar().pushMessage(
                "Feixe", f"Não foi possível recarregar as camadas: {motivo}", Qgis.Warning, 8
            )
            return None
        camadas.marcar_versao(versao_plugin())
        if self.barra:
            self.barra.mostrar_modo(camadas.modo_atual())
        for aviso in r.get("avisos") or []:
            self.iface.messageBar().pushMessage("Feixe", aviso, Qgis.Warning, 10)
        if camadas.modos_montados() or camadas.tem_feedback():
            self.iface.messageBar().pushMessage(
                "Feixe", f"Camadas do Feixe recarregadas para a versão {versao_plugin()}.", Qgis.Info, 5
            )
        return r

    def _trocar_modo_pela_barra(self, chave):
        """A seta do botão de camadas. Voltando ao Executar com a atividade ativa terminada e trabalho em outra (a
        sincronização trouxe enquanto a pessoa avaliava), a troca automática acontece agora (D-213)."""
        self.trocar_modo(chave)
        if chave == "execucao":
            self._redirecionar()

    def trocar_modo(self, chave):
        """Seta do botão de camadas: liga o subgrupo do modo (Execução, Controle de qualidade ou Supervisão). O modo
        que ainda não foi montado é montado agora, sozinho (D-197): quem só supervisiona não paga a Execução, e vice-
        -versa."""
        if not camadas.tem_modo(chave):
            if self.montar_camadas(chave) is None:
                self.barra.mostrar_modo(camadas.modo_atual())
            self._mostrar_barra_cq()
            return
        try:
            camadas.modo(chave)
        except RuntimeError as e:
            self.iface.messageBar().pushMessage("Feixe", str(e).capitalize() + ".", Qgis.Info, 5)
        self._mostrar_barra_cq()

    def acao_qgis(self, nome, *args):
        """Ponte das rotas para o QGIS: despacha a ação registrada para a thread principal e espera o resultado."""
        fn = self.acoes_qgis.get(nome)
        if fn is None:
            raise KeyError(f"ação do QGIS desconhecida: {nome}")
        return dispatch.na_thread_principal(fn, *args)

    def zoom_para(self, xmin, ymin, xmax, ymax, srid=4674):
        canvas = self.iface.mapCanvas()
        origem = QgsCoordinateReferenceSystem(f"EPSG:{srid}")
        destino = canvas.mapSettings().destinationCrs()
        ret = QgsRectangle(xmin, ymin, xmax, ymax)
        if origem != destino:
            ret = QgsCoordinateTransform(origem, destino, QgsProject.instance()).transformBoundingBox(ret)
        canvas.setExtent(ret)
        canvas.refresh()
