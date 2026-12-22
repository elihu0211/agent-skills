"""簡報主題：把品牌（`_brand.yml`）與設計參數（`design.yml`）組成不可變的 `Theme`，繪圖函式都以它為第一個參數。

沒有模組層級的全域狀態：品牌由簡報目錄往上搜尋，不同目錄的簡報可以用不同品牌，測試也不必改全域設定。

版面原則：紙感底色（色票 `paper`）、細線、墨色主文字；顏色只表示語義，與 build-quarto-docs 的
`tikz-styles.tex` 同一套對齊，同一個系統在文件與簡報裡用同一個顏色——
藍＝系統元件／主流程、靛＝認證／安全、綠＝成功／內部、琥珀＝外部／公開、紅＝錯誤／警示、灰藍＝中性。
規格的語義 `kind` 對到品牌的色族：`blue`、`indigo`、`green`、`amber` 同名，`red` 對到色族 `rose`；
每個色族取本色（線與填滿）、`-text`（白底小字）與 `-lite`（淡底）三階，名稱對照只在 `_PALETTE_FAMILY`。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from pptx.dml.color import RGBColor

from . import brand as brand_mod
from . import design as design_mod
from .brand import Brand, Typeface
from .config import DEFAULT_LANG
from .design import (
    Box,
    ChartStyle,
    CoverFigure,
    Design,
    Diagram,
    Flowchart,
    FormulaStyle,
    Frame,
    Gaps,
    Layout,
    Limits,
    Lint,
    Page,
    PlotStyle,
    ShotStyle,
    TableStyle,
    Type,
)
from .spec import SEMANTIC

# 語義 kind 與色票色族不同名的：kind 的 `red` 取色族 `rose`（品牌語義色 `danger` 預設也指向它）
_PALETTE_FAMILY = {"red": "rose"}


@dataclass(frozen=True)
class Tone:
    """一個語義色：line 用於線與填滿，text 是白底小字用的深色，tint 是淡底。"""

    line: RGBColor
    text: RGBColor
    tint: RGBColor


@dataclass(frozen=True)
class Card:
    fill: RGBColor
    line: RGBColor
    ink: RGBColor  # 內文
    head: RGBColor  # 標題
    weight: float  # 框線寬（pt）
    dash: bool = False  # 框線是否虛線（分層圖的示意層）


@dataclass(frozen=True)
class Theme:
    brand: Brand
    design: Design
    lang: str
    # 墨色與中性
    ink: RGBColor  # 標題、主要內文、表格的頭尾粗線
    gray: RGBColor  # 次要文字、說明
    muted: RGBColor  # 頁尾、一般連線
    rule: RGBColor  # 細分隔線
    dim: RGBColor  # 圖表裡沒被強調的資料（淡化的長條）
    white: RGBColor
    row_alt: RGBColor  # 泳道的交錯列底
    gray_fill: RGBColor  # 中性卡片底
    tones: Mapping[str, Tone]
    cards: Mapping[str, Card]
    series_cycle: tuple[RGBColor, ...]  # 圖表系列的循環色

    # ---- 取自設計參數與品牌的別名 ----
    @property
    def font_headings(self) -> Typeface:
        """標題字型：佈景主題的 major 字型，標題 placeholder 以 `+mj-*` 引用。"""
        return self.brand.headings

    @property
    def font_base(self) -> Typeface:
        """內文字型：佈景主題的 minor 字型，其餘文字以 `+mn-*` 引用或直接繼承。"""
        return self.brand.base

    @property
    def font_mono(self) -> str:
        return self.brand.monospace

    @property
    def layout(self) -> Layout:
        return self.design.layout

    @property
    def frame(self) -> Frame:
        return self.design.frame

    @property
    def type(self) -> Type:
        return self.design.type

    @property
    def limits(self) -> Limits:
        return self.design.limits

    @property
    def diagram(self) -> Diagram:
        return self.design.diagram

    @property
    def gaps(self) -> Gaps:
        return self.design.gaps

    @property
    def box(self) -> Box:
        return self.design.box

    @property
    def table(self) -> TableStyle:
        return self.design.table

    @property
    def formula(self) -> FormulaStyle:
        return self.design.formula

    @property
    def shots(self) -> ShotStyle:
        return self.design.shots

    @property
    def flowchart(self) -> Flowchart:
        return self.design.flowchart

    @property
    def cover(self) -> CoverFigure:
        return self.design.cover

    @property
    def plot(self) -> PlotStyle:
        return self.design.plot

    @property
    def chart(self) -> ChartStyle:
        return self.design.chart

    def edge_tone(self, tone: str) -> RGBColor:
        """連線的顏色角色（`design.yml` 的 `edges`）→ 品牌色。"""
        return {"ink": self.ink, "gray": self.gray, "muted": self.muted}.get(tone) or self.tones[tone].line

    @property
    def page(self) -> Page:
        return self.design.page

    @property
    def lint(self) -> Lint:
        return self.design.lint

    def size(self, block: str, name: str, tier: int = 0) -> float:
        """區塊的局部字級（pt，`design.yml` 的 `blocks`）；分階的取第 `tier` 階。"""
        return self.design.size(block, name, tier)

    @property
    def radius_pt(self) -> float:
        return self.design.geometry.radius_pt

    @property
    def line_hair(self) -> float:
        return self.design.geometry.hair_pt

    @property
    def line_normal(self) -> float:
        return self.design.geometry.normal_pt

    @property
    def line_strong(self) -> float:
        return self.design.geometry.strong_pt

    @property
    def accent(self) -> RGBColor:
        """簡報的主色（步驟的頂線與序號）：取「系統元件／主流程」的藍。"""
        return self.tones["blue"].line

    @property
    def accent_text(self) -> RGBColor:
        return self.tones["blue"].text

    # ---- 建構 ----
    @classmethod
    def build(cls, brand: Brand, design: Design | None = None, lang: str = DEFAULT_LANG) -> Theme:
        design = design or design_mod.load()

        def c(name: str) -> RGBColor:
            return RGBColor.from_string(brand.hex(name))

        ink, white, gray = c("ink"), c("white"), c("slate")
        rule, gray_fill = c("slate-rule"), c("slate-lite")
        family = {kind: _PALETTE_FAMILY.get(kind, kind) for kind in SEMANTIC}
        tones = {k: Tone(c(f), c(f"{f}-text"), c(f"{f}-lite")) for k, f in family.items()}
        weight = design.geometry
        cards = {
            "gray": Card(gray_fill, rule, ink, ink, weight.hair_pt),  # 中性：細灰邊，在暖白紙底上才看得出框
            "white": Card(white, rule, ink, ink, weight.normal_pt),
            "dark": Card(white, ink, ink, ink, weight.strong_pt),
            "solid_dark": Card(ink, ink, rule, white, weight.strong_pt),
        }
        for kind, tone in tones.items():  # blue＝system、indigo＝auth、green＝success、amber＝external、red＝error
            # 標題一律墨色，語義只由框線（與淡底）表示；框線比連線細，視線先落在字與流向
            cards[kind] = Card(white, tone.line, ink, ink, weight.normal_pt)
            cards[f"{kind}_fill"] = Card(tone.tint, tone.line, ink, ink, weight.normal_pt)
        muted = c("slate-mute")
        return cls(
            brand=brand,
            design=design,
            lang=lang,
            ink=ink,
            gray=gray,
            muted=muted,
            rule=rule,
            dim=c("slate-dim"),
            white=white,
            row_alt=c("slate-wash"),
            gray_fill=gray_fill,
            tones=MappingProxyType(tones),
            cards=MappingProxyType(cards),
            series_cycle=(tones["blue"].line, tones["green"].line, tones["amber"].line, tones["red"].line, muted),
        )

    @classmethod
    def load(cls, start: Path | None = None, lang: str = DEFAULT_LANG) -> Theme:
        """從 `start`（預設目前目錄）往上找 `_brand.yml`，配上套件內的 `design.yml`。"""
        return cls.build(brand_mod.discover(start or Path.cwd()), lang=lang)
