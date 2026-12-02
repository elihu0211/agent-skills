"""這台機器：瀏覽器依 CHROME_PATH → PATH → 各作業系統的標準位置（以假的 Windows 環境模擬）；字型掃描；--doctor。"""

from __future__ import annotations

import subprocess

import machine
from conftest import run_draw
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen


def test_browser_lookup_order(monkeypatch, tmp_path, fake_chrome):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "msedge").write_bytes(fake_chrome.read_bytes())
    (tmp_path / "bin" / "msedge").chmod(0o755)
    monkeypatch.delenv("CHROME_PATH", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    found = machine.find_browser()
    assert found.path == str(tmp_path / "bin" / "msedge") and "PATH" in found.how
    monkeypatch.setenv("CHROME_PATH", "/custom/chrome")
    assert machine.find_browser().path == "/custom/chrome"
    monkeypatch.delenv("CHROME_PATH")
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    monkeypatch.setattr(machine, "system", lambda: "windows")
    edge = tmp_path / "Local" / "Microsoft" / "Edge" / "Application"
    edge.mkdir(parents=True)
    (edge / "msedge.exe").touch()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    for var in ("ProgramFiles", "ProgramFiles(x86)"):
        monkeypatch.delenv(var, raising=False)
    found = machine.find_browser()
    assert found.path and found.path.endswith("Microsoft/Edge/Application/msedge.exe")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "empty"))
    missing = machine.find_browser()
    message = machine.browser_error(missing)
    assert missing.path is None and "環境變數 CHROME_PATH" in message and "msedge" in message
    assert "${ProgramFiles}/Google/Chrome/Application/chrome.exe（環境變數沒有設定）" in message


def _font(path, family):
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder([".notdef"])
    fb.setupCharacterMap({})
    fb.setupGlyf({".notdef": TTGlyphPen(None).glyph()})
    fb.setupHorizontalMetrics({".notdef": (500, 0)})
    fb.setupHorizontalHeader()
    fb.setupNameTable({"familyName": family, "styleName": "Regular"})
    fb.setupOS2()
    fb.setupPost()
    fb.save(path)


def test_font_scan_reads_family_names(monkeypatch, tmp_path):
    _font(tmp_path / "DoctorTest.ttf", "Doctor Test Sans")
    monkeypatch.setattr(machine, "font_dirs", lambda: [tmp_path])
    assert machine.installed(["Doctor Test Sans", "No Such Font"]) == {"Doctor Test Sans": True, "No Such Font": False}


def test_doctor(capsys, monkeypatch, tmp_path, fake_chrome):
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    swatches = 'color:\n  palette: {ink: "#111111", slate: "#555555", slate-mute: "#666666", white: "#FFFFFF"}\n'
    (tmp_path / "_brand.yml").write_text(swatches + 'typography:\n  base: "No Such Font 9F3A, sans-serif"\n',
                                         encoding="utf-8")
    monkeypatch.setenv("CHROME_PATH", str(fake_chrome))
    rc, (report,), _ = run_draw(capsys, "--doctor", "--json", tmp_path)
    assert rc == 1 and report["fonts"] == {"No Such Font 9F3A": False} and report["browser"]
    assert report["fallback"] is False and (tmp_path / "_brand.yml").samefile(report["brand"])
    assert set(report["absent_families"]) == {"rose", "blue", "purple", "teal", "yellow", "orange", "green"}
    (tmp_path / "_brand.yml").write_text(swatches, encoding="utf-8")
    assert run_draw(capsys, "--doctor", tmp_path)[0] == 0
