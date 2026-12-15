"""Pasta portátil sem QGIS: o pacote.json, a validação ao abrir, a cópia do workspace e o registro por pasta."""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3

from feixe.base_offline import portatil, registro, textos
from feixe.sync import esquema
from feixe.sync.workspace import Workspace


def _meta(versao=None, conta="u_1", ambiente="dev"):
    return {"ambiente": ambiente, "usuario": conta, "uf": "DF", "versao_esquema": str(versao or esquema.VERSAO)}


def _dados(**kw):
    d = portatil.novo("u_1", "dev", "0.1.0", esquema.VERSAO, "/p/Projeto.qgz", "Projeto.qgz", "PC-01", uuid="abc")
    d.update(kw)
    return d


# --- pacote.json ----------------------------------------------------------------------------------------------------
def test_pacote_json_grava_le_e_marca(tmp_path):
    pasta = str(tmp_path / "P-levado-2026-12-15")
    d = _dados(folhas=["2534-3"])
    portatil.gravar(pasta, d)
    assert portatil.pasta_do_projeto(os.path.join(pasta, "Projeto.qgz")) == os.path.abspath(pasta)
    assert portatil.pasta_do_projeto(str(tmp_path / "outro.qgz")) is None
    lido = portatil.ler(pasta)
    assert lido["estado"] == portatil.OFFLINE and lido["conta"] == "u_1" and lido["folhas"] == ["2534-3"]
    for campo in ("uuid", "ambiente", "versao_feixe", "versao_esquema", "criado_em", "projeto_origem",
                  "maquina_origem", "arquivo"):  # fmt: skip
        assert lido.get(campo) not in (None, ""), campo
    portatil.marcar(pasta, estado=portatil.DEVOLVIDO, devolvido_em="2026-12-15T12:00:00+00:00")
    assert portatil.ler(pasta)["estado"] == portatil.DEVOLVIDO
    assert not os.path.exists(portatil.caminhos(pasta).json + ".tmp")


def test_pacote_json_invalido(tmp_path):
    pasta = str(tmp_path / "x")
    try:
        portatil.ler(pasta)
        raise AssertionError("deveria recusar")
    except portatil.PacoteInvalido:
        pass
    os.makedirs(portatil.caminhos(pasta).feixe)
    with open(portatil.caminhos(pasta).json, "w") as f:
        f.write("{quebrado")
    try:
        portatil.ler(pasta)
        raise AssertionError("deveria recusar")
    except portatil.PacoteInvalido as e:
        assert "danificado" in str(e) and "Copie a pasta inteira" in str(e)
        assert "pacote.json" not in str(e) and "pacote.json" in e.detalhe  # o caminho só no detalhe


def test_nome_da_pasta_nao_repete(tmp_path):
    hoje = dt.date(2026, 12, 15)
    a = portatil.nome_pasta(str(tmp_path), "/x/Posic geo: local.qgz", hoje)
    assert os.path.basename(a) == "Posic geo_ local-levado-2026-12-15"
    os.makedirs(a)
    b = portatil.nome_pasta(str(tmp_path), "/x/Posic geo: local.qgz", hoje)
    assert os.path.basename(b) == "Posic geo_ local-levado-2026-12-15-2"


def test_pasta_final_vazia_e_ela_mesma(tmp_path):
    hoje = dt.date(2026, 12, 15)
    escolhida = tmp_path / "projeto offline do feixe"
    os.makedirs(escolhida)
    assert portatil.pasta_final(str(escolhida), "/x/Projeto de ADE.qgz", hoje) == str(escolhida)
    for lixo in (".DS_Store", "Thumbs.db", "desktop.ini"):  # o que o sistema põe sozinho não conta
        open(escolhida / lixo, "w").close()
    assert portatil.pasta_final(str(escolhida), "/x/Projeto de ADE.qgz", hoje) == str(escolhida)


def test_pasta_final_que_nao_existe_e_ela_mesma(tmp_path):
    escolhida = str(tmp_path / "nova pasta" / "do pendrive")
    assert portatil.pasta_final(escolhida, "/x/Projeto de ADE.qgz") == escolhida


def test_pasta_final_nao_vazia_cria_subpasta(tmp_path):
    hoje = dt.date(2026, 12, 15)
    escolhida = tmp_path / "Área de Trabalho" / "projeto offline do feixe"
    os.makedirs(escolhida)
    open(escolhida / "Projeto de ADE.qgz", "w").close()
    a = portatil.pasta_final(str(escolhida), "/x/Projeto de ADE.qgz", hoje)
    assert a == os.path.join(str(escolhida), "Projeto de ADE-levado-2026-12-15")
    os.makedirs(a)
    b = portatil.pasta_final(str(escolhida), "/x/Projeto de ADE.qgz", hoje)
    assert b == os.path.join(str(escolhida), "Projeto de ADE-levado-2026-12-15-2")
    # Só pasta dentro (sem arquivo) também é não vazia.
    so_pasta = tmp_path / "so pasta"
    os.makedirs(so_pasta / "sub")
    assert os.path.dirname(portatil.pasta_final(str(so_pasta), "p.qgz", hoje)) == str(so_pasta)


def test_relativo():
    assert portatil.relativo("/a/b/feixe/base_offline.gpkg", "/a/b") == "feixe/base_offline.gpkg"


# --- validar --------------------------------------------------------------------------------------------------------
def test_validar_ok_e_recusas():
    v, mig = esquema.VERSAO, set(esquema.MIGRACOES)
    assert portatil.validar(_dados(), "dev", _meta(), v, mig) == (portatil.OK, "")
    r, msg = portatil.validar(_dados(), "producao", _meta(), v, mig)
    assert r == portatil.RECUSADO and "outra versão do Feixe (desenvolvimento)" in msg and "'" not in msg
    r, msg = portatil.validar(_dados(versao_feixe="9.9.9"), "dev", _meta(versao=v + 1), v, mig)
    assert (r, msg) == (
        portatil.RECUSADO,
        'Atualize o Feixe para a versão 9.9.9 (botão "Atualizar o Feixe" na barra) para abrir esta pasta.',
    )
    r, msg = portatil.validar(_dados(formato=portatil.FORMATO + 1), "dev", _meta(), v, mig)
    assert r == portatil.RECUSADO and "Atualize o Feixe" in msg
    r, msg = portatil.validar(_dados(), "dev", {}, v, mig)
    assert r == portatil.RECUSADO and msg.startswith("Faltam as cargas") and "workspace.gpkg" not in msg
    r, msg = portatil.validar(_dados(), "dev", _meta(conta="outra"), v, mig)
    assert r == portatil.RECUSADO and "outro trabalho" in msg
    r, msg = portatil.validar(_dados(conta=""), "dev", _meta(), v, mig)
    assert r == portatil.RECUSADO and msg.startswith("Esta pasta está danificada")


def test_validar_esquema_velho_sem_migracao_recusa_em_vez_de_recriar():
    r, msg = portatil.validar(_dados(versao_feixe="0.1.0"), "dev", _meta(versao=3), 5, {3})  # falta a 4 -> 5
    assert r == portatil.RECUSADO and "Feixe 0.1.0" in msg and "envie de lá" in msg
    assert portatil.validar(_dados(), "dev", _meta(versao=3), 5, {3, 4}) == (portatil.OK, "")


def test_validar_devolvido_e_estado_desconhecido():
    r, msg = portatil.validar(_dados(estado="devolvido", devolvido_em="2026-12-14T19:00:00+00:00"), "dev", _meta(),
                              esquema.VERSAO, esquema.MIGRACOES)  # fmt: skip
    assert r == portatil.JA_DEVOLVIDO and "já foi enviado em 14/12/2026 às" in msg and "direto para a base" in msg
    r, _ = portatil.validar(_dados(estado="devolvendo"), "dev", _meta(), esquema.VERSAO, esquema.MIGRACOES)
    assert r == portatil.OK
    r, _ = portatil.validar(_dados(estado="futuro"), "dev", _meta(), esquema.VERSAO, esquema.MIGRACOES)
    assert r == portatil.RECUSADO


# --- cópia do workspace ---------------------------------------------------------------------------------------------
def test_copiar_workspace_leva_outbox_e_meta_sem_wal(tmp_path):
    ws = Workspace.abrir("dev", "u_1", "DF", raiz=str(tmp_path / "A"))
    try:
        with ws.transacao() as ex:
            ex.definir_meta("eu", json.dumps({"conta": "u_1"}))
            ex.executar(
                "INSERT INTO outbox (tabela, uuid, operacao, campos, hora, chave) VALUES (?, ?, ?, ?, ?, ?)",
                ("carga_trabalho", "u-1", "update", "{}", "2026-12-15T10:00:00+00:00", "k-1"),
            )
        destino = str(tmp_path / "feixe" / "workspace.gpkg")
        os.makedirs(os.path.dirname(destino))
        with ws._trava:
            n = portatil.copiar_workspace(ws.conn, destino, {portatil.META_UUID: "abc", portatil.META_MAQUINA: "PC"})
    finally:
        ws.fechar()
    assert n == 1  # a outbox vai como está: a chave evita o envio em dobro
    meta = portatil.meta_workspace(destino)
    assert meta["pacote.uuid"] == "abc" and meta["pacote.maquina_origem"] == "PC" and meta["usuario"] == "u_1"
    assert portatil.versao_workspace(destino) == esquema.VERSAO
    con = sqlite3.connect(destino)
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    assert con.execute("SELECT chave FROM outbox").fetchall() == [("k-1",)]
    con.close()
    assert not os.path.exists(destino + ".parcial") and not os.path.exists(destino + "-wal")


# --- registro por pasta ---------------------------------------------------------------------------------------------
def test_registro_uma_entrada_por_pasta(tmp_path):
    raiz = str(tmp_path)
    projeto = str(tmp_path / "proj" / "P.qgz")
    registro.anotar_pasta("dev", "u_1", "u1", str(tmp_path / "P-offline-1"), projeto,
                          {"levado_em": "2026-12-12T09:00:00+00:00"}, raiz=raiz)  # fmt: skip
    registro.anotar_pasta("dev", "u_1", "u2", str(tmp_path / "P-offline-2"), projeto,
                          {"levado_em": "2026-12-14T09:00:00+00:00"}, raiz=raiz)  # fmt: skip
    itens = registro.pastas_do_projeto("dev", "u_1", projeto, raiz=raiz)
    assert [i["uuid"] for i in itens] == ["u2", "u1"]  # a segunda não apaga a primeira; a mais recente primeiro
    assert registro.pastas_do_projeto("dev", "u_1", str(tmp_path / "outro.qgz"), raiz=raiz) == []
    assert registro.do_projeto("dev", "u_1", projeto, raiz=raiz) is None  # entrada de pasta não é pacote antigo
    registro.esquecer_pasta("dev", "u_1", "u2", raiz=raiz)
    assert [i["uuid"] for i in registro.pastas_do_projeto("dev", "u_1", projeto, raiz=raiz)] == ["u1"]
    # o arquivo fica em ~/.feixe/<amb>/<conta>/pacotes/registro.json, com o caminho da pasta
    with open(os.path.join(registro.pasta("dev", "u_1", raiz), "registro.json"), encoding="utf-8") as f:
        dados = json.load(f)
    assert dados["u1"]["pasta"] == os.path.abspath(str(tmp_path / "P-offline-1"))


def test_registro_pasta_e_pacote_antigo_convivem(tmp_path):
    raiz = str(tmp_path)
    projeto = str(tmp_path / "P.qgz")
    gpkg = tmp_path / "antigo.gpkg"
    gpkg.write_bytes(b"x")
    registro.anotar("dev", "u_1", projeto, str(gpkg), raiz=raiz)
    registro.anotar_pasta("dev", "u_1", "u1", str(tmp_path / "pasta"), projeto, raiz=raiz)
    assert registro.do_projeto("dev", "u_1", projeto, raiz=raiz)["gpkg"] == str(gpkg)
    assert len(registro.pastas_do_projeto("dev", "u_1", projeto, raiz=raiz)) == 1
    registro.esquecer("dev", "u_1", projeto, raiz=raiz)
    assert len(registro.pastas_do_projeto("dev", "u_1", projeto, raiz=raiz)) == 1


# --- textos ---------------------------------------------------------------------------------------------------------
def test_textos_da_pasta():
    assert textos.tamanho(1536 * 1024**2) == "1,5 GB"
    assert textos.pendentes_no_levar(1).startswith("1 ação sua ainda não enviada foi junto.")
    assert textos.pendentes_no_levar(3).startswith("3 ações suas ainda não enviadas foram junto.")
    assert textos.ficam_de_fora(["OSM"], [], ["Rascunho"]) == [
        "Só funcionam com internet: OSM.",
        "Não vão (camadas temporárias): Rascunho.",
    ]
    assert textos.insumos(0, 0) == ""
    assert textos.insumos(2, 3 * 1024**2) == "Vão também 2 arquivos do projeto (3 MB)."
    assert "2 trabalhos levados" in textos.pastas_fora(["A", "B"], "")
    um = textos.pastas_fora(["A"], " em 14/12/2026 às 16:05")
    assert um.startswith("Este projeto tem um trabalho levado em 14/12/2026 às 16:05, ainda não enviado.")
    assert um.endswith('clique em "Enviar edições".')
    assert textos.falta_cargas_ao_abrir(1) == (
        "As feições já foram enviadas. Falta 1 ação nas cargas; o Feixe envia sozinho quando houver rede."
    )
    # A cópia velha diz o computador só quando há um nome de verdade.
    velha = textos.copia_antiga(" em 14/12/2026 às 16:05", "ESTACAO-1")
    assert velha.startswith(
        "Esta é uma cópia velha: o trabalho já foi enviado em 14/12/2026 às 16:05 do computador ESTACAO-1."
    )
    assert "computador" not in textos.copia_antiga("", "computador") and "computador" not in textos.copia_antiga("", "")


def test_nome_do_ambiente_na_tela():
    assert portatil.nome_ambiente("hml") == "homologação"
    assert portatil.nome_ambiente("producao") == "produção"
    assert portatil.nome_ambiente("outro") == "outro"
