"""B1/C4: montar o grupo de camadas do Feixe no QGIS."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from ...core import log
from ...core.dados import feedback as dfeedback
from ...core.dados import grupos
from ...core.dados.local import grupos as grupos_local
from ..api import SEM_CCAR, TODOS, ErroApi, sem_conexao

SUPERVISAO_SEM_CCAR = (
    "A supervisão precisa da conexão com a CCAR, que não está respondendo: o grupo Feixe veio só com a Execução. "
    "Carregue as camadas de novo quando a conexão voltar."
)
MODOS = ("execucao", "cq", "supervisao")
BASE_SEM_CCAR = (
    "As camadas base do Feedback do CQ vêm da CCAR, que não está respondendo: o grupo veio só com as ocorrências."
)


def base_feedback(ctx) -> Tuple[Optional[Dict], List[str]]:
    """As camadas base das ocorrências que esperam a minha ciência (D-208), da CCAR. Sem ocorrência esperando: None.
    Sem a CCAR, ou sem leitura na base cartográfica: None e um aviso; o grupo vem só com as ocorrências."""
    with ctx.leitura() as lx:
        uuids = grupos_local.feedback(lx)["uuids"]
    if not uuids:
        return None, []
    try:
        with ctx.tx() as ex:
            base = dfeedback.camadas_base(ex, uuids)
    except ErroApi as e:
        if e.mensagem != SEM_CCAR:
            raise
        return None, [BASE_SEM_CCAR]
    except Exception as e:  # noqa: BLE001 - conexão caída ou base sem permissão: as ocorrências vêm mesmo assim
        if sem_conexao(e):
            return None, [BASE_SEM_CCAR]
        log.erro(f"camadas base do feedback: {e}")
        return None, [f"Não foi possível ler as camadas base do Feedback do CQ: {e}"]
    if base["faltam"]:
        log.erro(f"camadas base do feedback ausentes na base: {', '.join(base['faltam'])}")
    return base, []


def montar(ctx, modo: Optional[str] = None, modos: Optional[List[str]] = None, ligar: bool = True) -> dict:
    """Usada pela rota e pela barra. As consultas (subgrupos por atividade em produção, D-102) rodam aqui; o QGIS só
    recebe o resultado. A execução vem do workspace (C4), online ou offline; a supervisão, da CCAR, e sem ela o grupo
    vem só com a Execução e um aviso (`avisos`).

    `modo` None monta os três modos; um modo (a seta do botão de camadas, D-197) monta só ele: a CCAR só é consultada
    para a Supervisão, e o workspace só para a Execução e o CQ.

    `modos` (a recarga depois de atualizar o Feixe, D-218) remonta só os modos que já estavam no projeto, e com `ligar`
    False mantém o modo ligado."""
    pedidos = [modo] if modo is not None else (list(modos) if modos else None)
    for m in pedidos or []:
        if m not in MODOS:
            raise ErroApi(400, f"modo desconhecido: {m}")
    eu = ctx.eu()
    supervisor = "supervisor" in eu["papeis"]
    ws = ctx.ws()
    execucao = []
    if pedidos is None or set(pedidos) - {"supervisao"}:
        with ctx.leitura() as lx:
            execucao = grupos_local.execucao(lx)
    supervisao, responsaveis, avisos = None, [], []
    if supervisor and (pedidos is None or "supervisao" in pedidos):
        try:
            with ctx.tx() as ex:
                supervisao = grupos.supervisao(ex, eu.get("uf"))
                responsaveis = grupos.responsaveis(ex, eu.get("uf"))
        except ErroApi as e:
            if e.mensagem != SEM_CCAR:
                raise
            avisos.append(SUPERVISAO_SEM_CCAR)
        except Exception as e:  # noqa: BLE001 - a conexão caiu no meio: o mesmo caso, sem a CCAR
            if not sem_conexao(e):
                raise
            avisos.append(SUPERVISAO_SEM_CCAR)
    base, avisos_base = base_feedback(ctx)
    avisos += avisos_base
    args = (eu, responsaveis, supervisao, execucao, ws.caminho, pedidos, base, ligar)
    resultado = ctx.qgis("montar_camadas", *args)
    avisos += [f"Feedback do CQ: {e}" for e in (resultado.get("feedback") or {}).get("erros") or []]
    resultado = {**resultado, "avisos": avisos}
    ctx.publicar("qgis", {"acao": "camadas", **resultado})
    return resultado


def registrar(r, ctx) -> None:
    @r.rota("POST", "/api/camadas/montar", exige=TODOS)
    def _montar(req):
        corpo = req.corpo if isinstance(req.corpo, dict) else {}
        return 200, montar(ctx, corpo.get("modo"))
