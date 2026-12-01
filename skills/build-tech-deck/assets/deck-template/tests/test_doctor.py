"""環境檢查（deckstyle doctor）：從字型檔的名稱表認出家族（含 .ttc 集合），缺品牌字型就以結束碼 1 停下。

字型檔用 fontTools 現場造（只有 .notdef 的極小字型），不依賴測試機器裝了什麼字型。
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from conftest import write
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTCollection, TTFont

from deckstyle import brand, cli, doctor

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
    """doctor 只掃這個暫存目錄，不看測試機器的系統字型；PowerPoint 與 pdftoppm 的探測固定成有。"""
    d = tmp_path / "fonts"
    d.mkdir()
    monkeypatch.setattr(doctor, "font_dirs", lambda *_a, **_k: [d])
    monkeypatch.setattr(doctor, "powerpoint", lambda *_a, **_k: doctor.Tool(True, "PowerPoint"))
    monkeypatch.setattr(doctor, "pdftoppm", lambda *_a, **_k: doctor.Tool(True, "pdftoppm"))
    return d


# ---- 讀字型家族 ----


def test_reads_family_and_typographic_family(tmp_path: Path) -> None:
    """粗體等字重的 ID 1 常帶字重（如「Noto Sans CJK TC Bold」），ID 16 才是共同的家族名；兩個都要認。"""
    _font(tmp_path / "a.ttf", "Noto Sans CJK TC Bold", "Regular", typographic="Noto Sans CJK TC")
    assert doctor.installed_families([tmp_path]) == {"noto sans cjk tc bold", "noto sans cjk tc"}


def test_reads_every_font_in_a_collection(tmp_path: Path) -> None:
    _collection(tmp_path / "cjk.ttc", "Noto Sans CJK TC", "Noto Sans CJK JP")
    assert doctor.installed_families([tmp_path]) == {"noto sans cjk tc", "noto sans cjk jp"}


def test_scans_subdirectories_and_any_suffix_case(tmp_path: Path) -> None:
    _font(tmp_path / "nested" / "deeper" / "SOURCE.TTF", "Source Sans 3")
    _font(tmp_path / "mono.otf", "JetBrains Mono")  # 副檔名不決定格式：fontTools 看檔頭
    assert doctor.installed_families([tmp_path]) == {"source sans 3", "jetbrains mono"}


def test_broken_files_and_missing_dirs_are_skipped(tmp_path: Path) -> None:
    write(tmp_path / "broken.ttf", "not a font")
    write(tmp_path / "readme.txt", "x")
    _font(tmp_path / "ok.ttf", "Source Sans 3")
    assert doctor.installed_families([tmp_path, tmp_path / "missing"]) == {"source sans 3"}


# ---- 字型目錄與外部工具 ----


def test_platform_data_covers_every_platform() -> None:
    data = doctor._platforms()
    for key in ("fonts", "font_install"):
        assert set(data[key]) == {"darwin", "windows", "linux"}, key
    assert doctor.platform_key("win32") == "windows" and doctor.platform_key("freebsd14") == "linux"
    assert "fc-cache" in doctor.install_hint("linux") and "字體簿" in doctor.install_hint("darwin")


def test_font_dirs_expand_globs_to_existing_directories_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "assets" / "Font7").mkdir(parents=True)
    (tmp_path / "assets" / "Font8").mkdir()
    data = {"fonts": {"linux": [f"{tmp_path}/assets/Font*", f"{tmp_path}/missing/Font*", "${NOPE}/x"]}}
    monkeypatch.setattr(doctor, "_platforms", lambda: data)
    assert doctor.font_dirs("linux", {}, tmp_path) == [tmp_path / "assets" / "Font7", tmp_path / "assets" / "Font8"]


def test_font_dirs_cover_system_and_user_on_each_platform(tmp_path: Path) -> None:
    home = tmp_path / "home"
    mac = doctor.font_dirs("darwin", {}, home)
    assert Path("/System/Library/Fonts") in mac and Path("/Library/Fonts") in mac and home / "Library" / "Fonts" in mac
    win = doctor.font_dirs("win32", {"WINDIR": r"C:\Windows", "LOCALAPPDATA": r"C:\Users\u\AppData\Local"}, home)
    assert win == [Path(r"C:\Windows") / "Fonts", Path(r"C:\Users\u\AppData\Local") / "Microsoft" / "Windows" / "Fonts"]
    assert doctor.font_dirs("win32", {}, home) == []
    linux = doctor.font_dirs("linux", {}, home)
    assert (
        Path("/usr/share/fonts") in linux and home / ".local" / "share" / "fonts" in linux and home / ".fonts" in linux
    )


def test_powerpoint_on_other_platforms_is_not_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor.export, "has_libreoffice", lambda: None)
    tool = doctor.powerpoint("linux")
    assert not tool.ok and "linux" in tool.detail and ".pptx 照常產出" in tool.detail


@pytest.mark.parametrize(("found", "ok"), [(True, True), (False, False)])
def test_powerpoint_uses_the_platform_probe(monkeypatch: pytest.MonkeyPatch, found: bool, ok: bool) -> None:
    monkeypatch.setattr(doctor.export, "has_libreoffice", lambda: None)
    monkeypatch.setitem(doctor._PROBES, "win32", lambda: found)
    tool = doctor.powerpoint("win32")
    assert tool.ok is ok
    assert ("--pdf" in tool.detail) and (ok or "桌面版" in tool.detail)


def test_macos_probe_asks_launch_services_without_launching(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="com.microsoft.Powerpoint\n", stderr="")

    monkeypatch.setattr(doctor.subprocess, "run", fake_run)
    assert doctor.powerpoint("darwin").ok
    assert seen == [["osascript", "-e", 'id of application "Microsoft PowerPoint"']]


def test_macos_probe_without_osascript(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(*_args: Any, **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("osascript")

    monkeypatch.setattr(doctor.subprocess, "run", fake_run)
    assert not doctor.powerpoint("darwin").ok


def test_pdftoppm_hint_follows_the_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: None)
    assert "brew install poppler" in doctor.pdftoppm("darwin").detail
    assert "winget install" in doctor.pdftoppm("win32").detail
    assert "poppler-utils" in doctor.pdftoppm("linux").detail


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
    assert data["powerpoint"]["available"] is True


def test_cli_without_brand_says_where_to_put_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / ".git").mkdir()
    assert cli.main(["doctor", str(tmp_path)]) == 1
    assert "找不到 _brand.yml" in capsys.readouterr().err
