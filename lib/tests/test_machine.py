"""machine：平台鍵、路徑樣式、外部工具與系統字型目錄的共用找法。

以暫存目錄與假環境變數驗證，不看測試機器裝了什麼；Windows 的路徑寫法與 PATHEXT 在任何系統上都驗得到。
讀字型檔要 fontTools，由用它的技能測試（build-tech-deck 的 test_doctor、build-quarto-docs 的 test_doctor）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import machine  # noqa: E402

KEYS = {"darwin", "windows", "linux"}
POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="以 POSIX 的執行權限位元區分能不能執行")


def _exe(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def test_platform_keys() -> None:
    assert machine.system("darwin") == "darwin" and machine.system("win32") == "windows"
    assert machine.system("linux") == "linux" and machine.system("freebsd14") == "linux"


def test_expand_home_and_variables(tmp_path: Path) -> None:
    env = {"APPDATA": "C:/Users/u/AppData/Roaming", "EMPTY": ""}
    assert machine.expand("~/fonts", env, tmp_path) == f"{tmp_path}/fonts"
    assert machine.expand("${APPDATA}/TinyTeX/bin/*", env, tmp_path) == "C:/Users/u/AppData/Roaming/TinyTeX/bin/*"
    assert machine.expand("${NOPE}/x", env, tmp_path) is None  # 沒設定的變數：這一條不適用這台機器
    assert machine.expand("${EMPTY}/x", env, tmp_path) is None
    assert machine.expand("/opt/~user/x", env, tmp_path) == "/opt/~user/x"  # 只展開開頭的 ~


def test_paths_keep_existing_matches_in_order(tmp_path: Path) -> None:
    for name in ("Font8", "Font7"):
        (tmp_path / "assets" / name).mkdir(parents=True)
    patterns = [f"{tmp_path}/assets/Font*", f"{tmp_path}/missing", "${NOPE}/x", f"{tmp_path}/assets"]
    assert machine.paths(patterns, {}, tmp_path) == [
        tmp_path / "assets" / "Font7",
        tmp_path / "assets" / "Font8",
        tmp_path / "assets",
    ]


@POSIX_ONLY
def test_find_tool_prefers_path_then_the_dirs_in_order(tmp_path: Path) -> None:
    first = _exe(tmp_path / "Apps" / "A.app" / "office")
    _exe(tmp_path / "Apps" / "B.app" / "soffice")
    empty = tmp_path / "empty"
    empty.mkdir()
    dirs = [f"{tmp_path}/Apps/*.app"]
    # 目錄的順序優先於名稱的順序：先找到的目錄裡有哪個名稱就用它
    assert machine.find_tool(["soffice", "office"], dirs, {"PATH": str(empty)}) == str(first)
    on_path = _exe(tmp_path / "bin" / "office")
    assert machine.find_tool(["soffice", "office"], dirs, {"PATH": str(on_path.parent)}) == str(on_path)
    assert machine.find_tool(["nothing"], dirs, {"PATH": str(empty)}) is None


@POSIX_ONLY
def test_find_tool_skips_non_executables_and_unset_variables(tmp_path: Path) -> None:
    plain = tmp_path / "plain" / "tool"
    plain.parent.mkdir()
    plain.write_text("not executable", encoding="utf-8")
    assert machine.find_tool(["tool"], [str(plain.parent), "${NOPE}"], {"PATH": os.devnull}) is None


def test_find_tool_tries_pathext_suffixes(tmp_path: Path) -> None:
    """Windows 的 TinyTeX 在 %APPDATA%，執行檔帶 .exe：照 PATHEXT 的順序試副檔名。"""
    home = _exe(tmp_path / "Roaming" / "TinyTeX" / "bin" / "windows" / "xelatex.exe").parent
    env = {"PATH": str(tmp_path / "empty"), "APPDATA": str(tmp_path / "Roaming"), "PATHEXT": ".COM;.EXE;.BAT"}
    found = machine.find_tool(["xelatex"], ["${APPDATA}/TinyTeX/bin/*"], env)
    assert found is not None and Path(found) == home / "xelatex.exe"
    del env["APPDATA"]
    assert machine.find_tool(["xelatex"], ["${APPDATA}/TinyTeX/bin/*"], env) is None


def test_find_tool_with_a_path_only_checks_that_file(tmp_path: Path) -> None:
    """名稱帶目錄（如 --engine 給的路徑）只看那個檔案，不到安裝目錄找。

    檔名帶 .exe：Windows 只把副檔名在 PATHEXT 裡的檔案當成能執行，其他系統看執行權限。
    """
    exe = _exe(tmp_path / "tex" / "xelatex.exe")
    _exe(tmp_path / "other" / "tex" / "xelatex.exe")
    env = {"PATH": str(tmp_path / "empty")}
    found = machine.find_tool([str(exe)], [str(tmp_path / "other")], env)
    assert found is not None and Path(found) == exe
    assert machine.find_tool([str(tmp_path / "missing" / "xelatex.exe")], [str(tmp_path / "other")], env) is None
    assert machine.find_tool(["tex/xelatex.exe"], [str(tmp_path / "other")], env) is None  # 相對路徑也不併到目錄後


def test_font_table_covers_every_platform() -> None:
    assert set(machine._table()["fonts"]) == KEYS and all(machine._table()["fonts"].values())


def test_font_dirs_cover_system_and_user_and_skip_missing(tmp_path: Path) -> None:
    home = tmp_path / "home"
    for rel in ("Library/Fonts", ".local/share/fonts", ".fonts"):
        (home / rel).mkdir(parents=True)
    assert home / "Library" / "Fonts" in machine.font_dirs("darwin", {}, home)
    linux = machine.font_dirs("linux", {}, home)
    assert home / ".local" / "share" / "fonts" in linux and home / ".fonts" in linux
    assert home / "Library" / "Fonts" not in linux
    windows = tmp_path / "Windows"
    (windows / "Fonts").mkdir(parents=True)
    env = {"WINDIR": str(windows), "LOCALAPPDATA": str(tmp_path / "Local")}  # 使用者那層沒建
    assert machine.font_dirs("win32", env, home) == [windows / "Fonts"]
    assert machine.font_dirs("win32", {}, home) == []  # 變數都沒設定：沒有一條適用


def test_font_dirs_follow_the_data_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """目錄只寫在資料檔：加一個位置改資料檔，不改程式；glob 只收實際存在的目錄。"""
    (tmp_path / "assets" / "Font7").mkdir(parents=True)
    (tmp_path / "assets" / "Font8.txt").write_text("", encoding="utf-8")
    monkeypatch.setattr(machine, "_table", lambda: {"fonts": {"linux": [f"{tmp_path}/assets/Font*"]}})
    assert machine.font_dirs("linux", {}, tmp_path) == [tmp_path / "assets" / "Font7"]
