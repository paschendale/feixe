"""Regras e textos da barra do Feixe que não dependem do QGIS (D3c), para testar sem ele: que ações do CQ aparecem,
o texto da barra de status e as mensagens depois de avaliar, registrar ocorrência e dar ciência."""

from __future__ import annotations

from typing import Dict, List, Optional

# Ações da barra (e do menu Complementos > Feixe) que só aparecem para quem tem o que fazer com elas.
ACOES_AVALIADOR = ("proxima_amostra", "conforme", "nao_conforme", "ocorrencia")
ACAO_CIENTE = "ciente"
ACOES_CORRECAO = ("proxima_ocorrencia", "tratada")  # correção de inspeção (D5)
ACOES_EXECUCAO = ("proxima", "pular", "concluir", "desfazer")  # as cargas de produção (B2)


def titulo_atualizar(estado: Optional[str], versao: Optional[str]) -> str:
    """O nome da ação Atualizar (menu Complementos > Feixe e dica): com a versão só quando há uma mais nova
    (disponível ou obrigatória). Em dia, o manifesto traz a própria versão instalada, que não vai no nome."""
    if versao and estado in ("disponivel", "obrigatoria"):
        return f"Atualizar o Feixe para a {versao}"
    return "Atualizar o Feixe"


def acoes_visiveis(estado: Optional[Dict], modo: Optional[str] = None) -> Dict[str, bool]:
    """As do avaliador só para quem tem amostras em passagens abertas (avaliadas ou não: trocar a avaliação e
    registrar ocorrência valem enquanto a passagem está aberta) e está no modo Avaliar, com o grupo Controle de
    qualidade ligado (D-148); as da execução (cargas e correção) só no modo Executar, com o grupo Execução ligado
    (D-150). Sem o grupo Feixe (modo None), nenhuma dessas. O Ciente não depende de modo nem de atividade (D-208):
    aparece sempre que há ocorrência à espera da minha ciência, e sem o grupo Feedback do CQ no projeto, o traz."""
    estado = estado or {}
    avaliador = (estado.get("amostras") or 0) > 0 and modo == "cq"
    execucao = modo == "execucao"
    vis = dict.fromkeys(ACOES_AVALIADOR, avaliador)
    vis.update(dict.fromkeys(ACOES_EXECUCAO, execucao))
    vis[ACAO_CIENTE] = (estado.get("ciencia") or 0) > 0
    # Correção de inspeção: para quem está com uma folha na correção aberta (mesmo com tudo tratado: desmarcar vale
    # enquanto a etapa está aberta).
    for chave in ACOES_CORRECAO:
        vis[chave] = (estado.get("correcao") or 0) > 0 and execucao
    return vis


def texto_status(progresso: Optional[Dict], cq: bool = False) -> str:
    """Barra de status do QGIS: "Feixe · 2534-1 · 35/93" nas cargas, "Feixe · CQ 2534-1 · 7/20 amostras" no CQ e
    "Feixe · Correção 2534-3 · 12/40 tratadas" na correção de inspeção (o andamento traz `tratadas`)."""
    if not progresso:
        return "Feixe"
    p = progresso
    if "tratadas" in p:
        return f"Feixe · Correção {p['folha_revisao']} · {p['tratadas']}/{p['total']} tratadas"
    if cq:
        return f"Feixe · CQ {p['folha_revisao']} · {p['concluidas']}/{p['total']} amostras"
    return f"Feixe · {p['folha_revisao']} · {p['concluidas']}/{p['total']}"


# --- atividade ativa (D-195) ------------------------------------------------------------------------------------------
LIMITE_ATIVIDADE = 48  # caracteres do nome da atividade no botão da barra; o nome inteiro fica na dica


def _curto(texto: str, limite: int = LIMITE_ATIVIDADE) -> str:
    return texto if len(texto) <= limite else texto[: limite - 1].rstrip(" -·") + "…"


def texto_pendentes(p: Optional[Dict]) -> str:
    """O que falta: "37 cargas", "12 ocorrências", "3 cargas e 12 ocorrências" ou "nada pendente"."""
    p = p or {}
    partes = []
    pares = (
        ("cargas", "carga", "cargas"), ("amostras", "amostra", "amostras"), ("ocorrencias", "ocorrência", "ocorrências")
    )  # fmt: skip
    for chave, um, varios in pares:
        n = p.get(chave) or 0
        if n:
            partes.append(f"{n} {um if n == 1 else varios}")
    return " e ".join(partes) or "nada pendente"


def texto_atividade(rotulo: Optional[str], progresso: Optional[Dict] = None, pendentes: Optional[Dict] = None) -> str:
    """O botão da atividade ativa na barra: "Aquisição BC100 - Hidrografia · 2534-3 · 12/40" com a carga atual nela;
    sem carga atual, o que falta ("· 37 cargas"). Sem atividade: vazio (o botão some)."""
    if not rotulo:
        return ""
    nome = _curto(rotulo)
    if progresso:
        if "tratadas" in progresso:
            return f"{nome} · {progresso['folha_revisao']} · {progresso['tratadas']}/{progresso['total']} tratadas"
        if progresso.get("amostras"):
            return f"{nome} · {progresso['folha_revisao']} · {progresso['concluidas']}/{progresso['total']} amostras"
        return f"{nome} · {progresso['folha_revisao']} · {progresso['concluidas']}/{progresso['total']}"
    return f"{nome} · {texto_pendentes(pendentes)}"


def item_atividade(rotulo: str, pendentes: Optional[Dict]) -> str:
    """Uma linha do seletor: "Revisão pontual BC100 - Hidrografia — 12 cargas"."""
    return f"{rotulo} — {texto_pendentes(pendentes)}"


def mensagem_fim_da_atividade(rotulo: str, outras: List[Dict], amostras: bool = False) -> str:
    """Próxima carga sem pendente na atividade ativa: diz que acabou ali e onde ainda há trabalho. Na Execução, com
    trabalho em outra, o Feixe já troca sozinho (D-213): a lista só sobra para quando a troca não acontece."""
    texto = f"Acabaram as suas {'amostras' if amostras else 'cargas'} em {rotulo}."
    com_trabalho = [o for o in outras if (o.get("pendentes") or {}).get("total")]
    if not com_trabalho:
        return texto
    lista = "; ".join(f"{o['rotulo']} ({texto_pendentes(o['pendentes'])})" for o in com_trabalho)
    return f"{texto} Você ainda tem trabalho em: {lista}. Troque na barra do Feixe."


def execucao_habilitada(ativa: Optional[Dict], subgrupos: List[Dict], cargas_no_workspace: int = 0) -> Dict[str, bool]:
    """O que a barra deixa ligado na Execução quando o trabalho acaba (D-207), pelo que falta no workspace (online ou
    offline). `cargas`: Próxima carga, Pular e Concluir, só com carga pendente na atividade ativa (sem subgrupo de
    atividade, a Próxima anda entre todas: qualquer carga pendente). `atividade`: o botão da atividade ativa e o
    Trocar de atividade, só com alguma coisa pendente (cargas ou ocorrências) em algum subgrupo da Execução. Reabre
    sozinho: a barra relê isto a cada conclusão, desfazer, troca de atividade e sincronização que muda algo."""
    if ativa is None:
        return {"cargas": cargas_no_workspace > 0, "atividade": True}
    cargas = ((ativa.get("pendentes") or {}).get("cargas") or 0) > 0
    atividade = any(((s.get("pendentes") or {}).get("total") or 0) > 0 for s in subgrupos)
    return {"cargas": cargas, "atividade": atividade}


def _total(s: Optional[Dict]) -> int:
    return ((s or {}).get("pendentes") or {}).get("total") or 0


def proxima_atividade(chave_ativa: Optional[str], subgrupos: List[Dict]) -> Optional[Dict]:
    """Para onde o Feixe leva quem terminou a atividade ativa (D-213): a primeira outra com trabalho pendente (cargas
    ou ocorrências), na ordem dos subgrupos da Execução, que é a do seletor da barra. Nenhuma: None."""
    return next((s for s in subgrupos if s["chave"] != chave_ativa and _total(s) > 0), None)


def atividade_para_redirecionar(ativa: Optional[Dict], subgrupos: List[Dict]) -> Optional[Dict]:
    """A troca automática (D-213) só acontece quando a atividade ativa não tem mais nada pendente (ou não há ativa) e
    outra tem: quem ainda tem trabalho onde está nunca é tirado de lá."""
    if _total(ativa) > 0:
        return None
    return proxima_atividade(ativa["chave"] if ativa else None, subgrupos)


def texto_troca_de_atividade(de: Optional[str], para: Dict) -> Dict[str, str]:
    """O aviso da troca automática (D-213): título, texto e o botão único. `de` None: a pessoa não tinha atividade
    (chegou trabalho pela sincronização depois de terminar tudo)."""
    destino = f"{para['rotulo']} ({texto_pendentes(para.get('pendentes'))})"
    if de:
        titulo = "Atividade terminada"
        texto = f"Você terminou {de}.<br><br>Agora você vai para <b>{destino}</b>."
    else:
        titulo = "Trabalho novo"
        texto = f"Chegou trabalho para você.<br><br>Agora você vai para <b>{destino}</b>."
    return {"titulo": titulo, "texto": texto, "botao": f"Ir para {_curto(para['rotulo'], 40)}"}


def ha_atividade_nova(montadas: List[str], grupos_execucao: List[Dict]) -> bool:
    """A sincronização trouxe carga numa atividade sem subgrupo na Execução (`grupos_execucao` do workspace; os de CQ
    ficam no modo Avaliar): a Execução precisa ser montada de novo para ela aparecer (D-213)."""
    return any(g.get("fase") != "cq" and g["chave"] not in montadas for g in grupos_execucao)


SEM_TRABALHO = (
    "Você terminou todas as suas atividades. Quando o supervisor passar mais trabalho, a barra volta a ligar sozinha."
)


STATUS = {1: "conforme", 0: "não conforme"}

FIM_DAS_AMOSTRAS = (
    "Você avaliou todas as suas amostras. Agora é com o supervisor: ele vê o resultado do plano no Feixe e decide o "
    "próximo passo do lote."
)


def mensagem_avaliada(r: Dict) -> str:
    """Depois de avaliar: o que ficou e para onde o Feixe levou (a próxima amostra) ou que acabou e o que vem depois."""
    a = r.get("amostra") or {}
    p = r.get("progresso") or {}
    partes = [f"Amostra {STATUS.get(a.get('status'), 'avaliada')}"]
    if a.get("elemento"):
        partes.append(a["elemento"])
    if p:
        partes.append(f"{p['folha_revisao']} {p['concluidas']}/{p['total']}")
    texto = " · ".join(partes) + "."
    proxima = r.get("proxima")
    if proxima and proxima.get("amostra"):
        prox = proxima["amostra"]
        return f"{texto} Próxima: {prox.get('elemento') or 'amostra'} em {prox.get('folha_revisao')}."
    if proxima:
        return f"{texto} Indo para a próxima amostra."
    return f"{texto} {FIM_DAS_AMOSTRAS}"


def mensagem_ocorrencia(r: Dict) -> str:
    """Depois de registrar: a ocorrência e, com a amostra ainda pendente, o lembrete da decisão (que é do avaliador)."""
    o = r.get("ocorrencia") or {}
    a = r.get("amostra") or {}
    texto = f"Ocorrência registrada · {o.get('elemento') or 'sem elemento'} · {o.get('folha_revisao') or ''}".rstrip(
        " ·"
    )
    if r.get("na_amostra") is False:
        return f"{texto}, só no ponto: não conta nesta amostra e vai para a correção de inspeção."
    if a and a.get("status") is None:
        return f"{texto}. Ao terminar esta amostra, marque Conforme ou Não conforme."
    return f"{texto}."


def mensagem_ciente(o: Dict, restantes: int) -> str:
    texto = f"Ciente · {o.get('elemento') or 'ocorrência'} · {o.get('folha_revisao') or ''}".rstrip(" ·") + "."
    if restantes:
        return f"{texto} {'Falta' if restantes == 1 else 'Faltam'} {restantes} para dar ciência."
    return f"{texto} Não há mais ocorrências esperando a sua ciência."


FORA_DAS_AMOSTRAS = (
    "O ponto ficou fora das suas amostras: a ocorrência vai dentro de uma amostra sua de uma passagem de CQ aberta. "
    "Clique dentro da amostra (contorno em Amostras)."
)


# --- correção de inspeção (D5) ----------------------------------------------------------------------------------------

FIM_DA_CORRECAO = (
    "Todas as ocorrências do lote estão tratadas: a sua parte na correção terminou. Agora é com o supervisor: o lote "
    "aparece para ele em Esperando você, e ele decide o próximo passo."
)


def mensagem_tratada(r: Dict) -> str:
    """Depois de marcar (ou desmarcar): o andamento da folha e a próxima, ou que a folha terminou e quem decide."""
    o = r.get("ocorrencia") or {}
    p = r.get("progresso") or {}
    feito = "Tratada" if o.get("tratado") else "Tratamento desfeito"
    partes = [feito, o.get("elemento") or "ocorrência"]
    if p:
        partes.append(f"{p['folha_revisao']} {p['tratadas']}/{p['total']}")
    texto = " · ".join(partes) + "."
    f = r.get("fila")
    if f:
        texto += f" O próximo lote da sua fila é o {f['folha_revisao']} ({f['atribuidas']} cargas), já com você."
    if p and not p.get("pendentes"):
        return f"{texto} {FIM_DA_CORRECAO}"
    prox = r.get("proxima")
    if prox:
        return f"{texto} Próxima: {prox.get('elemento') or 'ocorrência'} em {prox.get('folha_revisao')}."
    return texto


def mensagem_ocorrencia_atual(o: Dict, p: Optional[Dict]) -> str:
    """Ao chegar numa ocorrência (Próxima ocorrência): o que corrigir ali, para a pessoa ler sem abrir o formulário."""
    anotacao = o.get("anotacao") or "(sem anotação)"
    onde = f" · {p['tratadas']}/{p['total']} tratadas" if p else ""
    elemento = o.get("elemento") or "Ocorrência"
    return f"{elemento} ({o.get('folha_revisao')}): {anotacao}{onde}. Corrija e marque Tratada."


NOMES_MODO = {"execucao": "Execução", "cq": "Controle de qualidade", "supervisao": "Supervisão"}


def texto_camadas(modos: List[str], pedido: Optional[str] = None) -> str:
    """A mensagem depois de montar as camadas: o modo pedido (a seta do botão) ou os modos montados (o clique)."""
    if pedido:
        return f"Camadas do Feixe carregadas: {NOMES_MODO.get(pedido, pedido)}."
    nomes = [NOMES_MODO.get(m, m) for m in modos]
    if not nomes:
        return "Camadas do Feixe carregadas."
    lista = nomes[0] if len(nomes) == 1 else f"{', '.join(nomes[:-1])} e {nomes[-1]}"
    return f"Camadas do Feixe carregadas: {lista}."
