"""這台機器的執行環境（不是 hook 說的 AI 宿主）：平台鍵、路徑樣式、外部工具的執行檔與已安裝的字型。

各技能的環境檢查與找工具的程式共用這裡的找法；要找哪些工具、去哪些目錄找、缺了怎麼裝，寫在各技能自己的資料檔。
系統字型目錄各技能都一樣，寫在同目錄同名的資料檔（`machine.toml`），程式碼不寫死路徑。

路徑樣式一律用 `/`（Windows 也認得）：開頭的 `~` 是使用者家目錄，`${VAR}` 是環境變數（沒設定或是空字串，
這一條就不適用這台機器，略過），含 `*` 的是 glob。平台鍵：darwin、windows，其餘類 Unix 系統一律 linux。

只用標準函式庫；讀字型的函式用到時才載入 fontTools，由呼叫的技能宣告這個相依。
由 repo 的 `scripts/sync.py` 連同資料檔複製成各技能的 `_machine.py` 與 `_machine.toml`
（目前是 build-quarto-docs、build-tech-deck、draw-layered-diagrams、guard-tikz-figures）。
"""

from __future__ import annotations

import functools
import glob
import os
import re
import shutil
import struct
import sys
import tomllib
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

TABLE = Path(__file__).with_suffix(".toml")
FONT_SUFFIXES = (".ttf", ".otf", ".ttc", ".otc")
_COLLECTIONS = (".ttc", ".otc")
#: name 表的家族名稱：1 家族、16 排版家族、21 WWS 家族。粗體等字重的 ID 1 常帶字重（如「Noto Sans CJK TC Bold」），
#: 16 才是共同的家族名，所以都認
FAMILY_NAME_IDS = (1, 16, 21)
#: XeTeX（fontspec）另認的名稱：4 完整名稱，以及家族 1、16 各配字重名稱 2、17 的「家族 字重」
FULL_NAME_ID = 4
STYLE_NAME_IDS = (2, 17)
#: 讀字型檔時可能遇到的錯（另加 fontTools 的 TTLibError）：壞檔或讀不懂的格式略過，不影響其他字型
BAD_FONT = (OSError, EOFError, struct.error, KeyError, IndexError, ValueError, AssertionError)
_VAR = re.compile(r"\$\{([^}]+)\}")


def system(platform: str = sys.platform) -> str:
    """`sys.platform` → 平台鍵：darwin、windows，其餘類 Unix 系統一律 linux。"""
    return {"darwin": "darwin", "win32": "windows"}.get(platform, "linux")


def expand(pattern: str, env: Mapping[str, str] = os.environ, home: Path | None = None) -> str | None:
    """展開開頭的 `~` 與 `${VAR}`；用到沒設定的環境變數就回 None（這一條不適用這台機器）。"""
    unset = False

    def value(m: re.Match[str]) -> str:
        nonlocal unset
        found = env.get(m.group(1))
        unset |= not found
        return found or ""

    path = _VAR.sub(value, pattern)
    if unset:
        return None
    return str(home or Path.home()) + path[1:] if path == "~" or path.startswith("~/") else path


def paths(patterns: Iterable[str], env: Mapping[str, str] = os.environ, home: Path | None = None) -> list[Path]:
    """依序展開一串路徑樣式，只收實際存在的路徑（同一條 glob 的結果依名稱排序）。"""
    out: list[Path] = []
    for pattern in patterns:
        path = expand(pattern, env, home)
        if path is not None:
            out += [Path(p) for p in sorted(glob.glob(path))]
    return out


def find_tool(
    names: Iterable[str], dirs: Iterable[str], env: Mapping[str, str] = os.environ, home: Path | None = None
) -> str | None:
    """外部工具的執行檔：先依序在 PATH 找 `names`，再依序到 `dirs` 的每個目錄找這些名稱；都沒有回 None。

    `dirs` 是安裝程式的預設位置，常不在 PATH 上（例如從 Finder 或開始功能表啟動的編輯器繼承到的 PATH）。
    名稱帶目錄時只看那個檔案。Windows 的執行檔帶副檔名（xelatex.exe、quarto.cmd），照 PATHEXT 的順序試；
    其他系統沒有 PATHEXT。不能執行的檔案不算。
    """
    names = list(names)
    for name in names:
        if found := shutil.which(name, path=env.get("PATH")):
            return found
    suffixes = ["", *(ext.lower() for ext in env.get("PATHEXT", "").split(";") if ext)]
    bare = [name for name in names if not os.path.dirname(name)]
    for folder in paths(dirs, env, home):
        for name in bare:
            for suffix in suffixes:
                candidate = folder / f"{name}{suffix}"
                if candidate.is_file() and os.access(candidate, os.X_OK):
                    return str(candidate)
    return None


# ---------- 字型 ----------


@functools.cache
def _table() -> dict[str, Any]:
    with TABLE.open("rb") as f:
        return tomllib.load(f)


def font_dirs(
    platform: str = sys.platform, env: Mapping[str, str] = os.environ, home: Path | None = None
) -> list[Path]:
    """這個平台的系統與使用者字型目錄（資料檔的 `fonts`），只收存在的。"""
    return [p for p in paths(_table()["fonts"].get(system(platform), []), env, home) if p.is_dir()]


def font_files(dirs: Iterable[Path]) -> Iterator[Path]:
    """目錄（含子目錄）裡的字型檔，依路徑排序；副檔名不分大小寫，格式由 fontTools 看檔頭判斷。"""
    for folder in dirs:
        for root, subdirs, files in os.walk(folder):
            subdirs.sort()
            for name in sorted(files):
                if name.lower().endswith(FONT_SUFFIXES):
                    yield Path(root) / name


@contextmanager
def faces(path: Path) -> Iterator[list[Any]]:
    """字型檔裡的每一套字型（延遲載入的 fontTools `TTFont`）；集合（.ttc、.otc）有多套。離開時關檔。"""
    from fontTools.ttLib import TTCollection, TTFont

    if path.suffix.lower() in _COLLECTIONS:
        holder = TTCollection(path, lazy=True)
        fonts = holder.fonts
    else:
        holder = TTFont(path, lazy=True)
        fonts = [holder]
    try:
        yield fonts
    finally:
        holder.close()


def names_by_id(font: Any) -> dict[int, set[str]]:
    """一套字型 name 表的 {名稱 ID: 各平台與語言登記的文字}，去空白、casefold；沒有 name 表就是空的。"""
    out: dict[int, set[str]] = {}
    if "name" in font:
        for rec in font["name"].names:
            out.setdefault(rec.nameID, set()).add(rec.toUnicode(errors="replace").strip().casefold())
    return out


def font_names(path: Path, *, full: bool = False) -> set[str]:
    """一個字型檔（集合則是其中每一套）登記的家族名稱，casefold。

    CSS 的 font-family 與 PowerPoint 依家族名稱找字型；`full` 另收 XeTeX 也認的完整名稱與「家族 字重」，
    `BoldFont=* Bold` 這類指名靠它們找到粗體。
    """
    out: set[str] = set()
    with faces(path) as fonts:
        for font in fonts:
            names = names_by_id(font)
            out.update(*(names.get(i, ()) for i in FAMILY_NAME_IDS))
            if full:
                out |= names.get(FULL_NAME_ID, set())
                for family, style in zip((1, 16), STYLE_NAME_IDS, strict=True):
                    out |= {f"{f} {s}" for f in names.get(family, ()) for s in names.get(style, ())}
    return out


def installed(names: Iterable[str], dirs: Iterable[Path], *, full: bool = False) -> dict[str, bool]:
    """每個字型名稱有沒有出現在 `dirs` 的字型檔裡（大小寫不分；`full` 同 `font_names`）；全部找到就提早結束。

    壞檔或 fontTools 讀不懂的格式略過，不擋住其他字型。
    """
    from fontTools.ttLib import TTLibError

    names = list(names)
    want = {name.casefold() for name in names}
    found: set[str] = set()
    for path in font_files(dirs):
        if found >= want:
            break
        try:
            found |= font_names(path, full=full) & want
        except (TTLibError, *BAD_FONT):
            continue
    return {name: name.casefold() in found for name in names}
