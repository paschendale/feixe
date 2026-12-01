import json

from feixe.core import atualizacao as at


def test_ordem_das_versoes():
    ordem = ["0.1.0-rc.1", "0.1.0-rc.2", "0.1.0-rc.10", "0.1.0", "0.1.1-rc.1", "0.1.1", "0.2.0", "1.0.0"]
    assert sorted(ordem, key=at.chave) == ordem
    assert at.chave("0.1") is None and at.chave("v0.1.0") is None and at.chave(None) is None


def test_canal_e_url():
    assert at.canal("0.1.0-rc.3") == "hml" and at.canal("0.1.0") == "estavel"
    assert (
        at.url_manifesto("https://x.github.io/feixe/", "0.1.0-rc.1") == "https://x.github.io/feixe/atualizacao-hml.json"
    )
    assert at.url_manifesto("https://x.github.io/feixe", "0.2.0") == "https://x.github.io/feixe/atualizacao.json"


def _m(versao, minima=None):
    return {"versao": versao, "minima": minima, "notas": "n", "zip": "https://z/feixe.zip"}


def test_situacao():
    assert at.situacao("0.1.0-rc.2", _m("0.1.0-rc.2"))["estado"] == at.EM_DIA
    assert at.situacao("0.1.0-rc.1", _m("0.1.0-rc.2"))["estado"] == at.DISPONIVEL
    assert at.situacao("0.1.0-rc.1", _m("0.1.0-rc.3", "0.1.0-rc.3"))["estado"] == at.OBRIGATORIA
    assert at.situacao("0.1.0-rc.2", _m("0.1.0-rc.3", "0.1.0-rc.2"))["estado"] == at.DISPONIVEL
    # Build local à frente do publicado não é aviso.
    assert at.situacao("0.2.0", _m("0.1.0"))["estado"] == at.EM_DIA
    assert at.situacao("0.1.0", None)["estado"] == at.DESCONHECIDO
    assert at.situacao("dev", _m("0.1.0", "0.1.0"))["estado"] == at.DESCONHECIDO


def test_manifesto_invalido_nunca_bloqueia():
    for texto in (None, "", "<html>proxy</html>", "[]", json.dumps({"versao": "x"}), json.dumps(_m("0.1.0", "y"))):
        assert at.ler_manifesto(texto) is None
        assert at.situacao("0.1.0-rc.1", at.ler_manifesto(texto))["estado"] == at.DESCONHECIDO
    assert at.ler_manifesto(json.dumps(_m("0.1.0")))["versao"] == "0.1.0"


def test_texto_aviso():
    assert at.texto_aviso(at.situacao("0.1.0-rc.2", _m("0.1.0-rc.2"))) is None
    assert "0.1.0-rc.3" in at.texto_aviso(at.situacao("0.1.0-rc.1", _m("0.1.0-rc.3")))
    assert "não pode mais" in at.texto_aviso(at.situacao("0.1.0-rc.1", _m("0.1.0-rc.3", "0.1.0-rc.3")))


def test_manifesto_do_release():
    from scripts.ci.gerar_plugins_xml import manifesto

    assert manifesto([]) == {}
    versoes = [
        {"versao": "0.1.0-rc.1", "zip": "z1", "mensagem": "primeira"},
        {"versao": "0.1.0-rc.3", "zip": "z3", "mensagem": "Corrige o push.\n\nObrigatória: sim\n"},
        {"versao": "0.1.0-rc.10", "zip": "z10", "mensagem": "Ajustes no painel."},
        {"versao": "0.1.0-rc.2", "zip": "z2", "mensagem": "obrigatoria: SIM"},
    ]
    m = manifesto(versoes)
    assert m == {"versao": "0.1.0-rc.10", "minima": "0.1.0-rc.3", "notas": "Ajustes no painel.", "zip": "z10"}
    m = manifesto(versoes[:2])
    assert m["minima"] == "0.1.0-rc.3" and m["notas"] == "Corrige o push."
    assert manifesto(versoes[:1])["minima"] is None


def test_id_do_plugin_no_repositorio_e_a_pasta():
    # O instalador do QGIS usa file_name.partition(".")[0] como id do plugin: tem de dar "feixe".
    import re

    from scripts.ci.gerar_plugins_xml import entrada

    meta = {"name": "Feixe", "description": "d", "qgisminimumversion": "3.22", "author": "a"}
    xml = entrada(meta, "0.1.0-rc.1", "https://x/feixe-0.1.0-rc.1.zip", "2026-12-01", True)
    nome = re.search(r"<file_name>(.*)</file_name>", xml).group(1)
    assert nome.partition(".")[0] == "feixe"


def test_nome_da_homologacao_no_repositorio():
    from scripts.ci.gerar_plugins_xml import entrada

    meta = {"name": "Feixe", "description": "d", "qgisminimumversion": "3.22", "author": "a"}
    assert 'name="Feixe - Homologação"' in entrada(meta, "0.1.0-rc.2", "u", "2026-12-01", True)
    assert 'name="Feixe"' in entrada(meta, "0.1.0", "u", "2026-12-01", False)


def test_repositorio_lista_so_a_mais_recente():
    # O instalador do QGIS deixa a última entrada de mesmo id sobrescrever as outras: só pode haver uma.
    from scripts.ci.gerar_plugins_xml import mais_recente

    itens = [("0.1.0-rc.3", "c"), ("0.1.0-rc.10", "d"), ("0.1.0-rc.1", "a")]
    assert mais_recente(itens) == [("0.1.0-rc.10", "d")]
    assert mais_recente([]) == []
