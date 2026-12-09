"""Estado do lote no CQ do fluxo e o resultado por elemento (sem banco)."""

from __future__ import annotations

from feixe.core.dados import cq_fluxo as dcf


def _plano(elemento, amostras, avaliadas, nc, ac=1, fc=4.0):
    return {"elemento": elemento, "atividade": f"CQ - {elemento}", "amostras": amostras, "avaliadas": avaliadas,
            "nao_conformes": nc, "excede": nc > ac, "fracao_critica": fc}  # fmt: skip


def _passagem(decisao, planos, faltam=0):
    return {"decisao": decisao, "cq": {"planos": planos, "faltam": faltam}}


def test_decisao_gravada_ou_deduzida_pelo_que_abriu_depois():
    assert dcf.decisao({"situacao": "em_andamento", "resultado": None}) is None
    assert dcf.decisao({"situacao": "concluida", "resultado": "reprovada"}) == "reprovada"
    sem = {"situacao": "concluida", "resultado": None, "revisao": 1}
    assert dcf.decisao({**sem, "resultado": "aprovada", "revisao_seguinte": 2}) == "aprovada"  # a gravada vale
    # Sem decisão gravada (convertida do DF): a nova revisão reabre a aquisição na revisão seguinte (cq(1) >
    # aquisicao(2)); a correção de inspeção ou uma revisão pontual na mesma revisão é aprovada; sem seguinte, também.
    assert dcf.decisao({**sem, "revisao_seguinte": 2}) == "reprovada"
    assert dcf.decisao({**sem, "revisao_seguinte": 1}) == "aprovada"
    assert dcf.decisao({**sem, "revisao_seguinte": None}) == "aprovada"


def test_estado_pela_passagem_mais_recente():
    p = [_plano("Omissão", 20, 20, 0)]
    assert dcf.estado([]) == "antes"
    assert dcf.estado([_passagem(None, [])]) == "em_avaliacao"  # sem amostras sorteadas ainda
    assert dcf.estado([_passagem(None, p, faltam=3)]) == "em_avaliacao"
    assert dcf.estado([_passagem(None, p)]) == "esperando"
    assert dcf.estado([_passagem("reprovada", p)]) == "nova_revisao"
    assert dcf.estado([_passagem("reprovada", p), _passagem("aprovada", p)]) == "aprovada"
    assert dcf.estado([_passagem("reprovada", p), _passagem(None, p, faltam=1)]) == "em_avaliacao"


def test_elementos_somam_a_passagem_mais_recente_de_cada_lote():
    lotes = [
        {
            "passagens": [
                _passagem("reprovada", [_plano("Omissão", 20, 20, 5)]),
                _passagem(None, [_plano("Omissão", 20, 10, 0)]),
            ]
        },
        {"passagens": [_passagem("aprovada", [_plano("Omissão", 20, 20, 2), _plano("Comissão", 20, 20, 0, fc=None)])]},
        {"passagens": []},
    ]
    om, co = dcf.elementos(lotes)
    assert om == {"elemento": "Omissão", "amostras": 40, "avaliadas": 30, "nao_conformes": 2, "fracao_critica": 4.0,
                  "lotes": 2, "acima": 1}  # fmt: skip
    assert (co["elemento"], co["lotes"], co["acima"], co["fracao_critica"]) == ("Comissão", 1, 0, None)
