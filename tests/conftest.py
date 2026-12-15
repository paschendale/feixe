import importlib.util
import os
import sys
import tempfile

import pytest
from feixe.core import recursos

# Testes com o Python do QGIS (os `*_qgis.py`): o ambiente do QGIS headless tem de estar pronto antes do primeiro
# `import qgis.core`, que acontece ao coletar o primeiro desses módulos. Sem o QGIS (CI), nada disso roda e eles pulam.
if importlib.util.find_spec("qgis") is not None:
    _MACOS = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))
    _PROJ = os.path.join(os.path.dirname(_MACOS), "Resources", "proj")
    if os.path.isdir(_PROJ):
        os.environ.setdefault("PROJ_LIB", _PROJ)
        os.environ.setdefault("PROJ_DATA", _PROJ)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QGIS_CUSTOM_CONFIG_PATH", tempfile.mkdtemp(prefix="feixe-testes-qgis-"))

# A única referência Python ao QgsApplication dos testes. Ela vive o processo inteiro: se ficasse só no corpo de uma
# fixture de módulo, o fim do módulo soltaria o wrapper e o PyQt destruiria o QgsApplication (com o QgsProject e os
# provedores dentro); o módulo seguinte acharia `instance()` vazio, criaria outro e chamaria `initQgis` de novo no
# mesmo processo, e o primeiro `QgsProject.clear()` caía em segfault.
_APP = []


@pytest.fixture(scope="session")
def app():
    """O QgsApplication headless, um por processo, iniciado uma vez e nunca encerrado (o processo acaba antes)."""
    qcore = pytest.importorskip("qgis.core")
    if not _APP:
        a = qcore.QgsApplication.instance()
        if a is None:
            qcore.QgsApplication.setPrefixPath(_MACOS, True)
            a = qcore.QgsApplication([], False)
            a.initQgis()
        _APP.append(a)
    return _APP[0]


@pytest.fixture
def ciencia_ligada(monkeypatch):
    """A ciência de erros está desligada no Feixe (D-218); os testes do comportamento dela a ligam."""
    monkeypatch.setattr(recursos, "CIENCIA_DE_ERROS", True)
