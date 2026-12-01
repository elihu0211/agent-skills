"""品牌：從專案的 `_brand.yml`（Quarto 的 brand.yml）取色票與字型，換算成分層圖的色族與 CSS 字型組。

搜尋規則同 Quarto（共用 `_brand_common.py`）：從規格所在目錄往上找第一份 `_brand.yml`／`_brand.yaml`
（或 `_brand/` 下），上到專案根（含 .git 的目錄）為止。找不到就用技能附的 `../assets/_brand.yml`。
色族同時支援完整 8 色與極簡品牌對照（`purple→indigo`、`orange/yellow→amber`、`slate-mute` 可推導）。
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

import _brand_common as bc
import yaml


# YAML 1.2 loader：避免 `no` / `on` / `off` 節點 ID 或鍵在 PyYAML 1.1 下被轉成 bool
class _Yaml12Loader(yaml.SafeLoader):
    pass


for _ch, _mappings in list(_Yaml12Loader.yaml_implicit_resolvers.items()):
    _Yaml12Loader.yaml_implicit_resolvers[_ch] = [
        (tag, regexp) for tag, regexp in _mappings if tag != "tag:yaml.org,2002:bool"
    ]
_Yaml12Loader.add_implicit_resolver(
    "tag:yaml.org,2002:bool",
    re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
    list("tTfF"),
)


def yaml12_load(text: str):
    return yaml.load(text, Loader=_Yaml12Loader)


FALLBACK = Path(__file__).resolve().parent.parent / "assets" / "_brand.yml"
# 規格裡的色族名稱 → 品牌色票候選清單（依序取值，支援跨技能共用同一份 _brand.yml）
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
# 每張圖都會用到的核心色票（slate-mute 若未填可由 slate 與 white 混出）
REQUIRED = MappingProxyType({
    "ink": "標題與方塊標題的字色",
    "slate": "副標字色、gray 色族",
    "white": "畫布與方塊底色、混色基準",
})
PANEL, BORDER, LINE = 0.14, 0.36, 0.50
FILL = 0.5
TEXT_CONTRAST, TEXT_STEP = 4.5, 0.05
EDGE_SHARE = 0.5
_HEX = re.compile(r"^#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$")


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
    absent: Mapping[str, str]
    body: str
    heading: str
    mono: str
    fonts: tuple[str, ...]

    def tone(self, family: str) -> Tone:
        return self.tones[family]


def _hex(value, where: str) -> str:
    try:
        return bc.normalize_hex(value, where)
    except ValueError:
        raise BrandError(f"{where} 要是 #RRGGBB 色碼：{value!r}") from None


def mix(color: str, other: str, share: float) -> str:
    return bc.mix_srgb(color, other, share)


def contrast(a: str, b: float | str) -> float:
    return bc.contrast_ratio(a, str(b))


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


def _families(value) -> list[str]:
    return bc.parse_font_stack(value)


def css_stack(families: list[str], generic: str) -> str:
    named = [f"'{name}'" for name in families if name.lower() not in bc.GENERIC_FONTS]
    return ",".join([*named, generic])


def find(start: Path) -> Path | None:
    """從 start 往上找第一份 `_brand.yml`／`_brand.yaml`（含 `_brand/`），到專案根為止。"""
    return bc.find_brand(start)


def parse(data, path: Path, fallback: bool = False) -> Theme:
    if not isinstance(data, Mapping):
        raise BrandError("最上層要是對照表")
    color = data.get("color")
    raw = color.get("palette") if isinstance(color, Mapping) else None
    if not isinstance(raw, Mapping):
        raise BrandError("缺 color.palette：分層圖的顏色只從品牌的色票來")
    palette = {str(k): _hex(v, f"color.palette.{k}") for k, v in raw.items()}
    if "slate-mute" not in palette and "slate" in palette and "white" in palette:
        palette["slate-mute"] = bc.mix_srgb(palette["slate"], palette["white"], 0.72)
    if missing := [name for name in REQUIRED if name not in palette]:
        uses = "；".join(f"{name}（{REQUIRED[name]}）" for name in missing)
        raise BrandError(f"color.palette 缺分層圖要用的色票：{uses}")

    tones: dict[str, Tone] = {}
    absent: dict[str, str] = {}
    for family, candidates in FAMILIES.items():
        hit = next((c for c in candidates if c in palette), None)
        if hit is not None:
            tones[family] = derive(palette, hit)
        else:
            absent[family] = candidates[0]

    typography = data.get("typography")
    typography = typography if isinstance(typography, Mapping) else {}
    body = _families(typography.get("base"))
    heading = _families(typography.get("headings")) or body
    mono = _families(typography.get("monospace"))
    named = [name for name in (*body, *heading, *mono) if name.lower() not in bc.GENERIC_FONTS]
    return Theme(
        path=path,
        fallback=fallback,
        ink=palette["ink"],
        subtle=palette["slate"],
        mute=palette["slate-mute"],
        white=palette["white"],
        edge=bc.mix_srgb(palette["ink"], palette["slate"], EDGE_SHARE),
        tones=MappingProxyType(tones),
        absent=MappingProxyType(absent),
        body=css_stack(body, "sans-serif"),
        heading=css_stack(heading, "sans-serif"),
        mono=css_stack(mono, "monospace"),
        fonts=tuple(dict.fromkeys(named)),
    )


def load(path: Path, fallback: bool = False) -> Theme:
    path = path.resolve()
    try:
        data = yaml12_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise BrandError(f"{path}：讀不到品牌檔：{e}") from None
    try:
        return parse(data, path, fallback)
    except BrandError as e:
        raise BrandError(f"{path}：{e}") from None


def discover(start: Path) -> Theme:
    """依 Quarto 的搜尋規則找專案品牌；專案沒有就用技能附的備用品牌。"""
    found = find(start)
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
