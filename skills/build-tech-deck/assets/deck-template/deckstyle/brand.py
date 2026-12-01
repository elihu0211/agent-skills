"""品牌：讀 Quarto 官方的 `_brand.yml`（brand.yml 規格），簡報的顏色與字型只從這裡來。

`_brand.yml` 是品牌的唯一真值：Quarto 文件（HTML、Typst、reveal.js）與簡報讀同一份，不再各維護一套。
搜尋規則同 Quarto：從簡報目錄往上，找到的第一份 `_brand.yml`（或 `_brand/_brand.yml`）；上到專案根為止。

引擎對色票名稱有約定（缺了簡報畫不出來，載入時就擋）：`ink`、`white`、`paper`（投影片底色），與每個色族 `slate`（另需 `-lite`、`-mute`、
`-rule`、`-wash`）、`blue`、`green`、`amber`、`rose`（各需 `-lite`、`-text`）。語義色（`foreground`、`primary`…）
可寫色票名稱或 `#RRGGBB`。

字型分三個角色，都照 CSS 的 font-family 寫「英數字型, 中文字型」：`typography.headings` 是標題（佈景主題的
major 字型，沒寫就同 base）、`typography.base` 是內文（minor 字型）、`typography.monospace` 是封面架構縮影的
等寬小字（沒寫就用內文的英數字型）。`typography.fonts` 宣告的家族一併記下，`deckstyle doctor` 逐一檢查有沒有裝。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from . import _brand_common, yamlio

_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
# 最簡核心色票（只需提供這 7 個基準色，其餘色階與語義色可自動依固定對比與混色規則推導；顯式宣告仍優先）
CORE_PALETTE = ("ink", "white", "slate", "blue", "green", "amber", "rose")
REQUIRED_PALETTE = (
    "ink",
    "white",
    "paper",
    "slate",
    "slate-lite",
    "slate-mute",
    "slate-rule",
    "slate-wash",
    *(f"{f}{s}" for f in ("blue", "green", "amber", "rose") for s in ("", "-lite", "-text")),
)
REQUIRED_COLORS = (
    "foreground",
    "background",
    "primary",
    "secondary",
    "tertiary",
    "success",
    "warning",
    "danger",
    "light",
    "dark",
    "link",
)
_COLOR_DEFAULTS = {
    "foreground": "ink",
    "background": "white",
    "primary": "blue",
    "secondary": "slate",
    "tertiary": "slate-lite",
    "success": "green",
    "warning": "amber",
    "danger": "rose",
    "light": "slate-wash",
    "dark": "ink",
    "link": "blue-text",
}


class BrandError(ValueError):
    """`_brand.yml` 不合規格；訊息帶出出錯的位置。"""


@dataclass(frozen=True)
class Typeface:
    """一個字型角色：英數（佈景主題的 latin 與 cs）與中日韓文字（ea）各一個家族；只寫一個時兩者相同。"""

    latin: str
    ea: str


@dataclass(frozen=True)
class Brand:
    name: str
    palette: Mapping[str, str]  # 色票名稱 → 六位大寫色碼（不含 #）
    color: Mapping[str, str]  # 語義色名稱 → 六位大寫色碼
    base: Typeface  # 內文（typography.base）
    headings: Typeface  # 標題（typography.headings；沒寫時同 base）
    monospace: str  # 層級代號與圖說的等寬字型（typography.monospace；沒寫時同內文英數）
    fonts: tuple[str, ...] = ()  # typography.fonts 宣告的家族
    path: Path | None = None

    def hex(self, palette_name: str) -> str:
        return self.palette[palette_name]

    def families(self) -> dict[str, list[str]]:
        """品牌用到的每個字型家族 → 用在哪些角色（依宣告順序，同名合併）；`deckstyle doctor` 據此檢查安裝。"""
        roles = (
            (self.headings.latin, "標題英數"),
            (self.headings.ea, "標題中文"),
            (self.base.latin, "內文英數"),
            (self.base.ea, "內文中文"),
            (self.monospace, "等寬"),
            *((f, "typography.fonts") for f in self.fonts),
        )
        out: dict[str, list[str]] = {}
        for family, role in roles:
            if role not in (used := out.setdefault(family, [])):
                used.append(role)
        return out


def _hex(value: Any, where: str) -> str:
    try:
        return _brand_common.normalize_hex(value, where)[1:]
    except ValueError as e:
        raise BrandError(str(e)) from None


def _family(name: Any) -> str:
    """CSS 的單一家族名稱去掉空白與引號；不是字串就回空字串。"""
    return name.strip().strip("'\"").strip() if isinstance(name, str) else ""


def _stack(value: Any) -> Typeface | None:
    """一個字型角色：照 CSS 的 font-family 寫「英數字型, 中文字型」，PPTX 的 latin 與 ea 各取一個，只寫一個就共用。

    brand.yml 也允許寫成 `{family: ..., weight: ...}`；沒有 family（例如只設顏色）就當沒寫。
    """
    stack = [f for f in _brand_common.parse_font_stack(value) if f.lower() not in _brand_common.GENERIC_FONTS]
    if not stack:
        return None
    latin, cjk = _brand_common.split_latin_cjk(stack)
    return Typeface(latin or stack[0], cjk or stack[0])


def _derive_missing_palette(palette: dict[str, str]) -> dict[str, str]:
    """支援跨技能極簡 `_brand.yml`：有寫明確鍵就保留，未寫的可推導色階自動由基準色換算。"""
    out = dict(palette)
    if "amber" not in out:
        for alt in ("orange", "yellow"):
            if alt in out:
                out["amber"] = out[alt]
                break
    missing = [n for n in CORE_PALETTE if n not in out]
    if missing:
        raise BrandError(f"color.palette 缺引擎必要的色票：{', '.join(missing)}")

    white = f"#{out['white']}"
    ink = f"#{out['ink']}"
    slate = f"#{out['slate']}"
    out.setdefault("paper", _brand_common.mix_srgb(white, slate, 0.97)[1:])
    out.setdefault("slate-lite", _brand_common.mix_srgb(slate, white, 0.14)[1:])
    out.setdefault("slate-mute", _brand_common.mix_srgb(slate, white, 0.72)[1:])
    out.setdefault("slate-rule", _brand_common.mix_srgb(slate, white, 0.30)[1:])
    out.setdefault("slate-wash", _brand_common.mix_srgb(slate, white, 0.06)[1:])
    for fam in ("blue", "green", "amber", "rose"):
        base = f"#{out[fam]}"
        lite = out.setdefault(f"{fam}-lite", _brand_common.mix_srgb(base, white, 0.14)[1:])
        out.setdefault(f"{fam}-text", _brand_common.derive_text_color(base, f"#{lite}", ink)[1:])
    return out


def parse(data: Any, path: Path | None = None) -> Brand:
    """驗證已解析的 `_brand.yml` 並建出 `Brand`。"""
    if not isinstance(data, Mapping):
        raise BrandError("最上層須為對應表")
    color = data.get("color")
    if not isinstance(color, Mapping) or not isinstance(color.get("palette"), Mapping):
        raise BrandError("缺 color.palette")
    raw_palette = {str(k): _hex(v, f"color.palette.{k}") for k, v in color["palette"].items()}
    palette = _derive_missing_palette(raw_palette)
    semantic: dict[str, str] = {}
    for key in REQUIRED_COLORS:
        if key not in color:
            semantic[key] = palette[_COLOR_DEFAULTS[key]]
            continue
        ref = color[key]
        semantic[key] = palette[ref] if isinstance(ref, str) and ref in palette else _hex(ref, f"color.{key}")
    typography = data.get("typography")
    typography = typography if isinstance(typography, Mapping) else {}
    base = _stack(typography.get("base"))
    if base is None:
        raise BrandError("缺 typography.base（字型家族）")
    headings = _stack(typography.get("headings")) or base
    mono = _stack(typography.get("monospace"))
    fonts = typography.get("fonts", [])
    if not isinstance(fonts, list) or any(not isinstance(f, Mapping) or not _family(f.get("family")) for f in fonts):
        raise BrandError("typography.fonts 須為清單，每項有 family（如 {family: Noto Sans CJK TC, source: system}）")
    meta = data.get("meta")
    name = meta.get("name") if isinstance(meta, Mapping) else None
    return Brand(
        name=str(name or "brand"),
        palette=MappingProxyType(palette),
        color=MappingProxyType(semantic),
        base=base,
        headings=headings,
        monospace=mono.latin if mono else base.latin,
        fonts=tuple(dict.fromkeys(_family(f["family"]) for f in fonts)),
        path=path,
    )


def find(start: Path) -> Path | None:
    """從 `start` 往上找第一份 `_brand.yml`／`_brand.yaml`（或 `_brand/` 下）；找不到回傳 None。"""
    return _brand_common.find_brand(start)


def load(path: Path) -> Brand:
    try:
        return parse(yamlio.load(path), path)
    except BrandError as e:
        raise BrandError(f"{path}：{e}") from None


def discover(start: Path) -> Brand:
    """依 Quarto 的搜尋規則找並載入品牌；找不到就丟 `BrandError`，說明該放哪。"""
    path = find(start)
    if path is None:
        raise BrandError(
            f"{start} 往上找不到 _brand.yml：在專案根放一份 Quarto 的 brand.yml（色票、語義色、typography）"
        )
    return load(path)
