"""依作業系統而異的事都在資料檔 platforms.yml：字型目錄、外部工具先找 PATH 再找預設位置、缺了怎麼裝。

查找以暫存目錄與假環境變數驗證，不看測試機器裝了什麼。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest

from deckstyle import platforms

KEYS = {"darwin", "windows", "linux"}


def _exe(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return path


def _use(monkeypatch: pytest.MonkeyPatch, data: dict[str, Any]) -> None:
    monkeypatch.setattr(platforms, "data", lambda: data)


def test_every_item_covers_every_platform() -> None:
    data = platforms.data()
    assert set(data["fonts"]["dirs"]) == KEYS and set(data["fonts"]["install"]) == KEYS
    assert set(data["powerpoint"]["install"]) == KEYS
    for tool in ("libreoffice", "pdftoppm"):
        assert data[tool]["names"], tool
        assert set(data[tool]["locations"]) == KEYS and set(data[tool]["install"]) == KEYS, tool
    assert set(data["libreoffice"]["env"]) == KEYS


def test_libreoffice_on_macos_uses_the_native_backend() -> None:
    """無頭模式的預設後端只認 LibreOffice 自帶字型：品牌字型被換掉、中文印成方框（2026-12-01 實測 26.8.3）。"""
    assert platforms.env("libreoffice", "darwin") == {"SAL_USE_VCLPLUGIN": "osx"}
    assert platforms.env("libreoffice", "linux") == {} and platforms.env("pdftoppm", "darwin") == {}


def test_platform_keys() -> None:
    assert platforms.key("darwin") == "darwin" and platforms.key("win32") == "windows"
    assert platforms.key("linux") == "linux" and platforms.key("freebsd14") == "linux"


def test_install_hints_come_from_the_data_file() -> None:
    assert "fc-cache" in platforms.install_hint("fonts", "linux") and "字體簿" in platforms.install_hint(
        "fonts", "darwin"
    )
    assert platforms.install_hint("pdftoppm", "darwin") == "brew install poppler"
    assert "winget" in platforms.install_hint("libreoffice", "win32")


# ---- 字型目錄 ----


def test_font_dirs_expand_globs_to_existing_directories_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "assets" / "Font7").mkdir(parents=True)
    (tmp_path / "assets" / "Font8").mkdir()
    _use(
        monkeypatch,
        {"fonts": {"dirs": {"linux": [f"{tmp_path}/assets/Font*", f"{tmp_path}/missing/Font*", "${NOPE}/x"]}}},
    )
    assert platforms.font_dirs("linux", {}, tmp_path) == [tmp_path / "assets" / "Font7", tmp_path / "assets" / "Font8"]


def test_font_dirs_cover_system_and_user_on_each_platform(tmp_path: Path) -> None:
    home = tmp_path / "home"
    mac = platforms.font_dirs("darwin", {}, home)
    assert Path("/System/Library/Fonts") in mac and Path("/Library/Fonts") in mac and home / "Library" / "Fonts" in mac
    win = platforms.font_dirs("win32", {"WINDIR": r"C:\Windows", "LOCALAPPDATA": r"C:\Users\u\AppData\Local"}, home)
    assert win == [Path(r"C:\Windows") / "Fonts", Path(r"C:\Users\u\AppData\Local") / "Microsoft" / "Windows" / "Fonts"]
    assert platforms.font_dirs("win32", {}, home) == []
    linux = platforms.font_dirs("linux", {}, home)
    assert (
        Path("/usr/share/fonts") in linux and home / ".local" / "share" / "fonts" in linux and home / ".fonts" in linux
    )


# ---- 外部工具 ----


@pytest.mark.skipif(sys.platform == "win32", reason="以 POSIX 的執行權限位元造假執行檔")
def test_find_prefers_path_then_the_platform_locations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bundled = _exe(tmp_path / "Apps" / "Office.app" / "soffice")
    _use(
        monkeypatch,
        {"office": {"names": ["soffice", "office"], "locations": {"darwin": [f"{tmp_path}/Apps/*.app/soffice"]}}},
    )
    empty = tmp_path / "empty"
    empty.mkdir()
    assert platforms.find("office", "darwin", {"PATH": str(empty)}) == str(bundled)  # 不在 PATH 上，找預設位置
    on_path = _exe(tmp_path / "bin" / "office")
    assert platforms.find("office", "darwin", {"PATH": str(on_path.parent)}) == str(on_path)  # PATH 優先
    assert platforms.find("office", "linux", {"PATH": str(empty)}) is None  # 這個平台沒寫位置


@pytest.mark.skipif(sys.platform == "win32", reason="以 POSIX 的執行權限位元造假執行檔")
def test_find_skips_non_executables_and_unset_variables(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plain = tmp_path / "plain" / "tool"
    plain.parent.mkdir()
    plain.write_text("not executable")
    _use(monkeypatch, {"tool": {"names": ["tool"], "locations": {"linux": [str(plain), "${NOPE}/tool"]}}})
    assert platforms.find("tool", "linux", {"PATH": os.devnull}) is None


def test_libreoffice_and_poppler_default_locations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """常見的安裝位置不在 PATH 上：macOS 的 .app 套件、Windows 的 Program Files、winget 的 Links。"""
    seen: list[list[Path]] = []
    real = platforms.paths

    def spy(patterns: list[str], env: Any = os.environ, home: Path | None = None) -> list[Path]:
        seen.append(found := real(patterns, env, home))
        return found

    monkeypatch.setattr(platforms, "paths", spy)
    env = {"PATH": os.devnull, "ProgramFiles": "C:/Program Files", "LOCALAPPDATA": "C:/Users/u/AppData/Local"}
    platforms.find("libreoffice", "darwin", env, tmp_path)
    platforms.find("libreoffice", "win32", env, tmp_path)
    platforms.find("pdftoppm", "win32", env, tmp_path)
    mac, win, poppler = seen
    assert Path("/Applications/LibreOffice.app/Contents/MacOS/soffice") in mac
    assert tmp_path / "Applications" / "LibreOffice.app" / "Contents" / "MacOS" / "soffice" in mac
    assert win == [Path("C:/Program Files/LibreOffice/program/soffice.exe")]  # ProgramFiles(x86) 沒設定就略過
    assert Path("C:/Users/u/AppData/Local/Microsoft/WinGet/Links/pdftoppm.exe") in poppler
