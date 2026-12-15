"""Diálogos do Modo Offline com o QGIS: o botão verde do envio leva ao próximo passo, o que acontece ao enviar, a
tabela de edições, a escolha da mesma versão para todas, o descarte com o estado à vista e a entrada (Converter) com o
resto em "Detalhes".

Só roda com o Python do QGIS (pula sem ele)::

    /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 -m pytest -p no:cacheprovider \\
        tests/test_base_offline_dialogos_qgis.py
"""

from __future__ import annotations

import os

import pytest

pytest.importorskip("qgis.core")

from feixe.base_offline import dialogos, textos  # noqa: E402

D = dialogos.DialogoDevolver
UMA = [("lml_nome_local_p", "2", "1", "0", "")]
DUAS = [("a", "1", "0", "0", textos.no_banco(2, 0)), ("b", "0", "0", "1", ""), ("c", "–", "–", "–", "só leitura")]


def _envio(linhas, conflitos=0, pendentes=0, recusas=0, abertas=0, total=3, original=None, concluidas=None):
    return D(None, textos.TITULO_ENVIO, "Modo Offline desde 14/12/2026 às 16:05 · ", linhas, (2, 1, 0, total),
             conflitos, pendentes, recusas, abertas, textos.botao_devolver(total), original=original,
             concluidas=concluidas)  # fmt: skip


def _visiveis(d):
    return [r.text() for r in d.findChildren(dialogos.QLabel) if r.isVisibleTo(d)]


def test_botao_verde_do_envio_leva_ao_proximo_passo(app):
    d = _envio(UMA, conflitos=2, pendentes=2, recusas=1, abertas=1)
    assert (d.principal.text(), d.acao_principal) == ("Escolher 2 versões", D.ESCOLHER)
    assert textos.CERTEZA not in _visiveis(d)  # a pergunta só quando o botão envia
    d = _envio(UMA, conflitos=2, pendentes=0, recusas=2, abertas=2)
    assert (d.principal.text(), d.acao_principal) == ("Resolver 2 edições", D.RECUSAS)
    d = _envio(UMA, conflitos=2, pendentes=0, recusas=2, abertas=0)
    assert (d.principal.text(), d.acao_principal) == ("Sim, enviar 3 edições", D.DEVOLVER)
    assert textos.CERTEZA in _visiveis(d)
    d.principal.click()
    assert d.acao == D.DEVOLVER and d.result() == 1
    d = _envio([("a", "0", "0", "0", "")], total=0)
    assert d.principal.text() == "Sim, encerrar" and d.principal.toolTip() == textos.DICA_ENCERRAR
    # os botões por linha continuam, para quem quer
    nomes = {b.text() for b in _envio(UMA, conflitos=1, pendentes=1, recusas=1, abertas=1).findChildren(
        dialogos.QPushButton)}  # fmt: skip
    assert {"Escolher versão", "Resolver", "Ver no mapa", "Ainda não"} <= nomes


def test_envio_diz_o_que_acontece_com_e_sem_o_original(app):
    d = _envio(DUAS, total=2, original="C:\\Projetos\\projeto.qgz", concluidas=3)
    visiveis = _visiveis(d)
    assert visiveis[0] == textos.inicio_envio("C:\\Projetos\\projeto.qgz")
    assert visiveis[0].endswith('"C:\\Projetos\\projeto.qgz". Este projeto offline será excluído.')
    assert textos.MODIFICACOES in visiveis
    assert "Foram concluídas 3 cargas de trabalho nesta sessão." in visiveis
    assert visiveis.index(textos.MODIFICACOES) < visiveis.index(textos.CERTEZA)
    assert d.principal.text() == "Sim, enviar 2 edições"
    sem = _envio(DUAS, total=2, original="", concluidas=1)
    assert "um projeto em branco vai abrir" in _visiveis(sem)[0]
    assert "Foi concluída 1 carga de trabalho nesta sessão." in _visiveis(sem)
    assert d.windowTitle() == "Feixe — Enviar edições"


def test_envio_sem_edicoes_so_encerra(app):
    d = _envio([("a", "0", "0", "0", ""), ("c", "–", "–", "–", "só leitura")], total=0, original="/p.qgz",
               concluidas=0)  # fmt: skip
    visiveis = _visiveis(d)
    assert textos.MODIFICACOES not in visiveis and not d.resumo.isVisibleTo(d)
    assert "Nenhuma carga de trabalho foi concluída nesta sessão." in visiveis
    nomes = [b.text() for b in d.findChildren(dialogos.QPushButton) if b.isVisibleTo(d)]
    assert nomes == ["Ainda não", "Sim, encerrar"]  # sem edições, nada para ver no mapa


def test_tabela_do_envio_camada_e_edicoes(app):
    d = _envio(UMA)
    assert d.resumo.columnCount() == 2 and d.resumo.rowCount() == 1
    assert [d.resumo.horizontalHeaderItem(i).text() for i in range(2)] == ["Camada", "Edições"]
    assert (d.resumo.item(0, 0).text(), d.resumo.item(0, 1).text()) == ("lml_nome_local_p", "3")
    assert d.resumo.isVisibleTo(d) and not d.detalhes.aberto
    assert d.tabela.parent() is d.detalhes.conteudo  # novas, alteradas e apagadas ficam em Detalhes
    d = _envio(DUAS)
    # só as camadas com edição; a coluna "Mudaram na base" quando diz alguma coisa
    assert d.resumo.columnCount() == 3 and d.resumo.rowCount() == 2
    assert d.resumo.horizontalHeaderItem(2).text() == "Mudaram na base"
    assert d.resumo.item(0, 2).text() == "2 mudaram, sem problema"
    assert d.tabela.item(2, 4).text() == "só para ver"
    # nada de jargão visível no envio
    textos_visiveis = _visiveis(d)
    assert not any("transação" in t or "gatilho" in t for t in textos_visiveis)
    d.detalhes.botao.click()
    assert textos.RODAPE_ENVIO in _visiveis(d)


def test_escolher_versao_proxima_concluir_e_todas(app):
    itens = [{"pergunta": f"p{i}", "minha": None, "outra": None, "rotulo_minha": "Minha versão",
              "rotulo_outra": "Versão da base", "ver_no_mapa": lambda: None} for i in range(3)]  # fmt: skip
    d = dialogos.DialogoEscolher(None, itens)
    assert d.contador.text() == "Feição 1 de 3" and d.confirmar.text() == "Próxima →"
    assert d.bt_minha.isChecked()  # o padrão continua "Minha versão"
    d.bt_outra.setChecked(True)
    d._confirmar()
    d._confirmar()
    assert d.contador.text() == "Feição 3 de 3" and d.confirmar.text() == "Concluir"
    assert d.todas_minha.text() == "Usar a minha versão em todas"
    d.todas_base.click()
    assert d.result() == 1 and d.escolhas == {0: "outra", 1: "outra", 2: "outra"}
    d = dialogos.DialogoEscolher(None, itens)
    d.todas_minha.click()
    assert d.escolhas == {0: "minha", 1: "minha", 2: "minha"}
    um = dialogos.DialogoEscolher(None, itens[:1])
    assert um.todas_minha is None and um.confirmar.text() == "Concluir"


def test_descartar_mostra_que_ficou_marcado(app):
    itens = [
        {"frase": "Não foi possível criar esta feição de x.", "desfeita": False, "ver_no_mapa": lambda: None},
        {"frase": "Não foi possível apagar esta feição de y.", "desfeita": True, "ver_no_mapa": lambda: None},
    ]
    d = dialogos.DialogoRecusas(None, itens)
    b0, b1 = d.botoes_descartar
    assert b0.text() == "Descartar esta edição" and not b0.isChecked()
    assert b1.text() == "✓ Vai ser descartada" and b1.isChecked()
    b0.click()
    assert b0.text() == "✓ Vai ser descartada" and d.desfazer[0] is True
    b0.click()
    assert b0.text() == "Descartar esta edição" and d.desfazer[0] is False
    nomes = {b.text() for b in d.findChildren(dialogos.QPushButton)}
    assert {"Corrigir no mapa", "Voltar ao envio", "Ver no mapa"} <= nomes
    assert d.windowTitle() == "Feixe — Edições não aceitas"


def test_entrada_no_modo_offline_enxuta_com_o_resto_em_detalhes(app, tmp_path):
    grupos = [("gisdb · servidor:5432/gisdb", [("hid_trecho_l", "editar", 1200), ("lim_l", "consulta", 30)])]
    d = dialogos.DialogoLevar(
        None, "Hidrografia", ["2530-1", "2530-2"], grupos, ["Só funcionam com internet: OSM."],
        "1.230 feições na área", destino=str(tmp_path), insumos="Vão também 2 arquivos do projeto (3 MB).",
        final=lambda e: os.path.join(e, "Hidrografia - Offline - 2026-12-15"),
    )  # fmt: skip
    assert d.windowTitle() == "Feixe — Modo Offline"
    assert not d.detalhes.aberto
    visiveis = [r.text() for r in d.findChildren(dialogos.QLabel) if r.isVisibleTo(d)]
    assert visiveis[:3] == [
        "As seguintes atividades serão convertidas para trabalho offline: Hidrografia – 2530-1, Hidrografia – 2530-2",
        textos.PARA_QUE,
        "Selecione um local para salvar o projeto offline:",
    ]
    assert 'Vai ser criada a pasta "Hidrografia - Offline - 2026-12-15" neste local.' in visiveis
    for escondido in ("hid_trecho_l", "1.230 feições na área", "Vão também 2 arquivos do projeto (3 MB).",
                      "Só funcionam com internet: OSM.", "Sua fila em Hidrografia, com 4 km em volta."):  # fmt: skip
        assert escondido not in visiveis
    assert not any("servidor" in t or "5432" in t for t in visiveis)
    d.detalhes.botao.click()
    visiveis = [r.text() for r in d.findChildren(dialogos.QLabel) if r.isVisibleTo(d)]
    assert "hid_trecho_l" in visiveis and "só para ver" in visiveis and "editar" not in visiveis
    assert "Sua fila em Hidrografia, com 4 km em volta." in visiveis
    assert not any("servidor" in t for t in visiveis)  # um banco só: sem cabeçalho de conexão
    assert [b.text() for b in d.findChildren(dialogos.QPushButton) if b.isVisibleTo(d)][-2:] == [
        "Cancelar",
        "Converter",
    ]
    d._campo.textEdited.emit("")
    d._levar()
    assert d._erro.text() == 'Escolha onde salvar: digite o caminho ou clique em "Escolher…".'
    # Mais de uma atividade: cada folha com a dela.
    d = dialogos.DialogoLevar(None, "", [("Hidrografia", "2530-1"), ("ADE", "Lote 7")], [], [], "")
    assert d.intro.text().endswith("Hidrografia – 2530-1, ADE – Lote 7")


def test_resumo_tem_um_botao_que_diz_o_que_acontece_ao_fechar(app):
    from qgis.PyQt.QtWidgets import QPushButton

    r = dialogos.DialogoResumo(None, "Tudo enviado.", ["3 em Rios"], ["Folha 2534-3: concluída."], [],
                               textos.ABRIR_ORIGINAL)  # fmt: skip
    assert [b.text() for b in r.findChildren(QPushButton)] == [textos.ABRIR_ORIGINAL]
    r.fechar.click()
    assert r.result() == 1
    sem = dialogos.DialogoResumo(None, "Tudo enviado.", [], [], [])
    assert [b.text() for b in sem.findChildren(QPushButton)] == ["Fechar"]
