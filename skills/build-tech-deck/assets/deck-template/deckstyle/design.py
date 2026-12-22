"""設計參數載入器：讀 `design.yml`、驗證完整，回傳不可變的 `Design`。

版面、字級（頁面框架的與各區塊的）、區塊高度上限、頁框幾何、轉場、頁尾與 lint 門檻只在 `design.yml` 定義一次；
本檔只負責讀進來並擋掉不合規格的值（缺鍵、未知鍵、型別、版面關係），錯誤訊息指出出錯的位置。顏色與字型不在這裡，
見 `brand.py`。鍵名用 YAML 慣用的 kebab-case（`slide-w`），載入時換成 dataclass 欄位的 snake_case。

字級寫成 `scale`（字級表）的階名（`sm`、`md`…），載入時換成 pt：整份簡報只用表上那幾階，相差零點幾 pt、
肉眼分不出層級的字級不會再冒出來。`type` 與 `blocks` 也接受數字，留給不跟字級表走的縮圖（如封面的架構縮影）。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields
from pathlib import Path
from types import MappingProxyType
from typing import Any, get_type_hints

from . import yamlio

DESIGN_PATH = Path(__file__).with_name("design.yml")
SCHEMA = 1
TRANSITIONS = ("fade", "none")


class DesignError(ValueError):
    """`design.yml` 不合規格；訊息帶出出錯的位置。"""


@dataclass(frozen=True)
class Geometry:
    radius_pt: float
    hair_pt: float
    normal_pt: float
    strong_pt: float
    cell_pt: float  # 表格儲存格框線


@dataclass(frozen=True)
class Layout:
    """版面（英吋）。"""

    slide_w: float
    slide_h: float
    left: float
    right: float
    top: float
    bottom: float
    footer_text: float
    note_h: float
    source_h: float
    lede_h: float
    gap: float
    side_w: float
    side_gap: float
    stack_gap: float

    def __post_init__(self) -> None:
        if not 0 <= self.left < self.right <= self.slide_w:
            raise DesignError("layout：須滿足 0 <= left < right <= slide-w")
        if not 0 <= self.top < self.bottom < self.footer_text < self.slide_h:
            raise DesignError("layout：須滿足 0 <= top < bottom < footer-text < slide-h")
        if self.side_w + self.side_gap >= self.right - self.left:
            raise DesignError("layout：side-w + side-gap 須小於內容寬")

    @property
    def width(self) -> float:
        """內容區寬度。"""
        return self.right - self.left


@dataclass(frozen=True)
class Frame:
    """頁框幾何（英吋與比例）：各種頁面的標題、標籤、副標與署名位置。"""

    ref_y: float
    legend_swatch_w: float
    legend_swatch_h: float
    legend_pad: float
    legend_gap: float
    title_y: float
    title_h: float
    lede_y: float
    cover_category_y: float
    cover_title_y: float
    cover_title_h: float
    cover_subtitle_y: float
    cover_subtitle_h: float
    cover_margin: float
    cover_split: float
    cover_subtitle_w: float
    meta_y: float
    meta_h: float
    divider_ref_y: float
    divider_title_y: float
    divider_title_h: float
    divider_sub_y: float
    divider_sub_h: float
    closing_title_y: float
    closing_title_h: float
    closing_sub_h: float


@dataclass(frozen=True)
class Type:
    """字級（pt）與單倍行高。"""

    cover_category: float
    cover_title: float
    cover_subtitle: float
    cover_author: float
    cover_meta: float
    divider_ref: float
    divider_title: float
    divider_sub: float
    closing_title: float
    slide_ref: float
    legend: float
    slide_title: float
    footer: float
    note: float
    source: float
    lede: float
    panel_title: float
    panel_body: float
    label: float
    kpi_value: float
    body: float
    body_min: float
    title_line: float
    title_tracking: float
    subtitle_line: float
    line_em: float  # PowerPoint 的單倍行高（em），不是字級


@dataclass(frozen=True)
class Limits:
    """區塊高度上限（英吋）。"""

    card_max_h: float
    row_max_h: float
    steps_max_h: float
    columns_max_h: float
    chart_max_h: float
    chart_min_row_h: float
    chart_min_plot_h: float
    side_max_frac: float
    flow_max_h: float
    caption_h: float


@dataclass(frozen=True)
class Diagram:
    """圖解的佈局與外形（英吋與比例）；各值的意義見 `design.yml` 的 `diagram`。"""

    col_gap: float
    col_gap_3: float
    col_gap_flow: float
    col_gap_min: float
    row_gap: float
    row_gap_2: float
    row_gap_min: float
    row_gap_line: float
    band_gap: float
    header_h: float
    zone_pad: float
    cell_gap: float
    pyramid_top: float
    tier_gap: float
    tier_max_h: float
    lane_label_w: float
    step_max_w: float
    step_max_h: float
    arrow_shaft: float
    arrow_head_h: float
    arrow_head_frac: float
    roof_slope: float
    shape_pad: float
    diamond_air: float
    pill_h: float
    pill_pad: float
    field_head_h: float
    field_pad: float
    field_gap: float
    field_line: float
    blocked_mark_d: float
    label_margin: float
    label_pad: float
    label_lift: float

    def __post_init__(self) -> None:
        for name in ("pyramid_top", "arrow_shaft", "arrow_head_frac"):
            if not 0 < getattr(self, name) < 1:
                raise DesignError(f"diagram：{name.replace('_', '-')} 是比例，須在 (0, 1)：{getattr(self, name)!r}")


#: 邊的種類：一般、確定、候選、攔截（帶 ✕）；`design.yml` 的 `edges` 每種各給一個樣式
EDGE_KINDS = ("forward", "green", "dashed", "blocked")
#: 連線可用的顏色角色：墨色、深灰、輔助灰與語義色
EDGE_TONES = ("ink", "gray", "muted", "blue", "indigo", "green", "amber", "red")


@dataclass(frozen=True)
class EdgeStyle:
    tone: str
    dash: bool

    def __post_init__(self) -> None:
        if self.tone not in EDGE_TONES:
            raise DesignError(f"edges：tone 須為 {'、'.join(EDGE_TONES)}：{self.tone!r}")


@dataclass(frozen=True)
class Page:
    transition: str
    footer: bool

    def __post_init__(self) -> None:
        if self.transition not in TRANSITIONS:
            raise DesignError(f"page：transition 須為 {' 或 '.join(TRANSITIONS)}：{self.transition!r}")


@dataclass(frozen=True)
class Lint:
    safety: float
    orphan_chars: float
    bold_extra: float
    single_line: float  # 不折行的單行框：字寬超過框寬的這個比例就報單行過長
    box_pad: float  # 圓角方框裡的字離左右框線的最小距離（英吋）
    legend_min_delta: float  # 圖例的兩種方框，框線與底色的色差合計低於它就分不出來

    def __post_init__(self) -> None:
        if not 0 < self.safety <= 1:
            raise DesignError(f"lint：safety 須在 (0, 1]：{self.safety!r}")
        if not 0 < self.single_line <= 1:
            raise DesignError(f"lint：single-line 須在 (0, 1]：{self.single_line!r}")


#: 一個字級：一個數，或依欄數、節點數分階的一串數（第一階給項目最少的）
Size = float | tuple[float, ...]


@dataclass(frozen=True)
class Design:
    geometry: Geometry
    layout: Layout
    frame: Frame
    type: Type
    limits: Limits
    diagram: Diagram
    edges: Mapping[str, EdgeStyle]  # 邊的 kind → 顏色角色與虛實
    page: Page
    lint: Lint
    blocks: Mapping[str, Mapping[str, Size]]  # 區塊（kebab-case 名稱）→ 局部字級名稱（snake_case）→ pt
    scale: Mapping[str, float] = MappingProxyType({})  # 字級表：階名 → pt

    def size(self, block: str, name: str, tier: int = 0) -> float:
        """區塊的局部字級（pt）；分階的取第 `tier` 階。"""
        value = self.blocks[block][name]
        return value[tier] if isinstance(value, tuple) else value


def _pt(raw: Any, scale: Mapping[str, float]) -> float | None:
    """一個字級：字級表的階名換成 pt，正數照用；其餘回傳 None。"""
    if isinstance(raw, str):
        return scale.get(raw)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw <= 0:
        return None
    return float(raw)


def _build(cls: type, table: Any, where: str, scale: Mapping[str, float] | None = None) -> Any:
    """把一張 YAML 表轉成 frozen dataclass：缺鍵、未知鍵與型別不符都報錯，並指出 where。

    給了 `scale` 的表（`type`），數值欄也可寫字級表的階名。
    """
    if not isinstance(table, Mapping):
        raise DesignError(f"缺少 {where} 表")
    table = {str(k).replace("-", "_"): v for k, v in table.items()}
    wanted, names = get_type_hints(cls), {f.name for f in fields(cls)}
    missing, unknown = names - table.keys(), table.keys() - names
    if missing or unknown:
        parts = ([f"缺 {', '.join(sorted(missing))}"] if missing else []) + (
            [f"未知 {', '.join(sorted(unknown))}"] if unknown else []
        )
        raise DesignError(f"{where}：{'；'.join(parts)}")
    values: dict[str, Any] = {}
    for name in names:
        raw, typ = table[name], wanted[name]
        if typ is float:
            value = _pt(raw, scale or {})
            if value is None:
                hint = f"或字級表的階名（{', '.join(scale)}）" if scale else ""
                raise DesignError(f"{where} {name} 須為正數{hint}：{raw!r}")
            values[name] = value
        elif typ is bool:
            if not isinstance(raw, bool):
                raise DesignError(f"{where} {name} 須為 true 或 false：{raw!r}")
            values[name] = raw
        else:
            if not isinstance(raw, str) or not raw:
                raise DesignError(f"{where} {name} 須為非空字串：{raw!r}")
            values[name] = raw
    return cls(**values)


def _scale(table: Any) -> Mapping[str, float]:
    """`scale` 區段：階名 → pt，由小到大。"""
    if not isinstance(table, Mapping) or not table:
        raise DesignError("缺少 scale 表（字級表：階名 → pt）")
    raw = {str(k): _pt(v, {}) for k, v in table.items()}
    out = {k: v for k, v in raw.items() if v is not None}
    if bad := raw.keys() - out.keys():
        raise DesignError(f"scale {', '.join(sorted(bad))} 須為正數")
    values = list(out.values())
    if values != sorted(set(values)):
        raise DesignError("scale：各階須由小到大、不重複")
    return MappingProxyType(out)


def _sizes(table: Any, scale: Mapping[str, float]) -> Mapping[str, Mapping[str, Size]]:
    """`blocks` 區段：每個區塊一張表，值是字級（階名或正數）或非空的字級清單。"""
    if not isinstance(table, Mapping):
        raise DesignError("缺少 blocks 表")
    out: dict[str, Mapping[str, Size]] = {}
    for block, sizes in table.items():
        if not isinstance(sizes, Mapping):
            raise DesignError(f"blocks {block}：須為對應表（字級名稱 → pt）")
        entry: dict[str, Size] = {}
        for name, raw in sizes.items():
            values = [_pt(v, scale) for v in (raw if isinstance(raw, list) else [raw])]
            if not values or None in values:
                raise DesignError(
                    f"blocks {block}.{name} 須為字級表的階名（{', '.join(scale)}）、正數或它們的清單：{raw!r}"
                )
            pts = [v for v in values if v is not None]
            entry[str(name).replace("-", "_")] = tuple(pts) if isinstance(raw, list) else pts[0]
        out[str(block)] = MappingProxyType(entry)
    return MappingProxyType(out)


def _edges(table: Any) -> Mapping[str, EdgeStyle]:
    """`edges` 區段：每種邊各一個樣式，不多不少。"""
    if not isinstance(table, Mapping) or set(table) != set(EDGE_KINDS):
        raise DesignError(f"edges 須剛好有 {'、'.join(EDGE_KINDS)} 四種")
    return MappingProxyType({kind: _build(EdgeStyle, table[kind], f"edges {kind}") for kind in EDGE_KINDS})


def parse(data: Any) -> Design:
    """驗證已解析的 YAML 並建出 `Design`；任何不合規格都丟 `DesignError`。"""
    if not isinstance(data, Mapping):
        raise DesignError("最上層須為對應表")
    if data.get("schema") != SCHEMA:
        raise DesignError(f"schema 須為 {SCHEMA}：{data.get('schema')!r}")
    sections = {"geometry", "layout", "frame", "scale", "type", "limits", "diagram", "edges", "page", "lint", "blocks"}
    if unknown := set(data) - sections - {"schema"}:
        raise DesignError(f"未知的區段 {', '.join(sorted(map(str, unknown)))}")
    scale = _scale(data.get("scale"))
    design = Design(
        geometry=_build(Geometry, data.get("geometry"), "geometry"),
        layout=_build(Layout, data.get("layout"), "layout"),
        frame=_build(Frame, data.get("frame"), "frame"),
        type=_build(Type, data.get("type"), "type", scale),
        limits=_build(Limits, data.get("limits"), "limits"),
        diagram=_build(Diagram, data.get("diagram"), "diagram"),
        edges=_edges(data.get("edges")),
        page=_build(Page, data.get("page"), "page"),
        lint=_build(Lint, data.get("lint"), "lint"),
        blocks=_sizes(data.get("blocks"), scale),
        scale=scale,
    )
    fr = design.frame
    if not (fr.ref_y < fr.title_y and fr.title_y + fr.title_h < design.layout.top):
        raise DesignError("frame：須滿足 ref-y < title-y，且 title-y + title-h < layout 的 top")
    if not fr.title_y < fr.lede_y < design.layout.top + design.layout.lede_h:
        raise DesignError("frame：須滿足 title-y < lede-y < layout 的 top + lede-h（資料列在標題之下、內容之上）")
    return design


def load(path: Path = DESIGN_PATH) -> Design:
    """讀 `design.yml` 並驗證。"""
    return parse(yamlio.load(path))
