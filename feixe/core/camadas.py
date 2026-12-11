"""Camadas do Feixe no projeto aberto do QGIS: o grupo "Feixe", organizado por tarefa (D-101).

A execução lê o workspace local (C4, D-111): as camadas de quem executa abrem o GeoPackage pelo OGR, funcionam
offline e mostram na hora o que a pessoa fez (a conclusão local, antes do push). A supervisão lê a CCAR, com a mesma
credencial do Authentication Manager (authcfg). Roda na thread principal (mexe no projeto e na árvore de camadas).

Três subgrupos, um por modo de trabalho; só um fica ligado (a barra troca o modo, sem recarregar), e o Feedback do CQ:

Execução (todos), do workspace, um subgrupo por atividade (D-195), com o nome dela, mesmo com uma só. Só um fica
ligado: a atividade ativa, a que "Próxima carga" percorre e a barra mostra. Ligar outro subgrupo na árvore troca a
atividade ativa (e desliga o anterior), como escolher no seletor da barra.
- Minhas cargas: a tabela `carga_trabalho` do workspace, filtrada pela conta do workspace e pelas passagens abertas,
  com a folha, a etapa, a atividade e o progresso da pessoa vindos da view `vw_minhas_cargas_info` (junção pelo `id`,
  em memória, renovada a cada recarga). Feita para ficar ligada o dia todo sobre a imagem (D-101): a carga atual (a
  da barra: próxima, concluir, zoom do painel) só com contorno duplo magenta com halo branco, para ver a imagem
  inteira dentro dela; pendentes com hachura espaçada azul-clara; concluídas há até 3 dias com hachura verde mais
  densa; concluídas antes, hachura cruzada cinza-clara. Cores claras e saturadas porque a imagem por baixo é escura
  (vegetação, solo, água). Só `concluido` é editável, e a edição não vai pelo OGR: sai do buffer do QGIS no commit e
  passa pelas regras da execução e pela outbox (`core/edicao.py`).
- Minhas folhas: a view `vw_minhas_folhas` (só leitura), moldura e rótulo das folhas em que a pessoa tem cargas de
  passagens abertas.
- Correções a fazer: na revisão planejada com "incluir correções a serem feitas", as não tratadas da folha.
- Correção de inspeção (D5), num subgrupo "Correção · tema": Ocorrências pendentes (as não tratadas da folha, de
  todas as revisões; a ocorrência atual com o pino maior em magenta), Ocorrências tratadas (desligada) e Minhas
  folhas; Minhas cargas só se a etapa tem cargas pela grade além da carga da folha, que nunca aparece (é a folha
  inteira). Só leitura: Tratada e Desfazer são ações da camada e da barra.

Controle de qualidade (só quem avalia), do workspace, um subgrupo "CQ · tema" por tema: por elemento (uma atividade de
  CQ por medida), Ocorrências - <elemento> (os pontos de `cq_inspecao` nas minhas amostras, pino com a anotação
  curta) e Amostras - <elemento> (as minhas cargas de CQ com o status da amostra pela view juntada
  `vw_minhas_amostras_info`: pendente, conforme, não conforme; a amostra atual só com o contorno magenta com halo,
  como a carga atual). Um elemento ativo por vez (D-196): só as camadas dele e o subgrupo do tema dele ficam ligados,
  "Próxima amostra" só anda nele e a barra o mostra. A avaliação não passa pelo buffer do QGIS: Amostras é só
  leitura, e Conforme e Não conforme são ações da camada e da barra.

Feedback do CQ (D-208), no topo e fora dos modos: não é modo, e trocar de modo ou de atividade não o desliga. Só existe
  com alguma ocorrência para mostrar. Ocorrências para ciência (o operador: as que apontam uma carga minha, de qualquer
  atividade, ainda sem ciência), Com ciência (as que dei nos últimos 30 dias, desligada) e Camadas base: as camadas da
  EDGV vinculadas à atividade de CQ em que as ocorrências foram registradas (`dados.feedback`), da CCAR, filtradas pela
  extensão dos lotes e só leitura. Sem a CCAR, o grupo vem sem a base.

Supervisão (só supervisor, e só com a CCAR respondendo), das passagens abertas dos lotes da UF (a camada Lotes traz
todos os lotes cujo fluxo passa pela atividade, D-201):
- Cargas por responsável: uma cor bem distinta por pessoa, estável entre uma montagem e outra.
- Cargas a atribuir: sem responsável e fora da fila de qualquer pessoa, esperando o supervisor; sem as amostras de CQ
  (fase D). As que estão na fila de alguém ficam em Cargas por responsável, hachuradas na cor da pessoa.
- Folhas: subgrupo com uma camada por tema ("Folhas · Hidrografia"...), de `ctrl_lote` da UF, rotulada
  "MI-revisão · responsável · etapa", com o estilo da articulação do DF. A mesma folha tem um lote por tema; numa
  camada só, os rótulos dos temas se sobrepunham. Só o tema com mais folhas fica ligado.
"""

from __future__ import annotations

import json
import os
import re
from typing import Dict, List, Optional

from qgis.core import (
    Qgis,
    QgsDataSourceUri,
    QgsExpressionContextUtils,
    QgsFeatureRequest,
    QgsFillSymbol,
    QgsLayerTreeGroup,
    QgsLinePatternFillSymbolLayer,
    QgsLineSymbol,
    QgsPalLayerSettings,
    QgsProject,
    QgsRuleBasedRenderer,
    QgsSimpleFillSymbolLayer,
    QgsSingleSymbolRenderer,
    QgsSymbol,
    QgsTextBufferSettings,
    QgsTextFormat,
    QgsVectorLayer,
    QgsVectorLayerJoinInfo,
    QgsVectorLayerSimpleLabeling,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor

from .ambiente import Ambiente
from .dados.cargas import SQL_PASSAGENS_ATUAIS
from .dados.local import SQL_ABERTAS, carga_da_folha
from .dados.local import grupos as lgrupos

GRUPO = "Feixe"
PASTA_ESTILOS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "estilos")
_UF = re.compile(r"^[A-Z]{2}$")


def _uri(amb: Ambiente, authcfg: str, tabela: str, chave: str, filtro: str = "") -> str:
    u = QgsDataSourceUri()
    u.setConnection(amb.host, str(amb.porta), amb.banco, "", "", _modo_ssl(amb.sslmode), authcfg)
    u.setDataSource("mapcartacomp", tabela, "geom", filtro, chave)
    u.setSrid("4674")
    u.setWkbType(QgsWkbTypes.MultiPolygon)
    # Sem consultas a mais ao abrir a camada: a extensão sai das estatísticas, e a chave das views (id, id_lote) já é
    # única por construção; sem isso o provider confere a unicidade da view inteira a cada camada aberta.
    u.setUseEstimatedMetadata(True)
    u.setParam("checkPrimaryKeyUnicity", "0")
    return u.uri(False)


def _modo_ssl(sslmode: Optional[str]):
    return {
        "disable": QgsDataSourceUri.SslDisable,
        "allow": QgsDataSourceUri.SslAllow,
        "require": QgsDataSourceUri.SslRequire,
        "verify-ca": QgsDataSourceUri.SslVerifyCa,
        "verify-full": QgsDataSourceUri.SslVerifyFull,
    }.get(sslmode or "", QgsDataSourceUri.SslPrefer)


def _filtro_uf(uf: Optional[str], coluna: str = "uf") -> str:
    # A UF vem do SGBC e é validada aqui antes de entrar no filtro da camada (que não aceita parâmetros).
    if uf and _UF.match(uf):
        return f"{coluna} = '{uf}'"
    return ""


def _filtro_passagens(uf: Optional[str]) -> str:
    sub = SQL_PASSAGENS_ATUAIS + (f" AND {_filtro_uf(uf, 'l.uf')}" if _filtro_uf(uf) else "")
    partes = [p for p in (_filtro_uf(uf), f"id_lote_etapa IN ({sub})") if p]
    return " AND ".join(partes)


def _camada(amb, authcfg, nome, tabela, chave, filtro="", estilo=None) -> QgsVectorLayer:
    camada = QgsVectorLayer(_uri(amb, authcfg, tabela, chave, filtro), nome, "postgres")
    if not camada.isValid():
        raise RuntimeError(f"camada '{nome}' inválida: {camada.dataProvider().error().message()}")
    if estilo:
        msg, ok = camada.loadNamedStyle(os.path.join(PASTA_ESTILOS, estilo))
        if not ok:
            raise RuntimeError(f"estilo {estilo}: {msg}")
    return camada


# --- camadas do workspace (C4) ----------------------------------------------------------------------------------------
VW_CARGA_INFO, VW_MINHAS_FOLHAS = "vw_minhas_cargas_info", "vw_minhas_folhas"  # as views de sync/esquema.py
VW_AMOSTRA_INFO, VW_OCORRENCIA_INFO = "vw_minhas_amostras_info", "vw_ocorrencias_info"
_EU = "(SELECT valor FROM meta WHERE chave = 'usuario')"  # a conta do workspace, sem citar nada no filtro
# Colunas técnicas do espelho, fora da tabela de atributos (o formulário já mostra só o que a pessoa usa).
_OCULTAS = {
    "fid", "uuid", "id_lote_etapa", "id_atividade", "id_cq_plano", "uf", "responsavel", "geocodigo", "criado_em",
    "criado_por", "atualizado_em", "atualizado_por", "xmin", "ymin", "xmax", "ymax", "cx", "cy", "versao_base", "sujo",
    "id_lote", "situacao_etapa", "minhas_na_folha", "minhas_concluidas_na_folha",
    # CQ (D3c)
    "id_amostra", "id_carga_trabalho", "id_carga_avaliada", "id_carga_amostra", "tratado_por", "ciente_por",
    "situacao_cq", "amostras_na_folha", "avaliadas_na_folha", "plano_letra", "plano_nivel", "plano_lqa",
}  # fmt: skip


def _camada_gpkg(gpkg: str, tabela: str, nome: str, filtro: str = "") -> QgsVectorLayer:
    camada = QgsVectorLayer(f"{gpkg}|layername={tabela}", nome, "ogr")
    if filtro and camada.isValid():
        camada.setSubsetString(filtro)
    if not camada.isValid():
        raise RuntimeError(f"camada '{nome}' do espaço de trabalho inválida: {camada.dataProvider().error().message()}")
    return camada


def do_workspace(camada) -> bool:
    return isinstance(camada, QgsVectorLayer) and camada.providerType() == "ogr"


EDITAVEIS = ("minhas_cargas", "ocorrencias")  # papéis cuja edição vai pela outbox (`core/edicao.py`)


def editavel_pelo_feixe(camada) -> bool:
    """Minhas cargas e as ocorrências do avaliador, do workspace: a edição delas vai pela outbox
    (`core/edicao.py`)."""
    return do_workspace(camada) and camada.customProperty(_PAPEL) in EDITAVEIS


def papel(camada) -> Optional[str]:
    return camada.customProperty(_PAPEL) if isinstance(camada, QgsVectorLayer) else None


def _filtro_minhas(atividades: Optional[List[int]] = None) -> str:
    """Minhas cargas de passagens abertas (e das atividades do subgrupo), sobre o workspace. As cargas de CQ (as
    amostras) ficam nas camadas do CQ."""
    extra = f" AND id_atividade IN ({_em(atividades)})" if atividades else ""
    # A carga da folha na correção de inspeção (D5) fica fora: é a folha inteira, e a correção anda pelas ocorrências.
    return (
        f"responsavel = {_EU} AND id_cq_plano IS NULL AND NOT {carga_da_folha('')} "
        f"AND id_lote_etapa IN (SELECT id FROM lote_etapa WHERE situacao IN {SQL_ABERTAS}){extra}"
    )


def _filtro_minhas_folhas(atividades: Optional[List[int]] = None) -> str:
    """A view já tem só as folhas com cargas minhas abertas; com subgrupos, só as da atividade."""
    if not atividades:
        return ""
    return (
        "id_lote IN (SELECT le.id_lote FROM carga_trabalho c JOIN lote_etapa le ON le.id = c.id_lote_etapa "
        f"WHERE c.responsavel = {_EU} AND le.situacao IN {SQL_ABERTAS} AND c.id_atividade IN ({_em(atividades)}))"
    )


def _juntar_info(camada: QgsVectorLayer, info: QgsVectorLayer, chave: str = "id") -> None:
    """Folha, etapa, atividade e progresso da pessoa na folha, da view, em memória (uma leitura da view por recarga;
    sem o cache, cada feição faria uma consulta e a tabela de atributos levaria dezenas de segundos)."""
    j = QgsVectorLayerJoinInfo()
    j.setJoinLayer(info)
    j.setJoinFieldName(chave)
    j.setTargetFieldName(chave)
    j.setPrefix("")
    j.setUsingMemoryCache(True)
    j.setEditable(False)
    camada.addJoin(j)


def _esconder_colunas(camada: QgsVectorLayer) -> None:
    cfg = camada.attributeTableConfig()
    colunas = cfg.columns()
    for c in colunas:
        c.hidden = c.name in _OCULTAS
    cfg.setColumns(colunas)
    camada.setAttributeTableConfig(cfg)


def _tem_feicao(camada: QgsVectorLayer) -> bool:
    """A camada mostra alguma feição? Lê uma só, sem atributos nem geometria (contar percorria a camada inteira)."""
    pedido = QgsFeatureRequest().setNoAttributes().setFlags(QgsFeatureRequest.NoGeometry).setLimit(1)
    return next(camada.getFeatures(pedido), None) is not None


def cores_distintas(n: int) -> List[QColor]:
    """n cores bem separadas para categorias (uma por pessoa): tons pelo ângulo de ouro, alternando saturação e
    brilho para vizinhos de tom não se confundirem. Determinístico: a mesma ordem dá as mesmas cores."""
    cores = []
    for i in range(n):
        cor = QColor()
        cor.setHsv(int((i * 137.508) % 360), (200, 140, 230)[i % 3], (230, 190, 160)[(i // 3) % 3])
        cores.append(cor)
    return cores


# --- Minhas cargas: estilo e carga atual (D-101) ----------------------------------------------------------------------
VAR_ATUAL = "feixe_carga_atual"  # variável do projeto com o id da carga atual; o estilo lê dela
_ATUAL = f'coalesce("id" = to_int(@{VAR_ATUAL}), false)'


def _contorno(cor: str, largura: float, opacidade: float = 1.0) -> QgsSimpleFillSymbolLayer:
    c = QColor(cor)
    c.setAlphaF(opacidade)
    camada = QgsSimpleFillSymbolLayer()
    camada.setBrushStyle(Qt.NoBrush)
    camada.setStrokeColor(c)
    camada.setStrokeWidth(largura)
    return camada


def _hachura(cor: str, angulo: float, distancia: float, largura: float, opacidade: float):
    c = QColor(cor)
    c.setAlphaF(opacidade)
    h = QgsLinePatternFillSymbolLayer()
    h.setLineAngle(angulo)
    h.setDistance(distancia)  # mm na tela: o espaçamento não muda com o zoom
    h.setSubSymbol(QgsLineSymbol.createSimple({"color": c.name(QColor.HexArgb), "width": str(largura)}))
    return h


def _simbolo(*camadas) -> QgsFillSymbol:
    s = QgsFillSymbol()
    s.deleteSymbolLayer(0)
    for c in camadas:
        s.appendSymbolLayer(c)
    return s


def estilo_minhas(camada: QgsVectorLayer) -> None:
    """Estilo do executor, para trabalhar com a camada ligada sobre a imagem. As regras são exclusivas: a carga
    atual não leva hachura, mesmo pendente."""
    regras = [
        (
            "Carga atual",
            _ATUAL,
            _simbolo(_contorno("#FFFFFF", 2.0, 0.85), _contorno("#FF2BD6", 0.9)),
        ),
        (
            "Pendente",
            f"NOT {_ATUAL} AND NOT coalesce(\"concluido\", false)",
            _simbolo(_hachura("#5AB0FF", 45, 3.0, 0.35, 0.9), _contorno("#5AB0FF", 0.4)),
        ),
        (
            "Concluída nos últimos 3 dias",
            f"NOT {_ATUAL} AND \"concluido\" AND coalesce(\"concluido_em\" > now() - to_interval('3 days'), true)",
            _simbolo(_hachura("#3DDC6A", -45, 1.6, 0.4, 0.9), _contorno("#3DDC6A", 0.4)),
        ),
        (
            "Concluída há mais de 3 dias",
            f"NOT {_ATUAL} AND \"concluido\" AND \"concluido_em\" <= now() - to_interval('3 days')",
            _simbolo(
                _hachura("#D0D0D0", 45, 1.8, 0.3, 0.8), _hachura("#D0D0D0", -45, 1.8, 0.3, 0.8),
                _contorno("#D0D0D0", 0.3, 0.9),
            ),
        ),
    ]  # fmt: skip
    raiz = QgsRuleBasedRenderer.Rule(None)
    for rotulo, expressao, simbolo in regras:
        raiz.appendChild(QgsRuleBasedRenderer.Rule(simbolo, 0, 0, expressao, rotulo))
    camada.setRenderer(QgsRuleBasedRenderer(raiz))


def definir_atual(id_carga: Optional[int]) -> None:
    """Marca a carga atual (variável do projeto) e redesenha Minhas cargas. Tira a seleção da camada: a seleção do
    QGIS pinta de amarelo por cima do contorno e ficaria para trás na carga já concluída."""
    QgsExpressionContextUtils.setProjectVariable(QgsProject.instance(), VAR_ATUAL, "" if id_carga is None else id_carga)
    for camada in camadas_minhas():
        camada.removeSelection()
        camada.triggerRepaint()


def carga_atual() -> Optional[int]:
    v = QgsExpressionContextUtils.projectScope(QgsProject.instance()).variable(VAR_ATUAL)
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# --- CQ: amostras e ocorrências (D3c) --------------------------------------------------------------------------------
VAR_AMOSTRA = "feixe_amostra_atual"  # a amostra atual (a carga de CQ), separada da carga atual da produção
_AMOSTRA_ATUAL = f'coalesce("id" = to_int(@{VAR_AMOSTRA}), false)'
PINO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "icones", "pino.svg")
COR_OCORRENCIA = {
    "ocorrencias": "#FF3B30", "ocorrencias_ciencia": "#FF9F0A", "ocorrencias_cientes": "#8E8E93",
    "correcoes": "#FFD60A", "correcao_pendentes": "#FFD60A", "correcao_tratadas": "#34C759",
}  # fmt: skip
NOME_CIENCIA, NOME_CORRECOES = "Ocorrências para ciência", "Correções a fazer"
NOME_CIENTES = f"Com ciência ({lgrupos.DIAS_CIENTES} dias)"
FEEDBACK, NOME_BASE = "Feedback do CQ", "Camadas base"  # grupo fora dos modos (D-208) e o subgrupo da base
COR_BASE = "#6B7B8C"  # a EDGV de fundo, neutra: o que chama o olho é o pino da ocorrência
NOME_PENDENTES, NOME_TRATADAS = "Ocorrências pendentes", "Ocorrências tratadas"  # correção de inspeção (D5)
VAR_OCORRENCIA = "feixe_ocorrencia_atual"  # o uuid da ocorrência atual na correção
_OCORRENCIA_ATUAL = f'coalesce("uuid" = @{VAR_OCORRENCIA}, false)'


def estilo_amostras(camada: QgsVectorLayer) -> None:
    """No espírito do executor (D-101), para avaliar sobre a imagem: a amostra atual só com o contorno magenta com
    halo; pendentes com hachura amarela espaçada; conformes com hachura verde densa; não conformes com hachura cruzada
    vermelha, que se vê de longe. O status vem da view juntada (texto no OGR: `to_int`)."""
    status = 'to_int("status")'
    regras = [
        ("Amostra atual", _AMOSTRA_ATUAL, _simbolo(_contorno("#FFFFFF", 2.0, 0.85), _contorno("#FF2BD6", 0.9)), True),
        (
            "Pendente", f'NOT {_AMOSTRA_ATUAL} AND "status" IS NULL',
            _simbolo(_hachura("#FFD23F", 45, 3.0, 0.35, 0.9), _contorno("#FFD23F", 0.5)), True,
        ),
        (
            "Conforme", f"NOT {_AMOSTRA_ATUAL} AND {status} = 1",
            _simbolo(_hachura("#3DDC6A", -45, 1.6, 0.4, 0.9), _contorno("#3DDC6A", 0.5)), True,
        ),
        (
            "Não conforme", f"NOT {_AMOSTRA_ATUAL} AND {status} = 0",
            _simbolo(
                _hachura("#FF5A4E", 45, 1.8, 0.4, 0.9), _hachura("#FF5A4E", -45, 1.8, 0.4, 0.9),
                _contorno("#FF5A4E", 0.6),
            ),
            True,
        ),
    ]  # fmt: skip
    camada.setRenderer(_regras(regras))
    # O elemento que se avalia agora, escrito na amostra atual (D-148): grande, magenta com halo branco, no centro.
    rot = QgsPalLayerSettings()
    rot.isExpression = True
    rot.fieldName = f"CASE WHEN {_AMOSTRA_ATUAL} THEN 'Avaliando: ' || \"elemento\" END"
    # O enum mudou de lugar (QgsPalLayerSettings.Placement no 3.22; Qgis.LabelPlacement a partir do 3.26).
    lp = getattr(Qgis, "LabelPlacement", None)
    rot.placement = lp.OverPoint if lp is not None else QgsPalLayerSettings.Placement.OverPoint
    fmt = QgsTextFormat()
    fmt.setSize(12)
    fmt.setColor(QColor("#FF2BD6"))
    fonte = fmt.font()
    fonte.setBold(True)
    fmt.setFont(fonte)
    buf = QgsTextBufferSettings()
    buf.setEnabled(True)
    buf.setSize(1.6)
    buf.setColor(QColor("white"))
    fmt.setBuffer(buf)
    rot.setFormat(fmt)
    camada.setLabeling(QgsVectorLayerSimpleLabeling(rot))
    camada.setLabelsEnabled(True)


def estilo_ocorrencias(camada: QgsVectorLayer, papel_: str) -> None:
    """Pino (a ponta no ponto) com contorno branco e a anotação curta ao lado, com halo, para ler sobre a imagem. Cor
    por quem olha: vermelho para o avaliador, laranja para ciência, amarelo para a lista de correção."""
    from qgis.core import QgsMarkerSymbol, QgsMarkerSymbolLayer, QgsSvgMarkerSymbolLayer

    def simbolo_pino(cor: str, tamanho: float = 7.0, contorno: str = "#FFFFFF", largura: float = 0.4):
        pino = QgsSvgMarkerSymbolLayer(PINO, tamanho, 0)
        pino.setFillColor(QColor(cor))
        pino.setStrokeColor(QColor(contorno))
        pino.setStrokeWidth(largura)
        pino.setVerticalAnchorPoint(QgsMarkerSymbolLayer.Bottom)
        simbolo = QgsMarkerSymbol()
        simbolo.changeSymbolLayer(0, pino)
        return simbolo

    cor = COR_OCORRENCIA.get(papel_, "#FF3B30")
    if papel_ == "correcao_pendentes":
        # A ocorrência atual (Próxima ocorrência) com o pino maior em magenta, como a carga e a amostra atuais.
        raiz = QgsRuleBasedRenderer.Rule(None)
        for rotulo, expressao, simbolo in (
            ("Ocorrência atual", _OCORRENCIA_ATUAL, simbolo_pino("#FF2BD6", 10.0, "#FFFFFF", 0.6)),
            ("Por tratar", f"NOT {_OCORRENCIA_ATUAL}", simbolo_pino(cor)),
        ):
            regra = QgsRuleBasedRenderer.Rule(simbolo, 0, 0, expressao, rotulo)
            raiz.appendChild(regra)
        camada.setRenderer(QgsRuleBasedRenderer(raiz))
    else:
        camada.setRenderer(QgsSingleSymbolRenderer(simbolo_pino(cor)))
    rot = QgsPalLayerSettings()
    rot.isExpression = True
    rot.fieldName = (
        'CASE WHEN "anotacao" IS NULL OR trim("anotacao") = \'\' THEN "elemento" '
        'WHEN length("anotacao") > 28 THEN left("anotacao", 27) || \'…\' ELSE "anotacao" END'
    )
    fmt = QgsTextFormat()
    fmt.setSize(9)
    fmt.setColor(QColor("#1B1B1B"))
    buf = QgsTextBufferSettings()
    buf.setEnabled(True)
    buf.setSize(1.2)
    buf.setColor(QColor("white"))
    fmt.setBuffer(buf)
    rot.setFormat(fmt)
    rot.dist = 1.5
    camada.setLabeling(QgsVectorLayerSimpleLabeling(rot))
    camada.setLabelsEnabled(True)


def definir_amostra_atual(id_carga: Optional[int]) -> None:
    """Marca a amostra atual (variável do projeto; o estilo de Amostras lê dela) e redesenha as camadas de amostras,
    sem a seleção (a seleção do QGIS pinta por cima do contorno)."""
    QgsExpressionContextUtils.setProjectVariable(
        QgsProject.instance(), VAR_AMOSTRA, "" if id_carga is None else id_carga
    )
    for camada in camadas_amostras():
        camada.removeSelection()
        camada.triggerRepaint()


def amostra_atual() -> Optional[int]:
    v = QgsExpressionContextUtils.projectScope(QgsProject.instance()).variable(VAR_AMOSTRA)
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def definir_ocorrencia_atual(uuid: Optional[str]) -> None:
    """Marca a ocorrência atual da correção (variável do projeto; o estilo de Ocorrências pendentes lê dela) e
    redesenha, sem a seleção."""
    QgsExpressionContextUtils.setProjectVariable(QgsProject.instance(), VAR_OCORRENCIA, uuid or "")
    for camada in camadas_do_papel("correcao_pendentes", "correcao_tratadas"):
        camada.removeSelection()
        camada.triggerRepaint()


def ocorrencia_atual() -> Optional[str]:
    v = QgsExpressionContextUtils.projectScope(QgsProject.instance()).variable(VAR_OCORRENCIA)
    return str(v) if v else None


def camada_com_ocorrencia(uuid: str, *papeis: str) -> Optional[QgsVectorLayer]:
    for camada in camadas_do_papel(*(papeis or ("correcao_pendentes", "correcao_tratadas"))):
        if next(camada.getFeatures(f"\"uuid\" = '{uuid}'"), None) is not None:
            return camada
    return None


EXECUCAO, CONTROLE, SUPERVISAO = "Execução", "Controle de qualidade", "Supervisão"
_PAPEL = "feixe/papel"  # propriedade da camada (e do subgrupo) que diz o que ela é, sem depender do nome
PAPEL_FEEDBACK = "feedback"  # o grupo Feedback do CQ (D-208), que não é modo
# Atividade ativa (D-195): a chave e as atividades de cada subgrupo da Execução, e a chave da ativa no grupo Execução.
_CHAVE, _ATIVIDADES, _ATIVA = "feixe/chave", "feixe/atividades", "feixe/ativa"
_ATIVIDADE = "feixe/atividade"  # a atividade (o elemento) das camadas Amostras e Ocorrências do CQ (D-196)
_ELEMENTOS = "feixe/elementos"  # os elementos do CQ (JSON), guardados no grupo Controle de qualidade (D-197)
_VERSAO = "feixe/versao"  # a versão do Feixe que montou o grupo: outra versão recarrega as camadas (D-218)
_SPEC = "feixe/spec"  # o que um subgrupo da Supervisão precisa para se encher (JSON), guardado nele (D-197)
PAPEL_INFO = "minhas_cargas_info"  # a view juntada a Minhas cargas, no projeto e fora da árvore
PAPEL_INFO_AMOSTRA, PAPEL_INFO_OCORRENCIA = "amostras_info", "ocorrencias_info"  # as views juntadas do CQ
_INFOS = {
    PAPEL_INFO: (VW_CARGA_INFO, "Feixe · minhas cargas (lote e progresso)"),
    PAPEL_INFO_AMOSTRA: (VW_AMOSTRA_INFO, "Feixe · amostras (status e plano)"),
    PAPEL_INFO_OCORRENCIA: (VW_OCORRENCIA_INFO, "Feixe · ocorrências (lote e amostra)"),
}
MODOS = {"execucao": EXECUCAO, "cq": CONTROLE, "supervisao": SUPERVISAO}  # modo de trabalho -> subgrupo do Feixe
_SEM_MODO = {
    "cq": "você não tem amostras de CQ em passagens abertas",
    "supervisao": "o modo supervisão é só para supervisor",
}


def _em(ids: List[int]) -> str:
    return ", ".join(str(int(i)) for i in ids) or "NULL"


def _folhas_do_grupo(uf: Optional[str], atividades: List[int]) -> str:
    """Todos os lotes cujo fluxo passa por uma atividade do subgrupo: os que estão nela, os que já passaram e os que
    ainda vão chegar (D-201). O supervisor identifica qualquer um no mapa e vê a etapa atual e o andamento."""
    sub = (
        "SELECT l.id FROM mapcartacomp.lote l JOIN mapcartacomp.fluxo_etapa fe ON fe.id_fluxo = l.id_fluxo "
        "JOIN mapcartacomp.fluxo_etapa_atividade fa ON fa.id_fluxo_etapa = fe.id "
        f"WHERE fa.id_atividade IN ({_em(atividades)})"
    )
    return " AND ".join(p for p in (_filtro_uf(uf), f"id_lote IN ({sub})") if p)


def _cargas_do_grupo(uf: Optional[str], atividades: List[int], responsavel: bool) -> str:
    """Cargas por responsável: as atribuídas e as que estão na fila de alguém (`na_fila_de`, migração 015), que já têm
    destino. Cargas a atribuir: só as sem responsável, pendentes e fora de qualquer fila."""
    if responsavel:
        quem = "(responsavel IS NOT NULL OR na_fila_de IS NOT NULL)"
    else:
        quem = "responsavel IS NULL AND NOT concluido AND na_fila_de IS NULL"
    return f"{_filtro_passagens(uf)} AND id_atividade IN ({_em(atividades)}) AND {quem}"


def _estilo_minhas_folhas(camada: QgsVectorLayer) -> None:
    """Moldura das folhas em que trabalho: contorno azul-escuro com halo claro e o rótulo MI-revisão, sem preencher."""
    camada.setRenderer(QgsSingleSymbolRenderer(_simbolo(_contorno("#FFFFFF", 1.4, 0.7), _contorno("#004182", 0.6))))
    rot = QgsPalLayerSettings()
    rot.fieldName = "folha_revisao"
    fmt = QgsTextFormat()
    fmt.setSize(12)
    fonte = fmt.font()
    fonte.setBold(True)
    fmt.setFont(fonte)
    fmt.setColor(QColor("#004182"))
    buf = QgsTextBufferSettings()
    buf.setEnabled(True)
    buf.setSize(1)
    buf.setColor(QColor("white"))
    fmt.setBuffer(buf)
    rot.setFormat(fmt)
    camada.setLabeling(QgsVectorLayerSimpleLabeling(rot))
    camada.setLabelsEnabled(True)


def _a_atribuir(camada: QgsVectorLayer) -> None:
    camada.setRenderer(
        QgsSingleSymbolRenderer(_simbolo(_hachura("#C88A00", 45, 2.5, 0.3, 0.8), _contorno("#C88A00", 0.3, 0.9)))
    )


def _preenchido(cor: QColor, opacidade: int = 120) -> QgsFillSymbol:
    return QgsFillSymbol.createSimple(
        {"color": f"{cor.red()},{cor.green()},{cor.blue()},{opacidade}", "outline_color": cor.darker(160).name(),
         "outline_width": "0.3"}
    )  # fmt: skip


def _regras(regras: List[tuple]) -> QgsRuleBasedRenderer:
    """(rótulo, expressão, símbolo, ligada) -> estilo por regras; regra desligada = desmarcada na legenda."""
    raiz = QgsRuleBasedRenderer.Rule(None)
    for rotulo, expressao, simbolo, ligada in regras:
        r = QgsRuleBasedRenderer.Rule(simbolo, 0, 0, expressao, rotulo)
        r.setActive(ligada)
        raiz.appendChild(r)
    return QgsRuleBasedRenderer(raiz)


CONCLUIDAS = "Concluídas"
ESTILO_RESPONSAVEL, ESTILO_SITUACAO = "Por responsável", "Por situação"


def _na_fila(cor: QColor) -> QgsFillSymbol:
    """Carga na fila de alguém: hachura na cor da pessoa, sem preencher, para não parecer já atribuída."""
    return _simbolo(_hachura(cor.name(), 135, 1.6, 0.4, 0.9), _contorno(cor.name(), 0.4, 0.9))


def estilos_cargas(camada: QgsVectorLayer, pessoas: List[Dict], cores: Dict[str, QColor]) -> None:
    """Dois estilos na mesma camada (menu Estilos do QGIS): por responsável (padrão) e por situação. Nos dois, as
    concluídas ficam desmarcadas na legenda: a camada mostra o que está pendente, e quem quiser liga as concluídas.
    As cargas na fila de alguém (sem responsável até a pessoa puxar a folha) vêm hachuradas na cor dela."""
    concluida = QgsFillSymbol.createSimple({"color": "160,160,160,70", "outline_color": "110,110,110,160"})
    por_resp = []
    for p in pessoas:
        cor, na_fila = cores[p["conta"]], p.get("na_fila") or 0
        if p["pendentes"] or not na_fila:
            por_resp.append(
                (
                    f"{p['nome']} ({p['pendentes']})",
                    f'NOT "concluido" AND "responsavel" = \'{p["conta"]}\'',
                    _preenchido(cor),
                    True,
                )
            )
        if na_fila:
            por_resp.append(
                (
                    f"{p['nome']} · na fila ({na_fila})",
                    f'"responsavel" IS NULL AND "na_fila_de" = \'{p["conta"]}\'',
                    _na_fila(cor),
                    True,
                )
            )
    contas = ", ".join(f"'{p['conta']}'" for p in pessoas) or "''"
    por_resp.append(
        ("Outros (carregue as camadas de novo)",
         f"NOT \"concluido\" AND coalesce(\"responsavel\", \"na_fila_de\") NOT IN ({contas})",
         _preenchido(QColor(150, 150, 150), 90), True)
    )  # fmt: skip
    por_resp.append((CONCLUIDAS, '"concluido"', concluida, False))
    pendente = _preenchido(QColor("#2E7BD6"), 110)
    por_situacao = [
        ("Pendentes", 'NOT "concluido" AND "responsavel" IS NOT NULL', pendente, True),
        ("Na fila", '"responsavel" IS NULL AND "na_fila_de" IS NOT NULL', _na_fila(QColor("#2E7BD6")), True),
        (CONCLUIDAS, '"concluido"', concluida.clone(), False),
    ]
    gerente = camada.styleManager()
    camada.setRenderer(_regras(por_situacao))
    gerente.renameStyle(gerente.currentStyle(), ESTILO_SITUACAO)
    gerente.addStyleFromLayer(ESTILO_RESPONSAVEL)
    gerente.setCurrentStyle(ESTILO_RESPONSAVEL)
    camada.setRenderer(_regras(por_resp))
    gerente.addStyleFromLayer(ESTILO_RESPONSAVEL)


def _sub_do_modo(grupo: QgsLayerTreeGroup, chave: str) -> QgsLayerTreeGroup:
    """O subgrupo do modo no grupo Feixe, criado na ordem de sempre (Execução, Controle de qualidade, Supervisão)."""
    nome = MODOS[chave]
    existente = grupo.findGroup(nome)
    if existente is not None:
        return existente
    ordem = list(MODOS.values())
    antes = sum(
        1 for n in grupo.children() if isinstance(n, QgsLayerTreeGroup)
        and (n.name() in ordem[: ordem.index(nome)] or n.customProperty(_PAPEL) == PAPEL_FEEDBACK)
    )  # fmt: skip
    return grupo.insertGroup(antes, nome)


def _remover_modo(grupo: QgsLayerTreeGroup, chave: str) -> None:
    sub = grupo.findGroup(MODOS[chave])
    if sub is None:
        return
    QgsProject.instance().removeMapLayers([c.layerId() for c in sub.findLayers()])
    grupo.removeChildNode(sub)


def marcar_versao(versao: str) -> None:
    """Grava no grupo Feixe a versão que acabou de montá-lo (D-218)."""
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    if grupo is not None:
        grupo.setCustomProperty(_VERSAO, versao)


def montado_por_outra_versao(versao: str) -> bool:
    """O projeto tem o grupo Feixe montado por outra versão do Feixe (ou por uma anterior à marca, D-218): é preciso
    recarregar as camadas, que podem ter mudado de filtro, estilo ou formulário."""
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    return grupo is not None and grupo.customProperty(_VERSAO) != versao


def modos_montados() -> List[str]:
    return [c for c in MODOS if tem_modo(c)]


def tem_modo(chave: str) -> bool:
    """O subgrupo do modo já está montado no grupo Feixe."""
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    return grupo is not None and grupo.findGroup(MODOS[chave]) is not None


def montar(
    amb: Ambiente,
    authcfg: str,
    eu: Dict,
    responsaveis: List[Dict],
    grupos_supervisao: Optional[List[Dict]],
    grupos_execucao: List[Dict],
    gpkg: str,
    preferidas: Optional[List[Optional[str]]] = None,
    modos: Optional[List[str]] = None,
    feedback: Optional[Dict] = None,
    ligar: bool = True,
) -> Dict:
    """(Re)monta o grupo Feixe no topo do projeto, por tarefa (D-101) e por atividade em produção (D-102).

    `modos` None (o clique no botão de camadas) monta os três modos que a pessoa tem e liga o do papel; uma lista (a
    seta do botão, ou uma ação da barra que precisa do modo) remonta só esses e liga o primeiro, sem mexer nos outros
    subgrupos já montados (D-197).

    - Execução, do workspace `gpkg` (C4): Minhas cargas e Minhas folhas, só das passagens abertas, num subgrupo por
      atividade; só o da atividade ativa fica ligado (D-195): a que estava ativa antes de recarregar, senão a primeira
      de `preferidas` (a da carga atual), senão a primeira com pendência. Funciona sem a CCAR.
    - Controle de qualidade, do workspace: uma camada Amostras e uma Ocorrências (e Meus lotes), filtradas pelo
      elemento ativo, com o tema e o elemento no nome (D-197).
    - Supervisão (só supervisor), da CCAR: um subgrupo por atividade em produção na UF (as de CQ de um tema juntas),
      um ligado por vez. Só o ligado vem com as camadas (Lotes, Cargas por responsável e Cargas a atribuir); os outros
      ficam vazios e se enchem quando alguém os liga na árvore (`acompanhar_supervisao`). `grupos_supervisao` None = a
      CCAR não respondeu: o grupo vem sem a Supervisão.

    O grupo Feedback do CQ (D-208) não é modo: vem na montagem toda e, montando só um modo, quando ainda não existe.
    `feedback` traz as camadas base das ocorrências (`dados.feedback.camadas_base`), ou None sem a CCAR.

    `ligar` False (a sincronização trouxe uma atividade nova, D-213) remonta os `modos` sem trocar o modo ligado:
    quem está avaliando continua no Avaliar.

    `grupos_*` vêm de `dados.grupos` (a execução, de `dados.local.grupos`); `responsaveis` de
    `dados.grupos.responsaveis` (por atividade). Devolve o modo ligado, os modos montados e o nome de cada camada.
    """
    uf = eu.get("uf")
    supervisor = "supervisor" in (eu.get("papeis") or []) and grupos_supervisao is not None
    pedidos = list(modos) if modos else list(MODOS)
    if supervisor and "supervisao" in pedidos and not authcfg:
        raise RuntimeError("usuário e senha ainda não configurados")
    projeto = QgsProject.instance()
    raiz = projeto.layerTreeRoot()
    grupo = raiz.findGroup(GRUPO)
    ativa_antes, elemento_antes, sup_antes = chave_ativa(), elemento_ativo(), _supervisao_ativa()
    modo_antes = modo_atual()
    if modos is None and grupo is not None:
        projeto.removeMapLayers([c.layerId() for c in grupo.findLayers()])
        raiz.removeChildNode(grupo)
        grupo = None
    if modos is None:
        projeto.removeMapLayers([c.id() for c in _auxiliares()])
    else:
        for chave in pedidos:
            if grupo is not None:
                _remover_modo(grupo, chave)
    if grupo is None:
        grupo = raiz.insertGroup(0, GRUPO)
    carregadas: List[QgsVectorLayer] = []

    # As views juntadas (folha e progresso de Minhas cargas; status e plano das amostras; folha e amostra das
    # ocorrências): no projeto (para a junção sobreviver a salvar e abrir o projeto), fora da árvore, e só as usadas.
    # Montando só um modo, as que já estão no projeto são relidas e reaproveitadas.
    infos = _Infos(gpkg, renovar=True)
    plano = lgrupos.plano_execucao(grupos_execucao or [])
    if "execucao" in pedidos:
        _montar_execucao(_sub_do_modo(grupo, "execucao"), plano, gpkg, infos, carregadas)
        pendentes = {g["chave"]: (g.get("pendentes") or {}).get("total", 0) for g in grupos_execucao}
        chaves = [x["chave"] for x in subgrupos_execucao()]
        ativar(lgrupos.escolher_ativa(chaves, [ativa_antes, *(preferidas or [])], pendentes))
    if "cq" in pedidos:
        elementos = [
            {"id_atividade": int(e["id_atividade"]), "tema": s["rotulo"].split(" · ", 1)[-1], "elemento": e["elemento"]}
            for s in plano if s["tipo"] == "cq" for e in s["elementos"]
        ]  # fmt: skip
        if elementos:
            _montar_cq(_sub_do_modo(grupo, "cq"), elementos, gpkg, infos, carregadas)
            # O elemento ativo (D-196): o de antes de recarregar, senão o primeiro com amostra por avaliar.
            falta = {f"e-{e['id_atividade']}": e.get("pendentes", 0) for g in grupos_execucao
                     for e in g.get("elementos") or []}  # fmt: skip
            escolhido = lgrupos.escolher_ativa([f"e-{e['id_atividade']}" for e in elementos], [
                None if elemento_antes is None else f"e-{elemento_antes}"], falta)  # fmt: skip
            ativar_elemento(int(escolhido[2:]) if escolhido else None)
    if supervisor and "supervisao" in pedidos:
        _montar_supervisao(_sub_do_modo(grupo, "supervisao"), amb, authcfg, uf, responsaveis, grupos_supervisao,
                           sup_antes, carregadas)  # fmt: skip

    fb = montar_feedback(gpkg, amb, authcfg, feedback) if modos is None or not tem_feedback() else None
    if raiz.findGroup(GRUPO) is grupo and not grupo.children():
        raiz.removeChildNode(grupo)  # pediu um modo que não tem (CQ sem amostras): nada de grupo Feixe vazio
    # O modo ligado: o pedido; com tudo, o do papel (supervisão para o supervisor; CQ para quem só tem amostras).
    if not ligar and modo_antes is not None:
        inicial = modo_antes
    elif modos:
        inicial = modos[0]
    elif tem_modo("supervisao"):
        inicial = "supervisao"
    elif tem_modo("cq") and not _sub_do_modo_existente("execucao"):
        inicial = "cq"
    else:
        inicial = "execucao"
    try:
        escolhido = modo(inicial)
        sem_modo = None
    except RuntimeError as e:
        escolhido, sem_modo = modo_atual(), _SEM_MODO.get(inicial, str(e))
    return {
        "modo": escolhido,
        "sem_modo": sem_modo,
        "modos": [c for c in MODOS if tem_modo(c)],
        "ativa": chave_ativa(),
        "elemento": elemento_ativo(),
        "grupos": {"execucao": [g["rotulo"] for g in grupos_execucao],
                   "supervisao": [g["rotulo"] for g in grupos_supervisao] if supervisor else []},
        "camadas": [{"nome": c.name()} for c in carregadas],
        "feedback": fb,
    }  # fmt: skip


def _sub_do_modo_existente(chave: str) -> bool:
    """O subgrupo do modo existe e tem alguma camada (a Execução de quem só avalia fica vazia)."""
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    sub = grupo.findGroup(MODOS[chave]) if grupo is not None else None
    return sub is not None and bool(sub.findLayers())


def _por(sub: QgsLayerTreeGroup, camada: QgsVectorLayer, papel_: str, carregadas: List, visivel: bool = True) -> None:
    camada.setCustomProperty(_PAPEL, papel_)
    QgsProject.instance().addMapLayer(camada, False)
    sub.addLayer(camada).setItemVisibilityChecked(visivel)
    carregadas.append(camada)


def _montar_execucao(execucao: QgsLayerTreeGroup, plano: List[Dict], gpkg: str, infos: _Infos, carregadas) -> None:
    """Os subgrupos da Execução (produção e correção de inspeção), do workspace. A ciência não fica aqui: tem o
    grupo Feedback do CQ, fora dos modos (D-208)."""
    from . import formularios

    for spec in plano:
        if spec["tipo"] == "cq":
            continue
        sub = execucao if spec["rotulo"] is None else execucao.addGroup(spec["rotulo"])
        atividades = spec["atividades"]
        if spec["chave"]:
            sub.setCustomProperty(_CHAVE, spec["chave"])
            sub.setCustomProperty(_ATIVIDADES, ",".join(str(int(i)) for i in atividades))
        if spec["tipo"] == "correcao":
            # Correção de inspeção (D5): as ocorrências da folha, de todas as revisões; as tratadas desligadas.
            sub.setCustomProperty(_PAPEL, "correcao")
            pend = _camada_ocorrencias(gpkg, infos, NOME_PENDENTES, "correcao_pendentes",
                                       lgrupos.filtro_correcao(False, atividades))  # fmt: skip
            _por(sub, pend, "correcao_pendentes", carregadas)
            trat = _camada_ocorrencias(gpkg, infos, NOME_TRATADAS, "correcao_tratadas",
                                       lgrupos.filtro_correcao(True, atividades))  # fmt: skip
            _por(sub, trat, "correcao_tratadas", carregadas, False)
            if spec["cargas"]:
                minhas = _camada_minhas(gpkg, infos, atividades)
                _por(sub, minhas, "minhas_cargas", carregadas)
            folhas = _camada_gpkg(gpkg, VW_MINHAS_FOLHAS, "Meus lotes", _filtro_minhas_folhas(atividades))
            _estilo_minhas_folhas(folhas)
            formularios.folhas_cq(folhas)
            _por(sub, folhas, "minhas_folhas", carregadas)
            continue
        if spec["correcoes"]:
            corr = _camada_ocorrencias(gpkg, infos, NOME_CORRECOES, "correcoes",
                                       lgrupos.filtro_correcoes(atividades))  # fmt: skip
            _por(sub, corr, "correcoes", carregadas, _tem_feicao(corr))
        minhas = _camada_minhas(gpkg, infos, atividades)
        _por(sub, minhas, "minhas_cargas", carregadas)
        folhas = _camada_gpkg(gpkg, VW_MINHAS_FOLHAS, "Meus lotes", _filtro_minhas_folhas(atividades))
        _estilo_minhas_folhas(folhas)
        formularios.minhas_folhas(folhas, minhas.id())
        _por(sub, folhas, "minhas_folhas", carregadas)


def _camada_minhas(gpkg: str, infos: _Infos, atividades: Optional[List[int]]) -> QgsVectorLayer:
    from . import formularios

    minhas = _camada_gpkg(gpkg, "carga_trabalho", "Minhas cargas", _filtro_minhas(atividades))
    _juntar_info(minhas, infos.de(PAPEL_INFO))
    estilo_minhas(minhas)
    formularios.minhas_cargas(minhas)
    _esconder_colunas(minhas)
    return minhas


def _montar_cq(controle: QgsLayerTreeGroup, elementos: List[Dict], gpkg: str, infos: _Infos, carregadas) -> None:
    """Controle de qualidade (D-197): uma camada Ocorrências, uma Amostras e uma Meus lotes, que mostram só o elemento
    ativo (`ativar_elemento` troca o filtro e o nome). Os elementos ficam guardados no grupo, na ordem da barra."""
    from . import formularios

    controle.setCustomProperty(_PAPEL, "cq")
    controle.setCustomProperty(_ELEMENTOS, json.dumps(elementos, ensure_ascii=False))
    primeiro = elementos[0]["id_atividade"]
    oc = _camada_ocorrencias(gpkg, infos, "Ocorrências", "ocorrencias", lgrupos.filtro_ocorrencias(primeiro))
    _por(controle, oc, "ocorrencias", carregadas)
    am = _camada_gpkg(gpkg, "carga_trabalho", "Amostras", lgrupos.filtro_amostras(primeiro))
    _juntar_info(am, infos.de(PAPEL_INFO_AMOSTRA))
    estilo_amostras(am)
    formularios.amostras(am)
    _esconder_colunas(am)
    am.setReadOnly(True)  # a avaliação vai pelas ações (camada e barra), nunca pelo buffer do QGIS
    _por(controle, am, "amostras", carregadas)
    folhas = _camada_gpkg(gpkg, VW_MINHAS_FOLHAS, "Meus lotes", _filtro_minhas_folhas([primeiro]))
    _estilo_minhas_folhas(folhas)
    formularios.folhas_cq(folhas)
    _por(controle, folhas, "minhas_folhas", carregadas)
    controle.removeCustomProperty(_ATIVA)


def _montar_supervisao(sup: QgsLayerTreeGroup, amb, authcfg, uf, responsaveis, grupos_supervisao, antes,
                       carregadas) -> None:  # fmt: skip
    """Um subgrupo por atividade em produção, vazio, com o que precisa para se encher guardado nele; só o ligado (o
    de antes de recarregar, senão o de mais lotes) vem com as camadas."""
    contas = sorted({r["conta"] for r in responsaveis})
    cores = dict(zip(contas, cores_distintas(len(contas))))
    for g in grupos_supervisao:
        sub = sup.addGroup(g["rotulo"])
        sub.setCustomProperty(_PAPEL, g["chave"])
        pessoas: Dict[str, Dict] = {}
        for r in responsaveis:
            if r["id_atividade"] in g["atividades"]:
                p = pessoas.setdefault(
                    r["conta"], {"conta": r["conta"], "nome": r["nome"], "pendentes": 0, "na_fila": 0}
                )
                p["pendentes"] += r["pendentes"]
                p["na_fila"] += r.get("na_fila") or 0
        spec = {
            "uf": uf, "atividades": [int(i) for i in g["atividades"]],
            "pessoas": sorted(pessoas.values(), key=lambda p: p["nome"]),
            "cores": {c: cores[c].name() for c in pessoas},
        }  # fmt: skip
        sub.setCustomProperty(_SPEC, json.dumps(spec, ensure_ascii=False))
        sub.setItemVisibilityChecked(False)
        sub.setExpanded(False)
    chaves = [g["chave"] for g in grupos_supervisao]
    lotes = {g["chave"]: g.get("lotes", 0) for g in grupos_supervisao}
    escolhida = antes if antes in chaves else (max(chaves, key=lambda c: lotes[c]) if chaves else None)
    if escolhida is not None:
        carregadas.extend(_ligar_supervisao(sup, escolhida, amb, authcfg))


def _supervisao() -> Optional[QgsLayerTreeGroup]:
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    return grupo.findGroup(SUPERVISAO) if grupo is not None else None


def _supervisao_ativa() -> Optional[str]:
    sup = _supervisao()
    v = sup.customProperty(_ATIVA) if sup is not None else None
    return str(v) if v else None


def _ligar_supervisao(sup: QgsLayerTreeGroup, chave: str, amb, authcfg) -> List[QgsVectorLayer]:
    """Liga (e abre) só o subgrupo `chave` da Supervisão; se ele ainda está vazio, monta as camadas dele da CCAR.
    Devolve as camadas criadas."""
    criadas: List[QgsVectorLayer] = []
    alvo = None
    for sub in sup.children():
        if not isinstance(sub, QgsLayerTreeGroup):
            continue
        meu = sub.customProperty(_PAPEL) == chave
        alvo = sub if meu else alvo
        if sub.itemVisibilityChecked() != meu:
            sub.setItemVisibilityChecked(meu)
        sub.setExpanded(meu)
    if alvo is None:
        return criadas
    sup.setCustomProperty(_ATIVA, chave)
    if not alvo.findLayers():
        criadas = _preencher_supervisao(alvo, amb, authcfg)
    return criadas


def _preencher_supervisao(sub: QgsLayerTreeGroup, amb, authcfg) -> List[QgsVectorLayer]:
    """As camadas de um subgrupo da Supervisão, da CCAR: Lotes, Cargas por responsável (concluídas desmarcadas;
    estilo alternativo por situação) e Cargas a atribuir."""
    from . import formularios

    if not authcfg:
        raise RuntimeError("usuário e senha ainda não configurados")
    try:
        spec = json.loads(sub.customProperty(_SPEC) or "")
    except ValueError:
        raise RuntimeError("carregue as camadas do Feixe de novo") from None
    uf, atividades = spec.get("uf"), spec["atividades"]
    # As três da CCAR antes de pôr qualquer uma na árvore: se a conexão cair no meio, o subgrupo fica vazio (e se
    # enche na próxima vez que for ligado), nunca pela metade.
    f = _camada(amb, authcfg, "Lotes", "ctrl_lote", "id_lote", _folhas_do_grupo(uf, atividades), "folhas.qml")
    resp = _camada(amb, authcfg, "Cargas por responsável", "vw_carga_supervisao", "id",
                   _cargas_do_grupo(uf, atividades, True))  # fmt: skip
    livres = _camada(amb, authcfg, "Cargas a atribuir", "vw_carga_supervisao", "id",
                     _cargas_do_grupo(uf, atividades, False))  # fmt: skip
    formularios.folhas_supervisao(f)
    cores = {c: QColor(v) for c, v in (spec.get("cores") or {}).items()}
    estilos_cargas(resp, spec.get("pessoas") or [], cores)
    formularios.cargas_supervisao(resp)
    _a_atribuir(livres)
    formularios.cargas_supervisao(livres)
    criadas: List[QgsVectorLayer] = []
    _por(sub, f, "folhas", criadas)
    _por(sub, resp, "cargas_responsavel", criadas)
    _por(sub, livres, "cargas_a_atribuir", criadas)
    return criadas


def acompanhar_supervisao(amb, authcfg) -> Optional[str]:
    """A árvore mudou: quem ligou outro subgrupo da Supervisão escolheu outra atividade. Ele fica o único ligado (as
    atividades são exclusivas, como na Execução) e, se ainda estava vazio, ganha as camadas da CCAR. Devolve o rótulo
    do subgrupo que passou a ser o ligado, ou None. Sem a CCAR, levanta o erro da conexão (o subgrupo fica vazio)."""
    sup = _supervisao()
    if sup is None:
        return None
    atual = _supervisao_ativa()
    outro = next((s for s in sup.children() if isinstance(s, QgsLayerTreeGroup) and s.itemVisibilityChecked()
                  and s.customProperty(_PAPEL) != atual), None)  # fmt: skip
    if outro is None:
        return None
    try:
        _ligar_supervisao(sup, str(outro.customProperty(_PAPEL)), amb, authcfg)
    except Exception:
        # Volta para a anterior (já cheia, sem ir à CCAR) e o subgrupo que falhou fica desligado: ligar de novo tenta
        # de novo, e o sinal da árvore não fica tentando sozinho.
        sup.removeCustomProperty(_ATIVA)
        anterior = next((s for s in sup.children() if s.customProperty(_PAPEL) == atual and s.findLayers()), None)
        for s in sup.children():
            if isinstance(s, QgsLayerTreeGroup):
                s.setItemVisibilityChecked(s is anterior)
                s.setExpanded(s is anterior)
        if anterior is not None:
            sup.setCustomProperty(_ATIVA, atual)
        raise
    return outro.name()


def _auxiliares() -> List[QgsVectorLayer]:
    """Camadas do Feixe fora da árvore (as views juntadas)."""
    return [c for c in QgsProject.instance().mapLayers().values() if c.customProperty(_PAPEL) in _INFOS]


class _Infos:
    """As views juntadas de uma montagem, criadas na primeira vez que uma camada pede (ou reaproveitadas do projeto,
    quando a camada nasce depois da montagem: ocorrências para ciência que chegaram pela sincronização, ou um modo
    montado sozinho). `renovar`: a reaproveitada é relida uma vez (a junção nova lê a view como ela está agora)."""

    def __init__(self, gpkg: str, renovar: bool = False):
        self.gpkg = gpkg
        self.renovar = renovar
        self._camadas: Dict[str, QgsVectorLayer] = {}

    def de(self, papel_: str) -> QgsVectorLayer:
        if papel_ not in self._camadas:
            existente = next((c for c in _auxiliares() if c.customProperty(_PAPEL) == papel_), None)
            if existente is not None:
                if self.renovar:
                    existente.dataProvider().reloadData()
                self._camadas[papel_] = existente
            else:
                vw, nome = _INFOS[papel_]
                info = _camada_gpkg(self.gpkg, vw, nome)
                info.setCustomProperty(_PAPEL, papel_)
                QgsProject.instance().addMapLayer(info, False)
                self._camadas[papel_] = info
        return self._camadas[papel_]


def _camada_ocorrencias(gpkg: str, infos: _Infos, nome: str, papel_: str, filtro: str) -> QgsVectorLayer:
    from . import formularios

    camada = _camada_gpkg(gpkg, "cq_inspecao", nome, filtro)
    _juntar_info(camada, infos.de(PAPEL_INFO_OCORRENCIA), "uuid")
    estilo_ocorrencias(camada, papel_)
    formularios.ocorrencias(camada, papel_)
    _esconder_colunas(camada)
    if papel_ != "ocorrencias":
        camada.setReadOnly(True)  # ciência e correção são só leitura; o Ciente é ação (camada e barra)
    return camada


def camada_ciencia_nova(gpkg: str, infos: Optional[_Infos] = None) -> Optional[QgsVectorLayer]:
    """Ocorrências para ciência, só se houver alguma (o operador que nunca recebeu ocorrência não ganha camada
    vazia). Uma camada só: a vazia é descartada antes de entrar no projeto."""
    camada = _camada_gpkg(gpkg, "cq_inspecao", NOME_CIENCIA, lgrupos.filtro_ciencia())
    if not _tem_feicao(camada):
        return None
    from . import formularios

    _juntar_info(camada, (infos or _Infos(gpkg)).de(PAPEL_INFO_OCORRENCIA), "uuid")
    estilo_ocorrencias(camada, "ocorrencias_ciencia")
    formularios.ocorrencias(camada, "ocorrencias_ciencia")
    _esconder_colunas(camada)
    camada.setReadOnly(True)
    return camada


def _camada_cientes(gpkg: str, infos: Optional[_Infos] = None) -> Optional[QgsVectorLayer]:
    """Com ciência: as que dei nos últimos dias (cinza, desligada), para reler depois. Só se houver alguma."""
    camada = _camada_gpkg(gpkg, "cq_inspecao", NOME_CIENTES, lgrupos.filtro_cientes())
    if not _tem_feicao(camada):
        return None
    from . import formularios

    _juntar_info(camada, (infos or _Infos(gpkg)).de(PAPEL_INFO_OCORRENCIA), "uuid")
    estilo_ocorrencias(camada, "ocorrencias_cientes")
    formularios.ocorrencias(camada, "ocorrencias_cientes")
    _esconder_colunas(camada)
    camada.setReadOnly(True)
    return camada


def _uri_base(amb: Ambiente, authcfg: str, b: Dict) -> str:
    u = QgsDataSourceUri()
    u.setConnection(amb.host, str(amb.porta), amb.banco, "", "", _modo_ssl(amb.sslmode), authcfg)
    u.setDataSource(b["esquema"], b["camada"], b["geom"], b.get("filtro") or "", b.get("chave") or "")
    if b.get("srid"):
        u.setSrid(str(b["srid"]))
    tipo = QgsWkbTypes.parseType(str(b.get("tipo") or ""))
    if tipo != QgsWkbTypes.Unknown:
        u.setWkbType(tipo)
    u.setUseEstimatedMetadata(True)
    u.setParam("checkPrimaryKeyUnicity", "0")
    return u.uri(False)


def _camada_base(amb: Ambiente, authcfg: str, b: Dict) -> QgsVectorLayer:
    """Uma camada base (a EDGV que o avaliador inspecionou), da CCAR, filtrada pela extensão dos lotes das
    ocorrências e só leitura: a ciência não corrige (D-66)."""
    camada = QgsVectorLayer(_uri_base(amb, authcfg, b), b["camada"], "postgres")
    if not camada.isValid():
        raise RuntimeError(f"camada base {b['esquema']}.{b['camada']}: {camada.dataProvider().error().message()}")
    camada.setReadOnly(True)
    simbolo = QgsSymbol.defaultSymbol(camada.geometryType())
    if simbolo is not None:  # cor fixa: a camada é remontada a cada sincronização, e a cor sorteada mudaria
        simbolo.setColor(QColor(COR_BASE))
        camada.setRenderer(QgsSingleSymbolRenderer(simbolo))
    return camada


def _feedback() -> Optional[QgsLayerTreeGroup]:
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    return grupo.findGroup(FEEDBACK) if grupo is not None else None


def tem_feedback() -> bool:
    return _feedback() is not None


def montar_feedback(gpkg: str, amb: Optional[Ambiente] = None, authcfg: str = "",
                    base: Optional[Dict] = None) -> Dict:  # fmt: skip
    """(Re)monta o grupo Feedback do CQ (D-208), no topo do grupo Feixe e fora dos modos: trocar de modo ou de
    atividade não o desliga. Ocorrências para ciência (ligada), Com ciência (desligada) e, com a CCAR respondendo, as
    Camadas base em que o avaliador as registrou (`dados.feedback.camadas_base`).
    Sem ocorrência para mostrar, o grupo sai. Devolve as contagens, as camadas base e os erros de carregar a base."""
    projeto = QgsProject.instance()
    raiz = projeto.layerTreeRoot()
    grupo = raiz.findGroup(GRUPO)
    antigo = grupo.findGroup(FEEDBACK) if grupo is not None else None
    ligado = antigo.itemVisibilityChecked() if antigo is not None else True
    if antigo is not None:
        projeto.removeMapLayers([c.layerId() for c in antigo.findLayers()])
        grupo.removeChildNode(antigo)
    infos = _Infos(gpkg, renovar=True)
    ciencia = camada_ciencia_nova(gpkg, infos)
    cientes = _camada_cientes(gpkg, infos)
    saida: Dict = {"pendentes": 0, "cientes": 0, "base": [], "erros": []}
    if ciencia is None and cientes is None:
        if grupo is not None and not grupo.children():
            raiz.removeChildNode(grupo)
        return saida
    if grupo is None:
        grupo = raiz.insertGroup(0, GRUPO)
    fb = grupo.insertGroup(0, FEEDBACK)
    fb.setCustomProperty(_PAPEL, PAPEL_FEEDBACK)
    carregadas: List[QgsVectorLayer] = []
    if ciencia is not None:
        _por(fb, ciencia, "ocorrencias_ciencia", carregadas)
        saida["pendentes"] = ciencia.featureCount()
    if cientes is not None:
        _por(fb, cientes, "ocorrencias_cientes", carregadas, False)
        saida["cientes"] = cientes.featureCount()
    if ciencia is not None and amb is not None and authcfg and (base or {}).get("camadas"):
        sub = fb.addGroup(NOME_BASE)
        sub.setCustomProperty(_PAPEL, "feedback_base")
        for b in base["camadas"]:
            try:
                camada = _camada_base(amb, authcfg, b)
            except RuntimeError as e:
                saida["erros"].append(str(e))
                continue
            _por(sub, camada, "feedback_base", carregadas)
            saida["base"].append(f"{b['esquema']}.{b['camada']}")
        if not sub.children():
            fb.removeChildNode(sub)
    fb.setItemVisibilityChecked(ligado)
    fb.setExpanded(True)
    return saida


def ligar(camada) -> None:
    """Liga a camada na árvore (a de ciência, quando chegam ocorrências)."""
    if camada is None:
        return
    no = QgsProject.instance().layerTreeRoot().findLayer(camada.id())
    if no is not None:
        no.setItemVisibilityChecked(True)


def _controle() -> Optional[QgsLayerTreeGroup]:
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    return grupo.findGroup(CONTROLE) if grupo is not None else None


def _atividade_da(camada) -> Optional[int]:
    v = camada.customProperty(_ATIVIDADE) if isinstance(camada, QgsVectorLayer) else None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def elementos_cq() -> List[Dict]:
    """Os elementos do CQ guardados no grupo Controle de qualidade, na ordem da montagem: chave (`e-<id>`), a
    atividade, o tema, o elemento, o rótulo ("CQ · Hidrografia · Omissão") e se é o ativo (`ligado`)."""
    controle = _controle()
    try:
        lista = json.loads(controle.customProperty(_ELEMENTOS) or "[]") if controle is not None else []
    except ValueError:
        lista = []
    ativo = elemento_ativo()
    return [
        {"chave": f"e-{e['id_atividade']}", "id_atividade": int(e["id_atividade"]), "tema": e["tema"],
         "elemento": e["elemento"], "rotulo": f"CQ · {e['tema']} · {e['elemento']}",
         "ligado": int(e["id_atividade"]) == ativo}
        for e in lista
    ]  # fmt: skip


def elemento_ativo() -> Optional[int]:
    controle = _controle()
    v = controle.customProperty(_ATIVA) if controle is not None else None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def ativa_cq() -> Optional[Dict]:
    """O elemento ativo do CQ; None sem o grupo Controle de qualidade."""
    ida = elemento_ativo()
    return next((e for e in elementos_cq() if e["id_atividade"] == ida), None)


def _camadas_cq() -> List[QgsVectorLayer]:
    controle = _controle()
    return [n.layer() for n in controle.findLayers() if n.layer() is not None] if controle is not None else []


def cq_em_edicao() -> bool:
    """Alguma camada do CQ está em edição (o filtro de uma camada em edição não muda: o elemento fica)."""
    return any(c.isEditable() for c in _camadas_cq())


def execucao_em_edicao() -> bool:
    """Alguma camada da Execução está em edição: remontar a Execução agora jogaria a edição fora (D-213)."""
    ex = _execucao()
    return ex is not None and any(n.layer() is not None and n.layer().isEditable() for n in ex.findLayers())


def ativar_elemento(id_atividade: Optional[int]) -> Optional[Dict]:
    """Faz do elemento o ativo (D-196, D-197): Ocorrências, Amostras e Meus lotes passam a mostrar só ele, com o tema
    e o elemento no nome da camada, para quem avalia saber sempre o que está avaliando. Uma camada de cada também
    acaba com as hachuras de outro elemento por baixo da amostra atual (a mesma célula sorteada em mais de um
    elemento, D-150). Elemento que não está no grupo, ou camada do CQ em edição: nada muda."""
    controle = _controle()
    if controle is None or id_atividade is None:
        return ativa_cq()
    e = next((x for x in elementos_cq() if x["id_atividade"] == int(id_atividade)), None)
    if e is None or cq_em_edicao():
        return ativa_cq()
    ida = int(id_atividade)
    if elemento_ativo() == ida:
        return e
    nome = f"{e['tema']} · {e['elemento']}"
    for c in _camadas_cq():
        p = papel(c)
        if p == "amostras":
            c.setSubsetString(lgrupos.filtro_amostras(ida))
            c.setName(f"Amostras · {nome}")
        elif p == "ocorrencias":
            c.setSubsetString(lgrupos.filtro_ocorrencias(ida))
            c.setName(f"Ocorrências · {nome}")
        elif p == "minhas_folhas":
            c.setSubsetString(_filtro_minhas_folhas([ida]))
            c.setName(f"Meus lotes · {e['tema']}")
        else:
            continue
        c.setCustomProperty(_ATIVIDADE, ida)
        c.removeSelection()
        c.triggerRepaint()
    controle.setCustomProperty(_ATIVA, ida)
    return ativa_cq()


def ligar_elemento(camada) -> None:
    """Liga o elemento da camada (Amostras ou Ocorrências): ele passa a ser o ativo (`ativar_elemento`)."""
    ativar_elemento(_atividade_da(camada))


def atividades_cq_ativas() -> Optional[List[int]]:
    """O elemento que "Próxima amostra" percorre; None sem o grupo do CQ (vale entre todos)."""
    a = ativa_cq()
    return [a["id_atividade"]] if a is not None else None


def _gpkg_do_grupo() -> Optional[str]:
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    for no in grupo.findLayers() if grupo is not None else []:
        if do_workspace(no.layer()):
            return no.layer().source().split("|")[0]
    return None


def modo_atual() -> Optional[str]:
    """Modo ligado agora (execucao, cq ou supervisao), pela visibilidade dos subgrupos; None sem o grupo Feixe."""
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    if grupo is None:
        return None
    for chave, nome in MODOS.items():
        sub = grupo.findGroup(nome)
        if sub is not None and sub.itemVisibilityChecked():
            return chave
    return None


def modo(chave: str) -> str:
    """Liga o subgrupo do modo e desliga (e recolhe) os outros. Só visibilidade: nada é recarregado do banco."""
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    if grupo is None:
        raise RuntimeError("carregue as camadas do Feixe primeiro")
    if grupo.findGroup(MODOS[chave]) is None:
        raise RuntimeError(_SEM_MODO.get(chave, "modo sem camadas"))
    for outra, nome in MODOS.items():
        sub = grupo.findGroup(nome)
        if sub is not None:
            sub.setItemVisibilityChecked(outra == chave)
            sub.setExpanded(outra == chave)
    return chave


# --- atividade ativa (D-195) -----------------------------------------------------------------------------------------


def _execucao() -> Optional[QgsLayerTreeGroup]:
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    return grupo.findGroup(EXECUCAO) if grupo is not None else None


def subgrupos_execucao() -> List[Dict]:
    """Os subgrupos de atividade da Execução, na ordem da árvore: chave, rótulo (o nome do subgrupo), atividades,
    se é correção de inspeção e se está ligado."""
    ex = _execucao()
    saida = []
    for no in ex.children() if ex is not None else []:
        if not isinstance(no, QgsLayerTreeGroup) or not no.customProperty(_CHAVE):
            continue
        ids = [int(i) for i in str(no.customProperty(_ATIVIDADES) or "").split(",") if i]
        saida.append({"chave": str(no.customProperty(_CHAVE)), "rotulo": no.name(), "atividades": ids,
                      "correcao": no.customProperty(_PAPEL) == "correcao",
                      "ligado": no.itemVisibilityChecked()})  # fmt: skip
    return saida


def chave_ativa() -> Optional[str]:
    ex = _execucao()
    v = ex.customProperty(_ATIVA) if ex is not None else None
    return str(v) if v else None


def ativa() -> Optional[Dict]:
    """O subgrupo da atividade ativa; None sem o grupo Feixe ou sem subgrupo de atividade (ninguém com carga)."""
    subs = subgrupos_execucao()
    chave = chave_ativa()
    return next((s for s in subs if s["chave"] == chave), None)


def atividades_ativas() -> Optional[List[int]]:
    """As atividades que "Próxima carga" percorre; None quando não há subgrupo de atividade (vale entre todas)."""
    a = ativa()
    return a["atividades"] if a is not None else None


def chave_da_atividade(id_atividade: Optional[int]) -> Optional[str]:
    """O subgrupo da Execução que tem a atividade (a carga ou a folha que vira a atual leva a atividade junto)."""
    if id_atividade is None:
        return None
    return next((s["chave"] for s in subgrupos_execucao() if int(id_atividade) in s["atividades"]), None)


def ativar(chave: Optional[str]) -> Optional[Dict]:
    """Faz do subgrupo a atividade ativa: só ele fica ligado (e aberto) na Execução. Chave que não existe: nada muda."""
    ex = _execucao()
    subs = subgrupos_execucao()
    if ex is None or chave not in [s["chave"] for s in subs]:
        return ativa()
    ex.setCustomProperty(_ATIVA, chave)
    for no in ex.children():
        if isinstance(no, QgsLayerTreeGroup) and no.customProperty(_CHAVE):
            meu = no.customProperty(_CHAVE) == chave
            if no.itemVisibilityChecked() != meu:
                no.setItemVisibilityChecked(meu)
            no.setExpanded(meu)
    return ativa()


def acompanhar_ativa() -> Optional[str]:
    """A árvore mudou: quem ligou outro subgrupo da Execução escolheu outra atividade; o anterior desliga (um só
    ligado). Devolve "execucao" se a atividade mudou, senão None. No CQ, o elemento se troca pela barra (D-197): há
    uma camada de cada, e ligar ou desligar uma delas não muda o elemento."""
    subs = subgrupos_execucao()
    chave = chave_ativa()
    outros = [s["chave"] for s in subs if s["ligado"] and s["chave"] != chave]
    if outros:
        ativar(outros[0])
        return "execucao"
    return None


# --- Minhas cargas: seleção e recarga (B2) ----------------------------------------------------------------------------


def camadas_minhas() -> List[QgsVectorLayer]:
    """As camadas Minhas cargas do grupo Feixe (uma por atividade, quando a pessoa tem mais de uma)."""
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    if grupo is None:
        return []
    return [
        n.layer() for n in grupo.findLayers()
        if n.layer() is not None and n.layer().customProperty(_PAPEL) == "minhas_cargas"
    ]  # fmt: skip


def camada_minhas() -> Optional[QgsVectorLayer]:
    camadas = camadas_minhas()
    return camadas[0] if camadas else None


def camadas_do_papel(*papeis: str) -> List[QgsVectorLayer]:
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    if grupo is None:
        return []
    return [n.layer() for n in grupo.findLayers() if n.layer() is not None and papel(n.layer()) in papeis]


def camadas_amostras() -> List[QgsVectorLayer]:
    return camadas_do_papel("amostras")


def camada_ciencia() -> Optional[QgsVectorLayer]:
    camadas = camadas_do_papel("ocorrencias_ciencia")
    return camadas[0] if camadas else None


def camada_com_amostra(id_carga: int) -> Optional[QgsVectorLayer]:
    for camada in camadas_amostras():
        if next(camada.getFeatures(f'"id" = {int(id_carga)}'), None) is not None:
            return camada
    return None


def amostra_selecionada() -> Optional[int]:
    """Id da carga de CQ da primeira amostra selecionada (a escolha à mão vale mais que a atual)."""
    for camada in camadas_amostras():
        for f in camada.getSelectedFeatures():
            return int(f["id"])
    return None


def amostra_no_ponto(x: float, y: float) -> Optional[int]:
    """A amostra minha (carga de CQ de passagem aberta) que contém o ponto, em SIRGAS 2000 geográfico: a atual, se o
    ponto cai nela; senão a que estiver sob o clique. Fora de todas: None."""
    from qgis.core import QgsGeometry, QgsPointXY, QgsRectangle

    ponto = QgsGeometry.fromPointXY(QgsPointXY(x, y))
    pedido = QgsFeatureRequest().setFilterRect(QgsRectangle(x, y, x, y))
    achadas = []
    # Só no elemento ativo (D-196): a mesma célula pode estar sorteada em outro elemento, desligado.
    ativo = elemento_ativo()
    for camada in [c for c in camadas_amostras() if ativo is None or _atividade_da(c) == ativo]:
        for f in camada.getFeatures(pedido):
            if f.hasGeometry() and f.geometry().intersects(ponto):
                achadas.append(int(f["id"]))
    atual = amostra_atual()
    if atual in achadas:
        return atual
    return achadas[0] if achadas else None


def ocorrencia_selecionada(*papeis: str) -> Optional[str]:
    """Uuid da primeira ocorrência selecionada nas camadas dos papéis (a ciência: Ocorrências para ciência)."""
    for camada in camadas_do_papel(*(papeis or ("ocorrencias_ciencia",))):
        for f in camada.getSelectedFeatures():
            return str(f["uuid"])
    return None


def camada_com_carga(id_carga: int) -> Optional[QgsVectorLayer]:
    for camada in camadas_minhas():
        if next(camada.getFeatures(f'"id" = {int(id_carga)}'), None) is not None:
            return camada
    return None


def carga_selecionada() -> Optional[int]:
    """Id da primeira carga selecionada em Minhas cargas, ou None (a escolha à mão vale mais que a atual)."""
    for camada in camadas_minhas():
        for f in camada.getSelectedFeatures():
            return int(f["id"])
    return None


_DESATUALIZADA = "feixe/desatualizada"  # camada escondida que deixou de reler: relê quando aparecer (D-197)


def recarregar_cargas(so_workspace: bool = False) -> None:
    """As camadas do grupo Feixe releem a origem: depois de uma escrita da execução (`so_workspace`: só as do
    workspace, que mostram na hora; as da CCAR esperam o push) ou de uma sincronização que mudou algo (todas). Só as
    que estão à vista releem agora (D-197): as escondidas (outro modo, outra atividade, Ocorrências tratadas
    desligada) ficam marcadas e releem quando aparecem (`renovar_desatualizadas`); a sincronização a cada minuto não
    relê mais a supervisão inteira na CCAR. Camada em edição fica como está, para não atrapalhar quem edita; ela
    recarrega quando a edição termina."""
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    if grupo is None:
        return
    renovadas: set = set()
    for no in grupo.findLayers():
        camada = no.layer()
        if not isinstance(camada, QgsVectorLayer) or camada.isEditable():
            continue
        if so_workspace and not do_workspace(camada):
            continue
        if not no.isVisible():
            camada.setCustomProperty(_DESATUALIZADA, True)
            continue
        _reler(camada, renovadas)


def renovar_desatualizadas() -> int:
    """A árvore mudou: as camadas marcadas por `recarregar_cargas` que ficaram à vista releem agora. Devolve quantas."""
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    renovadas: set = set()
    n = 0
    for no in grupo.findLayers() if grupo is not None else []:
        camada = no.layer()
        if not isinstance(camada, QgsVectorLayer) or not camada.customProperty(_DESATUALIZADA):
            continue
        if camada.isEditable() or not no.isVisible():
            continue
        _reler(camada, renovadas)
        n += 1
    return n


def _reler(camada: QgsVectorLayer, renovadas: set) -> None:
    camada.removeCustomProperty(_DESATUALIZADA)
    _renovar_juncoes(camada, renovadas)
    camada.dataProvider().reloadData()
    camada.triggerRepaint()


def _renovar_juncoes(camada: QgsVectorLayer, renovadas: set) -> None:
    """A junção em memória não vê a view mudar: relê a view (uma vez por recarga) e refaz a junção com uma
    `QgsVectorLayerJoinInfo` nova. Devolver a cópia de `vectorJoins()` não serve: ela leva o cache antigo marcado como
    limpo, e o QGIS não relê a view (os valores juntados ficavam os da montagem)."""
    for j in camada.vectorJoins():
        info = j.joinLayer()
        if info is None:
            continue
        if info.id() not in renovadas:
            info.dataProvider().reloadData()
            renovadas.add(info.id())
        camada.removeJoin(j.joinLayerId())
        _juntar_info(camada, info, j.targetFieldName())


def cargas_selecionadas() -> Dict:
    """Ids das cargas selecionadas nas camadas de cargas do grupo Feixe."""
    grupo = QgsProject.instance().layerTreeRoot().findGroup(GRUPO)
    ids, camadas_ = set(), []
    for no in grupo.findLayers() if grupo else []:
        camada = no.layer()
        if not isinstance(camada, QgsVectorLayer) or not camada.selectedFeatureCount():
            continue
        papel = camada.customProperty(_PAPEL)
        if papel not in ("minhas_cargas", "cargas_responsavel", "cargas_a_atribuir"):
            continue  # não é camada de cargas (Folhas, Minhas folhas)
        ids.update(int(f["id"]) for f in camada.getSelectedFeatures())
        camadas_.append(camada.name())
    return {"ids": sorted(ids), "camadas": camadas_}


# --- Malha de folhas para escolher no mapa (Novas folhas) ---------------------------------------------------------

NOME_MALHA = "Folhas 1:100.000 · escolher"
ESCOLHIDA, NO_FEIXE, LIVRE = "escolhida", "no_feixe", "livre"


def camada_malha() -> Optional[QgsVectorLayer]:
    for camada in QgsProject.instance().mapLayersByName(NOME_MALHA):
        if camada.customProperty(_PAPEL) == "malha_folhas":
            return camada
    return None


def remover_malha() -> None:
    camada = camada_malha()
    if camada is not None:
        QgsProject.instance().removeMapLayer(camada.id())


def _valor(v):
    """Atributo de feição como valor Python: no QGIS 3.22 a 3.28, atributo nulo volta como QVariant nulo, que não vira
    JSON nem compara com None."""
    from qgis.PyQt.QtCore import QVariant

    if isinstance(v, QVariant):
        return None if v.isNull() else v.value()
    return v


def _estado(id_folha: int, no_feixe: Dict[int, str], escolhidas: set) -> str:
    if id_folha in escolhidas:
        return ESCOLHIDA
    return NO_FEIXE if id_folha in no_feixe else LIVRE


def _estilo_malha(camada: QgsVectorLayer) -> None:
    camada.setRenderer(
        _regras(
            [
                (
                    "Escolhidas agora",
                    f"\"estado\" = '{ESCOLHIDA}'",
                    QgsFillSymbol.createSimple(
                        {"color": "19,81,180,110", "outline_color": "#0C326F", "outline_width": "0.6"}
                    ),
                    True,
                ),
                (
                    "Já no Feixe",
                    f"\"estado\" = '{NO_FEIXE}'",
                    _simbolo(_hachura("#5C6B7A", 45, 1.6, 0.25, 0.7), _contorno("#5C6B7A", 0.4)),
                    True,
                ),
                ("Livres", f"\"estado\" = '{LIVRE}'", _simbolo(_contorno("#8A96A3", 0.25, 0.9)), True),
            ]
        )  # fmt: skip
    )
    rot = QgsPalLayerSettings()
    rot.isExpression = True
    rot.fieldName = '"cd_mi" || if("rotulo" IS NOT NULL, \'\\n\' || "rotulo", \'\')'
    rot.scaleVisibility = True
    rot.maximumScale, rot.minimumScale = 1, 4_000_000  # o país inteiro com 3 mil rótulos não se lê
    fmt = QgsTextFormat()
    fmt.setSize(9)
    fmt.setColor(QColor("#1B2733"))
    buf = QgsTextBufferSettings()
    buf.setEnabled(True)
    buf.setSize(0.8)
    buf.setColor(QColor("white"))
    fmt.setBuffer(buf)
    rot.setFormat(fmt)
    camada.setLabeling(QgsVectorLayerSimpleLabeling(rot))
    camada.setLabelsEnabled(True)


def mostrar_malha(folhas: List[Dict], no_feixe: Dict[int, str], escolhidas: List[int]) -> QgsVectorLayer:
    """Camada temporária (memória) no topo do projeto com a malha de folhas 1:100.000 e o estado de cada uma:
    escolhida agora (no painel), já no Feixe (o rótulo diz onde ou em que temas) ou livre. Substitui a anterior."""
    from qgis.core import QgsFeature, QgsField, QgsGeometry
    from qgis.PyQt.QtCore import QVariant

    remover_malha()
    camada = QgsVectorLayer("Polygon?crs=EPSG:4674", NOME_MALHA, "memory")
    camada.dataProvider().addAttributes([
        QgsField("id", QVariant.Int), QgsField("cd_mi", QVariant.String), QgsField("nm_carta", QVariant.String),
        QgsField("nomenclatura", QVariant.String), QgsField("estado", QVariant.String),
        QgsField("rotulo", QVariant.String),
    ])  # fmt: skip
    camada.updateFields()
    marcadas, feicoes = set(escolhidas), []
    for f in folhas:
        feicao = QgsFeature(camada.fields())
        feicao.setGeometry(QgsGeometry.fromWkt(f["wkt"]))
        feicao.setAttributes([
            f["id"], f["cd_mi"], f.get("nm_carta"), f.get("nomenclatura"), _estado(f["id"], no_feixe, marcadas),
            no_feixe.get(f["id"]),
        ])  # fmt: skip
        feicoes.append(feicao)
    camada.dataProvider().addFeatures(feicoes)
    camada.updateExtents()
    camada.setCustomProperty(_PAPEL, "malha_folhas")
    _estilo_malha(camada)
    QgsProject.instance().addMapLayer(camada, False)
    QgsProject.instance().layerTreeRoot().insertLayer(0, camada)
    return camada


def marcar_malha(no_feixe: Dict[int, str], escolhidas: List[int]) -> None:
    """Atualiza o estado das folhas da malha (o painel mudou a lista, ou o fluxo, que muda o que já está no Feixe)."""
    camada = camada_malha()
    if camada is None:
        return
    marcadas = set(escolhidas)
    i_estado, i_rotulo = camada.fields().indexOf("estado"), camada.fields().indexOf("rotulo")
    mudancas = {}
    for f in camada.getFeatures():
        novo = {i_estado: _estado(f["id"], no_feixe, marcadas), i_rotulo: no_feixe.get(f["id"])}
        if _valor(f["estado"]) != novo[i_estado] or _valor(f["rotulo"]) != novo[i_rotulo]:
            mudancas[f.id()] = novo
    if mudancas:
        camada.dataProvider().changeAttributeValues(mudancas)
        camada.triggerRepaint()


def folhas_da_malha(geometria, so_cobertas: bool = False) -> List[Dict]:
    """Folhas da malha que tocam a geometria (ponto ou retângulo, já no SIRGAS 2000 geográfico). `so_cobertas`: só as
    que a geometria cobre em parte de fato; encostar na borda de uma folha vizinha não conta."""
    from qgis.core import QgsFeatureRequest

    camada = camada_malha()
    if camada is None:
        return []
    pedido = QgsFeatureRequest().setFilterRect(geometria.boundingBox())
    return [
        {k: _valor(f[k]) for k in ("id", "cd_mi", "nm_carta", "estado", "rotulo")}
        for f in camada.getFeatures(pedido)
        if f.geometry().intersects(geometria)
        and (not so_cobertas or f.geometry().intersection(geometria).area() > 1e-9)
    ]
