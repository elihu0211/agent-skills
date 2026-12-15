"""deckstyle 自己的外部工具（LibreOffice、pdftoppm）：去哪裡找、執行時另加的環境變數、缺了怎麼裝，讀同目錄的資料檔 `platforms.yml`。

平台鍵、路徑樣式的展開、在 PATH 與安裝位置找執行檔，以及系統字型目錄，是各技能共用的 `_machine`。
要多找一個位置或換安裝指令，改資料檔，不改程式。
"""

from __future__ import annotations

import functools
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from . import _machine, yamlio

PATH = Path(__file__).with_name("platforms.yml")


@functools.cache
def data() -> dict[str, Any]:
    return yamlio.load(PATH)


def find(
    tool: str, platform: str = sys.platform, env: Mapping[str, str] = os.environ, home: Path | None = None
) -> str | None:
    """外部工具的執行檔：先依序在 PATH 找資料檔的 `names`，再到這個平台的 `homes` 目錄找；都沒有回 None。"""
    spec = data()[tool]
    return _machine.find_tool(spec["names"], spec["homes"].get(_machine.system(platform), []), env, home)


def powerpoint_font_dirs(
    platform: str = sys.platform, env: Mapping[str, str] = os.environ, home: Path | None = None
) -> list[Path]:
    """PowerPoint 自帶的字型目錄（資料檔的 `powerpoint.fonts`），只收存在的。"""
    patterns = data()["powerpoint"]["fonts"].get(_machine.system(platform), [])
    return [p for p in _machine.paths(patterns, env, home) if p.is_dir()]


def env(tool: str, platform: str = sys.platform) -> dict[str, str]:
    """執行 `tool` 時另加的環境變數（資料檔的 `env`）；沒寫就是 {}。"""
    return {str(k): str(v) for k, v in (data()[tool].get("env", {}).get(_machine.system(platform)) or {}).items()}


def install_hint(item: str, platform: str = sys.platform) -> str:
    """缺了 `item`（fonts、powerpoint、libreoffice、pdftoppm）時，這個平台怎麼裝。"""
    return data()[item]["install"][_machine.system(platform)]
