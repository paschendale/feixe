"""Diálogos do trabalho levado com o QGIS: o botão verde do envio leva ao próximo passo, a tabela só quando ajuda, a
escolha da mesma versão para todas, o descarte com o estado à vista e o Levar com o resto em "Detalhes".

Só roda com o Python do QGIS (pula sem ele)::

    /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 -m pytest -p no:cacheprovider \\
        tests/test_base_offline_dialogos_qgis.py
"""

from __future__ import annotations

import pytest

pytest.importorskip("qgis.core")

from feixe.base_offline import dialogos, textos  # noqa: E402

D = dialogos.DialogoDevolver
UMA = [("lml_nome_local_p", "2", "1", "0", "")]
DUAS = [("a", "1", "0", "0", textos.no_banco(2, 0)), ("b", "0", "0", "1", ""), ("c", "–", "–", "–", "só leitura")]


def _envio(linhas, conflitos=0, pendentes=0, recusas=0, abertas=0, total=3):
    return D(None, textos.TITULO_ENVIO, "Levado em 14/12/2026 às 16:05 · ", linhas, (2, 1, 0, total), conflitos,
             pendentes, recusas, abertas, textos.botao_devolver(total))  # fmt: skip


def test_botao_verde_do_envio_leva_ao_proximo_passo(app):
    d = _envio(UMA, conflitos=2, pendentes=2, recusas=1, abertas=1)
    assert (d.principal.text(), d.acao_principal) == ("Escolher 2 versões", D.ESCOLHER)
    assert d.principal.isEnabled()
    d = _envio(UMA, conflitos=2, pendentes=0, recusas=2, abertas=2)
    assert (d.principal.text(), d.acao_principal) == ("Resolver 2 edições", D.RECUSAS)
    d = _envio(UMA, conflitos=2, pendentes=0, recusas=2, abertas=0)
    assert (d.principal.text(), d.acao_principal) == ("Enviar 3 edições", D.DEVOLVER)
    d.principal.click()
    assert d.acao == D.DEVOLVER and d.result() == 1
    d = _envio([("a", "0", "0", "0", "")], total=0)
    assert d.principal.text() == "Encerrar" and d.principal.toolTip() == textos.DICA_ENCERRAR
    # os botões por linha continuam, para quem quer
    nomes = {b.text() for b in _envio(UMA, conflitos=1, pendentes=1, recusas=1, abertas=1).findChildren(
        dialogos.QPushButton)}  # fmt: skip
    assert {"Escolher versão", "Resolver", "Ver no mapa", "Agora não"} <= nomes


def test_tabela_do_envio_so_quando_ajuda(app):
    d = _envio(UMA)
    assert d.frase == "3 edições em lml_nome_local_p. Nada mudou na base depois que você levou o trabalho."
    assert not d.detalhes.aberto and d.tabela.parent() is d.detalhes.conteudo  # a tabela fica em Detalhes
    assert d.tabela.columnCount() == 4  # sem a coluna "Mudaram na base", toda vazia
    d = _envio(DUAS)
    assert d.frase is None and d.tabela.parent() is not d.detalhes.conteudo
    assert d.tabela.columnCount() == 5
    assert d.tabela.horizontalHeaderItem(4).text() == "Mudaram na base"
    assert d.tabela.item(2, 4).text() == "só para ver"
    # sem a coluna, a camada que não se edita diz isso no nome
    d = _envio([("a", "1", "0", "0", ""), ("b", "0", "1", "0", ""), ("c", "–", "–", "–", "só leitura")])
    assert d.tabela.columnCount() == 4 and d.tabela.item(2, 0).text() == "c (só para ver)"
    # nada de jargão visível no envio
    textos_visiveis = [r.text() for r in d.findChildren(dialogos.QLabel) if r.isVisibleTo(d)]
    assert textos.RODAPE_ENVIO in textos_visiveis
    assert not any("transação" in t or "gatilho" in t for t in textos_visiveis)
    assert d.windowTitle() == "Feixe — Enviar edições"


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


def test_levar_enxuto_com_o_resto_em_detalhes(app, tmp_path):
    grupos = [("gisdb · servidor:5432/gisdb", [("hid_trecho_l", "editar", 1200), ("lim_l", "consulta", 30)])]
    d = dialogos.DialogoLevar(
        None, "Hidrografia", ["2534-3", "2534-1"], grupos, ["Só funcionam com internet: OSM."],
        "1.230 feições na área", destino=str(tmp_path), insumos="Vão também 2 arquivos do projeto (3 MB).",
    )  # fmt: skip
    assert d.windowTitle() == "Feixe — Levar trabalho"
    assert not d.detalhes.aberto
    visiveis = [r.text() for r in d.findChildren(dialogos.QLabel) if r.isVisibleTo(d)]
    assert "2534-3, 2534-1" in visiveis and "A pasta vai ficar em:" in visiveis
    for escondido in ("hid_trecho_l", "1.230 feições na área", "Vão também 2 arquivos do projeto (3 MB).",
                      "Só funcionam com internet: OSM."):  # fmt: skip
        assert escondido not in visiveis
    assert not any("servidor" in t or "5432" in t for t in visiveis)
    d.detalhes.botao.click()
    visiveis = [r.text() for r in d.findChildren(dialogos.QLabel) if r.isVisibleTo(d)]
    assert "hid_trecho_l" in visiveis and "só para ver" in visiveis and "editar" not in visiveis
    assert not any("servidor" in t for t in visiveis)  # um banco só: sem cabeçalho de conexão
    assert "Levar" in {b.text() for b in d.findChildren(dialogos.QPushButton)}
    d._campo.textEdited.emit("")
    d._levar()
    assert d._erro.text() == 'Escolha onde salvar: digite o caminho ou clique em "Escolher…".'


def test_resumo_tem_um_botao_que_diz_o_que_acontece_ao_fechar(app):
    from qgis.PyQt.QtWidgets import QPushButton

    r = dialogos.DialogoResumo(None, "Tudo enviado.", ["3 em Rios"], ["Folha 2534-3: concluída."], [],
                               textos.ABRIR_ORIGINAL)  # fmt: skip
    assert [b.text() for b in r.findChildren(QPushButton)] == [textos.ABRIR_ORIGINAL]
    r.fechar.click()
    assert r.result() == 1
    sem = dialogos.DialogoResumo(None, "Tudo enviado.", [], [], [])
    assert [b.text() for b in sem.findChildren(QPushButton)] == ["Fechar"]
