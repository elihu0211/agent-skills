"""品牌：讀 Quarto 官方的 `_brand.yml`（brand.yml 規格），簡報的顏色與字型只從這裡來。

`_brand.yml` 是品牌的唯一真值：Quarto 文件（HTML、Typst、reveal.js）與簡報讀同一份，不再各維護一套。
找法和 Quarto 不同：Quarto 只認專案根（`_quarto.yml` 旁）的品牌檔或 `brand:` 指定的路徑；這裡從簡報目錄往上取最近的
一份（`_brand.yml`、`_brand.yaml` 或 `_brand/` 下的同名檔），到含 `.git` 的目錄為止（`_brand_common.find_brand`）。
專案只在根目錄放一份時，兩者找到的是同一份。

色票只有 `CORE_PALETTE` 七個必填，缺了載入時就擋；其餘由它們混色推導，寫了就用寫的（`_derive_missing_palette`）：
`paper`、`slate-lite`、`slate-mute`、`slate-rule`、`slate-wash` 由 `slate` 與 `white` 混出（`slate-mute` 在 `slate-lite`
上對比不足 4.5 時再往 `ink` 加深），`slate-dim` 由 `slate-rule` 往 `slate` 加深到對 `paper` 有 `DIM_CONTRAST`；
五個語義色族的 `-lite` 是本色與 `white` 混色、`-text` 是在 `-lite` 上對比不足 4.5 時往 `ink` 加深的字色。沒寫 `amber` 時依序借用
`orange`、`yellow`。語義色（`foreground`、`primary`…）可寫色票名稱或 `#RRGGBB`，沒寫的取 `_COLOR_DEFAULTS`。

字型分三個角色，都照 CSS 的 font-family 寫「英數字型, 中文字型」：`typography.headings` 是標題（佈景主題的
major 字型，沒寫就同 base）、`typography.base` 是內文（minor 字型）、`typography.monospace` 是封面架構縮影的
等寬小字（沒寫就用內文的英數字型）。`typography.fonts` 宣告的家族一併記下，`deckstyle doctor` 逐一檢查有沒有裝。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from . import _brand_common, yamlio

# 必填的基準色；其餘色階由它們推導（見模組說明）
CORE_PALETTE = ("ink", "white", "slate", "blue", "green", "amber", "rose")
# 五個語義色族：各自推導 `-lite` 淡底與 `-text` 字色
_FAMILIES = ("blue", "indigo", "green", "amber", "rose")
# 淡化資料（slate-dim）對投影片底色的最低對比：投影時看得見，亮度又和強調色拉得開。不取 3:1：那樣的灰與綠、紅等
# 強調色亮度相近（約 1.1–1.4:1），強調就不跳；淡化的長條都有數值標籤，資訊不只靠長條的顏色（WCAG 1.4.11）
DIM_CONTRAST = 2.0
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
    """一個字型角色：照 CSS 的 font-family 寫「英數字型, 中文字型」，PPTX 的 latin 取第一個、ea 取第二個，只寫一個就共用，
    之後的不用（`_brand_common.split_latin_cjk`，與 PDF 文件的字型欄位同一條規則）。

    brand.yml 也允許寫成 `{family: ..., weight: ...}`；沒有 family（例如只設顏色）就當沒寫。
    """
    latin, ea = _brand_common.split_latin_cjk(_brand_common.parse_font_stack(value))
    return Typeface(latin, ea) if latin else None


def _derive_missing_palette(palette: dict[str, str]) -> dict[str, str]:
    """補齊引擎讀的色階：寫了的保留，沒寫的由基準色混色推導；缺基準色就丟 `BrandError`。"""
    out = dict(palette)
    if "amber" not in out:
        for alt in ("orange", "yellow"):
            if alt in out:
                out["amber"] = out[alt]
                break
    missing = [n for n in CORE_PALETTE if n not in out]
    if missing:
        raise BrandError(f"color.palette 缺引擎必要的色票：{', '.join(missing)}")

    # indigo（認證／安全）不在七個基準色之內：沒寫時依序借用 purple、blue——與 build-quarto-docs
    # 的 tikz-styles.tex 同一套退用順序（該技能缺 indigo 退用 purple），blue 是本引擎才有的最終備援，
    # 確保只寫七色的極簡跨技能 _brand.yml 仍可用（見 test_minimal_brand_derives_lite_text_and_semantic_colors）。
    if "indigo" not in out:
        for alt in ("purple", "blue"):
            if alt in out:
                out["indigo"] = out[alt]
                break

    white = f"#{out['white']}"
    ink = f"#{out['ink']}"
    slate = f"#{out['slate']}"
    paper = "#" + out.setdefault("paper", _brand_common.mix_srgb(white, slate, 0.97)[1:])
    lite = "#" + out.setdefault("slate-lite", _brand_common.mix_srgb(slate, white, 0.14)[1:])
    # 頁尾與輔助小字：72% 混出後，在最深的淺底（slate-lite）上對比不到 4.5 就往 ink 加深
    mute = _brand_common.mix_srgb(slate, white, 0.72)
    out.setdefault("slate-mute", _brand_common.derive_text_color(mute, lite, ink)[1:])
    rule = "#" + out.setdefault("slate-rule", _brand_common.mix_srgb(slate, white, 0.30)[1:])
    out.setdefault("slate-wash", _brand_common.mix_srgb(slate, white, 0.06)[1:])
    # 圖表裡沒被強調的資料：從細線色往 slate 加深到在投影片底色上看得見（DIM_CONTRAST）
    out.setdefault("slate-dim", _brand_common.derive_text_color(rule, paper, slate, min_contrast=DIM_CONTRAST)[1:])
    for fam in _FAMILIES:
        base = f"#{out[fam]}"
        lite = out.setdefault(f"{fam}-lite", _brand_common.mix_srgb(base, white, 0.14)[1:])
        out.setdefault(f"{fam}-text", _brand_common.derive_text_color(base, f"#{lite}", ink)[1:])
    return out


def contrast_issues(brand: Brand) -> list[str]:
    """引擎畫出的配色組合中對比不足的（WCAG 2.2 相對亮度）：文字 4.5:1，淡化資料 `DIM_CONTRAST`。

    推導出的色階都達標；寫死在 `_brand.yml` 的值才可能低於門檻，`deckstyle theme` 列出來。
    """
    pairs = [
        ("ink", "paper", 4.5, "內文"),
        ("slate", "paper", 4.5, "資料來源"),
        ("slate-mute", "paper", 4.5, "頁尾"),
        ("slate-mute", "slate-lite", 4.5, "灰底上的輔助字"),
        ("slate-dim", "paper", DIM_CONTRAST, "淡化的長條"),
    ]
    for fam in _FAMILIES:
        pairs += [
            (f"{fam}-text", f"{fam}-lite", 4.5, f"{fam} 淡底上的字"),
            ("white", f"{fam}-text", 4.5, f"{fam} 徽章的白字"),
        ]
    out = []
    for fg, bg, need, role in pairs:
        ratio = _brand_common.contrast_ratio(f"#{brand.hex(fg)}", f"#{brand.hex(bg)}")
        if ratio < need:
            out.append(f"{fg} 在 {bg} 上只有 {ratio:.2f}:1（{role}需要 {need:g}:1）")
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
    """從 `start` 往上找最近的品牌檔並載入；找不到就丟 `BrandError`，說明該放哪。"""
    path = find(start)
    if path is None:
        raise BrandError(
            f"{start} 往上找不到 _brand.yml：在專案根放一份 Quarto 的 brand.yml（色票、語義色、typography）"
        )
    return load(path)
