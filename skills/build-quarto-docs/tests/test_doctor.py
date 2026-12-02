"""環境檢查：品牌字型（含中文粗體）以 name 表比對、工具依 PATH 與資料檔的位置找；缺必要項以 1 結束，找不到專案以 2。

字型檔用 fontTools 現場造，不依賴測試機器裝了什麼；平台資料改指向暫存目錄，Windows 的路徑寫法也能在任何機器上驗。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from conftest import SCRIPTS, write
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

sys.path.insert(0, str(SCRIPTS))
import doctor
from lint import tools

BRAND = """typography:
  fonts:
    - family: Probe Mono
      source: system
  base: "Probe Sans, Probe CJK"
  headings: "Probe CJK"
  monospace: "Probe Mono, monospace"
"""


def _font(path: Path, family: str, style: str = "Regular") -> Path:
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder([".notdef"])
    fb.setupCharacterMap({})
    fb.setupGlyf({".notdef": TTGlyphPen(None).glyph()})
    fb.setupHorizontalMetrics({".notdef": (500, 0)})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": family, "styleName": style})
    fb.setupOS2()
    fb.setupPost()
    path.parent.mkdir(parents=True, exist_ok=True)
    fb.save(str(path))
    return path


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """這台「機器」：字型目錄與工具目錄都在暫存區，平台資料指向它們。"""
    fonts, bin_dir = tmp_path / "fonts", tmp_path / "bin"
    bin_dir.mkdir()
    table = {
        "tools": {
            "quarto": {"role": "編譯", "required": True, "homes": {tools.system(): [str(bin_dir)]}, "install": {}},
            "pdftotext": {"role": "PDF 層", "required": False, "homes": {}, "install": {}},
        },
        "fonts": {tools.system(): [str(fonts)]},
        "font_install": {},
    }
    monkeypatch.setattr(tools, "platforms", lambda: table)
    monkeypatch.setattr(tools.shutil, "which", lambda _name: None)  # 只認資料檔的位置
    return tmp_path


def _project(root: Path) -> Path:
    write(root / "proj" / "_quarto.yml", "project:\n  type: default\n")
    write(root / "proj" / "_brand.yml", BRAND)
    return root / "proj"


def _install_all(machine: Path) -> None:
    for family in ("Probe Sans", "Probe CJK", "Probe Mono"):
        _font(machine / "fonts" / f"{family}.ttf", family)
    _font(machine / "fonts" / "nested" / "cjk-bold.ttf", "Probe CJK", "Bold")
    (machine / "bin" / "quarto").write_text("")


def test_everything_present_passes(machine: Path, capsys: pytest.CaptureFixture[str]):
    _install_all(machine)
    assert doctor.main([str(_project(machine) / "docs")]) == 0  # 專案裡任一路徑都行
    out = capsys.readouterr().out
    assert "✓ 字型：Probe CJK Bold" in out and "– 工具：pdftotext" in out  # 選用的缺了不算失敗


def test_missing_bold_face_of_the_cjk_font_fails(machine: Path, capsys: pytest.CaptureFixture[str]):
    _install_all(machine)
    (machine / "fonts" / "nested" / "cjk-bold.ttf").unlink()
    assert doctor.main([str(_project(machine)), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    bad = [i["name"] for i in report["items"] if not i["ok"] and i["required"]]
    assert bad == ["Probe CJK Bold"]


def test_missing_family_is_reported_once(machine: Path, capsys: pytest.CaptureFixture[str]):
    _install_all(machine)
    (machine / "fonts" / "Probe CJK.ttf").unlink()
    (machine / "fonts" / "nested" / "cjk-bold.ttf").unlink()
    assert doctor.main([str(_project(machine)), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert [i["name"] for i in report["items"] if not i["ok"] and i["required"]] == ["Probe CJK"]


def test_outside_a_quarto_project_is_exit_2(tmp_path: Path):
    assert doctor.main([str(tmp_path)]) == 2


def test_windows_style_homes_expand_environment_variables(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    home = tmp_path / "AppData" / "TinyTeX" / "bin" / "windows"
    home.mkdir(parents=True)
    (home / "xelatex.exe").write_text("")
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData"))
    monkeypatch.setenv("PATHEXT", ".COM;.EXE;.BAT")
    monkeypatch.setattr(tools.shutil, "which", lambda _name: None)
    assert tools.find_tool("xelatex", ["${APPDATA}/TinyTeX/bin/*"]) == str(home / "xelatex.exe")
    monkeypatch.delenv("APPDATA")
    assert tools.find_tool("xelatex", ["${APPDATA}/TinyTeX/bin/*"]) is None  # 變數沒設的那條略過


def test_platform_data_lists_every_os_for_every_tool():
    data = tools.platforms()
    for name, spec in data["tools"].items():
        assert set(spec["install"]) == {"darwin", "windows", "linux"}, name
    assert set(data["fonts"]) == {"darwin", "windows", "linux"}


def test_only_the_fonts_latex_uses_are_required(machine: Path, capsys: pytest.CaptureFixture[str]):
    """字型組第三個以後與 serif 這類通用家族，濾鏡都不填進 LaTeX，doctor 也不要求裝。"""
    _install_all(machine)
    proj = _project(machine)
    write(proj / "_brand.yml", BRAND.replace('"Probe Sans, Probe CJK"', '"Probe Sans, Probe CJK, Fallback Only, serif"'))
    assert doctor.main([str(proj), "--json"]) == 0
    names = {i["name"] for i in json.loads(capsys.readouterr().out)["items"]}
    assert "Fallback Only" not in names and "serif" not in names
