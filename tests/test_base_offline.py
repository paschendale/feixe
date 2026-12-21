"""Base offline: hash e comparação de valores, classificação das diferenças, registro e o pacote (sem QGIS)."""

from __future__ import annotations

import datetime as dt
import decimal
import sqlite3

from feixe.base_offline import diferencas as d
from feixe.base_offline import pacote, registro, textos, valores
from feixe.base_offline.diferencas import Retratada


# --- valores --------------------------------------------------------------------------------------------------------
def test_hash_estavel_e_sensivel():
    a = valores.hash_linha([1, "Lagoa", None, 1.5], b"\x01\x02")
    assert a == valores.hash_linha([1, "Lagoa", None, 1.5], b"\x01\x02")
    assert a != valores.hash_linha([1, "Lagoa", None, 1.6], b"\x01\x02")
    assert a != valores.hash_linha([1, "Lagoa", None, 1.5], b"\x01\x03")
    assert a != valores.hash_linha([1, "Lagoa", None, 1.5], None)


def test_canonico_char_com_espacos_e_milissegundos():
    assert valores.canonico("MI  ") == "MI"
    t = dt.datetime(2026, 12, 1, 10, 0, 0, 123456)
    assert valores.canonico(t) == "2026-12-01T10:00:00.123"
    assert valores.canonico(decimal.Decimal("1.50")) == valores.canonico(1.5)


def test_iguais_entre_pacote_e_banco():
    assert valores.iguais("2026-12-01T10:00:00.123Z", dt.datetime(2026, 12, 1, 10, 0, 0, 123456))
    assert valores.iguais("2026-12-01T10:00:00Z", dt.datetime(2026, 12, 1, 10, 0, 0))
    assert not valores.iguais("2026-12-01T10:00:01Z", dt.datetime(2026, 12, 1, 10, 0, 0))
    assert valores.iguais("2026-12-01", dt.date(2026, 12, 1))
    assert valores.iguais(1, True) and valores.iguais(0, False) and not valores.iguais(1, False)
    assert valores.iguais(-15.7801, -15.780099868774414)  # real (float4) no banco
    assert valores.iguais("MI", "MI ")
    assert valores.iguais(None, None) and not valores.iguais(None, 0) and not valores.iguais("", None)
    assert valores.iguais(3, 3) and not valores.iguais(3, 4)
    assert valores.iguais('{"a": 1}', {"a": 1})


def test_chave_texto():
    assert valores.chave_texto(198962) == "198962"
    assert valores.chave_texto(198962.0) == "198962"
    assert valores.chave_texto(None) is None


# --- diferenças -----------------------------------------------------------------------------------------------------
def _retrato():
    return {
        1: Retratada("10", "p1", "b1"),  # ninguém mexe
        2: Retratada("20", "p2", "b2"),  # eu altero
        3: Retratada("30", "p3", "b3"),  # eu apago
        4: Retratada("40", "p4", "b4"),  # o banco muda
        5: Retratada("50", "p5", "b5"),  # os dois alteram
        6: Retratada("60", "p6", "b6"),  # eu altero, o banco apaga
        7: Retratada("70", "p7", "b7"),  # eu apago, o banco altera
        8: Retratada("80", "p8", "b8"),  # os dois apagam
    }


def test_comparar_classifica_cada_caso():
    pacote_ = {1: "p1", 2: "p2x", 4: "p4", 5: "p5x", 6: "p6x", 9: "nova", 10: "colada"}
    banco = {"10": "b1", "20": "b2", "30": "b3", "40": "b4x", "50": "b5x", "70": "b7x"}
    r = d.comparar(_retrato(), pacote_, banco)
    assert r.novas == [9, 10]
    assert r.alteradas == [(2, "20")]
    assert r.apagadas == [(3, "30")]
    assert r.mudaram_no_banco == 1
    assert {(c.fid, c.minha, c.outra) for c in r.conflitos} == {
        (5, d.ALTERADA, d.ALTERADA), (6, d.ALTERADA, d.APAGADA), (7, d.APAGADA, d.ALTERADA),
    }  # fmt: skip
    assert r.alteracoes == 2 + 1 + 1 + 3


def test_operacoes_respeitam_escolhas_e_descartes():
    pacote_ = {1: "p1", 2: "p2x", 4: "p4", 5: "p5x", 6: "p6x", 9: "nova", 10: "colada"}
    banco = {"10": "b1", "20": "b2", "30": "b3", "40": "b4x", "50": "b5x", "70": "b7x"}
    r = d.comparar(_retrato(), pacote_, banco)
    assert [c.fid for c in r.pendentes({})] == [5, 6, 7]
    ops = r.operacoes({5: d.MINHA, 6: d.MINHA, 7: d.OUTRA, 10: d.DESCARTAR})
    assert [(o.tipo, o.fid, o.chave) for o in ops] == [
        (d.APAGAR, 3, "30"),
        (d.ATUALIZAR, 2, "20"),
        (d.ATUALIZAR, 5, "50"),
        (d.REINSERIR, 6, "60"),
        (d.INSERIR, 9, None),
    ]
    assert r.pendentes({5: d.MINHA, 6: d.MINHA, 7: d.OUTRA}) == []


def test_resumo():
    a = d.Diferencas(novas=[1], alteradas=[(2, "2")])
    b = d.Diferencas()
    c = d.Diferencas(conflitos=[d.Conflito(3, "3", d.ALTERADA, d.ALTERADA)])
    assert d.resumo({"a": a, "b": b, "c": c}) == {"alteracoes": 3, "camadas": 2, "conflitos": 1}


# --- registro -------------------------------------------------------------------------------------------------------
def test_registro_anota_e_esquece(tmp_path):
    gpkg = tmp_path / "p.gpkg"
    gpkg.write_bytes(b"x")
    projeto = str(tmp_path / "Posic.qgz")
    assert registro.do_projeto("dev", "u_1", projeto, raiz=str(tmp_path)) is None
    registro.anotar("dev", "u_1", projeto, str(gpkg), {"camadas": 2}, raiz=str(tmp_path))
    item = registro.do_projeto("dev", "u_1", projeto, raiz=str(tmp_path))
    assert item["gpkg"] == str(gpkg) and item["camadas"] == 2
    assert registro.do_projeto("dev", "outra", projeto, raiz=str(tmp_path)) is None
    gpkg.unlink()
    assert registro.do_projeto("dev", "u_1", projeto, raiz=str(tmp_path)) is None  # pacote sumiu
    registro.esquecer("dev", "u_1", projeto, raiz=str(tmp_path))
    assert registro.ler("dev", "u_1", raiz=str(tmp_path)) == {}


# --- pacote ---------------------------------------------------------------------------------------------------------
def _blob_ponto(x: float, y: float) -> bytes:
    import struct

    wkb = struct.pack("<BIdd", 1, 1, x, y)
    return b"GP\x00\x01" + struct.pack("<i", 4674) + wkb  # sem envelope


def _gpkg_falso(caminho: str) -> None:
    """O mínimo de GeoPackage que o pacote lê: a tabela da camada e o gpkg_geometry_columns."""
    conn = sqlite3.connect(caminho)
    conn.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT)")
    conn.execute("INSERT INTO gpkg_geometry_columns VALUES ('loc', 'geom')")
    conn.execute(
        "CREATE TABLE loc (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom BLOB, id INTEGER, nome TEXT, "
        "dt_atualizacao DATETIME)"
    )
    conn.executemany(
        "INSERT INTO loc (geom, id, nome, dt_atualizacao) VALUES (?, ?, ?, ?)",
        [(_blob_ponto(-47.9, -15.8), 100, "Vila A", "2026-12-01T10:00:00.000Z"),
         (_blob_ponto(-47.8, -15.7), 101, "Vila B", None)],
    )  # fmt: skip
    conn.commit()
    conn.close()


def test_pacote_manifesto_retrato_e_escolhas(tmp_path):
    gpkg = str(tmp_path / "p.gpkg")
    _gpkg_falso(gpkg)
    pacote.preparar(gpkg, {"ambiente": "dev", "folhas": ["2530-1"]})
    assert pacote.info(gpkg)["folhas"] == ["2530-1"]
    cam = pacote.CamadaPacote(
        layer_id="loc_abc", nome="Localidades", tabela="loc", provider="postgres", fonte="dbname='x' table=...",
        editavel=True, esquema="base", tabela_banco="loc", chave="id", coluna_geom="geom",
        colunas=["id", "nome", "dt_atualizacao"], conexao={"host": "h"},
    )  # fmt: skip
    pacote.gravar_camada(gpkg, cam)
    assert pacote.camadas(gpkg) == [cam]

    linhas = list(pacote.linhas(gpkg, cam))
    assert [(f, v["id"], v["nome"]) for f, v, _ in linhas] == [(1, 100, "Vila A"), (2, 101, "Vila B")]
    assert linhas[0][2][:1] == b"\x01"  # WKB, sem o cabeçalho do GeoPackage
    assert pacote.chaves(gpkg, cam) == {1: "100", 2: "101"}
    h = pacote.hashes(gpkg, cam)
    pacote.gravar_retrato(gpkg, "loc", [(fid, str(100 + fid - 1), hp, "b") for fid, hp in h.items()])
    assert pacote.retrato(gpkg, "loc")[1] == Retratada("100", h[1], "b")
    assert list(pacote.linhas(gpkg, cam, fids=[2]))[0][0] == 2

    pacote.escolher(gpkg, "loc", 1, d.MINHA)
    assert pacote.escolhas(gpkg, "loc") == {1: d.MINHA}
    pacote.escolher(gpkg, "loc", 1, None)
    assert pacote.escolhas(gpkg, "loc") == {}

    # a pessoa altera uma feição no pacote: só o hash dela muda
    conn = sqlite3.connect(gpkg)
    conn.execute("UPDATE loc SET nome = 'Vila B2' WHERE fid = 2")
    conn.commit()
    conn.close()
    h2 = pacote.hashes(gpkg, cam)
    assert h2[1] == h[1] and h2[2] != h[2]


# --- textos ---------------------------------------------------------------------------------------------------------
def test_textos_da_barra_e_do_envio():
    from feixe.base_offline import textos as t

    assert t.etiqueta_offline(1, 23, 2) == "Modo Offline · 1 folha · 23 edições · 2 cargas concluídas"
    assert t.etiqueta_offline(4, 1, 1) == "Modo Offline · 4 folhas · 1 edição · 1 carga concluída"
    assert t.etiqueta_offline(2, 0, 0) == "Modo Offline · 2 folhas · 0 edições · 0 cargas concluídas"
    assert t.etiqueta_offline(1, 1, 0, 2) == "Modo Offline · 1 folha · 1 edição · 0 cargas concluídas · 2 não aceitas"
    assert t.devolvido(37, 4) == "Enviado: 37 edições em 4 camadas."
    assert t.botao_devolver(23) == "Sim, enviar 23 edições"
    assert t.botao_devolver(1) == "Sim, enviar 1 edição"
    assert t.botao_devolver(0) == "Sim, encerrar" == t.ENCERRAR
    assert t.botao_escolher(1) == "Escolher versão" and t.botao_escolher(2) == "Escolher 2 versões"
    assert t.botao_resolver(1) == "Resolver 1 edição" and t.botao_resolver(3) == "Resolver 3 edições"
    assert t.no_banco(0, 0) == ""
    assert t.no_banco(2, 0) == "2 mudaram, sem problema"
    assert t.no_banco(2, 1) == "1 para decidir"
    assert t.subtitulo_envio(" em 14/12/2026 às 16:05", "u_2") == (
        "Modo Offline desde 14/12/2026 às 16:05 · enviando como u_2"
    )
    assert t.subtitulo_envio(" em 14/12/2026 às 16:05") == "Modo Offline desde 14/12/2026 às 16:05"
    assert t.grava_com(None) == ""
    # nomes antigos continuam valendo
    assert t.TRABALHAR == t.LEVAR == "Modo Offline" and t.DEVOLVER == t.ENVIAR == "Enviar edições"


def test_textos_da_entrada_no_modo_offline():
    pares = [("Hidrografia", "2530-1"), ("Hidrografia", "2530-2")]
    assert textos.converter(pares) == (
        "As seguintes atividades serão convertidas para trabalho offline: Hidrografia – 2530-1, Hidrografia – 2530-2"
    )
    assert textos.atividades_folhas([("ADE", "Lote livre 3")]) == "ADE – Lote livre 3"
    assert textos.onde_fica("/m/Hidrografia - Offline - 2026-12-15") == (
        'Vai ser criada a pasta "Hidrografia - Offline - 2026-12-15" neste local.'
    )
    assert textos.ONDE_SALVAR == "Selecione um local para salvar o projeto offline:"


def test_textos_do_envio_com_e_sem_o_original():
    com = textos.inicio_envio("C:\\Projetos\\projeto.qgz")
    assert com == (
        "O envio das edições vai sincronizar o trabalho com as bases de dados da CCAR e abrir o projeto original "
        '"C:\\Projetos\\projeto.qgz". Este projeto offline será excluído.'
    )
    sem = textos.inicio_envio("")
    assert "O projeto original não está neste computador: um projeto em branco vai abrir." in sem
    assert sem.endswith("Este projeto offline será excluído.")
    assert textos.inicio_envio(None) == "O envio das edições vai sincronizar o trabalho com as bases de dados da CCAR."
    assert textos.concluidas_na_sessao(3) == "Foram concluídas 3 cargas de trabalho nesta sessão."
    assert textos.concluidas_na_sessao(1) == "Foi concluída 1 carga de trabalho nesta sessão."
    assert textos.concluidas_na_sessao(0) == "Nenhuma carga de trabalho foi concluída nesta sessão."
    assert textos.CERTEZA == "Tem certeza de que quer concluir a sessão de trabalho offline?"


def test_coluna_mudaram_na_base_vazia():
    from feixe.base_offline import textos as t

    uma = [("lml_nome_local_p", "2", "1", "0", ""), ("lml_limite_l", "–", "–", "–", "só leitura")]
    assert t.coluna_base_vazia(uma)
    mudou = [("a", "1", "0", "0", "2 mudaram, sem problema")]
    assert not t.coluna_base_vazia(mudou)


def test_pergunta_do_conflito_e_frase_da_recusa():
    from feixe.base_offline import textos as t

    c = d.Conflito(1, "1", d.ALTERADA, d.ALTERADA)
    assert t.pergunta_conflito(c, "hid_massa_dagua_a") == (
        "Esta feição de hid_massa_dagua_a mudou na base depois que você entrou no Modo Offline. Qual versão fica?"
    )
    assert "foi apagada na base" in t.pergunta_conflito(d.Conflito(1, "1", d.ALTERADA, d.APAGADA), "x")
    assert "Você apagou" in t.pergunta_conflito(d.Conflito(1, "1", d.APAGADA, d.ALTERADA), "x")
    # neutro: quem mudou na base pode ser a própria pessoa, em outro computador
    for minha, outra in ((d.ALTERADA, d.ALTERADA), (d.ALTERADA, d.APAGADA), (d.APAGADA, d.ALTERADA)):
        frase = t.pergunta_conflito(d.Conflito(1, "1", minha, outra), "x")
        assert "outra pessoa" not in frase.lower() and "banco" not in frase
    assert t.outra_rotulo(c) == "Versão da base"
    assert t.outra_rotulo(d.Conflito(1, "1", d.ALTERADA, d.APAGADA)) == "Versão da base (apagada)"
    assert "outra pessoa" not in t.linha_conflitos(1, 1).lower()
    assert t.minha_rotulo(c) == "Minha versão"
    assert t.minha_rotulo(d.Conflito(1, "1", d.APAGADA, d.ALTERADA)) == "Minha versão (apagada)"
    frase = t.frase_recusa(
        d.APAGAR, "lml_posic_geo_localidade_p",
        "Usuario conectado [u_1 LML_POSIC_GEO_LOCALIDADE_P 198962] não pode excluir esse dado.",
        "Para excluir uma localidade validada no BNGB, é preciso usar função específica para exclusão ou, no caso de "
        "cidade e vila, entrar em contato com a GNG. Dúvidas contatar DGC/CCAR/GID-Desenv.",
    )  # fmt: skip
    assert frase.startswith("Não foi possível apagar esta feição de lml_posic_geo_localidade_p. Motivo: Para excluir")
    assert "Dúvidas" not in frase and frase.endswith("GNG.")
    assert (
        t.frase_recusa(d.ATUALIZAR, "x", "valor inválido", None)
        == "Não foi possível alterar esta feição de x. Motivo: valor inválido"
    )
    assert t.frase_recusa(d.INSERIR, "x", "", None) == "Não foi possível criar esta feição de x."


def test_linhas_do_envio_no_singular_e_no_plural():
    assert textos.linha_recusas(1, 1) == '1 edição não aceita. Clique em "Resolver".'
    assert textos.linha_recusas(3, 2) == '2 edições não aceitas. Clique em "Resolver".'
    assert textos.linha_recusas(2, 0) == "Resolvido."
    assert textos.linha_conflitos(1, 1) == (
        "1 feição para decidir: ela mudou na base depois que você entrou no Modo Offline."
    )
    assert textos.linha_conflitos(3, 2).startswith("2 feições para decidir")
    assert textos.linha_conflitos(3, 0) == "3 versões escolhidas."
    assert textos.linha_conflitos(1, 0) == "Versão escolhida."


def test_nenhum_texto_da_tela_usa_o_vocabulario_antigo():
    from feixe.base_offline import textos as t

    frases = [
        t.etiqueta_offline(2, 3, 1), t.devolvido(3, 1), t.botao_devolver(0), t.linha_recusas(2, 1),
        t.linha_conflitos(2, 2), t.levado("/x/Pasta", 3), t.conta_do_pacote("u_1"),
        t.pastas_fora(["a"], " em 14/12/2026 às 16:05"), t.pastas_fora(["a", "b"], ""), t.JA_VOLTOU, t.MUDARAM_AGORA,
        t.copia_antiga(" em 14/12/2026 às 16:05", "ESTACAO-1"), t.sem_banco_feixe(), t.ja_tinha_voltado(),
        t.falta_cargas_ao_abrir(2), t.SALVE_PARA_TERMINAR,
        t.fim_do_envio("/o/P.qgz", True, "/x/H - Sincronizado - 2026-12-15", True, []),
        t.fim_do_envio("/o/P.qgz", None, "/x/H - Sincronizado - 2026-12-15", False, ["a.shp"]),
        t.insumos(2, 2048), t.pendentes_no_levar(2),
        t.RODAPE_ENVIO, t.ABRIR_OFFLINE, *t.ficam_de_fora(["a"], ["b"], ["c"]),
        t.sem_folhas("X", [], True), t.sem_folhas("X", [("Y", True)], True), t.sem_amostras(None),
        t.concluidas_na_sessao(2), t.linha_conflitos(1, 1), t.subtitulo_envio(" em 14/12/2026 às 16:05"),
        t.onde_fica("/m/Pasta"),
    ]  # fmt: skip
    for f in frases:
        baixo = f.lower().replace("modo offline", "")  # o nome do recurso é a única forma de "offline" na tela
        for proibido in ("offline", "devolv", "banco", "pacote", "insumo", "voltar ao", "transação", "gatilho",
                         "levad", "levar trabalho", "levou"):  # fmt: skip
            assert proibido not in baixo, (proibido, f)


def test_base_offline_ligada_no_build_e_a_chave_local_so_dispensa_a_permissao(monkeypatch):
    import sys
    import types

    from feixe.core import recursos

    assert recursos.BASE_OFFLINE is True  # liberada: aparece para quem o supervisor liberou na Equipe
    valores_locais: dict = {}

    class Settings:
        def value(self, chave, padrao=None, type=None):  # noqa: A002
            return valores_locais.get(chave, padrao)

    core = types.ModuleType("qgis.core")
    core.QgsSettings = Settings
    monkeypatch.setitem(sys.modules, "qgis", types.ModuleType("qgis"))
    monkeypatch.setitem(sys.modules, "qgis.core", core)
    assert recursos.base_offline() is True and recursos.todos()["base_offline"] is True
    assert recursos.levar_sem_permissao() is False  # o build não dispensa a permissão
    valores_locais["feixe/recursos/base_offline"] = True
    assert recursos.base_offline() is True and recursos.levar_sem_permissao() is True
    # Um build com o recurso desligado: só a chave local o liga.
    monkeypatch.setattr(recursos, "BASE_OFFLINE", False)
    assert recursos.base_offline() is True
    valores_locais.clear()
    assert recursos.base_offline() is False and recursos.todos()["base_offline"] is False


def test_sem_folhas_diz_onde_ha_folhas_e_o_que_fazer():
    nada = textos.sem_folhas("Nome local", [], True)
    assert nada.startswith("Sua fila está vazia em Nome local. Peça uma folha ao supervisor")
    fora = textos.sem_folhas("Nome local", [("Posição geográfica de localidade", False)], True)
    assert fora.startswith("Suas folhas estão em Posição geográfica de localidade. Faça assim: 1)")
    assert "Carregar as camadas do Feixe" in fora and '3) "Modo Offline"' in fora
    trocar = textos.sem_folhas("Nome local", [("Localidades", True), ("Hidrografia", True)], True)
    assert trocar.startswith("Sem folhas em Nome local. Troque para Localidades no botão da atividade")
    assert "Ligue o modo Executar, escolha Localidades" in textos.sem_folhas(None, [("Localidades", True)], False)
    assert "outro tema" in textos.sem_amostras("CQ · Hidrografia")
