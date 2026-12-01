"""依作業系統而異的事：字型目錄、外部工具的位置與安裝方式，全部讀同目錄的資料檔 `platforms.yml`。

程式碼只管怎麼讀：平台鍵怎麼對應、`~` 與 `${VAR}` 怎麼展開、glob 只收存在的路徑、工具先找 PATH 再找預設位置。
要多找一個位置或換安裝指令，改資料檔，不改程式。
"""

from __future__ import annotations

import functools
import glob
import os
import re
import shutil
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from . import yamlio

PATH = Path(__file__).with_name("platforms.yml")
_VAR = re.compile(r"\$\{([^}]+)\}")


def key(platform: str = sys.platform) -> str:
    """`sys.platform` → 資料檔的平台鍵：darwin、windows，其餘類 Unix 系統一律 linux。"""
    return {"darwin": "darwin", "win32": "windows"}.get(platform, "linux")


@functools.cache
def data() -> dict[str, Any]:
    return yamlio.load(PATH)


def _expand(pattern: str, env: Mapping[str, str], home: Path) -> str | None:
    """展開 `~` 與 `${VAR}`；用到沒設定的環境變數就回 None（這一條不適用這台機器）。"""
    unset = False

    def value(m: re.Match[str]) -> str:
        nonlocal unset
        found = env.get(m.group(1))
        unset |= not found
        return found or ""

    path = _VAR.sub(value, pattern)
    if unset:
        return None
    return str(home) + path[1:] if path == "~" or path.startswith("~/") else path


def paths(patterns: list[str], env: Mapping[str, str] = os.environ, home: Path | None = None) -> list[Path]:
    """展開一串路徑樣式；glob 只收存在的，其餘照寫（存不存在由呼叫端判斷）。"""
    home = home or Path.home()
    out: list[Path] = []
    for pattern in patterns:
        path = _expand(pattern, env, home)
        if path is None:
            continue
        out += [Path(p) for p in sorted(glob.glob(path))] if glob.has_magic(path) else [Path(path)]
    return out


def font_dirs(
    platform: str = sys.platform, env: Mapping[str, str] = os.environ, home: Path | None = None
) -> list[Path]:
    """作業系統的字型目錄（系統與使用者兩層）；不存在的目錄由掃描時略過。"""
    return paths(data()["fonts"]["dirs"].get(key(platform), []), env, home)


def find(
    tool: str, platform: str = sys.platform, env: Mapping[str, str] = os.environ, home: Path | None = None
) -> str | None:
    """外部工具的執行檔：先依序在 PATH 找資料檔的 `names`，再看這個平台的 `locations`；都沒有回 None。"""
    spec = data()[tool]
    for name in spec["names"]:
        if exe := shutil.which(name, path=env.get("PATH")):
            return exe
    for path in paths(spec["locations"].get(key(platform), []), env, home):
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


def env(tool: str, platform: str = sys.platform) -> dict[str, str]:
    """執行 `tool` 時另加的環境變數（資料檔的 `env`）；沒寫就是 {}。"""
    return {str(k): str(v) for k, v in (data()[tool].get("env", {}).get(key(platform)) or {}).items()}


def install_hint(item: str, platform: str = sys.platform) -> str:
    """缺了 `item`（fonts、powerpoint、libreoffice、pdftoppm）時，這個平台怎麼裝。"""
    return data()[item]["install"][key(platform)]
