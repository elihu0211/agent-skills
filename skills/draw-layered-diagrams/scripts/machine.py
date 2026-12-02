"""這台機器的執行環境（不是 hook 文件裡說的 AI 宿主）：找截圖用的瀏覽器、掃已安裝的字型，給輸出 PNG 與 --doctor 用。

各作業系統要找的位置（與指定執行檔的環境變數名稱）寫在 ../assets/platforms.yml，這裡只有找法：環境變數 → PATH → 標準安裝位置。
Windows、macOS、Linux 走同一套程式，只差資料檔裡那一段。
"""

from __future__ import annotations

import glob
import os
import platform
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import yaml

PLATFORMS = Path(__file__).resolve().parent.parent / "assets" / "platforms.yml"
FONT_SUFFIXES = (".ttf", ".otf", ".ttc", ".otc")
# 字型 name 表裡的家族名稱：1 家族、16 排版家族、21 WWS 家族。CSS font-family 比的是家族名稱，
# 所以不像 XeTeX 的檢查另認 4（完整名稱）
FAMILY_NAME_IDS = (1, 16, 21)
_VAR = re.compile(r"\$\{([^}]+)\}")


def system() -> str:
    return platform.system().lower()


def _table() -> dict:
    return yaml.safe_load(PLATFORMS.read_text(encoding="utf-8"))


def expand(pattern: str) -> str | None:
    """展開 ~ 與 ${VAR}；用到沒設定的環境變數就回 None（這一條不適用這台機器）。"""
    unset = False

    def value(m: re.Match) -> str:
        nonlocal unset
        found = os.environ.get(m.group(1))
        unset |= not found
        return found or ""

    path = _VAR.sub(value, pattern)
    return None if unset else os.path.expanduser(path)


@dataclass
class Browser:
    path: str | None
    how: str  # 怎麼找到的；找不到時是找過的地方
    searched: list[str]


def find_browser() -> Browser:
    """環境變數（資料檔的 browser.env）指定的執行檔 → PATH 上的名稱 → 這個作業系統的標準安裝位置。"""
    table = _table()["browser"]
    var = table["env"]
    if env := os.environ.get(var):
        return Browser(env, f"環境變數 {var}", [])
    for name in table["names"]:
        if found := shutil.which(name):
            return Browser(found, f"PATH 上的 {name}", [])
    searched = [f"環境變數 {var}", f"PATH：{', '.join(table['names'])}"]
    for pattern in table["locations"].get(system(), []):
        path = expand(pattern)
        if path is None:
            searched.append(f"{pattern}（環境變數沒有設定）")
            continue
        if Path(path).is_file():
            return Browser(path, "標準安裝位置", [])
        searched.append(path)
    return Browser(None, "找不到", searched)


def browser_error(found: Browser) -> str:
    lines = "\n".join(f"  - {where}" for where in found.searched)
    return (
        f"找不到 Chrome、Chromium 或 Edge；找過：\n{lines}\n"
        f"安裝其中一個後重跑，或以環境變數 {_table()['browser']['env']} 指定執行檔"
    )


def font_dirs() -> list[Path]:
    out = []
    for pattern in _table()["fonts"].get(system(), []):
        path = expand(pattern)
        if path is not None:
            out += [Path(p) for p in sorted(glob.glob(path)) if Path(p).is_dir()]
    return out


def family_names(path: Path) -> set[str]:
    """一個字型檔（字型集合則是其中每一套）在 name 表登記的家族名稱，小寫。"""
    from fontTools.ttLib import TTCollection, TTFont

    collection = path.suffix.lower() in (".ttc", ".otc")
    holder = TTCollection(path, lazy=True) if collection else TTFont(path, lazy=True)
    try:
        fonts = holder.fonts if collection else [holder]
        return {
            rec.toUnicode(errors="replace").strip().lower()
            for font in fonts
            if "name" in font
            for rec in font["name"].names
            if rec.nameID in FAMILY_NAME_IDS
        }
    finally:
        holder.close()


def installed(families: list[str]) -> dict[str, bool]:
    """每個字型家族有沒有裝在這台機器（大小寫不分）；全部找到就提早結束。"""
    from fontTools.ttLib import TTLibError

    want = {name.lower() for name in families}
    found: set[str] = set()
    for folder in font_dirs():
        for root, _, files in os.walk(folder):
            for name in files:
                if not name.lower().endswith(FONT_SUFFIXES):
                    continue
                try:
                    found |= family_names(Path(root) / name) & want
                except (TTLibError, OSError, KeyError, ValueError, AssertionError, EOFError):
                    continue  # 壞檔或不支援的格式不影響其他字型
                if found >= want:
                    return {name: True for name in families}
    return {name: name.lower() in found for name in families}
