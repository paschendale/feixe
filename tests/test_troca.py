import io
import os
import zipfile

import pytest
from feixe.core import troca


def _zip(versao="0.1.0-rc.2", extra=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("feixe/metadata.txt", f"[general]\nname=Feixe\nversion={versao}\n")
        zf.writestr("feixe/__init__.py", "NOVA = True\n")
        for nome, conteudo in (extra or {}).items():
            zf.writestr(nome, conteudo)
    return buf.getvalue()


def _plugin(tmp_path):
    pasta = tmp_path / "plugins" / "feixe"
    pasta.mkdir(parents=True)
    (pasta / "metadata.txt").write_text("[general]\nversion=0.1.0-rc.1\n")
    (pasta / "velho.py").write_text("x = 1\n")
    return pasta


def test_conferir():
    troca.conferir(_zip(), "0.1.0-rc.2")
    with pytest.raises(troca.ZipInvalido, match="versão 0.1.0-rc.2"):
        troca.conferir(_zip(), "0.1.0-rc.3")
    with pytest.raises(troca.ZipInvalido, match="não é um zip"):
        troca.conferir(b"<html>proxy</html>", "0.1.0-rc.2")
    with pytest.raises(troca.ZipInvalido, match="fora da pasta"):
        troca.conferir(_zip(extra={"feixe/../fora.py": ""}), "0.1.0-rc.2")
    with pytest.raises(troca.ZipInvalido, match="fora da pasta"):
        troca.conferir(_zip(extra={"outro/x.py": ""}), "0.1.0-rc.2")


def test_trocar(tmp_path):
    pasta = _plugin(tmp_path)
    troca.trocar(str(pasta), _zip())
    assert "0.1.0-rc.2" in (pasta / "metadata.txt").read_text()
    assert not (pasta / "velho.py").exists()  # arquivo que saiu da versão nova não fica
    assert sorted(os.listdir(pasta.parent)) == ["feixe"]  # sem sobras


def test_trocar_volta_a_antiga_se_falhar(tmp_path, monkeypatch):
    pasta = _plugin(tmp_path)
    renomear = os.rename
    chamadas = []

    def falha_na_segunda(a, b):
        chamadas.append((a, b))
        if len(chamadas) == 2:
            raise PermissionError("arquivo em uso")
        renomear(a, b)

    monkeypatch.setattr(troca.os, "rename", falha_na_segunda)
    with pytest.raises(PermissionError):
        troca.trocar(str(pasta), _zip())
    monkeypatch.setattr(troca.os, "rename", renomear)
    assert "0.1.0-rc.1" in (pasta / "metadata.txt").read_text()
    assert (pasta / "velho.py").exists()
    assert sorted(os.listdir(pasta.parent)) == ["feixe"]


def test_limpar_sobras(tmp_path):
    pasta = _plugin(tmp_path)
    (pasta.parent / ".feixe-antiga-1").mkdir()
    (pasta.parent / ".feixe-nova-abc").mkdir()
    (pasta.parent / "outro_plugin").mkdir()
    troca.limpar_sobras(str(pasta))
    assert sorted(os.listdir(pasta.parent)) == ["feixe", "outro_plugin"]
