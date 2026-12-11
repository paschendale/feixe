"""Caixa-preta (`feixe.core.diagnostico`): sessão que cai é reconhecida na abertura seguinte, log sem segredos, zip."""

import faulthandler
import json
import logging
import os
import sys
import threading
import zipfile

import pytest
from feixe.core import diagnostico as dg


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    """Isola o estado global que a caixa-preta toca: o atributo em `sys`, o faulthandler, o logger e os ganchos."""
    monkeypatch.delattr(sys, dg._ATRIBUTO_SYS, raising=False)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    nivel = logging.getLogger("feixe").level
    yield str(tmp_path)
    faulthandler.disable()
    estado = getattr(sys, dg._ATRIBUTO_SYS, None)
    if estado:
        estado["falhas"].close()
        estado["trava"].close()
    for h in list(logging.getLogger("feixe").handlers):
        if isinstance(h, logging.handlers.RotatingFileHandler):
            logging.getLogger("feixe").removeHandler(h)
            h.close()
    logging.getLogger("feixe").setLevel(nivel)


def _texto(*partes):
    with open(os.path.join(*partes), encoding="utf-8") as f:
        return f.read()


def _json(*partes):
    return json.loads(_texto(*partes))


def _sessao_antiga(pasta, pid, fase, passo=None, falha=""):
    with open(os.path.join(pasta, f"sessao-{pid}.json"), "w") as f:
        json.dump({"pid": pid, "inicio": "2026-12-10T12:00:00+00:00", "versao": "0.9.0rc1", "fase": fase,
                   "passo": passo}, f)  # fmt: skip
    if falha:
        with open(os.path.join(pasta, f"falha-{pid}.txt"), "w") as f:
            f.write(falha)


def test_primeira_abertura_sem_queda(pasta):
    caixa = dg.CaixaPreta("1.0.0", pasta, pid=111)
    assert caixa.ligar() is None
    sessao = _json(os.path.join(pasta, "sessao-111.json"))
    assert sessao["fase"] == "aberto" and sessao["versao"] == "1.0.0"
    assert faulthandler.is_enabled()


def test_sessao_que_nao_descarregou_e_queda_com_ultimo_passo(pasta):
    _sessao_antiga(pasta, 99, "aberto", "parar o servidor do painel", "Windows fatal exception: access violation\n")
    queda = dg.CaixaPreta("1.0.0", pasta, pid=111).ligar()
    assert queda["passo"] == "parar o servidor do painel"
    assert queda["versao"] == "0.9.0rc1"
    guardada = os.path.join(pasta, queda["arquivo"])
    assert "access violation" in _texto(guardada)
    assert not os.path.exists(os.path.join(pasta, "sessao-99.json"))
    assert not os.path.exists(os.path.join(pasta, "falha-99.txt"))


def test_queda_depois_de_descarregar_conta_pela_falha_fatal(pasta):
    _sessao_antiga(pasta, 98, "descarregado", "fim", "Fatal Python error: Segmentation fault\n")
    queda = dg.CaixaPreta("1.0.0", pasta, pid=111).ligar()
    assert queda is not None and queda["fase"] == "descarregado"


def test_fechamento_limpo_nao_avisa_e_limpa(pasta):
    # Exceção tratada por alguém, que o faulthandler do Windows anota com o código: não é queda.
    _sessao_antiga(pasta, 97, "descarregado", "fim", "Windows fatal exception: code 0xe06d7363\n")
    assert dg.CaixaPreta("1.0.0", pasta, pid=111).ligar() is None
    assert not [n for n in os.listdir(pasta) if n.startswith(("falha-97", "sessao-97"))]


def test_sessao_de_outro_qgis_aberto_fica_entre_processos(pasta, tmp_path):
    import subprocess
    import time

    _sessao_antiga(pasta, 95, "aberto")
    codigo = (
        "import sys, time; sys.path.insert(0, sys.argv[2]); from feixe.core import diagnostico as dg; "
        "t = open(sys.argv[1], 'a+'); assert dg._travar(t); print('ok', flush=True); time.sleep(30)"
    )
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.Popen([sys.executable, "-c", codigo, os.path.join(pasta, "sessao-95.trava"), raiz],
                         stdout=subprocess.PIPE, text=True)  # fmt: skip
    try:
        assert p.stdout.readline().strip() == "ok"
        assert dg.CaixaPreta("1.0.0", pasta, pid=111).ligar() is None
        assert os.path.exists(os.path.join(pasta, "sessao-95.json"))
    finally:
        p.kill()
        p.wait()
    time.sleep(0.1)


def test_desligar_marca_descarregado_e_passos(pasta):
    caixa = dg.CaixaPreta("1.0.0", pasta, pid=111)
    caixa.ligar()
    caixa.passo("fechar o workspace")
    assert _json(os.path.join(pasta, "sessao-111.json"))["passo"] == "fechar o workspace"
    caixa.desligar()
    sessao = _json(os.path.join(pasta, "sessao-111.json"))
    assert sessao["fase"] == "descarregado"
    log = _texto(os.path.join(pasta, dg.ARQUIVO_LOG))
    assert "Fechando: fechar o workspace" in log
    assert faulthandler.is_enabled()  # fica até o fim do processo


def test_recarga_no_mesmo_processo_nao_se_ve_como_queda(pasta):
    caixa = dg.CaixaPreta("1.0.0", pasta, pid=os.getpid())
    caixa.ligar()
    caixa.desligar()
    nova = dg.CaixaPreta("1.0.1", pasta, pid=os.getpid())
    assert nova.ligar() is None
    sessao = _json(os.path.join(pasta, f"sessao-{os.getpid()}.json"))
    assert sessao["fase"] == "aberto" and sessao["versao"] == "1.0.1"
    nova.desligar()


@pytest.mark.parametrize(
    "texto,proibido",
    [
        ("conexão: host=10.0.0.1 port=5432 dbname=gis user=fulano password=segredo", ["10.0.0.1", "segredo", "fulano"]),
        ("postgresql://fulano:segredo@10.0.0.1:5432/gis", ["segredo", "10.0.0.1"]),
        ("token=abc123 na URL", ["abc123"]),
        ("senha: 'minha senha'", ["minha senha"]),
    ],
)
def test_redacao(texto, proibido):
    limpo = dg.redigir(texto)
    for p in proibido:
        assert p not in limpo


def test_log_em_arquivo_redige(pasta):
    caixa = dg.CaixaPreta("1.0.0", pasta, pid=111)
    caixa.ligar()
    logging.getLogger("feixe").info("falhou com password=segredo")
    caixa.desligar()
    log = _texto(os.path.join(pasta, dg.ARQUIVO_LOG))
    assert "segredo" not in log and "password=***" in log


def test_excecao_nao_tratada_do_feixe_vai_para_o_log(pasta):
    caixa = dg.CaixaPreta("1.0.0", pasta, pid=111)
    caixa.ligar()
    try:
        dg.redigir(None)  # TypeError dentro de feixe/
    except TypeError:
        sys.excepthook(*sys.exc_info())
    try:
        json.loads("{")  # fora de feixe/: não vai
    except ValueError:
        sys.excepthook(*sys.exc_info())
    caixa.desligar()
    log = _texto(os.path.join(pasta, dg.ARQUIVO_LOG))
    assert "Exceção não tratada" in log and "TypeError" in log
    assert "JSONDecodeError" not in log


def test_exportar(pasta, tmp_path):
    _sessao_antiga(pasta, 99, "aberto", "fechar o workspace", "Windows fatal exception: access violation\n")
    caixa = dg.CaixaPreta("1.0.0", pasta, pid=111)
    caixa.ligar()
    logging.getLogger("feixe").info("dbname=gis host=servidor")
    destino = str(tmp_path / "diag.zip")
    caixa.exportar(destino)
    caixa.desligar()
    with zipfile.ZipFile(destino) as z:
        nomes = z.namelist()
        assert "contexto.json" in nomes and dg.ARQUIVO_LOG in nomes
        assert any(n.startswith("falha-") and n.endswith("-99.txt") for n in nomes)
        assert json.loads(z.read("contexto.json"))["feixe"] == "1.0.0"
        assert b"servidor" not in z.read(dg.ARQUIVO_LOG)


def test_guarda_so_as_ultimas_falhas(pasta):
    for i in range(dg.MAX_FALHAS + 3):
        _sessao_antiga(pasta, 200 + i, "aberto", falha="Fatal Python error\n")
        os.utime(os.path.join(pasta, f"falha-{200 + i}.txt"), (1_000_000 + i * 100, 1_000_000 + i * 100))
    dg.CaixaPreta("1.0.0", pasta, pid=111).ligar()
    guardadas = [n for n in os.listdir(pasta) if n.startswith("falha-") and n.count("-") == 3]
    assert len(guardadas) == dg.MAX_FALHAS
