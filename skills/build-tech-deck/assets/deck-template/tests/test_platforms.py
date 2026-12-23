"""deckstyle 自己的外部工具在資料檔 platforms.yml：先找 PATH 再找各平台的安裝目錄、執行時加的環境變數、缺了怎麼裝。

查找以暫存目錄與假環境變數驗證，不看測試機器裝了什麼；平台鍵、路徑樣式與字型目錄的共用規則由共用模組 `_machine` 的測試守。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest

from deckstyle import _machine, platforms

KEYS = {"darwin", "windows", "linux"}


def _exe(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def _use(monkeypatch: pytest.MonkeyPatch, data: dict[str, Any]) -> None:
    monkeypatch.setattr(platforms, "data", lambda: data)


def test_every_item_covers_every_platform() -> None:
    data = platforms.data()
    assert set(data["fonts"]["install"]) == KEYS
    assert set(data["powerpoint"]["install"]) == KEYS
    for tool in ("libreoffice", "pdftoppm"):
        assert data[tool]["names"], tool
        assert set(data[tool]["homes"]) == KEYS and set(data[tool]["install"]) == KEYS, tool
    assert set(data["libreoffice"]["env"]) == KEYS


def test_libreoffice_on_macos_uses_the_native_backend() -> None:
    """無頭模式的預設後端只認 LibreOffice 自帶字型：品牌字型被換掉、中文印成方框（2026-12-01 實測 26.8.3）。"""
    assert platforms.env("libreoffice", "darwin") == {"SAL_USE_VCLPLUGIN": "osx"}
    assert platforms.env("libreoffice", "linux") == {} and platforms.env("pdftoppm", "darwin") == {}


def test_install_hints_come_from_the_data_file() -> None:
    assert "fc-cache" in platforms.install_hint("fonts", "linux") and "字體簿" in platforms.install_hint(
        "fonts", "darwin"
    )
    assert platforms.install_hint("pdftoppm", "darwin") == "brew install poppler"
    assert "winget" in platforms.install_hint("libreoffice", "win32")
    assert platforms.install_hint("libreoffice", "freebsd14") == platforms.install_hint("libreoffice", "linux")


# ---- 外部工具 ----


@pytest.mark.skipif(sys.platform == "win32", reason="以 POSIX 的執行權限位元造假執行檔")
def test_find_prefers_path_then_the_platform_homes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bundled = _exe(tmp_path / "Apps" / "Office.app" / "soffice")
    _use(monkeypatch, {"office": {"names": ["soffice", "office"], "homes": {"darwin": [f"{tmp_path}/Apps/*.app"]}}})
    empty = tmp_path / "empty"
    empty.mkdir()
    assert platforms.find("office", "darwin", {"PATH": str(empty)}) == str(bundled)  # 不在 PATH 上，找預設位置
    on_path = _exe(tmp_path / "bin" / "office")
    assert platforms.find("office", "darwin", {"PATH": str(on_path.parent)}) == str(on_path)  # PATH 優先
    assert platforms.find("office", "linux", {"PATH": str(empty)}) is None  # 這個平台沒寫位置


def test_libreoffice_and_poppler_default_homes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """常見的安裝位置不在 PATH 上：macOS 的 .app 套件、Windows 的 Program Files、winget 的 Links。"""
    seen: list[list[str]] = []
    real = _machine.find_tool

    def spy(names: Any, dirs: Any, env: Any = os.environ, home: Path | None = None) -> str | None:
        seen.append([_machine.expand(d, env, home) for d in dirs])
        return real(names, dirs, env, home)

    monkeypatch.setattr(_machine, "find_tool", spy)
    env = {"PATH": os.devnull, "ProgramFiles": "C:/Program Files", "LOCALAPPDATA": "C:/Users/u/AppData/Local"}
    platforms.find("libreoffice", "darwin", env, tmp_path)
    platforms.find("libreoffice", "win32", env, tmp_path)
    platforms.find("pdftoppm", "win32", env, tmp_path)
    mac, win, poppler = seen
    assert "/Applications/LibreOffice.app/Contents/MacOS" in mac
    assert f"{tmp_path}/Applications/LibreOffice.app/Contents/MacOS" in mac
    assert win == ["C:/Program Files/LibreOffice/program", None]  # ProgramFiles(x86) 沒設定，那一條不適用
    assert "C:/Users/u/AppData/Local/Microsoft/WinGet/Links" in poppler
