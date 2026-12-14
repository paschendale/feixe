"""Textos curtos da base offline (barra, diálogos, avisos), sem QGIS, para testar.

Frases curtas de propósito: textos longos não são lidos. Na recusa, o que conta é o HINT do banco (a regra), sem o
"Dúvidas contatar..." do fim.
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from .diferencas import APAGADA, APAGAR, ATUALIZAR, INSERIR, REINSERIR, Conflito

TRABALHAR = "Trabalhar offline"
DEVOLVER = "Devolver"


def _n(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def etiqueta_offline(folhas: int, alteracoes: int, recusas: int = 0) -> str:
    """A etiqueta laranja da barra: "Offline · 4 folhas · 37 alterações"."""
    partes = ["Offline", _n(folhas, "folha", "folhas"), _n(alteracoes, "alteração", "alterações")]
    if recusas:
        partes.append(_n(recusas, "que o banco não aceita", "que o banco não aceita"))
    return " · ".join(partes)


def _lista(nomes: List[str]) -> str:
    return nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1]


def sem_folhas(atual: Optional[str], outras: List[Tuple[str, bool]], modo_execucao: bool) -> str:
    """Trabalhar offline sem folhas na atividade ativa: onde há folhas na fila e o que fazer para chegar lá.
    `outras`: (atividade, já está nas camadas do Feixe) das atividades em que a pessoa tem folhas."""
    if not outras:
        em = f" em {atual}" if atual else ""
        return (f"Não há folhas na sua fila{em}, e a área do Trabalhar offline são as folhas da fila. Quando o "
                "supervisor puser uma folha na sua fila, clique de novo.")  # fmt: skip
    fora = [n for n, carregada in outras if not carregada]
    nomes = _lista([n for n, _ in outras])
    if fora:
        x = _lista(fora)
        essa = "essa atividade ainda não está" if len(fora) == 1 else "essas atividades ainda não estão"
        return (f"Você tem folhas na fila em {x}, mas {essa} nas camadas do Feixe. Clique em Carregar as "
                f"camadas do Feixe, escolha {fora[0]} no botão da atividade e clique em Trabalhar offline de "
                "novo.")  # fmt: skip
    if not modo_execucao or not atual:
        return (f"Ligue o modo Executar e escolha {outras[0][0]} no botão da atividade: a área do Trabalhar "
                f"offline são as folhas da sua fila nela. Você tem folhas em {nomes}.")  # fmt: skip
    return (f"Você está em {atual}, sem folhas na sua fila. Você tem folhas em {nomes}: troque de atividade no "
            "botão da barra e clique em Trabalhar offline de novo.")  # fmt: skip


def sem_amostras(elemento: Optional[str]) -> str:
    """`elemento`: o CQ do tema ativo ("CQ · Hidrografia"); a área junta as amostras de todos os elementos dele."""
    if not elemento:
        return "Escolha um elemento no botão da barra: no modo Avaliar, a área são as folhas das suas amostras."
    return f"Não há amostras suas em {elemento}. Escolha um elemento de outro tema no botão da barra."


def devolvido(alteracoes: int, camadas: int) -> str:
    return (f"Devolvido: {_n(alteracoes, 'alteração', 'alterações')} em {_n(camadas, 'camada', 'camadas')}. "
            "As camadas voltaram a ler o banco.")  # fmt: skip


def botao_devolver(alteracoes: int) -> str:
    return f"Devolver {_n(alteracoes, 'alteração', 'alterações')}" if alteracoes else "Voltar ao banco"


def linha_conflitos(conflitos: int, pendentes: int) -> str:
    """No Devolver: os conflitos que ainda esperam escolha."""
    if not pendentes:
        return "O conflito já tem escolha." if conflitos == 1 else f"Os {conflitos} conflitos já têm escolha."
    if conflitos == 1:
        return "Outra pessoa também mudou uma feição sua: escolha qual versão fica."
    return f"{pendentes} de {conflitos} feições mudadas também por outra pessoa esperam a sua escolha."


def linha_recusas(recusas: int, abertas: int) -> str:
    """No Devolver: as alterações que o banco não aceita."""
    if not abertas:
        return "A recusa do banco já foi resolvida." if recusas == 1 else "As recusas do banco já foram resolvidas."
    return f"O banco não aceita {_n(abertas, 'alteração', 'alterações')}. Corrija ou desfaça cada uma."


def no_banco(mudaram: int, conflitos: int) -> str:
    """A coluna "No banco, desde a saída" do Devolver."""
    if conflitos:
        return _n(conflitos, "conflito", "conflitos")
    if mudaram:
        return f"{_n(mudaram, 'mudou', 'mudaram')}, sem choque"
    return "nada mudou"


def pergunta_conflito(c: Conflito, camada: str) -> str:
    if c.minha == APAGADA:
        return f"Você apagou esta feição de {camada}, e outra pessoa a mudou. Qual fica?"
    if c.outra == APAGADA:
        return f"Outra pessoa apagou esta feição de {camada}, que você mudou. Qual fica?"
    return f"Outra pessoa também mudou esta feição de {camada}. Qual fica?"


_OPERACAO = {INSERIR: "criar", REINSERIR: "criar", ATUALIZAR: "alterar", APAGAR: "apagar"}
_DUVIDAS = re.compile(r"\s*D[uú]vidas[^.]*\.?\s*$", re.I)


def frase_recusa(operacao: str, camada: str, mensagem: str, dica: Optional[str]) -> str:
    """ "O banco não deixa apagar esta feição de lml_posic_geo_localidade_p: <regra>"."""
    regra = _DUVIDAS.sub("", (dica or "").strip()) or _DUVIDAS.sub("", mensagem.strip())
    regra = regra.replace("CONTEXT:", "").strip()
    acao = _OPERACAO.get(operacao, "gravar")
    return f"O banco não deixa {acao} esta feição de {camada}. {regra}".strip()


def minha_rotulo(c: Conflito) -> str:
    return "A minha (apagada)" if c.minha == APAGADA else "A minha"


def outra_rotulo(c: Conflito) -> str:
    return "A da outra pessoa (apagada)" if c.outra == APAGADA else "A da outra pessoa"
