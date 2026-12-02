"""Planos de CQ convertidos do DF: letra, LQA, Ac e fração crítica gravados como num plano do Feixe (sem banco)."""

from __future__ import annotations

import pytest
from scripts.db.migrar_df import parametros_plano


@pytest.mark.parametrize(
    "tema, n, esperado",
    [
        ("hid", 32, ("G", 4.0, 3, 2.5)),
        ("hid", 8, ("D", 4.0, 1, 2.5)),  # seta para baixo no Quadro 6: Ac da linha E
        ("ade", 50, ("H", 2.5, 3, 2.5)),
        ("ade", 5, ("C", 2.5, 0, 2.5)),
        ("ade", 14, ("E", 2.5, 1, 2.5)),  # n fora da tabela: letra do n mais próximo (13)
    ],
)
def test_plano_convertido_tem_ac_e_fracao_critica(tema, n, esperado):
    assert parametros_plano(tema, n) == esperado


def test_plano_sem_amostra_fica_sem_letra_e_sem_ac():
    assert parametros_plano("ade", 0) == (None, 2.5, None, 2.5)
