"""Windows 的 PowerPoint 匯出 PDF 時用不了 CFF 外框的 OpenType 字型：改用同一套字型的 TrueType 版匯出。

2026-12-26 實測（Microsoft 365 版本 16.0.17932）：Noto Sans CJK TC 的 OTF 明明裝了、GDI 也列得出來，PowerPoint 匯出的
PDF 卻沒有內嵌它，中文換成微軟正黑體，部分文字改以圖形輸出；同一套字型轉成 TrueType 外框後正常內嵌。

做法：匯出前把簡報用到、且只裝了 CFF 版的家族轉成 TrueType 版（家族名加「 TT」，不與原字型撞名），
放在 `%LOCALAPPDATA%/deckstyle/fonts`、登錄成使用者字型，只有匯出用的副本改指它；交付的 `.pptx` 不變。
轉換只做一次（來源字型換了才重轉）。只處理 Regular 與 Bold：PowerPoint 的粗細只有這兩種。
"""

from __future__ import annotations

import os
import re
import sys
import zipfile
from pathlib import Path
from typing import Any

from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, newTable

from . import pdffonts

SUFFIX = " TT"
_STYLES = ("Regular", "Bold")
_FONTS_KEY = r"Software\Microsoft\Windows NT\CurrentVersion\Fonts"
#: 三次曲線改二次曲線容許的誤差（字型單位，em 為 1000 時是千分之一）
_MAX_ERROR = 1.0
#: TrueType 的 maxp 多出的欄位；沒有 hinting 指令，一律填 0（maxZones 另設 1）
_MAXP_ZERO = (
    "maxTwilightPoints",
    "maxStorage",
    "maxFunctionDefs",
    "maxInstructionDefs",
    "maxStackElements",
    "maxSizeOfInstructions",
    "maxComponentElements",
    "maxComponentDepth",
    "maxPoints",
    "maxContours",
    "maxCompositePoints",
    "maxCompositeContours",
)


def _names(font: TTFont) -> tuple[str, str]:
    """（家族, 樣式）：有排版家族名（16、17）就用它，否則用 1、2。"""
    table: Any = font["name"]
    family = table.getDebugName(16) or table.getDebugName(1)
    return str(family), str(table.getDebugName(17) or table.getDebugName(2))


def _installed() -> list[Path]:
    """登錄在系統與使用者兩處的字型檔。"""
    assert sys.platform == "win32"
    import winreg

    system = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    found: list[Path] = []
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            key = winreg.OpenKey(root, _FONTS_KEY)
        except OSError:
            continue
        with key:
            for i in range(winreg.QueryInfoKey(key)[1]):
                value = str(winreg.EnumValue(key, i)[1])
                found.append(Path(value) if os.path.isabs(value) else system / value)
    return found


def cff_sources(families: set[str], files: list[Path]) -> dict[str, dict[str, Path]]:
    """`families` 裡只有 CFF 版的家族 → {樣式: 字型檔}。有 TrueType 版（`.ttf`、`.ttc`）的家族不必轉。"""
    cff: dict[str, dict[str, Path]] = {}
    truetype: set[str] = set()
    for path in files:
        suffix = path.suffix.lower()
        if suffix not in (".otf", ".ttf") or path.stem.endswith("-deckstyle"):
            continue
        try:
            with TTFont(path, lazy=True) as font:
                family, style = _names(font)
                outlines = "CFF " if "CFF " in font else "glyf"
        except Exception:  # noqa: BLE001, S112 — 讀不了的字型檔與這份簡報無關
            continue
        if family not in families or style not in _STYLES:
            continue
        if outlines == "glyf":
            truetype.add(family)
        else:
            cff.setdefault(family, {})[style] = path
    return {family: styles for family, styles in cff.items() if family not in truetype}


def to_truetype(source: Path, target: Path, family: str) -> None:
    """CFF 外框的 `source` 轉成 TrueType 外框、家族名改為 `family` 的 `target`。先寫暫存檔再改名，中斷不留半成品。"""
    font = TTFont(source)
    order = font.getGlyphOrder()
    glyphs = font.getGlyphSet()
    style = _names(font)[1]
    glyf: Any = newTable("glyf")  # fontTools 的型別宣告看不到各表自己的欄位
    glyf.glyphOrder = order
    glyf.glyphs = {}
    for name in order:
        pen = TTGlyphPen(None)
        glyphs[name].draw(Cu2QuPen(pen, _MAX_ERROR, reverse_direction=True))
        glyf.glyphs[name] = pen.glyph()
    font["glyf"] = glyf
    font["loca"] = newTable("loca")
    for tag in ("CFF ", "VORG"):
        if tag in font:
            del font[tag]
    glyf.compile(font)  # 算出每個字形的外框，下面的左側邊距要用
    metrics: Any = font["hmtx"]
    for name, glyph in glyf.glyphs.items():
        glyph.recalcBounds(glyf)
        metrics[name] = (metrics[name][0], getattr(glyph, "xMin", 0))
    maxp: Any = newTable("maxp")
    maxp.tableVersion = 0x00010000
    maxp.numGlyphs = len(order)
    for field in _MAXP_ZERO:
        setattr(maxp, field, 0)
    maxp.maxZones = 1
    font["maxp"] = maxp
    post: Any = font["post"]
    post.formatType = 3.0
    font.sfntVersion = "\x00\x01\x00\x00"
    postscript = f"{re.sub(r'[^A-Za-z0-9]', '', family)}-{style}"
    values = {1: family, 2: style, 3: postscript, 4: f"{family} {style}", 6: postscript}
    names: Any = font["name"]
    names.names = [r for r in names.names if r.nameID not in (*values, 16, 17)]
    for name_id, value in values.items():
        names.setName(value, name_id, 3, 1, 0x409)
    part = target.with_name(target.name + ".part")
    font.save(part)
    part.replace(target)


def _register(path: Path, family: str, style: str) -> None:
    """登錄成使用者字型（不需系統管理員），並讓目前的工作階段立刻看得到。"""
    assert sys.platform == "win32"
    import ctypes
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _FONTS_KEY) as key:
        winreg.SetValueEx(key, f"{family} {style} (TrueType)", 0, winreg.REG_SZ, str(path))
    ctypes.WinDLL("gdi32").AddFontResourceW(str(path))
    # WM_FONTCHANGE 廣播給所有視窗；沒回應的視窗不等
    ctypes.WinDLL("user32").SendMessageTimeoutW(0xFFFF, 0x001D, 0, 0, 2, 1000, None)


def prepare(pptx: Path) -> dict[str, str]:
    """備好 `pptx` 用到的字型的 TrueType 版，回傳 {原家族: 替身家族}（空表示不必替換）。"""
    if sys.platform != "win32":
        return {}
    sources = cff_sources(set(pdffonts.deck_faces(pptx)), _installed())
    if not sources:
        return {}
    cache = Path(os.environ["LOCALAPPDATA"]) / "deckstyle" / "fonts"
    cache.mkdir(parents=True, exist_ok=True)
    aliases = {}
    for family, styles in sources.items():
        twin = family + SUFFIX
        for style, source in styles.items():
            stat = source.stat()
            target = cache / f"{source.stem}-{stat.st_size}-{int(stat.st_mtime)}-deckstyle.ttf"
            if not target.is_file():
                print(f"… 首次匯出：把 {family} {style} 轉成 PowerPoint 能內嵌的 TrueType 版", file=sys.stderr)
                to_truetype(source, target, twin)
            _register(target, twin, style)
        aliases[family] = twin
    return aliases


def retarget(pptx: Path, aliases: dict[str, str]) -> None:
    """就地把 `pptx` 裡指名 `aliases` 鍵的字型改成對應的替身。"""
    if not aliases:
        return
    with zipfile.ZipFile(pptx) as z:
        parts = [(info, z.read(info)) for info in z.infolist()]
    with zipfile.ZipFile(pptx, "w", zipfile.ZIP_DEFLATED) as z:
        for info, data in parts:
            if info.filename.endswith(".xml"):
                for old, new in aliases.items():
                    data = data.replace(f'typeface="{old}"'.encode(), f'typeface="{new}"'.encode())
            z.writestr(info, data)
