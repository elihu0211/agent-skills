"""圖解的集中設定與意圖欄位：佈局、外形、線條只來自 `design.yml`，規格只寫誰在哪一格、誰疊成金字塔。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from conftest import ALL_TEMPLATES, TEMPLATES, load_template_spec, one_slide
from pptx import Presentation
from pptx.enum.dml import MSO_LINE
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches

from deckstyle import design, engine, lint, measure, spec, yamlio
from deckstyle.blocks import REGISTRY
from deckstyle.blocks._arch_edges import Wire, _inside
from deckstyle.blocks._arch_layout import gate_h, min_height, plan
from deckstyle.draw import edge_label_color, edge_style
from deckstyle.spec import SEMANTIC, SpecError
from deckstyle.theme import Theme

Build = Callable[..., Path]

TIERS = [
    {"id": "a", "col": 0, "row": 0, "kind": "blue", "title": "計畫"},
    {"id": "b", "col": 0, "row": 1, "kind": "indigo", "title": "執行"},
    {"id": "c", "col": 0, "row": 2, "kind": "green", "title": "現場"},
]


def _graph(nodes: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    return one_slide([("arch_graph", {"nodes": nodes, "cols": 2, "rows": 3, **kw})])


def _shapes(out: Path) -> list[Any]:
    return list(Presentation(str(out)).slides[1].shapes)


def _box(out: Path, title: str) -> Any:
    return next(s for s in _shapes(out) if s.has_text_frame and s.text_frame.text.startswith(title))


def _auto(out: Path, kind: MSO_SHAPE) -> Any:
    return next(s for s in _shapes(out) if s.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and s.auto_shape_type == kind)


def _with(theme: Theme, **diagram: float) -> Theme:
    """改掉 `design.yml` 的幾個 diagram 值後的佈景主題。"""
    return replace(theme, design=replace(theme.design, diagram=replace(theme.diagram, **diagram)))


def _luminance(rgb: Any) -> float:
    parts = [v / 255 for v in rgb]
    r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: Any, b: Any) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# ---- 集中設定 ----
@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda d: d.pop("diagram"), "diagram"),
        (lambda d: d["diagram"].pop("row-gap"), "缺 row_gap"),
        (lambda d: d["diagram"].update(extra=1), "未知 extra"),
        (lambda d: d["diagram"].update(**{"pyramid-top": 1.2}), "pyramid-top"),
        (lambda d: d["diagram"].update(**{"arrow-shaft": 1}), "arrow-shaft"),
        (lambda d: d["edges"].pop("dashed"), "edges"),
        (lambda d: d["edges"].update(dotted={"tone": "ink", "dash": True}), "edges"),
        (lambda d: d["edges"]["green"].update(tone="#00FF00"), "tone"),
    ],
)
def test_invalid_diagram_settings_are_rejected(edit: Any, message: str) -> None:
    data = yamlio.load(design.DESIGN_PATH)
    edit(data)
    with pytest.raises(design.DesignError, match=message):
        design.parse(data)


@pytest.mark.parametrize("kind", design.EDGE_KINDS)
def test_edges_meet_non_text_contrast_on_paper_and_white(kind: str, theme: Theme) -> None:
    """線條是讀圖必需的資訊：對紙色與白底都至少 3:1（WCAG 2.2 的 1.4.11）。"""
    color, _ = edge_style(theme, kind)
    paper = type(theme.ink).from_string(theme.brand.hex("paper"))
    assert min(_contrast(color, paper), _contrast(color, theme.white)) >= 3


def test_edge_kinds_do_not_rely_on_colour_alone(theme: Theme) -> None:
    """候選與攔截用虛線，和一般、確定的實線在黑白列印時也分得開。"""
    assert {k: edge_style(theme, k)[1] for k in design.EDGE_KINDS} == {
        "forward": False,
        "green": False,
        "dashed": True,
        "blocked": True,
    }


def test_unwritten_edge_kind_is_forward(theme: Theme) -> None:
    assert edge_style(theme, None) == edge_style(theme, "forward")


def test_changing_the_setting_changes_the_drawing(build_spec: Build, theme: Theme) -> None:
    """改 `design.yml` 一處就改到圖：金字塔上層的寬跟著 `pyramid-top` 走。"""
    spec = _graph(TIERS, pyramid=["a", "b", "c"])
    narrow = _box(build_spec(spec, _with(theme, pyramid_top=0.4)), "計畫").width
    wide = _box(build_spec(spec, _with(theme, pyramid_top=0.8)), "計畫").width
    assert wide == pytest.approx(2 * narrow, rel=0.01)


# ---- 配色與線條 ----
@pytest.mark.parametrize("kind", SEMANTIC)
def test_titles_share_one_ink_whatever_the_kind(kind: str, build_spec: Build, theme: Theme) -> None:
    """語義只由框線與淡底表示；標題若有的上色、有的墨色，同一張圖看起來就像兩套樣式。"""
    assert {theme.cards[k].head for k in (kind, f"{kind}_fill")} == {theme.ink}
    note = _box(build_spec(one_slide([("cards", {"items": [{"title": "收單", "kind": kind}]})])), "收單")
    assert note.text_frame.paragraphs[0].runs[0].font.color.rgb == theme.ink


def test_flow_arrows_follow_the_central_edge_style(build_spec: Build, theme: Theme) -> None:
    """流程區塊的箭頭不另外取色，和架構圖的一般連線同一個設定。"""
    flow = {"items": [{"title": "收單"}, {"title": "結案"}]}
    arrow = next(s for s in _shapes(build_spec(one_slide([("flow", flow)]))) if s.shape_type == MSO_SHAPE_TYPE.LINE)
    assert arrow.line.color.rgb == edge_style(theme, "forward")[0]


def test_boxes_are_lighter_than_the_arrows(theme: Theme) -> None:
    """框線比連線細：視線先落在字與流向，不落在框。"""
    assert all(theme.cards[k].weight < theme.line_strong for k in (*SEMANTIC, "gray", "white"))


def test_neutral_box_has_a_visible_outline(theme: Theme) -> None:
    """灰底和紙色幾乎同亮度，沒有邊線就看不出是一個方框。"""
    assert theme.cards["gray"].line != theme.cards["gray"].fill


@pytest.mark.parametrize("kind", design.EDGE_KINDS)
def test_edge_labels_meet_text_contrast(kind: str, theme: Theme) -> None:
    paper = type(theme.ink).from_string(theme.brand.hex("paper"))
    assert min(_contrast(edge_label_color(theme, kind), bg) for bg in (paper, theme.white)) >= 4.5


# ---- 金字塔 ----
def test_pyramid_widens_evenly_and_stays_centred(build_spec: Build, theme: Theme) -> None:
    out = build_spec(_graph(TIERS, pyramid=["a", "b", "c"]))
    a, b, c = (_box(out, n) for n in ("計畫", "執行", "現場"))
    assert a.width == pytest.approx(c.width * theme.diagram.pyramid_top, rel=0.01)
    assert b.width - a.width == pytest.approx(c.width - b.width, abs=Inches(0.01))
    centres = [s.left + s.width / 2 for s in (a, b, c)]
    assert max(centres) - min(centres) <= Inches(0.01)


def test_pyramid_grows_when_the_top_tier_needs_room(build_spec: Build, theme: Theme) -> None:
    """上層的字比設定的寬度長時整座加寬，不讓字折行；規格不必寫寬度。"""
    nodes = [{**TIERS[0], "title": "企業資源規劃與銷售預測計畫系統平台"}, *TIERS[1:]]
    spec = _graph(nodes, pyramid=["a", "b", "c"])
    out = build_spec(spec)
    top, base = _box(out, "企業"), _box(out, "現場")
    assert theme.diagram.pyramid_top * base.width < top.width <= base.width
    assert lint.lint_wrap(out) == []


@pytest.mark.parametrize(
    ("change", "pyramid"),
    [
        ({}, ["a", "x"]),  # 不存在的節點
        ({}, ["a"]),  # 只有一層
        ({}, ["c", "b", "a"]),  # 由下而上
        ({"col": 1}, ["a", "b", "c"]),  # 不同欄
        ({"shape": "roof"}, ["a", "b", "c"]),  # 不是方框
    ],
)
def test_malformed_pyramid_is_rejected(build_spec: Build, change: dict[str, Any], pyramid: list[str]) -> None:
    with pytest.raises(SpecError, match="pyramid"):
        build_spec(_graph([{**TIERS[0], **change}, *TIERS[1:]], pyramid=pyramid))


# ---- 同格並排、方向箭頭與屋頂 ----
def _arrows() -> list[dict[str, Any]]:
    cell = {"col": 1, "row": 0, "row_span": 3}
    return [
        {"id": "down", **cell, "shape": "arrow-down", "kind": "blue", "title": "指令"},
        {"id": "up", **cell, "shape": "arrow-up", "kind": "green", "title": "實績"},
    ]


def test_nodes_in_one_cell_share_it_side_by_side(build_spec: Build, theme: Theme) -> None:
    out = build_spec(_graph([*TIERS, *_arrows()]))
    down, up = _auto(out, MSO_SHAPE.DOWN_ARROW), _auto(out, MSO_SHAPE.UP_ARROW)
    assert down.width == pytest.approx(up.width, abs=Inches(0.01))
    assert up.left - (down.left + down.width) == pytest.approx(Inches(theme.diagram.cell_gap), abs=Inches(0.01))


def test_arrow_text_stays_inside_the_shaft(build_spec: Build, theme: Theme) -> None:
    """字只放在箭桿：不進箭頭頭部，寬度是箭頭寬乘 `arrow-shaft`。"""
    out = build_spec(_graph([*TIERS, *_arrows()]))
    arrow, text = _auto(out, MSO_SHAPE.DOWN_ARROW), _box(out, "指令")
    head = arrow.adjustments[1] * min(arrow.width, arrow.height)
    assert text.width == pytest.approx(arrow.width * theme.diagram.arrow_shaft, rel=0.01)
    assert text.top + text.height <= arrow.top + arrow.height - head + Inches(0.01)
    assert head <= Inches(theme.diagram.arrow_head_h) + Inches(0.01)


def test_roof_is_a_trapezoid_with_text_between_the_slopes(build_spec: Build, theme: Theme) -> None:
    roof = {"id": "r", "col": 0, "row": 0, "col_span": 2, "shape": "roof", "kind": "solid_dark", "title": "準時交貨"}
    out = build_spec(_graph([roof, *[{**n, "row": n["row"] + 1} for n in TIERS[:2]]]))
    shape, text = _auto(out, MSO_SHAPE.TRAPEZOID), _box(out, "準時")
    inset = shape.height * theme.diagram.roof_slope
    assert text.left == pytest.approx(shape.left + inset, abs=Inches(0.01))
    assert text.width == pytest.approx(shape.width - 2 * inset, abs=Inches(0.01))


@pytest.mark.parametrize("extra", [{"badge": "1"}, {"badges": ["雲"]}])
def test_silhouettes_take_no_badge(build_spec: Build, extra: dict[str, Any]) -> None:
    arrows = _arrows()
    with pytest.raises(SpecError, match="徽章"):
        build_spec(_graph([*TIERS, {**arrows[0], **extra}]))


def test_direction_arrows_take_no_edges(build_spec: Build) -> None:
    with pytest.raises(SpecError, match="不接連線"):
        build_spec(_graph([*TIERS, *_arrows()], edges=[{"from": "a", "to": "down"}]))


def test_side_by_side_nodes_take_no_edge_between_them(build_spec: Build) -> None:
    pair = [{"id": n, "col": 0, "row": 0, "title": n} for n in ("左", "右")]
    with pytest.raises(SpecError, match="同一格"):
        build_spec(_graph(pair, edges=[{"from": "左", "to": "右"}]))


def test_text_too_tall_for_an_arrow_stops_the_build(build_spec: Build) -> None:
    arrow = {**_arrows()[0], "row_span": 1, "sub": "\n".join("一二三四五六七八九十甲乙")}
    with pytest.raises(SpecError, match="放不下文字"):
        build_spec(_graph([*TIERS, arrow, *[{**n, "id": n["id"] + "2", "col": 1} for n in TIERS[1:]]]))


# ---- 分層底帶與跨層連線 ----
def _layered(**kw: Any) -> dict[str, Any]:
    """三層：上層一個節點，中層兩個，下層一個橫跨兩欄的節點。"""
    nodes = [
        {"id": "use", "col": 1, "row": 0, "title": "看板"},
        {"id": "a", "col": 0, "row": 1, "title": "收單"},
        {"id": "b", "col": 1, "row": 1, "title": "結案"},
        {"id": "wide", "col": 0, "row": 2, "col_span": 2, "title": "閘道"},
    ]
    bands = [
        {"row": 0, "title": "使用端"},
        {"row": 1, "title": "整合層", "kind": "green", "sub": "這次新建"},
        {"row": 2, "title": "現場"},
    ]
    return _graph(nodes, **{"bands": bands, **kw})


def _bands(out: Path, theme: Theme) -> list[Any]:
    """底帶：橫跨整個內容寬、沒有文字的矩形，由上而下。"""
    full = Inches(theme.layout.width)
    found = [
        s
        for s in _shapes(out)
        if s.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and abs(s.width - full) < 2000 and not s.text_frame.text
    ]
    return sorted(found, key=lambda s: s.top)


def _lines(out: Path) -> list[tuple[float, float, float, float]]:
    """連線段的（x1, y1, x2, y2），英吋。"""
    return [
        tuple(round(v / 914400, 3) for v in (s.begin_x, s.begin_y, s.end_x, s.end_y))
        for s in _shapes(out)
        if s.shape_type == MSO_SHAPE_TYPE.LINE
    ]


def _mid(shape: Any) -> float:
    return (shape.left + shape.width / 2) / 914400


def test_bands_tint_each_layer_without_touching(build_spec: Build, theme: Theme) -> None:
    out = build_spec(_layered())
    bands = _bands(out, theme)
    assert [b.fill.fore_color.rgb for b in bands] == [theme.gray_fill, theme.tones["green"].tint, theme.gray_fill]
    assert all(upper.top + upper.height < lower.top for upper, lower in pairwise(bands))
    for band, title in zip(bands, ("看板", "收單", "閘道"), strict=True):
        node = _box(out, title)
        assert band.top < node.top and node.top + node.height < band.top + band.height


def test_layer_names_have_their_own_column(build_spec: Build) -> None:
    """層名欄依最長的層名取寬，節點從它右邊開始；最長的也不折行。"""
    short = _box(build_spec(_layered()), "收單").left
    long = build_spec(_layered(bands=[{"row": 1, "title": "設備自動化層"}]))
    label, node = _box(long, "設備自動化層"), _box(long, "收單")
    assert label.left + label.width < node.left
    assert node.left > short
    assert lint.lint_wrap(long) == []


def test_wide_node_drops_a_straight_line_to_each_narrow_one(build_spec: Build) -> None:
    """跨欄節點接上一層的每個節點都是一條垂直線，落在窄的那一端的中心；兩個方向都一樣。"""
    edges = [{"from": "wide", "to": "a"}, {"from": "b", "to": "wide"}]
    out = build_spec(_layered(edges=edges))
    lines = _lines(out)
    assert len(lines) == 2
    for (x1, _, x2, _), title in zip(lines, ("收單", "結案"), strict=True):
        assert x1 == x2 == pytest.approx(_mid(_box(out, title)), abs=0.01)


def test_cross_layer_edges_merge_between_the_bands(build_spec: Build, theme: Theme) -> None:
    """跨層的邊不寫出入邊也從上下進出：橫段落在兩層底帶之間，收進同一節點的邊走同一軌。"""
    nodes = [
        {"id": "hub", "col": 0, "row": 0, "title": "樞紐"},
        *({"id": f"s{c}", "col": c, "row": 1, "title": f"系統{c}"} for c in range(3)),
    ]
    edges = [{"from": f"s{c}", "to": "hub"} for c in range(3)]
    bands = [{"row": 0, "title": "上"}, {"row": 1, "title": "下"}]
    out = build_spec(_graph(nodes, edges=edges, bands=bands, cols=3, rows=2))
    upper, lower = _bands(out, theme)
    flat = {y1 for x1, y1, x2, y2 in _lines(out) if x1 != x2}
    assert len(flat) == 1
    assert (upper.top + upper.height) / 914400 < flat.pop() < lower.top / 914400


def _merging(label: str) -> list[tuple[str, dict[str, Any]]]:
    """同層兩個節點都接到上層的樞紐；第一條是帶標籤的垂直線，第二條從旁邊併進來。"""
    nodes = [
        {"id": "hub", "col": 0, "row": 0, "title": "樞紐"},
        {"id": "s0", "col": 0, "row": 1, "title": "訂單"},
        {"id": "s1", "col": 1, "row": 1, "title": "倉儲"},
    ]
    edges = [{"from": "s0", "to": "hub", "label": label}, {"from": "s1", "to": "hub"}]
    bands = [{"row": 0, "title": "上"}, {"row": 1, "title": "下"}]
    return _graph(nodes, edges=edges, bands=bands, rows=2)


def test_line_goes_around_another_edges_label(build_spec: Build) -> None:
    """併成一軌會劃過別條邊的標籤時，改從方框邊上的其他位置進入，標籤仍讀得到。"""
    out = build_spec(_merging("出貨單"))
    assert lint.lint_overlap(out) == []


def test_label_crossed_by_a_merged_line_stops_the_build(build_spec: Build) -> None:
    """標籤長到擋住樞紐右半邊、怎麼走都繞不開時，建置停下並點名兩條邊。"""
    with pytest.raises(SpecError, match="s0→hub 的標籤「出貨單、退貨單與調撥單」被邊 s1→hub"):
        build_spec(_merging("出貨單、退貨單與調撥單"))


def test_bands_leave_room_beside_the_side_column(build_spec: Build) -> None:
    out = build_spec(_layered(side_thesis=[{"title": "先接中間層", "body": "兩端都不用改"}]))
    assert lint.lint_wrap(out) == []
    assert lint.lint_overlap(out) == []


@pytest.mark.parametrize(
    ("bands", "message"),
    [
        ([{"row": 3, "title": "多的"}], "超出網格"),
        ([{"row": 2, "row_span": 2, "title": "太高"}], "超出網格"),
        ([{"row": 0, "row_span": 2, "title": "上"}, {"row": 1, "title": "中"}], "已經屬於另一層"),
        ([{"row": 0, "title": "上", "kind": "solid_dark"}], "kind"),
        ([{"row": 0, "title": "上", "kind": "green", "dash": True}], "拿掉 kind"),
    ],
)
def test_malformed_bands_are_rejected(build_spec: Build, bands: list[dict[str, Any]], message: str) -> None:
    with pytest.raises(SpecError, match=message):
        build_spec(_layered(bands=bands))


def test_context_layer_has_no_frame_and_dashes_its_nodes_and_links(build_spec: Build, theme: Theme) -> None:
    """示意層不畫層帶；層內節點虛線灰框灰字，接到它的邊沒寫 kind 就是虛線，其餘節點與邊照舊。"""
    bands = [{"row": 0, "title": "上層"}, {"row": 1, "title": "現場", "dash": True}]
    nodes = [
        {"id": "a", "col": 0, "row": 0, "title": "看板"},
        {"id": "b", "col": 1, "row": 0, "title": "收單"},
        {"id": "c", "col": 0, "row": 1, "title": "閘道"},
    ]
    edges = [{"from": "a", "to": "b"}, {"from": "c", "to": "a"}]
    out = build_spec(_graph(nodes, edges=edges, bands=bands, cols=2, rows=2))
    (upper,) = _bands(out, theme)
    assert upper.fill.fore_color.rgb == theme.gray_fill
    inside, outside = _box(out, "閘道"), _box(out, "看板")
    assert inside.line.color.rgb == theme.muted and inside.line.dash_style == MSO_LINE.DASH
    assert outside.line.dash_style != MSO_LINE.DASH
    inks = {
        title: _box(out, title).text_frame.paragraphs[0].runs[0].font.color.rgb for title in ("看板", "現場", "閘道")
    }
    assert inks == {"看板": theme.ink, "現場": theme.muted, "閘道": theme.muted}
    links = [s for s in _shapes(out) if s.shape_type == MSO_SHAPE_TYPE.LINE]
    assert {(s.line.color.rgb == theme.muted, s.line.dash_style == MSO_LINE.DASH) for s in links} == {
        (False, False),
        (True, True),
    }


# ---- 處理層 ----
_INPUTS = [
    {"id": "a", "col": 0, "row": 0, "title": "紀錄一"},
    {"id": "b", "col": 1, "row": 0, "title": "紀錄二"},
    {"id": "q", "col": 0, "row": 1, "col_span": 2, "title": "判斷"},
]
_INTO_ONE = [{"from": "a", "to": "q"}, {"from": "b", "to": "q"}]


def _gated(**kw: Any) -> dict[str, Any]:
    gates = [{"above": 1, "title": "規則推論"}]
    return _graph(_INPUTS, **{"edges": _INTO_ONE, "gates": gates, "rows": 2, **kw})


def test_gate_spans_the_graph_and_merges_the_lines_it_passes_on(build_spec: Build, theme: Theme) -> None:
    """處理層橫貫整圖、夾在兩列之間；兩條線各自收進上緣，出來併成對準結果中心的一支。"""
    out = build_spec(_gated())
    bar, first, second, result = (_box(out, title) for title in ("規則推論", "紀錄一", "紀錄二", "判斷"))
    assert bar.left <= first.left and bar.left + bar.width >= second.left + second.width
    assert first.top + first.height < bar.top and bar.top + bar.height < result.top
    lines = [s for s in _shapes(out) if s.shape_type == MSO_SHAPE_TYPE.LINE]
    above = [s for s in lines if s.top < bar.top]
    below = [s for s in lines if s.top >= bar.top]
    assert len(above) == 2 and len(below) == 1
    assert below[0].left == pytest.approx(result.left + result.width / 2, abs=Inches(0.01))
    assert lint.lint_overlap(out) == []
    text = measure.line_height(theme.size("arch-graph", "title"), theme.type.line_em, 1.0)
    pad = theme.diagram.node_pad_y  # 箭頭停在橫條上緣，字的上下都留節點內距才不會被箭頭碰到
    assert bar.height >= Inches(text + 2 * pad)


def test_gate_gives_up_its_padding_when_the_page_is_full(theme: Theme) -> None:
    """擠到最矮時橫條只留一行字的高，上下的箭頭仍各有一截：不為了內距把放得下的圖擋下來。"""
    kw = _gated()["slides"][0]["blocks"][0]
    layout, graph_w, _ = plan(theme, kw, min_height(theme, kw))
    gap = layout.rows.gaps[0]
    high = gate_h(theme, kw["gates"][0], graph_w, layout.tier, gap)
    assert high == pytest.approx(gate_h(theme, kw["gates"][0], graph_w, layout.tier, 0.0))
    assert (gap - high) / 2 >= theme.diagram.zone_pad - 1e-9


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"gates": [{"above": 0, "title": "最上面"}]}, "1 到 1"),
        ({"gates": [{"above": 1, "title": "一"}, {"above": 1, "title": "二"}]}, "已經有另一個處理層"),
        ({"bands": [{"row": 0, "row_span": 2, "title": "整層"}]}, "跨過"),
        ({"edges": [{"from": "a", "to": "q", "label": "送出"}]}, "不寫標籤"),
    ],
)
def test_malformed_gates_are_rejected(build_spec: Build, change: dict[str, Any], message: str) -> None:
    with pytest.raises(SpecError, match=message):
        build_spec(_gated(**change))


def test_outline_names_the_gate() -> None:
    assert "處理層：規則推論" in REGISTRY["arch_graph"].outline(_gated()["slides"][0]["blocks"][0])


def test_outline_lists_the_layer_of_each_node() -> None:
    text = REGISTRY["arch_graph"].outline(_layered()["slides"][0]["blocks"][0])
    assert "| 層 | 節點 | 說明 |" in text
    assert "| 整合層 | 收單 |" in text


# ---- 泳道的箭頭標籤 ----
def _lanes(label: str, step: int = 1) -> dict[str, Any]:
    steps: list[dict[str, Any]] = [
        {"lane": 0, "title": "接單", "kind": "blue"},
        {"lane": 1, "title": "派工", "kind": "indigo"},
        {"lane": 0, "title": "結案", "kind": "green"},
    ]
    steps[step]["edge_label"] = label
    return one_slide([("swimlane", {"lanes": [{"name": "計畫"}, {"name": "現場"}], "steps": steps})])


def test_swimlane_label_sits_clear_of_its_line(build_spec: Build, theme: Theme) -> None:
    out = build_spec(_lanes("製令"))
    label = _box(out, "製令")
    step = _box(out, "接單")
    line_y = step.top + step.height / 2
    assert label.left >= step.left + step.width
    assert line_y - (label.top + label.height) == pytest.approx(Inches(theme.diagram.label_lift), abs=Inches(0.01))
    assert lint.lint_overlap(out) == []


def test_swimlane_first_step_has_no_incoming_arrow_to_label(build_spec: Build) -> None:
    with pytest.raises(SpecError, match="第一步"):
        build_spec(_lanes("製令", step=0))


def test_swimlane_label_too_long_stops_the_build(build_spec: Build) -> None:
    with pytest.raises(SpecError, match="edge-label"):
        build_spec(_lanes("這一條箭頭上的標籤寫得比兩個方框之間的空隙長得多所以放不下"))


# ---- 範本 ----
@pytest.mark.parametrize("name", ALL_TEMPLATES)
def test_every_template_builds_clean(name: str, tmp_path: Path, theme: Theme) -> None:
    spec = load_template_spec(name)
    out = tmp_path / "t.pptx"
    engine.build(spec, out, TEMPLATES / name, theme)
    assert lint.lint_wrap(out) == []
    assert lint.lint_overlap(out) == []
    assert lint.lint_names(out, spec["lint"]["deny"]) == []


def test_architecture_template_keeps_few_colours_per_page() -> None:
    """一頁最多三種語義色；並列的元件不各給一色（style.md〈語義色〉）。"""
    for page in load_template_spec("architecture")["slides"]:
        for block in page["blocks"]:
            kinds = {it.get("kind") for it in (*block.get("nodes", ()), *block.get("steps", ()))} & set(SEMANTIC)
            assert len(kinds) <= 3, page["title"]


def test_architecture_template_writes_no_sizes() -> None:
    """架構圖範本示範「只寫意圖」：節點不覆寫字級，圖上沒有任何寬度或比例。"""
    nodes = [
        nd
        for page in load_template_spec("architecture")["slides"]
        for block in page["blocks"]
        for nd in block.get("nodes", ())
    ]
    assert nodes
    flat = [v for nd in nodes for k, v in nd.items() if k != "fields"]
    flat += [v for nd in nodes for field in nd.get("fields", ()) for v in field.values()]
    assert all(isinstance(v, (str, int)) for v in flat)
    assert not any({"tfs", "bfs"} & nd.keys() for nd in nodes)


# ---- 帶欄位清單的方框（資料表、類別） ----

ORDER = {
    "id": "a",
    "col": 0,
    "row": 0,
    "kind": "blue",
    "title": "訂單",
    "en": "sales_orders",
    "fields": [
        {"key": "PK", "name": "order_id", "type": "uuid", "note": "訂單編號"},
        {"name": "due_at", "type": "timestamptz", "note": "出貨期限"},
    ],
}


def _entity(**changes: Any) -> dict[str, Any]:
    return _graph([{**ORDER, **changes}], rows=1)


def _field_boxes(out: Path) -> list[Any]:
    return [s for s in _shapes(out) if s.name == measure.FIELDS]


def test_entity_box_aligns_every_column_row_by_row(build_spec: Build) -> None:
    """一欄一個文字框：名稱列是標題與識別字，其下各欄同高、同行數、左緣遞增，空的格也占一列。"""
    title, en, *columns = _field_boxes(build_spec(_entity()))
    assert (title.text_frame.text, en.text_frame.text) == ("訂單", "sales_orders")
    texts = [[p.text for p in c.text_frame.paragraphs] for c in columns]
    assert texts == [["PK", ""], ["order_id", "due_at"], ["uuid", "timestamptz"], ["訂單編號", "出貨期限"]]
    assert len({(c.top, c.height) for c in columns}) == 1
    assert [c.left for c in columns] == sorted({c.left for c in columns})
    for left, right in pairwise(columns):
        assert left.left + left.width <= right.left
    spacing = {p.line_spacing for c in columns for p in c.text_frame.paragraphs}
    assert len(spacing) == 1, "固定行高才會列列對齊"


def test_entity_box_leaves_out_columns_nobody_uses(build_spec: Build) -> None:
    """沒有任何一列寫到的欄不占位；清單從方框左側開始。"""
    plain = [{"name": "order_id", "note": "訂單編號"}, {"name": "due_at", "note": "出貨期限"}]
    _, _, *columns = _field_boxes(build_spec(_entity(fields=plain)))
    assert [c.text_frame.text.split("\n")[0] for c in columns] == ["order_id", "訂單編號"]


def test_entity_box_stops_when_fields_do_not_fit(build_spec: Build) -> None:
    """列數超過方框高度、一列排不進方框寬度，都停在建置並指出是哪個節點。"""
    many = [{"name": f"field_{i}"} for i in range(40)]
    with pytest.raises(SpecError, match="訂單.*40 列"):
        build_spec(_entity(fields=many))
    wide = [{"name": "very_long_column_name_" * 4, "note": "說明"}]
    with pytest.raises(SpecError, match="訂單"):
        build_spec(_entity(fields=wide))


@pytest.mark.parametrize("extra", [{"sub": "副標"}, {"shape": "roof"}, {"badges": ["雲"]}])
def test_entity_box_refuses_other_body_forms(extra: dict[str, Any]) -> None:
    with pytest.raises(SpecError, match="fields"):
        spec.validate(_entity(**extra))


def test_identifiers_are_allowed_only_inside_entity_boxes(build_spec: Build) -> None:
    """表名與欄名寫在 `en` 與 `fields` 不算代碼名稱；寫在標題等其他文字照樣標出。"""
    assert lint.lint_names(build_spec(_entity())) == []
    hits = lint.lint_names(build_spec(_graph([{**TIERS[0], "title": "load_data"}], rows=1)))
    assert [h["type"] for h in hits] == [lint.IDENTIFIER]


def test_entity_box_passes_layout_checks(build_spec: Build) -> None:
    out = build_spec(_entity(badge="主檔"))
    assert lint.lint_wrap(out) == [] and lint.lint_overlap(out) == []


# ---- 依內容排版：高度不夠時的讓步順序 ----
def _dense(rows: int, sub: str = "一行說明", **kw: Any) -> list[tuple[str, dict[str, Any]]]:
    """兩欄、`rows` 列的圖：左右相連，同欄上下不相連。"""
    nodes = [
        {"id": f"{side}{r}", "col": c, "row": r, "title": f"節點{side}{r}", "sub": sub}
        for r in range(rows)
        for c, side in enumerate("ab")
    ]
    edges = [{"from": f"a{r}", "to": f"b{r}"} for r in range(rows)]
    return [("arch_graph", {"nodes": nodes, "edges": edges, "cols": 2, "rows": rows, **kw})]


def _title_sizes(out: Path) -> set[float]:
    return {
        sh.text_frame.paragraphs[0].runs[0].font.size.pt
        for sh in _shapes(out)
        if sh.has_text_frame and sh.text_frame.text.startswith("節點")
    }


def test_roomy_graph_keeps_the_large_size_and_even_gaps(build_spec: Build, theme: Theme) -> None:
    """高度夠時用大字級，每列等高、列距就是設計值。"""
    out = build_spec(one_slide(_dense(3)))
    assert _title_sizes(out) == {theme.size("arch-graph", "title")}
    a, b = (_box(out, f"節點a{r}") for r in (0, 1))
    assert a.height == b.height
    assert (b.top - a.top - a.height) / Inches(1) == pytest.approx(theme.diagram.row_gap, abs=0.005)


def test_crowded_graph_steps_down_together_instead_of_crossing_the_border(build_spec: Build, theme: Theme) -> None:
    """列數多時整張圖一起換小一階：字級一致、沒有字壓到框線，也不必在規格寫字級。"""
    out = build_spec(one_slide(_dense(5, "兩行說明\n第二行")))
    assert _title_sizes(out) == {theme.size("arch-graph", "small_title")}
    assert lint.lint_overlap(out) == []


def test_spanning_node_keeps_the_large_size_when_the_rows_step_down(build_spec: Build, theme: Theme) -> None:
    """圖縮小一階時，跨列的大方框放得下就維持原字級，主從才分得清楚。"""
    (kind, kw), *_ = _dense(5, "兩行說明\n第二行")
    nodes = [{**nd, "col": nd["col"] + 1} for nd in kw["nodes"]]
    nodes.append({"id": "hub", "col": 0, "row": 0, "row_span": 5, "title": "節點樞紐"})
    out = build_spec(one_slide([(kind, {**kw, "nodes": nodes, "cols": 3})]))
    size = lambda title: _box(out, title).text_frame.paragraphs[0].runs[0].font.size.pt
    assert size("節點樞紐") == theme.size("arch-graph", "title")
    assert size("節點a0") == theme.size("arch-graph", "small_title")


def test_graph_that_cannot_fit_names_the_shortfall_and_the_longest_node(build_spec: Build) -> None:
    """縮到最緊仍放不下：說出要多高、有多高、哪個節點的字最多。"""
    blocks = _dense(8, "兩行說明\n第二行")
    blocks[0][1]["nodes"][5]["sub"] = "一\n二\n三\n四"
    with pytest.raises(SpecError, match=r"8 列的圖放不下文字：最矮也要 [\d.]+ 吋，這裡只有 [\d.]+ 吋.*節點「節點b2」"):
        build_spec(one_slide(blocks))


def test_zone_at_the_edge_stays_inside_the_margins(build_spec: Build, theme: Theme) -> None:
    """貼著圖左右緣的分組框比節點外擴一圈，仍不突出版心。"""
    zones = [{"col": c, "row": 0, "row_span": 3, "title": ""} for c in (0, 1)]
    out = build_spec(one_slide(_dense(3, zones=zones)))
    boxes = [sh for sh in _shapes(out) if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE]
    left, right = theme.layout.left, theme.layout.left + theme.layout.width
    assert min(sh.left for sh in boxes) / Inches(1) >= left - 0.005
    assert max(sh.left + sh.width for sh in boxes) / Inches(1) <= right + 0.005


def test_unrelated_lines_into_one_box_do_not_share_a_path(build_spec: Build) -> None:
    """左上與左邊兩個節點都接到右下：兩條線從不同高度進入，看得出是兩條。"""
    nodes = [
        {"id": "case", "col": 0, "row": 0, "title": "案件"},
        {"id": "top", "col": 1, "row": 0, "title": "加工"},
        {"id": "decision", "col": 0, "row": 1, "title": "決策"},
        {"id": "lot", "col": 1, "row": 1, "title": "批號"},
    ]
    edges = [
        {"from": "case", "to": "lot", "from_side": "right", "to_side": "left"},
        {"from": "decision", "to": "lot"},
    ]
    out = build_spec(_graph(nodes, edges=edges, rows=2))
    lot = _box(out, "批號")
    ends = {round(y2, 2) for _, _, x2, y2 in _lines(out) if abs(x2 - lot.left / Inches(1)) < 0.05}
    assert len(ends) == 2


@pytest.mark.parametrize(
    ("row", "badge", "rise"),
    [
        (0, {}, None),
        (1, {"badge": "量測"}, None),
        (0, {"badge": "量測系統"}, lambda t: t.diagram.pill_h / 2),
        (0, {"badge": "1"}, lambda t: t.box.badge_d / 2 - t.diagram.badge_inset),
        (0, {"badges": ["1", "2"]}, lambda t: t.box.badge_d / 2 - t.diagram.badge_inset),
    ],
    ids=["沒有徽章", "徽章在第二列", "膠囊", "圓形", "幾個圓形"],
)
def test_first_row_badge_stays_below_the_column_header(
    build_spec: Build, theme: Theme, row: int, badge: dict[str, Any], rise: Callable[[Theme], float] | None
) -> None:
    """第一列的徽章往上突出，欄標題的字就往上提到不相壓；圖不往下挪，排得滿的頁才不會因此放不下。"""
    nodes = [{**nd, **(badge if nd["row"] == row else {})} for nd in TIERS]
    out = build_spec(_graph(nodes, col_headers=["採計加測", "分類"]))
    header, node = _box(out, "採計加測"), _box(out, "計畫")
    assert (node.top - header.top) / Inches(1) == pytest.approx(theme.diagram.header_h, abs=0.001)
    if rise is None:
        assert header.height / Inches(1) == pytest.approx(theme.diagram.header_h, abs=0.001)
        return
    text_h = measure.line_height(theme.size("arch-graph", "header"), theme.type.line_em, 1.15)
    text_bottom = (header.top + header.height / 2) / Inches(1) + text_h / 2  # 字在框裡上下置中
    assert text_bottom + 0.035 < node.top / Inches(1) - rise(theme)
    assert header.height / Inches(1) >= text_h


@pytest.mark.parametrize(("col", "align"), [(3, PP_ALIGN.LEFT), (4, PP_ALIGN.RIGHT)], ids=["放得下", "最後一欄"])
def test_vertical_label_moves_left_when_it_would_leave_the_graph(
    build_spec: Build, theme: Theme, col: int, align: PP_ALIGN
) -> None:
    """直線的標籤寫在右側；最後一欄放不下、會超出內容區時改寫在左側，離線一樣遠。"""
    nodes = [{"id": f"n{r}", "col": col, "row": r, "title": title} for r, title in enumerate(("放行資格", "工程複判"))]
    edge = {"from": "n1", "to": "n0", "label": "複測合格兼屬"}
    out = build_spec(_graph(nodes, cols=5, rows=2, edges=[edge]))
    label, [(x, _, _, _)] = _box(out, edge["label"]), _lines(out)
    left, right = label.left / Inches(1), (label.left + label.width) / Inches(1)
    assert label.text_frame.paragraphs[0].alignment == align
    assert (left - x if align == PP_ALIGN.LEFT else x - right) == pytest.approx(0.08, abs=0.005)


def test_label_stays_put_when_the_other_side_is_taken() -> None:
    """左側也有東西時，標籤留在原來的右側，不為了收進版心去壓別條線。"""
    wire = Wire({}, [(5.0, 2.0), (5.0, 1.0)], (5.0, 1.5), (5.08, 1.0, 1.8, 1.0), (5.08, 1.4, 1.0, 0.2))
    assert _inside(wire, 6.1, []) is wire
    assert _inside(wire, 6.0, [(4.5, 1.0, 0.02, 1.0)]) is wire
    moved = _inside(wire, 6.0, [])
    assert moved.ink == pytest.approx((3.92, 1.4, 1.0, 0.2))
    assert moved.box == pytest.approx((3.12, 1.0, 1.8, 1.0))


def test_two_diagrams_on_a_page_are_kept_apart(build_spec: Build, theme: Theme) -> None:
    """上下疊兩張圖解，間距不小於圖內的列距，才看得出是兩張圖。"""
    flow = ("flow", {"items": [{"title": "步驟一", "body": "說明"}, {"title": "步驟二", "body": "說明"}]})
    out = build_spec(one_slide([*_dense(3), flow]))
    last, step = _box(out, "節點a2"), _box(out, "步驟一")
    assert (step.top - last.top - last.height) / Inches(1) >= theme.diagram.row_gap - 0.005


def test_text_on_the_border_of_a_framed_box_is_reported(build_spec: Build, tmp_path: Path) -> None:
    """有框線的方框連行距一起量：字壓到框線就報；同樣的字放在沒有框線的文字框裡不報。"""
    prs = Presentation(str(build_spec(one_slide(_dense(3)))))
    box = next(sh for sh in prs.slides[1].shapes if sh.has_text_frame and sh.text_frame.text.startswith("節點a0"))
    box.height = Inches(0.40)
    squeezed = tmp_path / "squeezed.pptx"
    prs.save(str(squeezed))
    assert [i["type"] for i in lint.lint_overlap(squeezed)] == ["文字超出框"]
    box.line.fill.background()
    prs.save(str(squeezed))
    assert lint.lint_overlap(squeezed) == []
