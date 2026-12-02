"""品牌：從專案的 `_brand.yml`（Quarto 的 brand.yml）取色票與字型，換算成分層圖的色族與 CSS 字型組。

從規格所在目錄往上找第一份 `_brand.yml`／`_brand.yaml`（或 `_brand/` 下），上到專案根（含 .git 的目錄）為止
（`_brand_common.find_brand`；Quarto 自己只認專案根那一份，專案只放一份時兩者相同）。找不到就用技能附的
`../assets/_brand.yml`。品牌少了某個色族的色票時退到相近的色票（FAMILIES），換算見 ../references/brand.md。
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

import _brand_common as bc
import specs
import yaml

FALLBACK = Path(__file__).resolve().parent.parent / "assets" / "_brand.yml"
# 規格裡的色族名稱 → 品牌色票候選（依序取第一個有的）：品牌沒有 purple 就用 indigo，沒有 yellow、orange 就都用 amber，
# 只有 amber 的品牌裡 yellow 與 orange 是同一色（相鄰兩層撞色時以 clashes 擋下）
FAMILIES = MappingProxyType({
    "rose": ("rose",),
    "blue": ("blue",),
    "purple": ("purple", "indigo"),
    "teal": ("teal",),
    "yellow": ("yellow", "amber"),
    "orange": ("orange", "amber"),
    "green": ("green",),
    "gray": ("slate",),
})
# 每張圖都會用到的核心色票；slate-mute（說明字）沒寫就由 slate 與 white 混出
REQUIRED = MappingProxyType({
    "ink": "標題與方塊標題的字色",
    "slate": "副標字色、gray 色族",
    "white": "畫布與方塊底色、混色基準",
})
PANEL, BORDER, LINE = 0.14, 0.36, 0.50
FILL = 0.5
TEXT_CONTRAST, TEXT_STEP = 4.5, 0.05
EDGE_SHARE = 0.5
MUTE_SHARE = 0.72  # 沒有 slate-mute 時：slate 72%＋white 28%


class BrandError(ValueError):
    """`_brand.yml` 讀不到或不合分層圖的約定；訊息寫出要補的色票或出錯的位置。"""


class Tone(NamedTuple):
    """一個色族的五個角色。"""

    fill: str
    panel: str
    border: str
    text: str
    line: str


@dataclass(frozen=True)
class Theme:
    """一份品牌換算出的繪圖用色與字型。"""

    path: Path
    fallback: bool
    ink: str
    subtle: str
    mute: str
    white: str
    edge: str
    tones: Mapping[str, Tone]
    swatches: Mapping[str, str]  # 色族 → 實際用到的色票名稱
    absent: Mapping[str, str]  # 品牌沒有的色族 → 要補的色票名稱
    body: str
    heading: str
    fonts: tuple[str, ...]

    def tone(self, family: str) -> Tone:
        return self.tones[family]


def derive(palette: Mapping[str, str], entry: str) -> Tone:
    base, white, ink = palette[entry], palette["white"], palette["ink"]
    panel = palette.get(f"{entry}-lite") or bc.mix_srgb(base, white, PANEL)
    start = palette.get(f"{entry}-text") or base
    text = bc.derive_text_color(start, panel, ink, min_contrast=TEXT_CONTRAST, step=TEXT_STEP)
    return Tone(
        bc.mix_srgb(panel, white, FILL),
        panel,
        bc.mix_srgb(base, white, BORDER),
        text,
        bc.mix_srgb(base, white, LINE),
    )


def css_stack(families: list[str], generic: str) -> str:
    named = [f"'{name}'" for name in families if name.lower() not in bc.GENERIC_FONTS]
    return ",".join([*named, generic])


def parse(data, path: Path, fallback: bool = False) -> Theme:
    if not isinstance(data, Mapping):
        raise BrandError("最上層要是對照表")
    color = data.get("color")
    raw = color.get("palette") if isinstance(color, Mapping) else None
    if not isinstance(raw, Mapping):
        raise BrandError("缺 color.palette：分層圖的顏色只從品牌的色票來")
    palette = {}
    for key, value in raw.items():
        try:
            palette[str(key)] = bc.normalize_hex(value)
        except ValueError:
            raise BrandError(f"color.palette.{key} 要是 #RRGGBB 色碼：{value!r}") from None
    if "slate-mute" not in palette and "slate" in palette and "white" in palette:
        palette["slate-mute"] = bc.mix_srgb(palette["slate"], palette["white"], MUTE_SHARE)
    if missing := [name for name in REQUIRED if name not in palette]:
        uses = "；".join(f"{name}（{REQUIRED[name]}）" for name in missing)
        raise BrandError(f"color.palette 缺分層圖要用的色票：{uses}")

    tones: dict[str, Tone] = {}
    swatches: dict[str, str] = {}
    absent: dict[str, str] = {}
    for family, candidates in FAMILIES.items():
        hit = next((c for c in candidates if c in palette), None)
        if hit is not None:
            tones[family], swatches[family] = derive(palette, hit), hit
        else:
            absent[family] = candidates[0]

    typography = data.get("typography")
    typography = typography if isinstance(typography, Mapping) else {}
    body = bc.parse_font_stack(typography.get("base"))
    heading = bc.parse_font_stack(typography.get("headings")) or body
    # monospace 不讀：圖裡沒有程式碼類的字
    named = [name for name in (*body, *heading) if name.lower() not in bc.GENERIC_FONTS]
    return Theme(
        path=path,
        fallback=fallback,
        ink=palette["ink"],
        subtle=palette["slate"],
        mute=palette["slate-mute"],
        white=palette["white"],
        edge=bc.mix_srgb(palette["ink"], palette["slate"], EDGE_SHARE),
        tones=MappingProxyType(tones),
        swatches=MappingProxyType(swatches),
        absent=MappingProxyType(absent),
        body=css_stack(body, "sans-serif"),
        heading=css_stack(heading, "sans-serif"),
        fonts=tuple(dict.fromkeys(named)),
    )


def load(path: Path, fallback: bool = False) -> Theme:
    path = path.resolve()
    try:
        data = specs.load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise BrandError(f"{path}：讀不到品牌檔：{e}") from None
    try:
        return parse(data, path, fallback)
    except BrandError as e:
        raise BrandError(f"{path}：{e}") from None


def discover(start: Path) -> Theme:
    """往上找專案品牌（見模組說明）；專案沒有就用技能附的備用品牌。"""
    found = bc.find_brand(start)
    return load(found) if found else load(FALLBACK, fallback=True)


COLOR_KEYS = ("color", "accent_color", "label_color")


def used(model, where: str = "") -> Iterator[tuple[str, str]]:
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


def clashes(theme: Theme, model) -> list[tuple[str, str, str]]:
    """相鄰兩層換算出同一組顏色就分不出層界：同一個色族，或品牌少了色票、兩個色族退到同一個色票。
    回傳（規則, 位置, 訊息）。"""
    out = []
    for i, (upper, lower) in enumerate(pairwise(model["bands"]), 2):
        a, b = upper["color"], lower["color"]
        if a in theme.absent or b in theme.absent or theme.tone(a) != theme.tone(b):
            continue
        if a == b:
            out.append(("layout", f"bands[{i}].color", f"和上一層同色族 {a}：相鄰層要不同色，換一個色族"))
            continue
        own = "、".join(f'{FAMILIES[f][0]}: "#RRGGBB"' for f in (a, b) if theme.swatches[f] != FAMILIES[f][0])
        message = (f"{b} 和上一層的 {a} 在品牌 {theme.path} 都換算成 {theme.swatches[b]}，相鄰兩層同色："
                   f"補上 {own}，或換一個色族")
        out.append(("brand", f"bands[{i}].color", message))
    return out
