"""品牌：從專案的 `_brand.yml`（Quarto 的 brand.yml）取色票與字型，換算成分層圖的色族與 CSS 字型組。

搜尋規則同 Quarto：從規格所在目錄往上，找到的第一份 `_brand.yml`（或 `_brand/_brand.yml`），上到專案根（含 .git 的目錄）為止。
都沒有就用技能附的 ../assets/_brand.yml：那是讓範例與測試畫得出來的備用品牌，專案自己的顏色仍寫在自己的 `_brand.yml`。
色族的五個角色由品牌的基準色依固定比例和白色混出，字色不夠深就往 ink 混，所以引擎裡沒有色階表。換算見 ../references/brand.md。
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

import yaml

FALLBACK = Path(__file__).resolve().parent.parent / "assets" / "_brand.yml"
# 規格裡的色族名稱 → 品牌色票的名稱。色族是規格的用語（語意分色），色票是品牌的；gray 對到品牌的 slate
FAMILIES = MappingProxyType({
    "rose": "rose",
    "blue": "blue",
    "purple": "purple",
    "teal": "teal",
    "yellow": "yellow",
    "orange": "orange",
    "green": "green",
    "gray": "slate",
})
# 每張圖都會用到的色票：主要字色、副標與 gray 色族、說明字、底色與混色基準
REQUIRED = MappingProxyType({
    "ink": "標題與方塊標題的字色",
    "slate": "副標字色、gray 色族",
    "slate-mute": "說明字",
    "white": "畫布與方塊底色、混色基準",
})
# 角色＝基準色占幾成、其餘是白（等同 CSS 的 color-mix(in srgb, 基準色 N%, white)）。
# 比例由舊版手挑色階回推的平均值取整：面板淡到字讀得清楚，框線深到白底上分得出層界
PANEL, BORDER, LINE = 0.14, 0.36, 0.50
# 層帶底色＝面板底色占這麼多、其餘是白：品牌的 -lite 深淺不一，層帶跟著面板走，面板才永遠比層帶深一階
FILL = 0.5
# 字色對層名面板底色至少要有這個對比（WCAG 2.2 AA 一般字級）；不足就每次往 ink 多混這麼多
TEXT_CONTRAST, TEXT_STEP = 4.5, 0.05
# 沒指定色族的連線：ink 占的比例，其餘是 slate，比標題字淡一階、比副標深
EDGE_SHARE = 0.5
GENERIC_FONTS = frozenset({
    "serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "math", "emoji", "fangsong",
    "ui-serif", "ui-sans-serif", "ui-monospace", "ui-rounded",
})
_HEX = re.compile(r"^#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$")


class BrandError(ValueError):
    """`_brand.yml` 讀不到或不合分層圖的約定；訊息寫出要補的色票或出錯的位置。"""


class Tone(NamedTuple):
    """一個色族的五個角色。"""

    fill: str  # 層帶底色；淡底節點、旁註與側欄底色
    panel: str  # 層名面板底色；條列面板的膠囊、大型箭頭
    border: str  # 層帶框線；說明框、旁註與條列面板框線
    text: str  # 層名與重點字色；帶色族的連線與箭頭
    line: str  # 方塊、群組與側欄框線


@dataclass(frozen=True)
class Theme:
    """一份品牌換算出的繪圖用色與字型。"""

    path: Path
    fallback: bool  # 專案沒有品牌、用技能附的備用品牌
    ink: str
    subtle: str
    mute: str
    white: str
    edge: str
    tones: Mapping[str, Tone]
    absent: Mapping[str, str]  # 品牌沒有的色族 → 要補的色票名稱
    body: str  # CSS font-family：內文
    heading: str  # CSS font-family：圖的標題與副標
    mono: str  # CSS font-family：等寬（目前沒有元素用到，留給程式碼類的字）
    fonts: tuple[str, ...]  # 品牌指名的字型家族（不含通用家族），--doctor 逐一檢查有沒有安裝

    def tone(self, family: str) -> Tone:
        return self.tones[family]


# ---------- 色彩 ----------


def _hex(value, where: str) -> str:
    if not isinstance(value, str) or not _HEX.match(value):
        raise BrandError(f"{where} 要是 #RRGGBB 色碼：{value!r}")
    digits = value[1:]
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    return f"#{digits.upper()}"


def _rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def mix(color: str, other: str, share: float) -> str:
    """color 占 share、other 占其餘，逐通道在 sRGB 線性內插（CSS color-mix(in srgb, ...)）。"""
    channels = (int(a * share + b * (1 - share) + 0.5) for a, b in zip(_rgb(color), _rgb(other), strict=True))
    return "#" + "".join(f"{c:02X}" for c in channels)


def _luminance(color: str) -> float:
    def linear(c: int) -> float:
        s = c / 255
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in _rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    """WCAG 對比值（1–21）。"""
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def derive(palette: Mapping[str, str], entry: str) -> Tone:
    """由色票 entry（可另有 entry-lite、entry-text）換算一個色族的五個角色。"""
    base, white, ink = palette[entry], palette["white"], palette["ink"]
    panel = palette.get(f"{entry}-lite") or mix(base, white, PANEL)
    start = palette.get(f"{entry}-text") or base
    text, share = start, 0.0
    while contrast(text, panel) < TEXT_CONTRAST and share < 1:
        share = round(share + TEXT_STEP, 2)
        text = mix(ink, start, share)
    return Tone(mix(panel, white, FILL), panel, mix(base, white, BORDER), text, mix(base, white, LINE))


# ---------- 字型 ----------


def _families(value) -> list[str]:
    """typography 的一項（字串，或帶 family 的對照表）拆成字型家族清單，照 CSS font-family 以逗號分隔。"""
    if isinstance(value, Mapping):
        value = value.get("family")
    if not isinstance(value, str):
        return []
    return [name.strip().strip("'\"") for name in value.split(",") if name.strip().strip("'\"")]


def css_stack(families: list[str], generic: str) -> str:
    named = [f"'{name}'" for name in families if name.lower() not in GENERIC_FONTS]
    return ",".join([*named, generic])


# ---------- 載入 ----------


def find(start: Path) -> Path | None:
    """從 start 往上找第一份 `_brand.yml`（或 `_brand/_brand.yml`），到專案根為止；找不到回傳 None。"""
    start = start.resolve()
    for d in (start, *start.parents):
        for candidate in (d / "_brand.yml", d / "_brand" / "_brand.yml"):
            if candidate.is_file():
                return candidate
        if (d / ".git").exists():  # 專案根：不再往上，免得讀到別的專案的品牌
            return None
    return None


def parse(data, path: Path, fallback: bool = False) -> Theme:
    if not isinstance(data, Mapping):
        raise BrandError("最上層要是對照表")
    color = data.get("color")
    raw = color.get("palette") if isinstance(color, Mapping) else None
    if not isinstance(raw, Mapping):
        raise BrandError("缺 color.palette：分層圖的顏色只從品牌的色票來")
    palette = {str(k): _hex(v, f"color.palette.{k}") for k, v in raw.items()}
    if missing := [name for name in REQUIRED if name not in palette]:
        uses = "；".join(f"{name}（{REQUIRED[name]}）" for name in missing)
        raise BrandError(f"color.palette 缺分層圖要用的色票：{uses}")
    tones = {family: derive(palette, entry) for family, entry in FAMILIES.items() if entry in palette}
    absent = {family: entry for family, entry in FAMILIES.items() if entry not in palette}
    typography = data.get("typography")
    typography = typography if isinstance(typography, Mapping) else {}
    body = _families(typography.get("base"))
    heading = _families(typography.get("headings")) or body
    mono = _families(typography.get("monospace"))
    named = [name for name in (*body, *heading, *mono) if name.lower() not in GENERIC_FONTS]
    return Theme(
        path=path,
        fallback=fallback,
        ink=palette["ink"],
        subtle=palette["slate"],
        mute=palette["slate-mute"],
        white=palette["white"],
        edge=mix(palette["ink"], palette["slate"], EDGE_SHARE),
        tones=MappingProxyType(tones),
        absent=MappingProxyType(absent),
        body=css_stack(body, "sans-serif"),
        heading=css_stack(heading, "sans-serif"),
        mono=css_stack(mono, "monospace"),
        fonts=tuple(dict.fromkeys(named)),
    )


_LOADED: dict[Path, Theme] = {}


def load(path: Path, fallback: bool = False) -> Theme:
    path = path.resolve()
    if path not in _LOADED:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
            raise BrandError(f"{path}：讀不到品牌檔：{e}") from None
        try:
            _LOADED[path] = parse(data, path, fallback)
        except BrandError as e:
            raise BrandError(f"{path}：{e}") from None
    return _LOADED[path]


def discover(start: Path) -> Theme:
    """依 Quarto 的搜尋規則找專案品牌；專案沒有就用技能附的備用品牌。"""
    found = find(start)
    return load(found) if found else load(FALLBACK, fallback=True)


# ---------- 規格用到的色族 ----------

COLOR_KEYS = ("color", "accent_color", "label_color")


def used(model, where: str = "") -> Iterator[tuple[str, str]]:
    """走過驗證後的模型，列出每個指定了色族的位置：(位置, 色族)。條列面板的條目是 (重點, 說明, 色族)。"""
    if isinstance(model, Mapping):
        for key, value in model.items():
            here = f"{where}.{key}" if where else str(key)
            if key in COLOR_KEYS and isinstance(value, str):
                yield here, value
            else:
                yield from used(value, here)
    elif isinstance(model, list):
        for i, item in enumerate(model, 1):
            yield from used(item, f"{where}[{i}]")
    elif isinstance(model, tuple) and len(model) == 3 and isinstance(model[2], str) and model[2] in FAMILIES:
        yield where, model[2]


def missing(theme: Theme, model) -> list[tuple[str, str]]:
    """規格用到、品牌沒有的色族：每個色族回報第一個用到的位置與要補的訊息。"""
    out: dict[str, tuple[str, str]] = {}
    for where, family in used(model):
        if family in theme.absent and family not in out:
            entry = theme.absent[family]
            message = (
                f"品牌 {theme.path} 的 color.palette 沒有 {entry}（色族 {family}）："
                f"補上 {entry}: \"#RRGGBB\"（可另加 {entry}-lite、{entry}-text），或改用品牌已有的色族"
            )
            out[family] = (where, message)
    return list(out.values())
