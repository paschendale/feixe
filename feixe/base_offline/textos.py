"""Textos curtos da base offline (barra, diálogos, avisos), sem QGIS, para testar.

Frases curtas de propósito: textos longos não são lidos. Na recusa, o que conta é o HINT do banco (a regra), sem o
"Dúvidas contatar..." do fim.
"""

from __future__ import annotations

import os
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
        return "Uma feição sua também mudou no banco: escolha qual versão fica."
    return f"{pendentes} de {conflitos} feições que também mudaram no banco esperam a sua escolha."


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


# Quem mudou no banco pode ser outra pessoa ou a própria pessoa, em outro computador (o projeto original continua no
# banco enquanto a pasta está fora): o texto não diz quem.
_QUEM = "depois que você levou o trabalho offline (por outra pessoa ou por você, em outro computador)"


def pergunta_conflito(c: Conflito, camada: str) -> str:
    if c.minha == APAGADA:
        return f"Você apagou esta feição de {camada}, e ela mudou no banco {_QUEM}. Qual fica?"
    if c.outra == APAGADA:
        return f"Esta feição de {camada}, que você mudou, foi apagada no banco {_QUEM}. Qual fica?"
    return f"Esta feição de {camada} também mudou no banco {_QUEM}. Qual fica?"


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
    return "A do banco (apagada)" if c.outra == APAGADA else "A do banco"


# --- pasta portátil -------------------------------------------------------------------------------------------------
def tamanho(n: int) -> str:
    """Bytes em texto curto: "820 KB", "37 MB", "1,4 GB"."""
    if n >= 1024**3:
        return f"{n / 1024**3:.1f} GB".replace(".", ",")
    if n >= 1024**2:
        return f"{round(n / 1024**2)} MB"
    return f"{max(1, round(n / 1024))} KB" if n else "0 KB"


def insumos(arquivos: int, n_bytes: int) -> str:
    """No Trabalhar offline: o que vai de insumos de arquivo."""
    if not arquivos:
        return "Nenhum insumo de arquivo no projeto: vão o projeto, a base e as suas cargas."
    return (f"Vão também {_n(arquivos, 'arquivo', 'arquivos')} de insumos do projeto ({tamanho(n_bytes)}), inteiros, "
            "com o projeto, a base e as suas cargas.")  # fmt: skip


def ficam_de_fora(servicos: List[str], faltando: List[str], memoria: List[str]) -> List[str]:
    """No Trabalhar offline: as camadas que não vão na pasta, uma frase por motivo."""
    saida = []
    if servicos:
        saida.append(f"Precisam de internet (serviços online, ficam como estão): {_lista(servicos)}.")
    if faltando:
        saida.append(f"Não estão no disco e não vão: {_lista(faltando)}.")
    if memoria:
        saida.append(f"Camadas temporárias, que o QGIS não grava: {_lista(memoria)}.")
    return saida


def pendentes_no_levar(n: int) -> str:
    return (f"{_n(n, 'alteração ainda não chegou', 'alterações ainda não chegaram')} ao banco; "
            f"{'vai junto' if n == 1 else 'vão junto'} e o Feixe não as aplica duas vezes.")  # fmt: skip


def onde_fica(escolhida: str, final: str) -> str:
    """A frase sob a pasta escolhida no Trabalhar offline: onde o trabalho vai ficar, antes de confirmar."""
    if os.path.normcase(os.path.abspath(escolhida)) != os.path.normcase(final):
        return (f"A pasta escolhida não está vazia: o Feixe cria dentro dela a pasta {os.path.basename(final)}, com a "
                "cópia do projeto. É ela que você abre no outro computador.")  # fmt: skip
    if os.path.isdir(final):
        return ("A pasta escolhida está vazia: o trabalho offline fica nela, com a cópia do projeto. É ela que você "
                "abre no outro computador.")  # fmt: skip
    return ("A pasta ainda não existe: o Feixe cria e o trabalho offline fica nela, com a cópia do projeto. É ela que "
            "você abre no outro computador.")  # fmt: skip


def levado(pasta: str, camadas: int) -> str:
    return (f"Trabalho offline pronto em {os.path.basename(pasta)}, com {_n(camadas, 'camada', 'camadas')} de banco "
            "no pacote. O projeto aberto agora é a cópia da pasta. Para trabalhar em outro computador, feche o "
            "projeto e leve a pasta inteira.")  # fmt: skip


def conta_do_pacote(conta: str) -> str:
    return f"Trabalho offline da conta {conta}: a conta deste computador não muda."


def pastas_fora(nomes: List[str], quando: str) -> str:
    """Ao abrir o projeto de origem com pastas offline que ainda não voltaram (aviso, sem travar nada)."""
    if len(nomes) == 1:
        return (f"Este projeto tem um trabalho offline que ainda não voltou ao banco: a pasta {nomes[0]}"
                f"{quando}.")  # fmt: skip
    return (f"Este projeto tem {len(nomes)} trabalhos offline que ainda não voltaram ao banco: as pastas "
            f"{_lista(nomes)}.")  # fmt: skip


ABRIR_OFFLINE = "Abrir o trabalho offline"


# --- Devolver da pasta portátil -------------------------------------------------------------------------------------
ABRIR_ORIGINAL = "Abrir o projeto original"
JA_VOLTOU = "Este trabalho offline já voltou ao banco."
MUDARAM_AGORA = "Feições suas mudaram no banco agora há pouco. Escolha qual versão fica."


def grava_com(conta: Optional[str]) -> str:
    return f"grava com a conta {conta}" if conta else "grava com o seu login"


def copia_antiga(quando: str, maquina: str) -> str:
    """A marca do banco é de outra cópia da pasta. `quando`: " em 14/12/2026 às 16:05" (`portatil.quando`)."""
    no = f" (no computador {maquina})" if maquina else ""
    return (f"Este trabalho offline já voltou ao banco{quando}{no}. Esta cópia da pasta é antiga e não é devolvida "
            "de novo. As camadas voltaram a ler o banco; o que foi feito nesta cópia ficou só no arquivo "
            "dela.")  # fmt: skip


def sem_banco_feixe() -> str:
    return ("O banco do Feixe não respondeu, e sem ele não dá para conferir se este trabalho offline já voltou. "
            "Nada foi gravado. Tente de novo na rede do IBGE.")  # fmt: skip


def ja_tinha_voltado() -> str:
    return "A base deste trabalho offline já tinha voltado ao banco. O Feixe só terminou de fechar a pasta."


def falta_cargas_ao_abrir(n: int) -> str:
    falta = _n(n, "alteração das cargas", "alterações das cargas")
    return (
        f"A base deste trabalho offline já voltou ao banco. Falta enviar {falta}; o Feixe envia quando o banco "
        "responder."
    )


def pasta_devolvida() -> str:
    return "O trabalho offline terminou de voltar ao banco. O projeto aberto continua sendo a cópia da pasta."
