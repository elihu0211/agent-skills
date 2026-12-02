"""Quarto `_brand.yml` 的尋找、色碼正規化、混色換算與字型堆疊解析（只用標準函式庫）。

由 repo 的 `scripts/sync.py` 複製成各技能的 `_brand_common.py`（目前是 build-quarto-docs、build-tech-deck、draw-layered-diagrams）。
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


def find_brand(start: Path) -> Path | None:
    """從 `start` 往上找第一份品牌檔（檔名同 Quarto，含 `.yaml` 與 `_brand/` 子目錄），到含 `.git` 的目錄為止。

    和 Quarto 不同：Quarto 只認專案根（`_quarto.yml` 旁）的品牌檔或 `brand:` 指定的路徑；
    這裡取最近的一份，子目錄可以有自己的品牌。專案只在根目錄放一份時，兩者找到的是同一份。
    """
    cur = start.resolve()
    if cur.is_file():
        cur = cur.parent
    for d in (cur, *cur.parents):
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
    """字型組 → (英數字型, 中文字型)：去掉 `serif` 這類通用家族後，第一個是英數、第二個是中文，只剩一個就兩者都用它，
    第三個以後不用；一個都沒有回 `("", "")`。

    只看位置，不從字型名稱猜哪個是中文：與 build-quarto-docs 的 PDF 濾鏡（`brand-latex.lua` 的 `split`）同一條規則，
    同一份品牌在簡報、圖與 PDF 拆出同樣的兩套字型。PPTX 的 latin／ea 與 LaTeX 的字型欄位各只放一套，沒有 CSS 的逐字後備。
    """
    named = [f for f in stack if f.lower() not in GENERIC_FONTS]
    if not named:
        return ("", "")
    return named[0], named[1] if len(named) > 1 else named[0]
