"""D-195: a atividade ativa. "Próxima carga" só anda nela, e o seletor da barra mostra o que falta em cada uma."""

from feixe.core.dados.local import cargas as lc
from feixe.core.dados.local import cq as lq
from feixe.core.dados.local import grupos as lg

from tests.sync.conftest import USUARIO, VERSAO, _aud, _u, carga
from tests.sync.test_cq_execucao import cq  # noqa: F401 - fixture


def _segunda_atividade(ws):
    """Uma revisão (atividade 101) na mesma folha 2534, em passagem aberta, com duas cargas minhas."""
    with ws.transacao() as ex:
        ex.gravar_remoto("atividade", {"id": 101, "cod_projeto": 5, "id_tema": 1, "fase": "aquisicao",
                                       "nome": "Revisão pontual BC100 - Hidrografia", "geracao": "grade",
                                       "grade_nivel": 5000, "ativo": True, "atualizado_em": VERSAO})  # fmt: skip
        ex.gravar_remoto("lote_etapa", {"id": 12, "uuid": _u(), "id_lote": 1, "id_fluxo_etapa": 10, "uf": "DF",
                                        "instancia": 2, "revisao": 2, "situacao": "em_andamento",
                                        "expor_ocorrencias": False, **_aud()})  # fmt: skip
        for c in (carga(1201, 12, USUARIO, -47.81, -15.80), carga(1202, 12, USUARIO, -47.30, -15.80)):
            ex.gravar_remoto("carga_trabalho", dict(c, id_atividade=101))


def test_proxima_fica_na_atividade_ativa(ws):
    _segunda_atividade(ws)
    with ws.leitura() as ex:
        # Entre todas, a 1201 (outra atividade) é a mais perto da 1002 fora da passagem; na ativa, não aparece.
        assert lc.proxima(ex, 1002, excluir=[1001, 1003])["id"] == 1201
        assert lc.proxima(ex, 1002, excluir=[1001, 1003], atividades=[100]) is None
        assert lc.proxima(ex, 1001, atividades=[100])["id"] == 1002
        assert lc.proxima(ex, 1201, atividades=[101])["id"] == 1202
        assert lc.proxima(ex, 1201, atividades=[101])["id_atividade"] == 101
        assert lc.proxima(ex, 1001, atividades=[]) is None


def test_pendentes_e_subgrupos_por_atividade(ws):
    _segunda_atividade(ws)
    with ws.leitura() as ex:
        assert lg.pendentes_por_atividade(ex) == {100: {"cargas": 3, "amostras": 0, "ocorrencias": 0},
                                                  101: {"cargas": 2, "amostras": 0, "ocorrencias": 0}}  # fmt: skip
        grupos = lg.execucao(ex)
    # Cada atividade no seu subgrupo, com o que falta (a 3001 é de passagem encerrada: fora).
    assert [(g["rotulo"], g["pendentes"]["total"]) for g in grupos] == [
        ("Aquisição BC100 - Hidrografia", 3), ("Revisão pontual BC100 - Hidrografia", 2)]  # fmt: skip
    plano = lg.plano_execucao(grupos)
    assert [p["chave"] for p in plano] == ["a-100", "a-101"]


# --- CQ: o elemento ativo (D-196) ------------------------------------------------------------------------------------


def _segundo_elemento(ws):
    """Comissão (atividade 201) na mesma passagem de CQ 12, com uma amostra minha entre a 4001 e a 4002."""
    with ws.transacao() as ex:
        ex.gravar_remoto("atividade", {"id": 201, "cod_projeto": 5, "id_tema": 1, "fase": "cq",
                                       "nome": "CQ Hidrografia - Comissão", "geracao": "amostra_area",
                                       "elemento": "Comissão", "ativo": True, "atualizado_em": VERSAO})  # fmt: skip
        ex.gravar_remoto("cq_plano", {"id": 803, "uuid": _u(), "id_lote_etapa": 12, "id_atividade": 201, "uf": "DF",
                                      "nivel_inspecao": "II", "letra_codigo": "B", "tamanho_lote_n": 9,
                                      "tamanho_amostra_n": 3, "numero_aceitacao_ac": 0, "lqa": 4.0,
                                      "resultado": "pendente", **_aud()})  # fmt: skip
        c = carga(4101, 12, USUARIO, -47.85, -15.80)
        c.update(id_atividade=201, id_cq_plano=803)
        ex.gravar_remoto("carga_trabalho", c)
        ex.gravar_remoto("cq_amostra", {"id": 9101, "uuid": _u(), "id_cq_plano": 803, "id_carga_trabalho": 4101,
                                        "uf": "DF", **_aud()})  # fmt: skip


def test_proxima_amostra_fica_no_elemento_ativo(ws, cq):  # noqa: F811
    _segundo_elemento(ws)
    with ws.leitura() as ex:
        # Entre todos, a mais perto da 4001 é a 4101 (Comissão); no elemento ativo (Omissão), a 4002.
        assert lq.proxima(ex, 4001)["carga"]["id"] == 4101
        assert lq.proxima(ex, 4001, [200])["carga"]["id"] == 4002
        assert lq.proxima(ex, 4002, [201])["carga"]["id"] == 4101
        assert lq.proxima_amostra(ex, None, 4001, [200])["carga"]["id"] == 4002
        assert lg.pendentes_por_atividade(ex)[201] == {"cargas": 0, "amostras": 1, "ocorrencias": 0}
        # O andamento do elemento na folha, não o da passagem inteira.
        assert lq.progresso_elemento(ex, 12, 200) == {"id_lote_etapa": 12, "folha_revisao": "2534-1", "total": 2,
                                                      "concluidas": 0}  # fmt: skip
    with ws.transacao() as ex:
        r = lq.avaliar(ex, 9001, 1, atividades=[200])
    assert r["proxima"]["carga"]["id"] == 4002  # depois de avaliar, a próxima do mesmo elemento
    with ws.transacao() as ex:
        r = lq.avaliar(ex, 9002, 1, atividades=[200])
    assert r["proxima"] is None  # acabou Omissão; a Comissão espera a troca, que é da pessoa
