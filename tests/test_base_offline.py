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
def test_textos_da_barra_e_do_devolver():
    from feixe.base_offline import textos as t

    assert t.etiqueta_offline(4, 37) == "Offline · 4 folhas · 37 alterações"
    assert t.etiqueta_offline(1, 1, 2) == "Offline · 1 folha · 1 alteração · 2 que o banco não aceita"
    assert t.devolvido(37, 4).startswith("Devolvido: 37 alterações em 4 camadas.")
    assert t.botao_devolver(37) == "Devolver 37 alterações"
    assert t.no_banco(0, 0) == "nada mudou"
    assert t.no_banco(2, 0) == "2 mudaram, sem choque"
    assert t.no_banco(2, 1) == "1 conflito"


def test_pergunta_do_conflito_e_frase_da_recusa():
    from feixe.base_offline import textos as t

    c = d.Conflito(1, "1", d.ALTERADA, d.ALTERADA)
    assert t.pergunta_conflito(c, "hid_massa_dagua_a") == (
        "Esta feição de hid_massa_dagua_a também mudou no banco depois que você levou o trabalho offline (por outra "
        "pessoa ou por você, em outro computador). Qual fica?"
    )
    assert "foi apagada no banco" in t.pergunta_conflito(d.Conflito(1, "1", d.ALTERADA, d.APAGADA), "x")
    assert "Você apagou" in t.pergunta_conflito(d.Conflito(1, "1", d.APAGADA, d.ALTERADA), "x")
    # neutro: quem mudou no banco pode ser a própria pessoa, em outro computador
    for minha, outra in ((d.ALTERADA, d.ALTERADA), (d.ALTERADA, d.APAGADA), (d.APAGADA, d.ALTERADA)):
        assert not t.pergunta_conflito(d.Conflito(1, "1", minha, outra), "x").startswith("Outra pessoa")
    assert t.outra_rotulo(c) == "A do banco"
    assert t.outra_rotulo(d.Conflito(1, "1", d.ALTERADA, d.APAGADA)) == "A do banco (apagada)"
    assert "outra pessoa" not in t.linha_conflitos(1, 1).lower()
    assert t.minha_rotulo(d.Conflito(1, "1", d.APAGADA, d.ALTERADA)) == "A minha (apagada)"
    frase = t.frase_recusa(
        d.APAGAR, "lml_posic_geo_localidade_p",
        "Usuario conectado [u_1 LML_POSIC_GEO_LOCALIDADE_P 198962] não pode excluir esse dado.",
        "Para excluir uma localidade validada no BNGB, é preciso usar função específica para exclusão ou, no caso de "
        "cidade e vila, entrar em contato com a GNG. Dúvidas contatar DGC/CCAR/GID-Desenv.",
    )  # fmt: skip
    assert frase.startswith("O banco não deixa apagar esta feição de lml_posic_geo_localidade_p. Para excluir")
    assert "Dúvidas" not in frase and frase.endswith("GNG.")
    assert (
        t.frase_recusa(d.ATUALIZAR, "x", "valor inválido", None)
        == "O banco não deixa alterar esta feição de x. valor inválido"
    )


def test_linhas_do_devolver_no_singular_e_no_plural():
    assert textos.linha_recusas(1, 1) == "O banco não aceita 1 alteração. Corrija ou desfaça cada uma."
    assert textos.linha_recusas(3, 2) == "O banco não aceita 2 alterações. Corrija ou desfaça cada uma."
    assert textos.linha_recusas(2, 0) == "As recusas do banco já foram resolvidas."
    assert "escolha qual versão fica" in textos.linha_conflitos(1, 1)
    assert textos.linha_conflitos(3, 2).startswith("2 de 3 feições")
    assert textos.linha_conflitos(3, 0) == "Os 3 conflitos já têm escolha."


def test_base_offline_desligada_no_build_e_ligada_so_pela_chave_local(monkeypatch):
    import sys
    import types

    from feixe.core import recursos

    assert recursos.BASE_OFFLINE is False  # a homologação sai desligada para todo mundo
    valores_locais: dict = {}

    class Settings:
        def value(self, chave, padrao=None, type=None):  # noqa: A002
            return valores_locais.get(chave, padrao)

    core = types.ModuleType("qgis.core")
    core.QgsSettings = Settings
    monkeypatch.setitem(sys.modules, "qgis", types.ModuleType("qgis"))
    monkeypatch.setitem(sys.modules, "qgis.core", core)
    assert recursos.base_offline() is False
    assert recursos.todos()["base_offline"] is False
    valores_locais["feixe/recursos/base_offline"] = True
    assert recursos.base_offline() is True
    assert recursos.todos()["base_offline"] is True


def test_sem_folhas_diz_onde_ha_folhas_e_o_que_fazer():
    nada = textos.sem_folhas("Nome local", [], True)
    assert "Não há folhas na sua fila em Nome local" in nada
    fora = textos.sem_folhas("Nome local", [("Posição geográfica de localidade", False)], True)
    assert "essa atividade ainda não está nas camadas do Feixe" in fora
    assert "Carregar as camadas do Feixe" in fora and "Posição geográfica de localidade" in fora
    trocar = textos.sem_folhas("Nome local", [("Localidades", True), ("Hidrografia", True)], True)
    assert trocar.startswith("Você está em Nome local, sem folhas na sua fila. Você tem folhas em Localidades e ")
    assert "Ligue o modo Executar e escolha Localidades" in textos.sem_folhas(None, [("Localidades", True)], False)
    assert "outro tema" in textos.sem_amostras("CQ · Hidrografia")
