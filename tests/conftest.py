import pytest
from feixe.core import recursos


@pytest.fixture
def ciencia_ligada(monkeypatch):
    """A ciência de erros está desligada no Feixe (D-218); os testes do comportamento dela a ligam."""
    monkeypatch.setattr(recursos, "CIENCIA_DE_ERROS", True)
