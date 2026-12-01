"""跨技能共用的 Quarto `_brand.yml` 尋找、色碼正規化、混色換算與字型堆疊解析（零外部依賴）。

同時供 `build-tech-deck`、`draw-layered-diagrams`、`build-quarto-docs` 透過 `sync_shared.py` 共用。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

BRAND_FILENAMES = (
    "_brand.yml",
    "_brand.yaml",
    "_brand/_brand.yml",
    "_brand/_brand.yaml",
)

GENERIC_FONTS = frozenset(
    {
        "serif",
        "sans-serif",
        "monospace",
        "cursive",
        "fantasy",
        "system-ui",
        "math",
        "emoji",
        "fangsong",
        "ui-serif",
        "ui-sans-serif",
        "ui-monospace",
        "ui-rounded",
    }
)

_HEX_RE = re.compile(r"^#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$")
_CJK_FONT_HINT = re.compile(
    r"(cjk|han|noto\s*(?:sans|serif|mono)\s*(?:tc|sc|hk|jp|kr)|pingfang|jhenghei|yahei|"
    r"heiti|songti|mingliu|pmingliu|kaiti|fangsong|genyo|genseki|genryu|jf-openhuninn|hiragino|meiryo|yu\s*gothic)",
    re.IGNORECASE,
)


def find_brand(start: Path, *, quarto_brand_ref: str | None = None) -> Path | None:
    """從 `start` 往上依 Quarto 規則找第一份品牌檔（含 `.yaml` 與 `_brand/` 子目錄），到 `.git` 為止。"""
    cur = start.resolve()
    if cur.is_file():
        cur = cur.parent
    for d in (cur, *cur.parents):
        if quarto_brand_ref:
            ref = (d / quarto_brand_ref).resolve()
            if ref.is_file():
                return ref
        for rel in BRAND_FILENAMES:
            candidate = d / rel
            if candidate.is_file():
                return candidate
        if (d / ".git").exists():
            return None
    return None


def normalize_hex(value: Any, where: str = "color") -> str:
    """正規化 `#RGB` / `#RRGGBB` 為 `#RRGGBB` 大寫。"""
    if not isinstance(value, str) or not _HEX_RE.match(value):
        raise ValueError(f"{where} 須為 #RRGGBB 或 #RGB 色碼：{value!r}")
    digits = value[1:]
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    return f"#{digits.upper()}"


def _rgb(color: str) -> tuple[int, int, int]:
    c = normalize_hex(color)
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def mix_srgb(color: str, other: str, share: float) -> str:
    """sRGB 線性混色（等同 CSS `color-mix(in srgb, color share%, other)`）。"""
    channels = (int(a * share + b * (1.0 - share) + 0.5) for a, b in zip(_rgb(color), _rgb(other), strict=True))
    return "#" + "".join(f"{max(0, min(255, c)):02X}" for c in channels)


def _luminance(color: str) -> float:
    def linear(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in _rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: str, b: str) -> float:
    """WCAG 2.2 相對亮度對比值（1.0–21.0）。"""
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def derive_text_color(
    start_color: str,
    panel_color: str,
    ink_color: str,
    *,
    min_contrast: float = 4.5,
    step: float = 0.05,
) -> str:
    """當字色對底色不足 `min_contrast` 時，逐步往 `ink_color` 混色。"""
    start = normalize_hex(start_color)
    panel = normalize_hex(panel_color)
    ink = normalize_hex(ink_color)
    text = start
    share = 0.0
    while contrast_ratio(text, panel) < min_contrast and share < 1.0:
        share = round(share + step, 2)
        text = mix_srgb(ink, start, share)
    return text


def parse_font_stack(value: Any) -> list[str]:
    """解析 CSS font-family 或 `{family: ...}` 為家族名稱清單（去除引號與空白）。"""
    if isinstance(value, Mapping):
        value = value.get("family")
    if not isinstance(value, str):
        return []
    out: list[str] = []
    for raw in value.split(","):
        name = raw.strip().strip("'\"").strip()
        if name:
            out.append(name)
    return out


def split_latin_cjk(stack: list[str]) -> tuple[str, str]:
    """從 CSS 字型堆疊選出主要英數與主要中文字型；避免把第二個拉丁 fallback（如 Georgia）錯當 CJK 字型。"""
    named = [f for f in stack if f.lower() not in GENERIC_FONTS]
    if not named:
        return ("", "")
    latin = next((f for f in named if not _CJK_FONT_HINT.search(f)), named[0])
    cjk = next((f for f in named if _CJK_FONT_HINT.search(f)), "")
    if not cjk:
        # 沒寫出明確 CJK 字型名稱時，沿用既有「第二個非通用字型或共用第一個」慣例（但只有 2 個或不含明顯拉丁通用名時）
        cjk = named[1] if len(named) == 2 else named[0]
    return latin, cjk
