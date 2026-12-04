from feixe.core.contas_dev import papel, rotular


def test_papel_mais_amplo():
    assert papel("O", False) == "operador"
    assert papel("OV", False) == "avaliador"
    assert papel("OSV", False) == "supervisor"
    assert papel("O", True) == "gerente"
    assert papel("C", False) == "consulta"
    assert papel("", False) is None
    assert papel("X", False) is None


def test_rotular_ordena_pelo_nome_e_mostra_o_papel():
    contas = rotular(
        [
            {"conta": "u_2", "nome": "Bruna", "perfis": "O", "gerente": False},
            {"conta": "u_1", "nome": "ana", "perfis": "S", "gerente": False},
            {"conta": "u_3", "nome": None, "perfis": "", "gerente": False},
        ]
    )
    assert [c["conta"] for c in contas] == ["u_1", "u_2", "u_3"]
    assert contas[0]["rotulo"] == "ana · u_1 · Supervisor"
    assert contas[2]["rotulo"] == "u_3 · u_3"
