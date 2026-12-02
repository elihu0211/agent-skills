"""這台機器的字型：在哪些目錄找、一個字型檔登記了哪些家族名稱、某個家族收了哪些字元。

doctor 用它確認品牌字型裝了沒，glyph-coverage 檢查用它讀字型的字元表。找的位置寫在 ../assets/platforms.yml，
這裡只有找法；字型以 name 表的家族名稱比對（大小寫不分），不看檔名：XeLaTeX 依家族名稱找字型，兩者一致。
"""

from __future__ import annotations

import glob
import os
from functools import cache
from pathlib import Path

from lint import tools

FONT_SUFFIXES = (".ttf", ".otf", ".ttc", ".otc")
#: name 表的家族名稱：1 家族、16 排版家族、21 WWS 家族；4 是完整名稱（fontspec 的 BoldFont=* Bold 依它找粗體）
FAMILY_NAME_IDS = (1, 16, 21)
FULL_NAME_ID = 4
#: 字重名稱：2 舊式、17 排版用
STYLE_NAME_IDS = (2, 17)
#: 讀字型檔時可能遇到的錯：壞檔或讀不懂的格式略過，不影響其他字型
_BAD_FONT = (OSError, KeyError, ValueError, AssertionError, EOFError)


def font_dirs(patterns: list[str]) -> list[Path]:
    out = []
    for pattern in patterns:
        path = tools.expand(pattern)
        if path is not None:
            out += [Path(p) for p in sorted(glob.glob(path)) if Path(p).is_dir()]
    return out


def system_font_dirs() -> list[Path]:
    """這個作業系統要掃的字型目錄（assets/platforms.yml 的 fonts）。"""
    return font_dirs(tools.platforms()["fonts"].get(tools.system(), []))


def _font_files(dirs: list[Path]):
    for folder in dirs:
        for root, _, files in os.walk(folder):
            for name in sorted(files):
                if name.lower().endswith(FONT_SUFFIXES):
                    yield Path(root) / name


def _open(path: Path):
    """字型檔裡的每一套字型；集合（.ttc、.otc）有多套。回傳 (holder, fonts)，用完要 holder.close()。"""
    from fontTools.ttLib import TTCollection, TTFont

    collection = path.suffix.lower() in (".ttc", ".otc")
    holder = TTCollection(path, lazy=True) if collection else TTFont(path, lazy=True)
    return holder, (holder.fonts if collection else [holder])


def _names(font) -> dict[int, str]:
    if "name" not in font:
        return {}
    return {r.nameID: r.toUnicode(errors="replace").strip().lower() for r in font["name"].names}


def font_names(path: Path) -> set[str]:
    """一個字型檔（集合則是其中每一套）在 name 表登記的家族與完整名稱，小寫。"""
    holder, fonts = _open(path)
    try:
        out: set[str] = set()
        for font in fonts:
            text = _names(font)
            out |= {text[i] for i in (*FAMILY_NAME_IDS, FULL_NAME_ID) if i in text}
            # XeTeX 也認「家族 字重」：舊式（1＋2）與排版用（16＋17）的組合
            out |= {f"{text[f]} {text[s]}" for f, s in ((1, 2), (16, 17)) if f in text and s in text}
        return out
    finally:
        holder.close()


def installed(names: list[str], dirs: list[Path]) -> dict[str, bool]:
    """每個名稱（家族或完整名稱）有沒有出現在這台機器的字型檔裡（大小寫不分）；全部找到就提早結束。"""
    from fontTools.ttLib import TTLibError

    want = {name.lower() for name in names}
    found: set[str] = set()
    for path in _font_files(dirs):
        try:
            found |= font_names(path) & want
        except (TTLibError, *_BAD_FONT):
            continue
        if found >= want:
            return dict.fromkeys(names, True)
    return {name: name.lower() in found for name in names}


@cache
def charsets(families: tuple[str, ...], dirs: tuple[Path, ...]) -> dict[str, frozenset[int]]:
    """每個家族收了哪些字元（Unicode 碼位）；這台機器沒有的家族不在結果裡。

    同一家族有多套字重時取 Regular（字元表各字重通常相同，粗體也由同一家族供字）；沒有 Regular 就取先找到的那套。
    掃一次目錄就把要的家族都找齊；每個家族都找到 Regular 就提早結束。
    """
    from fontTools.ttLib import TTLibError

    want = {family.lower(): family for family in families}
    chosen: dict[str, tuple[Path, int, bool]] = {}
    for path in _font_files(list(dirs)):
        try:
            holder, fonts = _open(path)
        except (TTLibError, *_BAD_FONT):
            continue
        try:
            for index, font in enumerate(fonts):
                text = _names(font)
                regular = any(text.get(i) == "regular" for i in STYLE_NAME_IDS)
                for name in {text[i] for i in FAMILY_NAME_IDS if i in text} & want.keys():
                    if name not in chosen or (regular and not chosen[name][2]):
                        chosen[name] = (path, index, regular)
        except (TTLibError, *_BAD_FONT):
            continue
        finally:
            holder.close()
        if len(chosen) == len(want) and all(r for _, _, r in chosen.values()):
            break
    out = {}
    for name, (path, index, _) in chosen.items():
        holder, fonts = _open(path)
        try:
            out[want[name]] = frozenset(fonts[index].getBestCmap() or {})
        finally:
            holder.close()
    return out
