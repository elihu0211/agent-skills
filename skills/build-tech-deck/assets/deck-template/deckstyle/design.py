"""設計參數載入器：讀 `design.yml`、驗證完整，回傳不可變的 `Design`。

版面、字級（頁面框架的與各區塊的）、區塊高度上限、頁框幾何、轉場、頁尾與 lint 門檻只在 `design.yml` 定義一次；
本檔只負責讀進來並擋掉不合規格的值（缺鍵、未知鍵、型別、版面關係），錯誤訊息指出出錯的位置。顏色與字型不在這裡，
見 `brand.py`。鍵名用 YAML 慣用的 kebab-case（`slide-w`），載入時換成 dataclass 欄位的 snake_case。

字級寫成 `scale`（字級表）的階名（`sm`、`md`…），載入時換成 pt：整份簡報只用表上那幾階，相差零點幾 pt、
肉眼分不出層級的字級不會再冒出來。`type` 與 `blocks` 也接受數字，留給不跟字級表走的縮圖（如封面的架構縮影）。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, get_type_hints

from . import yamlio

DESIGN_PATH = Path(__file__).with_name("design.yml")
SCHEMA = 1
TRANSITIONS = ("fade", "none")


class DesignError(ValueError):
    """`design.yml` 不合規格；訊息帶出出錯的位置。"""


def _key(name: str) -> str:
    """欄位名 → `design.yml` 裡的鍵名。"""
    return name.replace("_", "-")


def _check_fractions(where: str, section: Any, *names: str) -> None:
    """`-frac` 結尾的欄位與另外點名的 `names` 是比例，須在 (0, 1)。"""
    for name in (*names, *(f.name for f in fields(section) if f.name.endswith("_frac"))):
        if not 0 < getattr(section, name) < 1:
            raise DesignError(f"{where}：{_key(name)} 是比例，須在 (0, 1)：{getattr(section, name)!r}")


def _check_order(where: str, section: Any, low: str, high: str) -> None:
    """成對的下限與上限（或擠的時候與平常的值）：下限不可大於上限。"""
    lo, hi = getattr(section, low), getattr(section, high)
    if lo > hi:
        raise DesignError(f"{where}：{_key(low)}（{lo:g}）須不大於 {_key(high)}（{hi:g}）")


@dataclass(frozen=True)
class Geometry:
    radius_pt: float
    hair_pt: float
    normal_pt: float
    strong_pt: float
    cell_pt: float  # 表格儲存格框線
    accent_pt: float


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
    """字級（pt）、行高與行距的倍數、段距。"""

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
    line_spacing: float
    title_spacing: float
    en_spacing: float
    body_spacing: float
    para_gap: float
    line_em: float  # PowerPoint 的單倍行高（em），不是字級


@dataclass(frozen=True)
class Gaps:
    """並排或疊放的項目之間的距離（英吋）；各值的意義見 `design.yml` 的 `gaps`。"""

    cards: float
    columns: float
    steps: float
    kpi: float
    panels: float
    terms: float
    shots: float
    bench: float
    tracks: float
    phases: float
    thesis: float
    layers: float
    flow: float
    flow_label: float
    flow_label_tight: float
    notes: float
    notes_min: float

    def __post_init__(self) -> None:
        _check_order("gaps", self, "notes_min", "notes")


@dataclass(frozen=True)
class Box:
    """方框、註記與徽章的內距與留白（英吋）；各值的意義見 `design.yml` 的 `box`。"""

    pad_x: float
    pad_y: float
    node_pad_x: float
    node_pad_y: float
    air: float
    air_min: float
    badge_d: float
    badge_clear: float
    tag_pad: float
    tag_gap: float
    note_rule: float
    side_pad: float
    side_min: float
    panel_pad: float
    hatch: float

    def __post_init__(self) -> None:
        _check_order("box", self, "air_min", "air")


@dataclass(frozen=True)
class TableStyle:
    """表格的內距與線寬；各值的意義見 `design.yml` 的 `table`。"""

    cell_pad_x: float
    cell_pad_y: float
    head_extra: float
    big_row_h: float
    rule_pt: float


@dataclass(frozen=True)
class FormulaStyle:
    """算式面板的內距與段距（英吋）；各值的意義見 `design.yml` 的 `formula`。"""

    pad_x: float
    pad_y: float
    pad_y_min: float
    title_gap: float
    plug_gap: float
    terms_gap: float

    def __post_init__(self) -> None:
        _check_order("formula", self, "pad_y_min", "pad_y")


@dataclass(frozen=True)
class ShotStyle:
    """截圖圖說的高與間距（英吋）；各值的意義見 `design.yml` 的 `shots`。"""

    caption_gap: float
    caption_h: float
    caption_h_dense: float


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
    step_gap_x: float
    step_gap_y: float
    step_pad_x: float
    frame_pad_x: float
    band_label_gap: float
    node_pad_y: float
    air_tight: float
    arrow_shaft: float
    arrow_head_h: float
    arrow_head_frac: float
    roof_slope: float
    shape_pad: float
    diamond_air: float
    pill_h: float
    pill_pad: float
    badge_inset: float
    badge_row_gap: float
    field_head_h: float
    field_pad: float
    field_gap: float
    field_line: float
    blocked_mark_d: float
    edge_inset: float
    stub: float
    arrow_room: float
    route_label_gap: float
    label_margin: float
    label_pad: float
    label_lift: float

    def __post_init__(self) -> None:
        _check_fractions("diagram", self, "pyramid_top", "arrow_shaft")


@dataclass(frozen=True)
class Flowchart:
    """流程圖的節點與走線（英吋）；各值的意義見 `design.yml` 的 `flowchart`。"""

    node: float
    virtual: float
    rank: float
    track: float
    lane: float
    stub: float
    inset: float
    label_gap: float
    group_pad: float
    group_title: float
    air: float
    min_w: float
    connector_d: float


@dataclass(frozen=True)
class CoverFigure:
    """封面架構縮影的排版（英吋與 em）；各值的意義見 `design.yml` 的 `cover`。"""

    edge: float
    pad: float
    gap: float
    gap_min: float
    head_h: float
    body_h: float
    sub_line_h: float
    row_h: float
    boundary_h: float
    focus_title_h: float
    item_h: float
    item_gap: float
    stack_h: float
    stack_sub_h: float
    stack_gap: float
    item_pad: float
    map_arrow: float
    map_head_h: float
    map_row_h: float
    map_row_sub_h: float
    map_gap: float
    map_gap_min: float
    caption_h: float
    caption_clear: float
    tracking: float
    caption_tracking: float

    def __post_init__(self) -> None:
        _check_order("cover", self, "gap_min", "gap")
        _check_order("cover", self, "map_gap_min", "map_gap")


@dataclass(frozen=True)
class PlotStyle:
    """用形狀畫的統計圖的留白、粗細與列高（英吋、pt 與比例）；各值的意義見 `design.yml` 的 `plot`。"""

    pad: float
    gap_x: float
    title_h: float
    tick_gap: float
    line_pt: float
    line_dash_pt: float
    ref_pt: float
    line_dot_d: float
    point_d: float
    scatter_d: float
    scatter_gap: float
    line_max_ratio: float
    row_min_h: float
    row_max_h: float
    whisker_pt: float
    whisker_focus_pt: float
    whisker_muted_pt: float
    whisker_cap: float
    estimate_d: float
    estimate_focus_d: float
    estimate_muted_d: float
    range_frac: float
    actual_frac: float
    target_frac: float
    target_pt: float
    box_max_w: float
    box_frac: float
    outlier_d: float
    bar_gap: float
    cell_min_h: float
    cell_max_h: float
    cell_gap: float
    scale_w: float
    scale_max_h: float
    fold_row_min_h: float
    fold_row_max_h: float
    fold_bar_frac: float
    fold_bar_max_h: float
    callout_pad_x: float
    callout_pad_y: float
    callout_gap: float

    def __post_init__(self) -> None:
        _check_fractions("plot", self)
        for row in ("row", "cell", "fold_row"):
            _check_order("plot", self, f"{row}_min_h", f"{row}_max_h")
        if not self.actual_frac < self.target_frac < self.range_frac:
            raise DesignError("plot：須滿足 actual-frac < target-frac < range-frac（粗條、目標線與底帶才分得出來）")


@dataclass(frozen=True)
class ChartStyle:
    """原生圖表的繪圖區留白與線條；各值的意義見 `design.yml` 的 `chart`。"""

    pad: float
    title_h: float
    axis_h: float
    legend_h: float
    label_pad: float
    ref_label_h: float
    bar_gap: float
    series_overlap: float
    line_pt: float
    marker: float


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
    gaps: Gaps
    box: Box
    table: TableStyle
    formula: FormulaStyle
    shots: ShotStyle
    diagram: Diagram
    flowchart: Flowchart
    cover: CoverFigure
    plot: PlotStyle
    chart: ChartStyle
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
    if unknown := set(data) - {f.name for f in fields(Design)} - {"schema"}:
        raise DesignError(f"未知的區段 {', '.join(sorted(map(str, unknown)))}")
    scale = _scale(data.get("scale"))
    # 型別是 dataclass 的欄位各對應一個同名區段：加一節只要宣告它的 dataclass 與 `Design` 的欄位
    sections = {
        name: _build(cls, data.get(name), name, scale if cls is Type else None)
        for name, cls in get_type_hints(Design).items()
        if isinstance(cls, type) and is_dataclass(cls)
    }
    design = Design(
        **sections,
        edges=_edges(data.get("edges")),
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
