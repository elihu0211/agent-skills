"""環境檢查（deckstyle doctor）：從字型檔的名稱表認出家族（含 .ttc 集合），缺品牌字型就以結束碼 1 停下。

字型檔用 fontTools 現場造（只有 .notdef 的極小字型），不依賴測試機器裝了什麼字型。
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import write
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTCollection, TTFont

from deckstyle import _machine, brand, cli, doctor, export, platforms

BRAND_FONTS = ("Source Sans 3", "Noto Sans CJK TC", "JetBrains Mono")


def _font(path: Path, family: str, style: str = "Regular", typographic: str | None = None) -> Path:
    """只有 .notdef 的 TrueType；family 寫進 name ID 1，typographic 寫進 ID 16。"""
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder([".notdef"])
    fb.setupCharacterMap({})
    fb.setupGlyf({".notdef": TTGlyphPen(None).glyph()})
    fb.setupHorizontalMetrics({".notdef": (500, 0)})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    names: dict[str, str] = {"familyName": family, "styleName": style}
    if typographic:
        names["typographicFamily"] = typographic
    fb.setupNameTable(names)
    fb.setupOS2()
    fb.setupPost()
    path.parent.mkdir(parents=True, exist_ok=True)
    fb.save(str(path))
    return path


def _collection(path: Path, *families: str) -> Path:
    parts = [_font(path.with_name(f"part{i}.ttf"), f) for i, f in enumerate(families)]
    ttc = TTCollection()
    ttc.fonts = [TTFont(p) for p in parts]
    ttc.save(str(path))
    for p in parts:
        p.unlink()
    return path


@pytest.fixture
def fonts_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """doctor 只掃這個暫存目錄，不看測試機器的系統字型；PDF 匯出與 pdftoppm 的探測固定成有。"""
    d = tmp_path / "fonts"
    d.mkdir()
    monkeypatch.setattr(_machine, "font_dirs", lambda *_a, **_k: [d])
    monkeypatch.setattr(platforms, "powerpoint_font_dirs", lambda *_a, **_k: [])
    monkeypatch.setattr(doctor, "pdf_export", lambda *_a, **_k: doctor.Tool(True, "PowerPoint"))
    monkeypatch.setattr(doctor, "pdftoppm", lambda *_a, **_k: doctor.Tool(True, "pdftoppm"))
    return d


# ---- 讀字型家族 ----


def test_reads_family_and_typographic_family(tmp_path: Path) -> None:
    """粗體等字重的 ID 1 常帶字重（如「Noto Sans CJK TC Bold」），ID 16 才是共同的家族名；兩個都要認，大小寫不分。"""
    _font(tmp_path / "a.ttf", "Noto Sans CJK TC Bold", "Regular", typographic="Noto Sans CJK TC")
    assert _machine.font_names(tmp_path / "a.ttf") == {"noto sans cjk tc bold", "noto sans cjk tc"}
    assert _machine.installed(["NOTO SANS CJK TC", "Noto Sans CJK TC Bold"], [tmp_path]) == {
        "NOTO SANS CJK TC": True,
        "Noto Sans CJK TC Bold": True,
    }


def test_reads_every_font_in_a_collection(tmp_path: Path) -> None:
    _collection(tmp_path / "cjk.ttc", "Noto Sans CJK TC", "Noto Sans CJK JP")
    assert _machine.font_names(tmp_path / "cjk.ttc") == {"noto sans cjk tc", "noto sans cjk jp"}


def test_scans_subdirectories_and_any_suffix_case(tmp_path: Path) -> None:
    _font(tmp_path / "nested" / "deeper" / "SOURCE.TTF", "Source Sans 3")
    _font(tmp_path / "mono.otf", "JetBrains Mono")  # 副檔名不決定格式：fontTools 看檔頭
    assert _machine.installed(["Source Sans 3", "JetBrains Mono"], [tmp_path]) == {
        "Source Sans 3": True,
        "JetBrains Mono": True,
    }


def test_broken_files_and_missing_dirs_are_skipped(tmp_path: Path) -> None:
    write(tmp_path / "broken.ttf", "not a font")
    write(tmp_path / "readme.txt", "x")
    _font(tmp_path / "ok.ttf", "Source Sans 3")
    assert _machine.installed(["Source Sans 3", "Inter"], [tmp_path, tmp_path / "missing"]) == {
        "Source Sans 3": True,
        "Inter": False,
    }


def test_full_names_count_only_when_asked(tmp_path: Path) -> None:
    """XeTeX 另認完整名稱（ID 4）與「家族 字重」；CSS 與 PowerPoint 只比家族名稱，所以預設不收。"""
    _font(tmp_path / "b.ttf", "Probe CJK", "Bold")
    assert _machine.installed(["Probe CJK Bold"], [tmp_path]) == {"Probe CJK Bold": False}
    assert _machine.installed(["Probe CJK Bold"], [tmp_path], full=True) == {"Probe CJK Bold": True}


# ---- PDF 匯出與預覽工具（位置與探測本身在 test_platforms、test_export） ----


@pytest.fixture
def no_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    """測試機器裝了什麼不影響結果：PowerPoint 探測與工具查找都先當成沒有。"""
    for key, driver in list(export._DRIVERS.items()):
        monkeypatch.setitem(export._DRIVERS, key, replace(driver, probe=lambda: False))
    monkeypatch.setattr(platforms, "find", lambda *_a, **_k: None)
    monkeypatch.delenv(export.BACKEND_ENV, raising=False)


@pytest.mark.usefixtures("no_tools")
def test_pdf_export_on_linux_without_libreoffice_says_what_to_install() -> None:
    tool = doctor.pdf_export("linux")
    assert not tool.ok
    assert "linux" in tool.detail and platforms.install_hint("libreoffice", "linux") in tool.detail
    assert ".pptx 照常產出" in tool.detail


@pytest.mark.usefixtures("no_tools")
def test_pdf_export_reports_the_backend_export_would_choose(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "PowerPoint" in doctor.pdf_export("win32").detail and not doctor.pdf_export("win32").ok
    monkeypatch.setattr(platforms, "find", lambda tool, *_a, **_k: "/opt/lo/soffice" if tool == "libreoffice" else None)
    tool = doctor.pdf_export("win32")
    assert tool.ok and "LibreOffice（/opt/lo/soffice）" in tool.detail
    monkeypatch.setitem(export._DRIVERS, "win32", replace(export._DRIVERS["win32"], probe=lambda: True))
    tool = doctor.pdf_export("win32")
    assert tool.ok and tool.detail.startswith("Microsoft PowerPoint") and "--pdf" in tool.detail


@pytest.mark.usefixtures("no_tools")
@pytest.mark.parametrize("platform", ["darwin", "win32", "linux"])
def test_pdftoppm_hint_comes_from_the_data_file(platform: str) -> None:
    tool = doctor.pdftoppm(platform)
    assert not tool.ok and platforms.install_hint("pdftoppm", platform) in tool.detail


# ---- 整份品牌與命令列 ----


def _brand_file(repo: Path) -> brand.Brand:
    return brand.load(repo / "_brand.yml")


def test_check_reports_each_family_with_its_roles(repo: Path, fonts_dir: Path) -> None:
    _font(fonts_dir / "source.ttf", "Source Sans 3")
    _collection(fonts_dir / "cjk.ttc", "Noto Sans CJK JP", "Noto Sans CJK TC")
    report = doctor.check(_brand_file(repo))
    assert report.missing == ["JetBrains Mono"]
    roles, ok = report.fonts["Noto Sans CJK TC"]
    assert ok and roles == ["標題中文", "內文中文", "typography.fonts"]
    text = report.text()
    assert "✓ Source Sans 3" in text and "✗ JetBrains Mono" in text and "PDF 匯出：✓" in text


def test_family_names_match_case_insensitively(repo: Path, fonts_dir: Path) -> None:
    for i, family in enumerate(BRAND_FONTS):
        _font(fonts_dir / f"{i}.ttf", family.upper())
    assert doctor.check(_brand_file(repo)).missing == []


def test_cli_exits_1_and_lists_what_to_install(repo: Path, fonts_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _font(fonts_dir / "source.ttf", "Source Sans 3")
    assert cli.main(["doctor", str(repo)]) == 1
    out, err = capsys.readouterr()
    assert "✗ Noto Sans CJK TC" in out and "✗ JetBrains Mono" in out
    assert "缺 2 個品牌字型：Noto Sans CJK TC、JetBrains Mono" in err
    assert "PPTX 不內嵌字型" in err


def test_cli_exits_0_when_every_font_is_installed(
    repo: Path, fonts_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for i, family in enumerate(BRAND_FONTS):
        _font(fonts_dir / f"{i}.ttf", family)
    deck = write(repo / "deck" / "deck.yml", "title: x\n")
    assert cli.main(["doctor", str(deck)]) == 0  # 傳 deck.yml 也行：從它的目錄往上找品牌
    assert "品牌字型都已安裝" in capsys.readouterr().err


def test_cli_json(repo: Path, fonts_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _font(fonts_dir / "mono.ttf", "JetBrains Mono")
    assert cli.main(["doctor", str(repo), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["missing"] == ["Source Sans 3", "Noto Sans CJK TC"]
    assert {f["family"]: f["installed"] for f in data["fonts"]} == {
        "Source Sans 3": False,
        "Noto Sans CJK TC": False,
        "JetBrains Mono": True,
    }
    assert data["font_dirs"] == [str(fonts_dir)]
    assert data["pdf"]["available"] is True


def test_cli_without_brand_says_where_to_put_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / ".git").mkdir()
    assert cli.main(["doctor", str(tmp_path)]) == 1
    assert "找不到 _brand.yml" in capsys.readouterr().err


@pytest.mark.parametrize(("backend", "found"), [("powerpoint", True), ("libreoffice", False)])
def test_fonts_shipped_inside_powerpoint_count_only_when_it_exports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str, found: bool
) -> None:
    """Mac 版 PowerPoint 的微軟正黑體只在應用程式套件裡：由它匯出才讀得到，LibreOffice 匯出仍算缺。"""
    bundled = tmp_path / "DFonts"
    _font(bundled / "MSJH.ttf", "Microsoft JhengHei")
    monkeypatch.setattr(_machine, "font_dirs", lambda *_a, **_k: [])
    monkeypatch.setattr(platforms, "powerpoint_font_dirs", lambda *_a, **_k: [bundled])
    monkeypatch.setattr(export, "choose", lambda *_a, **_k: export.Backend(backend, "x", backend))

    dirs = doctor.font_dirs("darwin")

    assert _machine.installed(["Microsoft JhengHei"], dirs) == {"Microsoft JhengHei": found}


def test_powerpoint_font_dirs_are_declared_for_macos_only(tmp_path: Path) -> None:
    app = tmp_path / "Applications/Microsoft PowerPoint.app/Contents/Resources/DFonts"
    app.mkdir(parents=True)
    assert app in platforms.powerpoint_font_dirs("darwin", env={}, home=tmp_path)
    assert platforms.powerpoint_font_dirs("linux", env={}, home=tmp_path) == []
