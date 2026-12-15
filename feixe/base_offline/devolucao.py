"""O Devolver da pasta portátil: a ordem, o estado no `pacote.json` e a retomada depois de uma queda.

Ordem (decisão de 2026-12-15): **a base primeiro, depois as cargas** (o workspace da pasta: push da outbox e pull).
Assim a CCAR só vê uma carga concluída offline quando a edição dela já está no banco, e as recusas da base, que pedem
correção no mapa, não deixam a folha pronta para o supervisor. Até a base voltar, a outbox da pasta não sai
(`envio_liberado`, que a sincronização consulta antes do push).

Estado, no `pacote.json` e no `meta` do workspace da pasta (`pacote.estado`)::

    offline ──(começa a gravar a base)──> devolvendo ──(base gravada e outbox vazia)──> devolvido ──(fim do envio)──>
        projeto original aberto; pasta `<Projeto>-sincronizado-AAAA-MM-DD`, na Lixeira (ou onde está, se não der)

Campos do `pacote.json` usados aqui: `devolucao` (o id desta tentativa, gravado antes do commit da base e repetido na
marca do banco), `base_gravada_em` (a base está no banco; daqui em diante só falta a outbox), `devolvido_em` e
`copia_antiga` (a marca no banco era de outra cópia da pasta).

Retomada: o Devolver interrompido em qualquer ponto (rede, QGIS fechado) pode ser repetido e continua de onde parou.
Com `base_gravada_em`, a base não vai de novo. Sem ele, a marca do banco decide (`marca`): a mesma `devolucao` é esta
cópia, que caiu entre o commit e a anotação no `pacote.json`, e a base também não vai de novo; outra `devolucao` é uma
cópia velha da pasta, recusada e marcada devolvida. Item que não saiu da outbox por falha de rede (ou em `erro`, que o
push tenta até a quinta vez) segura o estado em `devolvendo`; recusa e conflito registrados saem da outbox e contam
como resolvidos.

Camadas da cópia: gravada a base, elas ficam só para ver (`travar_camadas`), sem trocar a fonte nem gravar o arquivo
do projeto (trocar a fonte e gravar o projeto na mesma hora derrubava o QGIS no Windows). Devolvida a pasta, o controle
faz o fim do envio (`fim`): abre o projeto original, que nunca mudou e lê a base, renomeia a pasta para
`-sincronizado-` e a manda para a Lixeira. A cópia velha (`copia_antiga`) não tem esse fim: as camadas dela voltam a
ler o banco (`voltar_camadas`) e ela fica onde está.

Puro Python: quem fala com o banco, com o QGIS e com a sincronização é o `Passos` que o controle passa.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import uuid as uuidmod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from . import portatil
from .marca import JaDevolvido, Marca

META_ESTADO = "pacote.estado"

# Desfechos de `devolver_pasta`
DEVOLVIDO = "devolvido"  # base no banco e outbox vazia: a pasta está devolvida
FALTA_CARGAS = "falta_cargas"  # base no banco; a outbox ainda tem itens (rede, erro): o Feixe tenta de novo
BASE_PENDENTE = "base_pendente"  # a base não foi gravada (a pessoa saiu do diálogo, recusas, conflitos, erro)
COPIA_ANTIGA = "copia_antiga"  # outra cópia da pasta já devolveu: esta é recusada e marcada devolvida
JA_DEVOLVIDO = "ja_devolvido"  # o pacote.json já diz devolvido
SEM_BANCO = "sem_banco"  # a marca não pôde ser consultada: sem ela, nada vai


@dataclass
class Desfecho:
    tipo: str
    marca: Optional[Marca] = None
    pendentes: int = 0
    base: Any = None  # o que `gravar_base` devolveu (None quando a base já estava no banco)
    sinc: Optional[Dict] = None
    erro: str = ""


class Passos:
    """O que o Devolver faz fora deste módulo. O controle implementa; os testes usam dublês."""

    def consultar_marca(self, uuid: str) -> Optional[Marca]:
        """A marca de devolvido no banco do Feixe; levanta exceção se o banco não responde."""
        raise NotImplementedError

    def gravar_base(self, uuid: str, devolucao: str, antes_de_gravar: Callable[[], None]) -> Any:
        """Ensaio, escolhas e gravação da base (com a marca). `antes_de_gravar()` é chamado logo antes da gravação de
        verdade. Volta o resultado (verdadeiro) se gravou, None se não. `JaDevolvido` se, na gravação, a marca de outra
        cópia apareceu."""
        raise NotImplementedError

    def travar_camadas(self) -> None:
        """A base está no banco: as camadas dela na cópia ficam só para ver (sem trocar a fonte nem gravar o projeto,
        para nada editado daqui em diante ficar só na pasta); idempotente."""
        raise NotImplementedError

    def voltar_camadas(self) -> None:
        """Cópia velha: as camadas dela voltam a ler o banco; idempotente."""
        raise NotImplementedError

    def sincronizar(self) -> Optional[Dict]:
        """Push da outbox da pasta e pull, pelo mecanismo do plugin. None se não deu para tentar."""
        raise NotImplementedError

    def pendentes(self) -> int:
        """Itens na outbox do workspace da pasta."""
        raise NotImplementedError

    def estado_no_workspace(self, estado: str) -> None:
        """Grava o estado no `meta` do workspace da pasta."""
        raise NotImplementedError


def _marcar(pasta: str, passos: Passos, **campos) -> Dict[str, Any]:
    dados = portatil.marcar(pasta, **campos)
    if "estado" in campos:
        with contextlib.suppress(Exception):  # o pacote.json é o que vale; o meta é a cópia para quem lê o workspace
            passos.estado_no_workspace(campos["estado"])
    return dados


def base_gravada(dados: Dict[str, Any]) -> bool:
    return bool(dados.get("base_gravada_em"))


def devolver_pasta(pasta: str, passos: Passos, agora: Callable[[], str] = portatil.agora_iso) -> Desfecho:
    """O Devolver de uma pasta portátil, do começo ou de onde parou."""
    dados = portatil.ler(pasta)
    uid = dados["uuid"]
    if dados.get("estado") == portatil.DEVOLVIDO:
        return Desfecho(JA_DEVOLVIDO)
    m: Optional[Marca] = None
    if not base_gravada(dados):
        try:
            m = passos.consultar_marca(uid)
        except Exception as e:  # noqa: BLE001
            return Desfecho(SEM_BANCO, erro=str(e))
        if m is not None:
            if m.devolucao and m.devolucao == dados.get("devolucao"):
                # Esta cópia: a base foi gravada e a queda veio antes de o pacote.json saber.
                dados = _marcar(pasta, passos, estado=portatil.DEVOLVENDO, base_gravada_em=m.em or agora())
            else:
                return _copia_antiga(pasta, passos, m)
    resultado = None
    if not base_gravada(dados):
        devolucao = dados.get("devolucao") or str(uuidmod.uuid4())

        def antes() -> None:
            _marcar(pasta, passos, estado=portatil.DEVOLVENDO, devolucao=devolucao)

        try:
            resultado = passos.gravar_base(uid, devolucao, antes)
        except JaDevolvido as e:
            return _copia_antiga(pasta, passos, e.marca)
        if not resultado:
            return Desfecho(BASE_PENDENTE)
        dados = _marcar(pasta, passos, estado=portatil.DEVOLVENDO, base_gravada_em=agora())
    passos.travar_camadas()
    return terminar(pasta, passos, agora, base=resultado, marca=m)


def terminar(pasta: str, passos: Passos, agora: Callable[[], str] = portatil.agora_iso, base: Any = None,
             marca: Optional[Marca] = None, sincronizar: bool = True) -> Desfecho:  # fmt: skip
    """Com a base no banco: as cargas (push e pull) e, outbox vazia, a pasta devolvida. `sincronizar` falso só confere
    a outbox (a sincronização de segundo plano acabou de rodar)."""
    s = passos.sincronizar() if sincronizar else None
    n = passos.pendentes()
    if n:
        return Desfecho(FALTA_CARGAS, marca=marca, pendentes=n, base=base, sinc=s)
    _marcar(pasta, passos, estado=portatil.DEVOLVIDO, devolvido_em=agora())
    return Desfecho(DEVOLVIDO, marca=marca, base=base, sinc=s)


def _copia_antiga(pasta: str, passos: Passos, m: Marca) -> Desfecho:
    _marcar(pasta, passos, estado=portatil.DEVOLVIDO, devolvido_em=m.em, copia_antiga=True)
    with contextlib.suppress(Exception):
        passos.voltar_camadas()
    return Desfecho(COPIA_ANTIGA, marca=m)


# --- o envio da outbox da pasta, enquanto a base não voltou --------------------------------------------------------
def pasta_do_workspace(caminho_workspace: Optional[str]) -> Optional[str]:
    """A pasta portátil de um workspace `<pasta>/feixe/workspace.gpkg`, se há `pacote.json` ao lado; senão None."""
    if not caminho_workspace:
        return None
    feixe = os.path.dirname(os.path.abspath(caminho_workspace))
    if os.path.basename(feixe) != portatil.PASTA_FEIXE:
        return None
    pasta = os.path.dirname(feixe)
    return pasta if os.path.isfile(portatil.caminhos(pasta).json) else None


def envio_liberado(caminho_workspace: Optional[str]) -> bool:
    """A outbox deste workspace pode ir à CCAR? Sempre, fora de uma pasta portátil; numa pasta, só depois que a base
    voltou ao banco (`base_gravada_em`) ou com a pasta devolvida. `pacote.json` que não se lê: não envia (na dúvida,
    a ordem base-primeiro vale)."""
    pasta = pasta_do_workspace(caminho_workspace)
    if pasta is None:
        return True
    try:
        dados = portatil.ler(pasta)
    except portatil.PacoteInvalido:
        return False
    return dados.get("estado") == portatil.DEVOLVIDO or base_gravada(dados)


# --- registros de recusa e conflito para o workspace da máquina ----------------------------------------------------
RESULTADOS_COPIADOS = ("recusado", "conflito_perdido", "base_devolvida")


def registros(caminho: str, desde: Optional[str]) -> List[Dict[str, Any]]:
    """As linhas do `sync_log` de um workspace desde `desde` (ISO; None = todas), em ordem."""
    conn = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True, timeout=10)
    try:
        conn.row_factory = sqlite3.Row
        sql = "SELECT usuario, uf, em, tabela, uuid, operacao, resultado, detalhe FROM sync_log"
        if desde:
            linhas = conn.execute(sql + " WHERE em >= ? ORDER BY id", (desde,)).fetchall()
        else:
            linhas = conn.execute(sql + " ORDER BY id").fetchall()
        return [dict(r) for r in linhas]
    finally:
        conn.close()


def copiar_registros(origem: str, destino: str, desde: Optional[str], conta: str, ambiente: str) -> int:
    """Copia as recusas, os conflitos perdidos e o registro da base devolvida do `sync_log` do workspace da pasta
    (`origem`) para o do workspace da conta nesta máquina (`destino`, se existe e é da mesma conta e ambiente), para a
    pessoa ainda vê-los depois que a pasta fechar. Não repete o que já está lá. Volta quantas linhas copiou."""
    if not os.path.isfile(destino) or not os.path.isfile(origem):
        return 0
    meta = portatil.meta_workspace(destino)
    if meta.get("usuario") != conta or meta.get("ambiente") != ambiente:
        return 0
    linhas = [r for r in registros(origem, desde) if r["resultado"] in RESULTADOS_COPIADOS]
    if not linhas:
        return 0
    conn = sqlite3.connect(destino, timeout=10)
    try:
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("BEGIN IMMEDIATE")
        try:
            n = 0
            for r in linhas:
                ja = conn.execute(
                    "SELECT 1 FROM sync_log WHERE em = ? AND tabela = ? AND IFNULL(uuid, '') = IFNULL(?, '') "
                    "AND resultado = ? AND operacao = ?",
                    (r["em"], r["tabela"], r["uuid"], r["resultado"], r["operacao"]),
                ).fetchone()
                if ja:
                    continue
                conn.execute(
                    "INSERT INTO sync_log (usuario, uf, em, tabela, uuid, operacao, resultado, detalhe) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (r["usuario"], r["uf"], r["em"], r["tabela"], r["uuid"], r["operacao"], r["resultado"],
                     r["detalhe"]),
                )  # fmt: skip
                n += 1
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
    return n


def detalhe(texto: Optional[str]) -> Dict[str, Any]:
    if not texto:
        return {}
    try:
        d = json.loads(texto)
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


@dataclass
class ResumoBase:
    """O que a base devolveu, por camada (vai para o `pacote.json`, para o resumo poder ser refeito depois)."""

    camada: str
    novas: int = 0
    alteradas: int = 0
    apagadas: int = 0
    ja_no_banco: int = 0  # novas que já estavam no banco, iguais, e não foram de novo
    do_banco: int = 0  # conflitos em que ficou a versão do banco
    desfeitas: int = 0  # alterações que a pessoa desfez porque o banco não aceitava
    extra: Dict[str, Any] = field(default_factory=dict)
