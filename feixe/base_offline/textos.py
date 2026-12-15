"""Textos curtos do trabalho levado (barra, diálogos, avisos), sem QGIS, para testar.

Frases curtas de propósito: textos longos não são lidos. Na recusa, o que conta é o HINT do banco (a regra), sem o
"Dúvidas contatar..." do fim.
"""

from __future__ import annotations

import os
import re
from typing import List, Optional, Tuple

from .diferencas import APAGADA, APAGAR, ATUALIZAR, INSERIR, REINSERIR, Conflito

LEVAR = "Levar trabalho"
ENVIAR = "Enviar edições"
# Nomes antigos, mantidos para quem ainda importa.
TRABALHAR = LEVAR
DEVOLVER = ENVIAR

TITULO_ENVIO = "Enviar edições"
ENCERRAR = "Encerrar"
DICA_ENCERRAR = "Não há edições. A pasta fecha e as camadas voltam ao normal."
RODAPE_ENVIO = "Se der erro, nada é enviado e a pasta continua como está."
DETALHE_ENVIO = (
    "As edições vão todas de uma vez, com o usuário que levou o trabalho, para o histórico registrar quem editou. Se "
    "algo der errado no meio, nada fica pela metade."
)
# Quem mudou na base pode ser outra pessoa ou a própria pessoa, em outro computador (o projeto original continua
# ligado à base enquanto a pasta está fora): a frase não diz quem, e a dica explica.
QUEM_MUDOU = "Pode ter sido outra pessoa ou você mesmo, em outro computador."
SO_PARA_VER = "só para ver"


def _n(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def etiqueta_offline(folhas: int, alteracoes: int, recusas: int = 0) -> str:
    """A etiqueta laranja da barra: "Trabalho levado · 4 folhas · 37 edições"."""
    partes = ["Trabalho levado", _n(folhas, "folha", "folhas"), _n(alteracoes, "edição", "edições")]
    if recusas:
        partes.append(_n(recusas, "não aceita", "não aceitas"))
    return " · ".join(partes)


def _lista(nomes: List[str]) -> str:
    return nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1]


def sem_folhas(atual: Optional[str], outras: List[Tuple[str, bool]], modo_execucao: bool) -> str:
    """Levar trabalho sem folhas na atividade ativa: o que fazer para chegar às folhas da fila.
    `outras`: (atividade, já está nas camadas do Feixe) das atividades em que a pessoa tem folhas."""
    if not outras:
        em = f" em {atual}" if atual else ""
        return f'Sua fila está vazia{em}. Peça uma folha ao supervisor e clique em "{LEVAR}" de novo.'
    fora = [n for n, carregada in outras if not carregada]
    if fora:
        x = fora[0]
        return (f'Suas folhas estão em {x}. Faça assim: 1) "Carregar as camadas do Feixe"; 2) escolha {x} no botão '
                f'da atividade; 3) "{LEVAR}".')  # fmt: skip
    if not modo_execucao or not atual:
        return (f"Ligue o modo Executar, escolha {outras[0][0]} no botão da atividade e clique em \"{LEVAR}\" de "
                "novo.")  # fmt: skip
    return f'Sem folhas em {atual}. Troque para {outras[0][0]} no botão da atividade e clique em "{LEVAR}" de novo.'


def sem_amostras(elemento: Optional[str]) -> str:
    """`elemento`: o CQ do tema ativo ("CQ · Hidrografia"); a área junta as amostras de todos os elementos dele."""
    if not elemento:
        return f'Escolha um elemento no botão da atividade e clique em "{LEVAR}" de novo.'
    return f"Sem amostras suas em {elemento}. Escolha outro tema no botão da atividade."


def devolvido(alteracoes: int, camadas: int) -> str:
    return f"Enviado: {_n(alteracoes, 'edição', 'edições')} em {_n(camadas, 'camada', 'camadas')}."


def botao_devolver(alteracoes: int) -> str:
    """O botão verde do envio quando não falta decidir nada."""
    return f"Enviar {_n(alteracoes, 'edição', 'edições')}" if alteracoes else ENCERRAR


def botao_escolher(pendentes: int) -> str:
    """O botão verde do envio enquanto há feições para decidir."""
    return "Escolher versão" if pendentes == 1 else f"Escolher {pendentes} versões"


def botao_resolver(abertas: int) -> str:
    """O botão verde do envio enquanto há edições não aceitas sem saída."""
    return f"Resolver {_n(abertas, 'edição', 'edições')}"


def subtitulo_envio(quando: str, conta: Optional[str] = None) -> str:
    """O subtítulo do envio. `quando`: " em 14/12/2026 às 16:05" (`portatil.quando`); `conta` só quando não é a
    deste computador."""
    partes = [f"Levado{quando}" if quando else ""]
    if conta:
        partes.append(f"enviando como {conta}")
    return " · ".join(p for p in partes if p)


def linha_conflitos(conflitos: int, pendentes: int) -> str:
    """No envio: as feições que ainda esperam a escolha da versão."""
    if not pendentes:
        return "Versão escolhida." if conflitos == 1 else f"{conflitos} versões escolhidas."
    if pendentes == 1:
        return "1 feição para decidir: ela mudou na base depois que você levou o trabalho."
    return f"{pendentes} feições para decidir: elas mudaram na base depois que você levou o trabalho."


def linha_recusas(recusas: int, abertas: int) -> str:
    """No envio: as edições não aceitas."""
    if not abertas:
        return "Resolvido."
    return f'{_n(abertas, "edição não aceita", "edições não aceitas")}. Clique em "Resolver".'


def no_banco(mudaram: int, conflitos: int) -> str:
    """A coluna "Mudaram na base" do envio; "" quando nada mudou (a coluna some se ficar toda vazia)."""
    if conflitos:
        return f"{conflitos} para decidir"
    if mudaram:
        return f"{_n(mudaram, 'mudou', 'mudaram')}, sem problema"
    return ""


_VAZIO = ("", "-", "–", "—", "nada mudou")


def coluna_base_vazia(linhas: List[Tuple[str, ...]]) -> bool:
    """A coluna "Mudaram na base" está toda vazia (só as camadas editáveis contam)."""
    return all((ln[4] or "").strip() in _VAZIO for ln in linhas if _editavel(ln))


def _editavel(linha: Tuple[str, ...]) -> bool:
    return all(str(v).strip().isdigit() for v in linha[1:4])


def frase_envio(linhas: List[Tuple[str, ...]]) -> Optional[str]:
    """No lugar da tabela, quando ela não ajuda: no máximo uma camada com edições e nada mudado na base. None quando
    a tabela deve aparecer."""
    if not coluna_base_vazia(linhas):
        return None
    editadas = [(ln[0], sum(int(v) for v in ln[1:4])) for ln in linhas if _editavel(ln)]
    editadas = [(nome, n) for nome, n in editadas if n]
    if len(editadas) > 1:
        return None
    nada = "Nada mudou na base depois que você levou o trabalho."
    if not editadas:
        return f"Nenhuma edição para enviar. {nada}"
    nome, n = editadas[0]
    return f"{_n(n, 'edição', 'edições')} em {nome}. {nada}"


def pergunta_conflito(c: Conflito, camada: str) -> str:
    depois = "depois que você levou o trabalho"
    if c.minha == APAGADA:
        return f"Você apagou esta feição de {camada}, mas ela mudou na base {depois}. Qual versão fica?"
    if c.outra == APAGADA:
        return f"Você mudou esta feição de {camada}, mas ela foi apagada na base {depois}. Qual versão fica?"
    return f"Esta feição de {camada} mudou na base {depois}. Qual versão fica?"


_OPERACAO = {INSERIR: "criar", REINSERIR: "criar", ATUALIZAR: "alterar", APAGAR: "apagar"}
_DUVIDAS = re.compile(r"\s*D[uú]vidas[^.]*\.?\s*$", re.I)


def frase_recusa(operacao: str, camada: str, mensagem: str, dica: Optional[str]) -> str:
    """ "Não foi possível apagar esta feição de lml_posic_geo_localidade_p. Motivo: <regra>"."""
    regra = _DUVIDAS.sub("", (dica or "").strip()) or _DUVIDAS.sub("", mensagem.strip())
    regra = regra.replace("CONTEXT:", "").strip()
    acao = _OPERACAO.get(operacao, "gravar")
    frase = f"Não foi possível {acao} esta feição de {camada}."
    return f"{frase} Motivo: {regra}" if regra else frase


def minha_rotulo(c: Conflito) -> str:
    return "Minha versão (apagada)" if c.minha == APAGADA else "Minha versão"


def outra_rotulo(c: Conflito) -> str:
    return "Versão da base (apagada)" if c.outra == APAGADA else "Versão da base"


# --- pasta do trabalho ---------------------------------------------------------------------------------------------
def tamanho(n: int) -> str:
    """Bytes em texto curto: "820 KB", "37 MB", "1,4 GB"."""
    if n >= 1024**3:
        return f"{n / 1024**3:.1f} GB".replace(".", ",")
    if n >= 1024**2:
        return f"{round(n / 1024**2)} MB"
    return f"{max(1, round(n / 1024))} KB" if n else "0 KB"


def insumos(arquivos: int, n_bytes: int) -> str:
    """No Levar trabalho: os arquivos do projeto que vão junto ("" quando não há nenhum)."""
    if not arquivos:
        return ""
    return f"Vão também {_n(arquivos, 'arquivo', 'arquivos')} do projeto ({tamanho(n_bytes)})."


def ficam_de_fora(servicos: List[str], faltando: List[str], memoria: List[str]) -> List[str]:
    """No Levar trabalho: as camadas que não vão na pasta, uma frase por motivo."""
    saida = []
    if servicos:
        saida.append(f"Só funcionam com internet: {_lista(servicos)}.")
    if faltando:
        saida.append(f"Não vão (arquivo não encontrado): {_lista(faltando)}.")
    if memoria:
        saida.append(f"Não vão (camadas temporárias): {_lista(memoria)}.")
    return saida


def pendentes_no_levar(n: int) -> str:
    if n == 1:
        return "1 ação sua ainda não enviada foi junto. Nada se perde nem se repete."
    return f"{n} ações suas ainda não enviadas foram junto. Nada se perde nem se repete."


def onde_fica(escolhida: str, final: str) -> str:
    """A frase sob "A pasta vai ficar em:" no Levar trabalho, antes de confirmar."""
    leva = "É essa pasta que você leva."
    if os.path.normcase(os.path.abspath(escolhida)) != os.path.normcase(final):
        return f"Será criada a pasta {os.path.basename(final)} dentro dela. {leva}"
    if os.path.isdir(final):
        return f"O trabalho fica nesta pasta. {leva}"
    return f"Esta pasta será criada. {leva}"


def levado(pasta: str, camadas: int = 0) -> str:
    return (f"Pronto. Você já está editando a cópia em {os.path.basename(pasta)}. Para usar em outro computador, "
            "feche o projeto e copie a pasta inteira.")  # fmt: skip


def conta_do_pacote(conta: str) -> str:
    return f"Trabalho levado pelo usuário {conta}. Ao enviar, a senha desse usuário será pedida."


def pastas_fora(nomes: List[str], quando: str) -> str:
    """Ao abrir o projeto original com trabalhos levados ainda não enviados (aviso, sem travar nada). `quando`:
    " em 14/12/2026 às 16:05" (`portatil.quando`); o nome das pastas vai na dica."""
    if len(nomes) == 1:
        return (f"Este projeto tem um trabalho levado{quando}, ainda não enviado. Abra a pasta do trabalho e clique em "
                f'"{ENVIAR}".')  # fmt: skip
    return (f"Este projeto tem {len(nomes)} trabalhos levados, ainda não enviados. Abra cada pasta e clique em "
            f'"{ENVIAR}".')  # fmt: skip


ABRIR_OFFLINE = "Abrir o trabalho levado"


# --- envio da pasta do trabalho -------------------------------------------------------------------------------------
ABRIR_ORIGINAL = "Abrir o projeto original"
JA_VOLTOU = "Este trabalho já foi enviado. Nada a fazer."
MUDARAM_AGORA = "Algumas feições suas mudaram na base agora há pouco. Escolha a versão de cada uma."


def grava_com(conta: Optional[str]) -> str:
    """O pedaço do subtítulo do envio sobre a conta: só quando não é a deste computador."""
    return f"enviando como {conta}" if conta else ""


def copia_antiga(quando: str, maquina: str) -> str:
    """A marca da base é de outra cópia da pasta. `quando`: " em 14/12/2026 às 16:05" (`portatil.quando`)."""
    nome = (maquina or "").strip()
    do = f" do computador {nome}" if nome and nome.lower() not in ("computador", "desconhecido") else ""
    return (f"Esta é uma cópia velha: o trabalho já foi enviado{quando}{do}. Nada desta cópia foi enviado. Se você "
            "editou aqui, fale com o supervisor.")  # fmt: skip


def sem_banco_feixe() -> str:
    return f'Sem rede do IBGE. Nada foi enviado. Conecte-se e clique em "{ENVIAR}" de novo.'


def ja_tinha_voltado() -> str:
    return "Este trabalho já tinha sido enviado. A pasta foi fechada."


def falta_cargas_ao_abrir(n: int) -> str:
    falta = "Falta 1 ação" if n == 1 else f"Faltam {n} ações"
    return f"As feições já foram enviadas. {falta} nas cargas; o Feixe envia sozinho quando houver rede."


# --- fim do envio ---------------------------------------------------------------------------------------------------
NAO_ESTA = None  # `fim_do_envio(abriu=...)`: o projeto original não está neste computador
TITULO_FIM = "Feixe — Envio concluído"
SALVE_PARA_TERMINAR = f'Salve as edições e clique em "{ENVIAR}" para terminar.'


def _arquivos(nomes: List[str], maximo: int = 5) -> str:
    if len(nomes) <= maximo:
        return _lista(nomes)
    return ", ".join(nomes[:maximo]) + f" e mais {len(nomes) - maximo}"


def fim_do_envio(original: str, abriu: Optional[bool], onde: str, lixeira: bool, alterados: List[str]) -> str:
    """O que aconteceu no fim do envio, em poucas frases. `abriu`: True (o projeto original abriu), False (ele está
    aqui e não abriu) ou `NAO_ESTA` (não está neste computador); `onde`: onde a pasta ficou (quando não foi para a
    Lixeira); `alterados`: os arquivos que só estão na pasta."""
    partes = ["Edições enviadas."]
    if abriu:
        partes.append("O projeto original foi aberto" + (" e a pasta do trabalho foi para a Lixeira." if lixeira
                                                          else "."))  # fmt: skip
    elif abriu is NAO_ESTA:
        partes.append(f"O projeto original não está neste computador (estava em {original}).")
    else:
        partes.append(f"O projeto original não abriu (está em {original}).")
    if lixeira and not abriu:
        partes.append("A pasta do trabalho foi para a Lixeira.")
    if not lixeira:
        if alterados:
            partes.append(f"Estes arquivos foram alterados só na pasta do trabalho: {_arquivos(alterados)}.")
            partes.append(f"A pasta ficou em {onde}.")
        else:
            partes.append(f"A pasta do trabalho ficou em {onde}. Pode apagá-la.")
    return " ".join(partes)
