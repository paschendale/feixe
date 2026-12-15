"""O lado do QGIS da base offline: achar as camadas de banco do projeto, a área, copiar para o pacote, trocar a fonte
das camadas, o indicador na árvore e as credenciais de cada conexão.

O menos invasivo possível: só as camadas de banco trocam de fonte (`setDataSource`), e ficam iguais o id da camada,
o grupo, a ordem, o nome, o estilo, os rótulos, o formulário, as listas de valores e a aderência. O filtro da camada
é aplicado na cópia (o pacote já vem filtrado) e volta com a fonte original. A marca de offline é um indicador do
QGIS na linha da camada, que não é salvo no projeto; a única marca no arquivo, se ele for salvo offline, é a
propriedade `feixe/base_offline` com as fontes originais, apagada no Devolver.

Roda na thread principal (toca camadas e projeto), menos `params_conexao` já resolvidos, que vão para o psycopg2.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from qgis.core import (
    QgsApplication,
    QgsAuthMethodConfig,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCredentials,
    QgsDataProvider,
    QgsDataSourceUri,
    QgsEditorWidgetSetup,
    QgsFeatureRequest,
    QgsFieldConstraints,
    QgsFields,
    QgsGeometry,
    QgsProject,
    QgsVectorDataProvider,
    QgsVectorFileWriter,
    QgsVectorLayer,
)

from ..sync.geometria import wkb_do_blob
from . import pacote as pac

PROPRIEDADE = ("feixe", "base_offline")
TITULO_SENHA = "Feixe: senha para enviar as edições"
CAMPO_FID = "feixe_fid"  # o fid do GeoPackage, escondido no formulário
MARGEM_M = 4000  # 4 km em volta das folhas
GRUPO_FEIXE = "Feixe"
# Albers equivalente sobre SIRGAS2000, o da grade estatística (`core/grade.py`): o buffer é em metros.
ALBERS = (
    "+proj=aea +lat_0=-12 +lon_0=-54 +lat_1=-2 +lat_2=-22 +x_0=5000000 +y_0=10000000 +ellps=GRS80 "
    "+towgs84=0,0,0,0,0,0,0 +units=m +no_defs"
)
SIRGAS = "EPSG:4674"

_SSL = {
    "SslPrefer": "prefer", "SslDisable": "disable", "SslAllow": "allow", "SslRequire": "require",
    "SslVerifyCa": "verify-ca", "SslVerifyFull": "verify-full",
}  # fmt: skip


# --- camadas do projeto ---------------------------------------------------------------------------------------------
@dataclass
class CamadaBanco:
    """Uma camada PostgreSQL do projeto, como o diálogo Trabalhar offline a mostra."""

    camada: QgsVectorLayer
    uri: QgsDataSourceUri
    editavel: bool
    motivo: str = ""  # por que vai só leitura
    feicoes: Optional[int] = None  # dentro da área

    @property
    def conexao(self) -> Dict[str, Any]:
        return conexao(self.uri)

    @property
    def chave_conexao(self) -> str:
        return chave_conexao(self.conexao)


def conexao(uri: QgsDataSourceUri) -> Dict[str, Any]:
    """A conexão da camada, sem senha (vai para o pacote e para a propriedade do projeto)."""
    nome = getattr(uri.sslMode(), "name", None) or ""
    if not nome:
        for k in _SSL:
            if getattr(QgsDataSourceUri, k, None) == uri.sslMode():
                nome = k
    return {
        "host": uri.host(), "port": uri.port(), "dbname": uri.database(), "user": uri.username(),
        "service": uri.service(), "authcfg": uri.authConfigId(), "sslmode": _SSL.get(nome, ""),
    }  # fmt: skip


def chave_conexao(c: Dict[str, Any]) -> str:
    if c.get("service"):
        return f"service={c['service']}"
    return f"{c.get('host') or 'localhost'}:{c.get('port') or '5432'}/{c.get('dbname')}"


def _do_feixe(no) -> bool:
    p = no.parent()
    while p is not None:
        if p.name() == GRUPO_FEIXE and p.parent() is not None and p.parent().parent() is None:
            return True
        p = p.parent()
    return False


def _no(camada) -> Optional[Any]:
    return QgsProject.instance().layerTreeRoot().findLayer(camada.id())


def camadas_de_banco(projeto: Optional[QgsProject] = None) -> List[CamadaBanco]:
    """As camadas PostgreSQL do projeto, na ordem da árvore, fora as do grupo Feixe (já offline pelo workspace)."""
    projeto = projeto or QgsProject.instance()
    saida: List[CamadaBanco] = []
    for no in projeto.layerTreeRoot().findLayers():
        camada = no.layer()
        if not isinstance(camada, QgsVectorLayer) or camada.providerType() != "postgres" or not camada.isValid():
            continue
        if _do_feixe(no) or camada.customProperty("feixe/papel"):
            continue
        uri = QgsDataSourceUri(camada.source())
        editavel, motivo = True, ""
        caps = camada.dataProvider().capabilities()
        precisa = (QgsVectorDataProvider.AddFeatures | QgsVectorDataProvider.ChangeAttributeValues
                   | QgsVectorDataProvider.DeleteFeatures)  # fmt: skip
        sem_chave = not uri.keyColumn() or "," in uri.keyColumn() or uri.table()[:1] == "("
        if camada.readOnly() or (caps & precisa) != precisa or sem_chave:
            editavel, motivo = False, "só para ver"
        saida.append(CamadaBanco(camada, uri, editavel, motivo))
    return saida


def em_edicao(camadas) -> List[str]:
    """Nomes das camadas com edição não salva."""
    return [c.name() for c in com_edicao(camadas)]


def com_edicao(camadas) -> list:
    """As camadas com edição não salva."""
    return [c for c in camadas if c.isEditable() and c.isModified()]


def salvar_edicoes(camadas) -> List[Tuple[str, str]]:
    """Salva as edições pendentes das camadas, como o "Salvar edições" do QGIS (a edição fecha). Volta [(camada,
    erro)] das que não salvaram (o QGIS deixa a edição aberta nelas)."""
    falhas = []
    for c in com_edicao(camadas):
        if not c.commitChanges():
            falhas.append((c.name(), "; ".join(c.commitErrors())))
    return falhas


# --- área -----------------------------------------------------------------------------------------------------------
def area(folhas: List[Dict]) -> Optional[QgsGeometry]:
    """A união das folhas (`geoms` de `folhas_da_fila`: blobs do GeoPackage, em SIRGAS2000) com 4 km em volta, em
    SIRGAS2000."""
    geoms = []
    for f in folhas:
        for blob in f["geoms"]:
            g = QgsGeometry()
            g.fromWkb(wkb_do_blob(blob))
            if not g.isEmpty():
                geoms.append(g)
    if not geoms:
        return None
    uniao = QgsGeometry.unaryUnion(geoms)
    sirgas = QgsCoordinateReferenceSystem(SIRGAS)
    albers = QgsCoordinateReferenceSystem.fromProj(ALBERS)
    ida = QgsCoordinateTransform(sirgas, albers, QgsProject.instance())
    volta = QgsCoordinateTransform(albers, sirgas, QgsProject.instance())
    g = QgsGeometry(uniao)
    g.transform(ida)
    g = g.buffer(MARGEM_M, 8)
    g.transform(volta)
    return g


def _na_camada(area_: QgsGeometry, camada: QgsVectorLayer) -> QgsGeometry:
    g = QgsGeometry(area_)
    sirgas = QgsCoordinateReferenceSystem(SIRGAS)
    if camada.crs().isValid() and camada.crs() != sirgas:
        g.transform(QgsCoordinateTransform(sirgas, camada.crs(), QgsProject.instance()))
    return g


def _feicoes(camada: QgsVectorLayer, area_: QgsGeometry, sem_atributos: bool = False):
    """As feições da camada (pelo provedor: com o filtro dela, sem campos virtuais) que tocam a área."""
    g = _na_camada(area_, camada)
    req = QgsFeatureRequest().setFilterRect(g.boundingBox())
    if sem_atributos:
        req.setNoAttributes()
    motor = QgsGeometry.createGeometryEngine(g.constGet())
    motor.prepareGeometry()
    sem_geom = camada.geometryType() < 0 or not camada.isSpatial()
    for f in camada.dataProvider().getFeatures(req if not sem_geom else QgsFeatureRequest()):
        if sem_geom or (f.hasGeometry() and motor.intersects(f.geometry().constGet())):
            yield f


def contar(camada: QgsVectorLayer, area_: QgsGeometry) -> int:
    return sum(1 for _ in _feicoes(camada, area_, sem_atributos=True))


# --- copiar ---------------------------------------------------------------------------------------------------------
def nome_tabela(camada: QgsVectorLayer, usadas: set) -> str:
    base = re.sub(r"[^A-Za-z0-9_]", "_", QgsDataSourceUri(camada.source()).table() or camada.name()).strip("_").lower()
    base = base or "camada"
    nome, i = base, 2
    while nome in usadas:
        nome, i = f"{base}_{i}", i + 1
    usadas.add(nome)
    return nome


def _campos_sem_restricao(fields: QgsFields) -> QgsFields:
    """Os campos do provedor sem NOT NULL nem único: a feição nova offline vai sem a chave e sem o que o banco
    preenche (`id_usuario`, `dt_atualizacao`)."""
    saida = QgsFields()
    for i in range(fields.count()):
        f = fields.at(i)
        f.setConstraints(QgsFieldConstraints())
        saida.append(f)
    return saida


def copiar(camada: QgsVectorLayer, area_: QgsGeometry, gpkg: str, tabela: str,
           progresso: Optional[Callable[[], bool]] = None) -> int:  # fmt: skip
    """Escreve no pacote as feições da camada que tocam a área. Volta quantas foram."""
    prov = camada.dataProvider()
    opcoes = QgsVectorFileWriter.SaveVectorOptions()
    opcoes.driverName = "GPKG"
    opcoes.layerName = tabela
    opcoes.fileEncoding = "UTF-8"
    opcoes.layerOptions = [f"FID={CAMPO_FID}"]
    opcoes.actionOnExistingFile = (
        QgsVectorFileWriter.CreateOrOverwriteLayer
        if os.path.exists(gpkg)
        else QgsVectorFileWriter.CreateOrOverwriteFile
    )
    escritor = QgsVectorFileWriter.create(
        gpkg, _campos_sem_restricao(prov.fields()), prov.wkbType(), camada.crs(),
        QgsProject.instance().transformContext(), opcoes,
    )  # fmt: skip
    if escritor.hasError() != QgsVectorFileWriter.NoError:
        raise RuntimeError(f"a camada {tabela} não foi criada na cópia: {escritor.errorMessage()}")
    n = 0
    try:
        for f in _feicoes(camada, area_):
            if not escritor.addFeature(f):
                raise RuntimeError(f"uma feição de {camada.name()} não foi copiada: {escritor.errorMessage()}")
            n += 1
            if progresso is not None and n % 200 == 0 and not progresso():
                raise InterruptedError("cancelado")
    finally:
        del escritor
    return n


def descrever(cb: CamadaBanco, tabela: str, colunas_banco: Optional[List[str]] = None) -> pac.CamadaPacote:
    """A linha do manifesto de uma camada levada."""
    camada, uri = cb.camada, cb.uri
    nomes = [camada.dataProvider().fields().at(i).name() for i in range(camada.dataProvider().fields().count())]
    if colunas_banco is not None:
        nomes = [n for n in nomes if n in colunas_banco]
    return pac.CamadaPacote(
        layer_id=camada.id(), nome=camada.name(), tabela=tabela, provider=camada.providerType(),
        fonte=camada.source(), editavel=cb.editavel, esquema=uri.schema() or "public", tabela_banco=uri.table(),
        chave=uri.keyColumn().strip('"') if cb.editavel else "", coluna_geom=uri.geometryColumn(), colunas=nomes,
        conexao=conexao(uri), somente_leitura=camada.readOnly(),
    )  # fmt: skip


# --- trocar a fonte -------------------------------------------------------------------------------------------------
def _opcoes() -> QgsDataProvider.ProviderOptions:
    o = QgsDataProvider.ProviderOptions()
    o.transformContext = QgsProject.instance().transformContext()
    return o


def para_o_pacote(camada: QgsVectorLayer, gpkg: str, c: pac.CamadaPacote) -> bool:
    """A camada passa a ler o pacote. Nome, estilo, formulário e o resto ficam."""
    camada.setDataSource(f"{gpkg}|layername={c.tabela}", camada.name(), "ogr", _opcoes())
    if not camada.isValid():
        return False
    i = camada.fields().indexOf(CAMPO_FID)
    if i >= 0:
        camada.setEditorWidgetSetup(i, QgsEditorWidgetSetup("Hidden", {}))
    camada.setReadOnly(not c.editavel)
    return True


def para_o_banco(camada: QgsVectorLayer, c: pac.CamadaPacote, fonte: Optional[str] = None) -> bool:
    """A camada volta à fonte original (e relê o banco). `fonte`: a original acertada para esta máquina
    (`fonte_nesta_maquina`)."""
    camada.setReadOnly(False)
    camada.setDataSource(fonte or c.fonte, camada.name(), c.provider, _opcoes())
    camada.setReadOnly(c.somente_leitura)
    camada.triggerRepaint()
    return camada.isValid()


def no_pacote(camada, gpkg: str) -> bool:
    return (
        isinstance(camada, QgsVectorLayer)
        and camada.providerType() == "ogr"
        and (os.path.normcase(camada.source().split("|")[0]) == os.path.normcase(gpkg))
    )


# --- propriedade do projeto -----------------------------------------------------------------------------------------
def ler_propriedade(projeto: Optional[QgsProject] = None) -> Optional[Dict]:
    projeto = projeto or QgsProject.instance()
    texto, ok = projeto.readEntry(*PROPRIEDADE, "")
    if not ok or not texto:
        return None
    try:
        return json.loads(texto)
    except ValueError:
        return None


def gravar_propriedade(gpkg: str, camadas_: List[pac.CamadaPacote], extra: Optional[Dict] = None) -> None:
    dados = dict(extra or {}, gpkg=gpkg,
                 camadas=[{"layer_id": c.layer_id, "fonte": c.fonte, "provider": c.provider, "tabela": c.tabela}
                          for c in camadas_])  # fmt: skip
    QgsProject.instance().writeEntry(*PROPRIEDADE, json.dumps(dados, ensure_ascii=False))


def apagar_propriedade() -> None:
    QgsProject.instance().removeEntry(*PROPRIEDADE)


# --- credenciais ----------------------------------------------------------------------------------------------------
def _usuario_authcfg(cid: str) -> Tuple[bool, str, str]:
    """(existe nesta máquina, usuário, senha) de uma configuração do Authentication Manager."""
    if not cid:
        return False, "", ""
    cfg = QgsAuthMethodConfig()
    ok, cfg = QgsApplication.authManager().loadAuthenticationConfig(cid, cfg, True)
    if not ok or not cfg.isValid():
        return False, "", ""
    return True, cfg.config("username", ""), cfg.config("password", "")


def _reino(c: Dict[str, Any], usuario: str) -> str:
    uri = QgsDataSourceUri()
    if c.get("service"):
        uri.setConnection(c["service"], c.get("dbname") or "", usuario or "", "")
    else:
        uri.setConnection(c.get("host") or "", str(c.get("port") or ""), c.get("dbname") or "", usuario or "", "")
    return uri.connectionInfo(False)


def params_conexao(c: Dict[str, Any], amb=None, credencial_feixe: Optional[Tuple[str, str]] = None,
                   perguntar: bool = True, senha_fonte: str = "", conta_fixa: Optional[str] = None,
                   titulo: str = TITULO_SENHA) -> Optional[Dict[str, Any]]:  # fmt: skip
    """Os parâmetros do psycopg2 para a conexão de uma camada, com o login da pessoa: o da própria conexão (usuário e
    senha na fonte, ou a configuração do Authentication Manager); sem senha, o do Feixe quando é o mesmo banco; por fim
    o QGIS pergunta (`perguntar`), como faria ao abrir a camada. None se a pessoa cancelou.

    `conta_fixa` (pacote portátil): a base vai sempre com a conta do pacote, nunca com a da máquina nem com a gravada na
    fonte. Usuário e senha da fonte ou do authcfg só valem se forem dessa conta; senão a senha é a da credencial do
    Feixe (a do pacote, `credencial_feixe`), em qualquer banco; por fim o QGIS pergunta com a conta preenchida, e outra
    conta digitada é recusada (None). `titulo`: o da caixa de senha do QGIS (para que é a senha)."""
    if conta_fixa:
        return _params_conta_fixa(c, conta_fixa, credencial_feixe, perguntar, senha_fonte, titulo)
    p = {"host": c.get("host"), "port": c.get("port"), "dbname": c.get("dbname"), "user": c.get("user"),
         "password": None, "service": c.get("service"), "sslmode": c.get("sslmode")}  # fmt: skip
    if senha_fonte:
        p["password"] = senha_fonte
    if c.get("authcfg"):
        cfg = QgsAuthMethodConfig()
        ok, cfg = QgsApplication.authManager().loadAuthenticationConfig(c["authcfg"], cfg, True)
        if ok and cfg.isValid():
            p["user"] = cfg.config("username", "") or p["user"]
            p["password"] = cfg.config("password", "") or p["password"]
    mesma_conta = credencial_feixe and (not p["user"] or p["user"] == credencial_feixe[0])
    if not p["password"] and mesma_conta and amb is not None and mesmo_banco(c, amb):
        p["user"], p["password"] = credencial_feixe
    if not p["password"] and perguntar:
        uri = QgsDataSourceUri()
        if c.get("service"):
            uri.setConnection(c["service"], c.get("dbname") or "", p["user"] or "", "")
        else:
            uri.setConnection(c.get("host") or "", str(c.get("port") or ""), c.get("dbname") or "", p["user"] or "", "")
        reino = uri.connectionInfo(False)
        ok, usuario, senha = QgsCredentials.instance().get(reino, p["user"] or "", "", titulo)
        if not ok:
            return None
        QgsCredentials.instance().put(reino, usuario, senha)
        p["user"], p["password"] = usuario, senha
    return p


def _params_conta_fixa(c: Dict[str, Any], conta: str, credencial: Optional[Tuple[str, str]], perguntar: bool,
                       senha_fonte: str, titulo: str = "") -> Optional[Dict[str, Any]]:  # fmt: skip
    p = {"host": c.get("host"), "port": c.get("port"), "dbname": c.get("dbname"), "user": conta, "password": None,
         "service": c.get("service"), "sslmode": c.get("sslmode")}  # fmt: skip
    if senha_fonte and (c.get("user") or "") == conta:
        p["password"] = senha_fonte
    existe, usuario, senha = _usuario_authcfg(c.get("authcfg") or "")
    if not p["password"] and existe and usuario == conta and senha:
        p["password"] = senha
    if not p["password"] and credencial and credencial[0] == conta and credencial[1]:
        p["password"] = credencial[1]
    if not p["password"] and perguntar:
        reino = _reino(c, conta)
        ok, usuario, senha = QgsCredentials.instance().get(reino, conta, "", titulo or TITULO_SENHA)
        if not ok or (usuario or "") != conta:
            return None
        QgsCredentials.instance().put(reino, usuario, senha)
        p["password"] = senha
    return p


def fonte_nesta_maquina(fonte: str, conta: Optional[str], authcfg_da_conta: str = "") -> str:
    """A fonte original de uma camada levada, acertada para voltar ao banco nesta máquina sem `authcfg` alheio. Fica
    como está quando não tem `authcfg`, ou quando o dela existe aqui (e, com `conta`, é dessa conta). Senão, com
    `authcfg_da_conta` (o do Feixe desta máquina, quando a conta configurada aqui é a `conta`); por fim sem `authcfg`,
    só com o usuário: a senha fica na sessão do QGIS (`lembrar_senha`), nunca no projeto."""
    uri = QgsDataSourceUri(fonte)
    cid = uri.authConfigId()
    if not cid:
        return fonte
    existe, usuario, _senha = _usuario_authcfg(cid)
    if existe and (not conta or usuario == conta):
        return fonte
    if authcfg_da_conta:
        uri.setAuthConfigId(authcfg_da_conta)
        uri.setUsername("")
        uri.setPassword("")
        return uri.uri(False)
    uri.setAuthConfigId("")
    uri.setUsername(conta or usuario or uri.username())
    uri.setPassword("")
    return uri.uri(False)


def lembrar_senha(fonte: str, senha: str) -> None:
    """A senha da fonte de uma camada (sem `authcfg`, com usuário), só na sessão do QGIS: o provedor do PostgreSQL pede
    a credencial pelo `connectionInfo` da fonte, e acha esta em vez de perguntar."""
    uri = QgsDataSourceUri(fonte)
    if uri.authConfigId() or not uri.username() or not senha:
        return
    QgsCredentials.instance().put(uri.connectionInfo(False), uri.username(), senha)


def mesmo_banco(c: Dict[str, Any], amb) -> bool:
    """A conexão da camada é o banco do Feixe deste ambiente (mesmo host, porta e banco)?"""
    return (
        (c.get("host") or "") == amb.host
        and str(c.get("port") or "5432") == str(amb.porta)
        and (c.get("dbname") == amb.banco)
    )


def senha_da_fonte(camada: QgsVectorLayer) -> str:
    """A senha gravada na própria fonte da camada (projetos antigos), só na memória."""
    return QgsDataSourceUri(camada.source()).password()


# --- indicador na árvore --------------------------------------------------------------------------------------------
class Indicadores:
    """O indicador "no pacote offline" na linha de cada camada levada (não é salvo no projeto)."""

    def __init__(self, iface, icone):
        self.iface = iface
        self.icone = icone
        self._postos: List[Tuple[Any, Any]] = []

    def marcar(self, layer_ids: List[str], dica: str) -> None:
        from qgis.gui import QgsLayerTreeViewIndicator

        self.limpar()
        vista = self.iface.layerTreeView()
        if vista is None:
            return
        raiz = QgsProject.instance().layerTreeRoot()
        for lid in layer_ids:
            no = raiz.findLayer(lid)
            if no is None:
                continue
            ind = QgsLayerTreeViewIndicator(vista)
            ind.setIcon(self.icone)
            ind.setToolTip(dica)
            vista.addIndicator(no, ind)
            self._postos.append((no, ind))

    def limpar(self) -> None:
        vista = self.iface.layerTreeView()
        for no, ind in self._postos:
            if vista is not None:
                with contextlib.suppress(RuntimeError):  # o nó já foi apagado
                    vista.removeIndicator(no, ind)
        self._postos = []


def nome_do_pacote(projeto: str, pasta: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_.-]", "_", os.path.splitext(os.path.basename(projeto or "projeto"))[0]) or "projeto"
    agora = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    return os.path.join(pasta, f"{stem}-{agora}.gpkg")


def repontar_workspace(velho: str, novo: str, projeto: Optional[QgsProject] = None) -> int:
    """As camadas que leem o arquivo `velho` (o workspace da máquina) passam a ler `novo` (o da pasta portátil), com o
    mesmo `layername` e o resto da fonte. É a garantia de que a cópia do projeto não guarda o caminho de `~/.feixe`
    quando a remontagem do grupo Feixe não roda. Volta quantas trocaram."""
    projeto = projeto or QgsProject.instance()
    velho_n = os.path.normcase(os.path.realpath(velho))
    n = 0
    for camada in list(projeto.mapLayers().values()):
        if not isinstance(camada, QgsVectorLayer) or camada.providerType() != "ogr":
            continue
        caminho, _, resto = camada.source().partition("|")
        if not caminho or os.path.normcase(os.path.realpath(caminho)) != velho_n:
            continue
        fonte = novo + ("|" + resto if resto else "")
        camada.setDataSource(fonte, camada.name(), "ogr", _opcoes())
        n += 1
    return n
