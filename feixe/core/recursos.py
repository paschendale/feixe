"""Recursos do Feixe que podem ser desligados no build, sem mexer no banco.

- `CIENCIA_DE_ERROS` (D-66, D-208, D-212): o operador recebe as ocorrências do CQ nas suas cargas e marca Ciente.
  Desligada desde a v0.1.0-rc.14 (D-215): o fluxo vai ser repensado antes de voltar. Desligada, nenhuma atividade
  pede Ciente (como se todas tivessem `ciencia` falsa): sem o grupo Feedback do CQ, sem o Ciente na barra, sem Para
  ciência no painel, e as rotas de Ciente recusam. O banco fica como está (`atividade.ciencia`, `ciente_em`), e os
  Cientes já dados continuam lá; a sincronização leva os que ficaram na outbox.
- `BASE_OFFLINE`: o Modo Offline e Enviar edições na barra. Copia as camadas da base cartográfica do projeto QGIS (só
  a área das folhas da fila) para uma pasta, com o projeto, os insumos e as cargas, troca a fonte delas e, no envio,
  grava no banco o que mudou, com ensaio, conflitos e recusas do banco. Ligado no build: o Modo Offline aparece para
  quem o supervisor liberou na tela Equipe. Desligado, a barra não mostra nada disso, a Equipe esconde a coluna e o
  projeto não é tocado.
- Permissão do Modo Offline (`usuario_feixe.pode_offline`, migração 016): o botão Modo Offline só aparece para quem o
  supervisor liberou na tela Equipe, e o plugin confere de novo no banco ao converter. Enviar edições nunca depende
  dela. Sobreposição para testes (`levar_sem_permissao`): a chave local `feixe/recursos/base_offline` = true no perfil
  do QGIS (Terminal Python: `QgsSettings().setValue("feixe/recursos/base_offline", True)`, e reabrir o QGIS) dispensa
  a permissão nesta máquina (e liga o recurso, se um build o desligar).

Lidos na hora do uso (nunca copiados para constantes de módulo), para os testes poderem ligar e desligar.
"""

from __future__ import annotations

CIENCIA_DE_ERROS = False
BASE_OFFLINE = True
CHAVE_LOCAL_BASE_OFFLINE = "feixe/recursos/base_offline"


def ciencia() -> bool:
    return CIENCIA_DE_ERROS


def _ligado_na_maquina(chave: str) -> bool:
    """A chave local no perfil do QGIS (QgsSettings). Sem QGIS (testes puros), desligada."""
    try:
        from qgis.core import QgsSettings
    except ImportError:
        return False
    try:
        return bool(QgsSettings().value(chave, False, type=bool))
    except Exception:  # noqa: BLE001
        return False


def base_offline() -> bool:
    return BASE_OFFLINE or _ligado_na_maquina(CHAVE_LOCAL_BASE_OFFLINE)


def levar_sem_permissao() -> bool:
    """A chave local da base offline ligada nesta máquina: o Modo Offline dispensa a permissão do supervisor (para
    testar). O recurso ligado só pelo build não dispensa."""
    return _ligado_na_maquina(CHAVE_LOCAL_BASE_OFFLINE)


def todos() -> dict:
    """O que vai ao painel (`/api/status`), para ele esconder o que está desligado."""
    return {"ciencia": ciencia(), "base_offline": base_offline()}
