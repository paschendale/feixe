"""Quem pode usar o Modo Offline (base offline): o supervisor decide, pessoa por pessoa, na tela Equipe
(`usuario_feixe.pode_offline`, migração 016).

O plugin lê a permissão do banco a cada sincronização que chega à CCAR e guarda no perfil do QGIS, por ambiente e
conta (`guardar`), para a barra decidir sem banco se mostra o Modo Offline. Ao converter, confere de novo no banco.
Enviar edições nunca depende dela.

Tolerância: a coluna pode ainda não existir no banco (a migração chega à homologação por uma tarefa à parte). A
leitura vai por `to_jsonb(linha)`, que não falha sem a coluna: sem ela, ninguém tem a permissão. A sobreposição para
testes (`recursos.levar_sem_permissao`) vale por cima de tudo isso.
"""

from __future__ import annotations

from typing import Optional

from . import recursos

# Sem a coluna `pode_offline`, a chave não existe no JSON da linha e a leitura dá nula: sem permissão.
SQL_PODE = (
    "SELECT coalesce((to_jsonb(f) ->> 'pode_offline')::boolean, false) AS pode "
    "FROM mapcartacomp.usuario_feixe f WHERE f.usuario = %s"
)
SQL_TEM_COLUNA = (
    "SELECT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = 'mapcartacomp.usuario_feixe'::regclass "
    "AND attname = 'pode_offline' AND attnum > 0 AND NOT attisdropped) AS tem"
)
# Para a lista da equipe (alias `f` = usuario_feixe, num LEFT JOIN): falso sem a linha ou sem a coluna.
EXPR_EQUIPE = "coalesce(bool_or((to_jsonb(f) ->> 'pode_offline')::boolean), false)"

SEM_PERMISSAO = "Seu supervisor ainda não liberou o Modo Offline para você."


def ler(ex, conta: str) -> bool:
    """A permissão da conta no banco (`ex`: um `Executor`). Sem linha em `usuario_feixe` ou sem a coluna: falso."""
    r = ex.um(SQL_PODE, (conta,))
    return bool(r and r.get("pode"))


def tem_coluna(ex) -> bool:
    r = ex.um(SQL_TEM_COLUNA)
    return bool(r and r.get("tem"))


# --- guardada no perfil do QGIS ---------------------------------------------------------------------------------------
def chave(ambiente: str, conta: str) -> str:
    return f"feixe/permissoes/{ambiente}/{conta}/levar_trabalho"


def _settings():
    """O QgsSettings do perfil; None sem QGIS (testes puros)."""
    try:
        from qgis.core import QgsSettings
    except ImportError:
        return None
    return QgsSettings()


def guardada(ambiente: str, conta: Optional[str]) -> bool:
    if not conta:
        return False
    s = _settings()
    if s is None:
        return False
    try:
        return bool(s.value(chave(ambiente, conta), False, type=bool))
    except Exception:  # noqa: BLE001
        return False


def guardar(ambiente: str, conta: Optional[str], pode: bool) -> bool:
    """Guarda a permissão lida do banco. Devolve se mudou (para a barra se refazer)."""
    if not conta:
        return False
    s = _settings()
    if s is None:
        return False
    antes = guardada(ambiente, conta)
    s.setValue(chave(ambiente, conta), bool(pode))
    return antes != bool(pode)


def pode_levar(ambiente: str, conta: Optional[str]) -> bool:
    """Se a barra mostra o Modo Offline: a chave local da base offline dispensa a permissão; senão, a guardada."""
    return recursos.levar_sem_permissao() or guardada(ambiente, conta)
