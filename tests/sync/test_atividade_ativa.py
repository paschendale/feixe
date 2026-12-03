"""D-195: a atividade ativa. "Próxima carga" só anda nela, e o seletor da barra mostra o que falta em cada uma."""

from feixe.core.dados.local import cargas as lc
from feixe.core.dados.local import grupos as lg

from tests.sync.conftest import USUARIO, VERSAO, _aud, _u, carga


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
        assert lg.pendentes_por_atividade(ex) == {100: {"cargas": 3, "ocorrencias": 0},
                                                  101: {"cargas": 2, "ocorrencias": 0}}  # fmt: skip
        grupos = lg.execucao(ex)
    # Cada atividade no seu subgrupo, com o que falta (a 3001 é de passagem encerrada: fora).
    assert [(g["rotulo"], g["pendentes"]["total"]) for g in grupos] == [
        ("Aquisição BC100 - Hidrografia", 3), ("Revisão pontual BC100 - Hidrografia", 2)]  # fmt: skip
    plano = lg.plano_execucao(grupos)
    assert [p["chave"] for p in plano] == ["a-100", "a-101"]
