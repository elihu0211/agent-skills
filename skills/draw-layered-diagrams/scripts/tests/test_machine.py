"""這台機器：瀏覽器依 CHROME_PATH → PATH → 各作業系統的標準位置（以假的 Windows 環境模擬）；字型掃描；--doctor。"""

from __future__ import annotations

import os
import subprocess
import sys

import _machine
import export
from conftest import FAKE_CHROME, executable, run_draw
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen


def test_browser_lookup_order(monkeypatch, tmp_path, fake_chrome):
    (tmp_path / "bin").mkdir()
    edge_on_path = executable(tmp_path / "bin" / "msedge", FAKE_CHROME, sys.executable)
    monkeypatch.delenv("CHROME_PATH", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    found = export.find_browser()
    assert os.path.normcase(found.path) == os.path.normcase(edge_on_path) and "PATH" in found.how
    monkeypatch.setenv("CHROME_PATH", "/custom/chrome")
    assert export.find_browser().path == "/custom/chrome"
    monkeypatch.delenv("CHROME_PATH")
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    monkeypatch.setattr(_machine, "system", lambda *_: "windows")
    monkeypatch.setenv("PATHEXT", ".COM;.EXE;.BAT")
    edge = tmp_path / "Local" / "Microsoft" / "Edge" / "Application"
    edge.mkdir(parents=True)
    (edge / "msedge.exe").touch()
    (edge / "msedge.exe").chmod(0o755)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    for var in ("ProgramFiles", "ProgramFiles(x86)"):
        monkeypatch.delenv(var, raising=False)
    found = export.find_browser()
    assert found.path and found.path.endswith("msedge.exe") and found.how == "標準安裝位置"
    assert "Microsoft/Edge/Application" in found.path.replace("\\", "/")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "empty"))
    missing = export.find_browser()
    message = export.browser_error(missing)
    assert missing.path is None and "環境變數 CHROME_PATH" in message and "msedge" in message
    assert "${ProgramFiles}/Google/Chrome/Application（環境變數沒有設定）" in message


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


def test_doctor_reads_family_names_from_the_font_dirs(capsys, monkeypatch, tmp_path, fake_chrome):
    """--doctor 以字型檔 name 表的家族名稱比對品牌字型；截斷的字型檔不影響其他字型。"""
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    _font(fonts / "DoctorTest.ttf", "Doctor Test Sans")
    (fonts / "Broken.ttf").write_bytes((fonts / "DoctorTest.ttf").read_bytes()[:40])
    monkeypatch.setattr(_machine, "font_dirs", lambda *_a, **_k: [fonts])
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    (tmp_path / "_brand.yml").write_text(
        'color:\n  palette: {ink: "#111111", slate: "#555555", white: "#FFFFFF"}\n'
        'typography:\n  base: "Doctor Test Sans, No Such Font 9F3A"\n', encoding="utf-8")
    monkeypatch.setenv("CHROME_PATH", str(fake_chrome))
    rc, (report,), _ = run_draw(capsys, "--doctor", "--json", tmp_path)
    assert rc == 1 and report["fonts"] == {"Doctor Test Sans": True, "No Such Font 9F3A": False}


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


def test_doctor_ignores_the_monospace_font(capsys, monkeypatch, tmp_path, fake_chrome):
    """圖裡沒有程式碼類的字：品牌的 monospace 沒裝不該讓 --doctor 失敗。"""
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    (tmp_path / "_brand.yml").write_text(
        'color:\n  palette: {ink: "#111111", slate: "#555555", white: "#FFFFFF"}\n'
        'typography:\n  monospace: "No Such Mono 7C1E"\n', encoding="utf-8")
    monkeypatch.setenv("CHROME_PATH", str(fake_chrome))
    rc, (report,), _ = run_draw(capsys, "--doctor", "--json", tmp_path)
    assert rc == 0 and report["fonts"] == {}


def test_doctor_brand_error_as_json(capsys, tmp_path):
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    (tmp_path / "_brand.yml").write_text("color: {}\n", encoding="utf-8")
    rc, (report,), _ = run_draw(capsys, "--doctor", "--json", tmp_path)
    assert rc == 1 and report["ok"] is False and "color.palette" in report["error"]
