"""區塊的最矮高度（`Block.floor`）與配高的水位解：下限是區塊與引擎之間的契約，不靠個案修補。

- 契約：區塊宣告的下限，畫在那麼矮的高度裡一定放得下（`test_every_declared_floor_is_enough_to_draw`），
  高度隨配到的份額單調不減（`test_planned_height_never_shrinks_as_the_share_grows`）。
- 配高：各區塊取同一個水位，高度是 `max(下限, 水位下畫得出的高度)`；解唯一、單調，沒有下限時就是從前的分配。
- 放不下：單一區塊比整頁還高，由區塊自己說出改法；下限加起來放不下，由引擎點名占高度的區塊並停下。
"""

from __future__ import annotations

from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from conftest import ALL_TEMPLATES, TEMPLATE, load_template_spec, one_slide
from pptx import Presentation
from pptx.util import Emu

from deckstyle import design, engine, lint
from deckstyle.blocks import REGISTRY, Context, floor_height, planned_height
from deckstyle.draw import _NOTE_GAP_MIN, stack_need
from deckstyle.spec import SpecError, slides_of
from deckstyle.theme import Theme

Build = Callable[..., Path]

CHART = {"categories": ["甲", "乙", "丙"], "series": [{"name": "數量", "values": [3, 2, 1]}], "type": "column"}
SIDE3 = [{"kind": "blue", "title": f"結論{i}", "body": ["第一行說明文字", "第二行說明文字"]} for i in range(3)]
COLS = {
    "cols": [
        {"title": "限制", "items": ["第一點說明", "第二點說明", "第三點說明"]},
        {"title": "驗證", "items": ["第一點說明", "第二點說明"]},
    ]
}
TABLE = {"col_w": [1, 1], "rows": [["項目", "數值"], *[[f"第{i}列", str(i)] for i in range(1, 12)]]}
FORMULA = {"expr": "誤差 ＝ 實際 − 預測", "terms": [{"sym": "實際", "means": "日報"}, {"sym": "預測", "means": "模型"}]}
CARDS = {
    "items": [{"kind": "blue", "title": f"卡{i}", "body": ["說明文字一", "說明文字二", "說明文字三"]} for i in range(3)]
}
KPI = {"items": [{"value": "1", "label": "甲", "sub": ["一", "二", "三"]}]}
GAP = 0.18
_Y = 1.7  # 區塊畫在頁面上的起點


def _alloc(
    theme: Theme, main: list[tuple[str, dict[str, Any]]], avail: float, floors: list[float] | None = None
) -> list[float]:
    """引擎對一頁的配高；`floors` 省略時由各區塊宣告的下限算。"""
    ctx = Context(assets=TEMPLATE, avail=avail)
    return engine._shares(theme, main, avail, GAP, engine._floors(theme, main, ctx) if floors is None else floors)


def _legacy_shares(theme: Theme, main: list[tuple[str, dict[str, Any]]], avail: float) -> list[float]:
    """下限功能之前的分配演算法（逐步結算）：沒有下限時，水位解必須與它相同。"""
    fixed = {
        i: planned_height(theme, k, kw, avail) for i, (k, kw) in enumerate(main) if REGISTRY[k].placement == "fixed"
    }
    rem = max(0.5, avail - sum(fixed.values()) - GAP * max(0, len(main) - 1))
    out = dict(fixed)
    pending = [i for i in range(len(main)) if i not in fixed]
    while pending:
        each = rem / len(pending)
        small = {i: v for i in pending if (v := planned_height(theme, *main[i], each)) < each - 1e-6}
        if not small:
            break
        for i, v in small.items():
            out[i] = v
            rem -= v
            pending.remove(i)
    for i in pending:
        out[i] = rem / len(pending)
    return [out[i] for i in range(len(main))]


def _side_boxes(path: Path, theme: Theme) -> list[Any]:
    """右側卡片欄的文字框，由上而下。"""
    slide = list(Presentation(str(path)).slides)[1]
    edge = Emu(int((theme.layout.right - theme.layout.side_w - 0.5) * 914400))
    boxes = [s for s in slide.shapes if s.has_text_frame and s.left >= edge and s.text_frame.text.startswith("結論")]
    return sorted(boxes, key=lambda s: s.top)


# ---- 卡片疊放 ----


def test_stack_need_is_the_notes_plus_the_minimum_gaps(theme: Theme) -> None:
    one = stack_need(theme, 3.0, SIDE3[:1], False)
    three = stack_need(theme, 3.0, SIDE3, False)
    assert three == pytest.approx(3 * one + 2 * _NOTE_GAP_MIN)
    assert stack_need(theme, 3.0, [], False) == 0.0


def test_a_stack_taller_than_the_page_says_how_to_fix_it(build_spec: Build) -> None:
    """卡片多到整頁都放不下：由區塊自己說出改法，建置停下，不畫出互相壓到的卡片。"""
    many = [{"kind": "blue", "title": f"結論{i}", "body": ["說明一", "說明二", "說明三"]} for i in range(8)]
    with pytest.raises(SpecError, match=r"的 chart 區塊：右側卡片疊起來至少要.*縮短卡片文字"):
        build_spec(one_slide([("chart", {**CHART, "side": many})]))


def test_engine_reserves_the_side_stack_before_sharing_the_rest(build_spec: Build, theme: Theme) -> None:
    """圖與欄位區塊同頁：均分的份額放不下卡片時，圖先拿到卡片所需的高度，讓得出來的欄位區塊讓，卡片互不壓疊。"""
    path = build_spec(one_slide([("chart", {**CHART, "side": SIDE3}), ("columns", COLS)]))
    boxes = _side_boxes(path, theme)
    assert len(boxes) == 3
    for upper, lower in pairwise(boxes):
        assert lower.top >= upper.top + upper.height - Emu(10), "卡片壓到下一張"


# ---- 水位解 ----


def test_a_block_gets_its_floor_and_the_rest_share_what_is_left(theme: Theme) -> None:
    main = [("chart", {**CHART, "side": SIDE3}), ("columns", COLS)]
    avail = 5.15  # 均分各 2.49 吋，圖放不下三張卡片（3.0 吋）
    chart_h, columns_h = _alloc(theme, main, avail)
    assert chart_h >= 3.0 - 1e-6
    assert chart_h + columns_h + GAP == pytest.approx(avail)
    assert columns_h < theme.limits.columns_max_h


def test_a_block_held_at_its_floor_takes_back_the_height_nobody_else_uses(theme: Theme) -> None:
    """圖表拿下限、同頁的公式依內容取高度後，剩下的高度還給撐得開的圖表，不讓頁面空著。"""
    main = [("chart", {**CHART, "side": SIDE3}), ("formula", FORMULA)]
    chart_h, formula_h = _alloc(theme, main, 5.15)
    assert chart_h + formula_h + GAP == pytest.approx(5.15)
    assert formula_h == pytest.approx(planned_height(theme, "formula", FORMULA, 99.0))  # 有空間就取自然高度


def test_content_blocks_keep_their_minimum_when_the_even_split_is_too_small(theme: Theme) -> None:
    """表格比均分份額高時，表格先拿最矮高度，剩下的給圖表；不是各拿一半讓表格被壓到放不下。"""
    ctx = Context(assets=TEMPLATE)
    floor = floor_height(theme, "table", TABLE, ctx)
    chart_floor = floor_height(theme, "chart", CHART, ctx)
    avail = floor + GAP + chart_floor + 0.2
    assert (avail - GAP) / 2 < floor, "測試情境要讓均分份額比表格的最矮高度小"
    table_h, chart_h = _alloc(theme, [("table", TABLE), ("chart", CHART)], avail)
    assert table_h >= floor - 1e-6
    assert chart_h == pytest.approx(chart_floor + 0.2)


FLOOR_FREE = [
    [("chart", CHART), ("chart", CHART)],
    [("chart", CHART), ("note", {"lines": ["結語"]})],
    [("chart", CHART), ("table", TABLE)],
    [("table", TABLE), ("cards", CARDS), ("chart", CHART)],
    [("kpi", KPI), ("chart", CHART), ("cards", CARDS)],
    [("banner", {"kind": "gray", "title": "橫幅"}), ("chart", CHART), ("table", TABLE)],
]


@pytest.mark.parametrize("main", FLOOR_FREE)
@pytest.mark.parametrize("avail", [3.0, 4.4, 5.15, 8.0])
def test_without_floors_the_water_level_is_the_previous_allocation(
    main: list[tuple[str, dict[str, Any]]], avail: float, theme: Theme
) -> None:
    """沒有下限時，水位解和從前逐步結算的分配相同：依內容取高度的區塊拿自己要的，其餘均分。

    從前的分配有個洞：表格在份額下壓不到內容所需的高度時（`planned_height` 比份額高），它仍把份額當成配額，
    畫出來比配到的高，整頁超出。水位解把這個高度算進去，剩下的才給別人，所以這種頁面兩者不同，改驗新的分配自洽。
    """
    new = _alloc(theme, main, avail, floors=[0.0] * len(main))
    legacy = _legacy_shares(theme, main, avail)
    if all(planned_height(theme, *m, s) <= s + 1e-6 for m, s in zip(main, legacy, strict=True)):
        assert new == pytest.approx(legacy, abs=1e-6)
    else:
        assert all(planned_height(theme, *m, s) <= s + 1e-6 for m, s in zip(main, new, strict=True))
        smallest = sum(planned_height(theme, *m, 0.0) for m in main) + GAP * (len(main) - 1)
        if smallest <= avail:  # 連最矮都放不下的頁面沒有解，交給下限與溢出檢查
            assert sum(new) + GAP * (len(main) - 1) <= avail + 1e-6


PAGES = [
    [("chart", {**CHART, "side": SIDE3}), ("columns", COLS)],
    [("chart", {**CHART, "side": SIDE3}), ("formula", FORMULA)],
    [("table", TABLE), ("chart", CHART)],
    [("kpi", KPI), ("chart", {**CHART, "side": SIDE3}), ("formula", FORMULA)],
    [("cards", CARDS), ("columns", COLS), ("chart", CHART)],
]


@pytest.mark.parametrize("main", PAGES)
def test_shares_respect_floors_fit_the_page_and_grow_with_it(
    main: list[tuple[str, dict[str, Any]]], theme: Theme
) -> None:
    """配高的性質：每個區塊不低於自己的下限、合計不超過可用高度、可用高度變大時沒有區塊變矮。"""
    ctx = Context(assets=TEMPLATE)
    floors = engine._floors(theme, main, ctx)
    need = sum(floors) + GAP * (len(main) - 1)
    previous: list[float] | None = None
    for avail in [need + step * 0.37 for step in range(12)]:
        shares = _alloc(theme, main, avail)
        assert all(s >= f - 1e-6 for s, f in zip(shares, floors, strict=True))
        assert sum(shares) + GAP * (len(main) - 1) <= avail + 1e-6
        if previous is not None:
            assert all(s >= p - 1e-6 for s, p in zip(shares, previous, strict=True)), "可用高度變大，區塊不該變矮"
        previous = shares


def test_floors_that_cannot_all_fit_name_the_blocks_that_take_the_height(theme: Theme) -> None:
    """下限加起來放不下：引擎直接停下並點名占高度的區塊，不畫出疊在一起的頁面。"""
    main = [("chart", {**CHART, "side": SIDE3}), ("chart", {**CHART, "side": SIDE3})]
    with pytest.raises(SpecError, match=r"最矮也要 .* in，超出可用範圍（4\.00 in）：chart 3\.\d+ in、chart 3\.\d+ in"):
        _alloc(theme, main, 4.0)


def test_overflow_after_drawing_names_the_blocks_that_take_the_height(build_spec: Build) -> None:
    banners = [("banner", {"kind": "gray", "title": f"橫幅 {i}"}) for i in range(8)]
    with pytest.raises(SpecError, match=r"超出可用範圍.*banner \d+\.\d+ in"):
        build_spec(one_slide(banners))


# ---- 區塊與引擎之間的契約 ----


def _template_blocks() -> list[tuple[str, dict[str, Any]]]:
    """全部範本示範頁裡每一種區塊的真實規格（每種區塊至少一份）。"""
    return [
        (name, kw)
        for tpl in ALL_TEMPLATES
        for page in slides_of(load_template_spec(tpl))
        if page["type"] not in ("divider", "closing")
        for name, kw in page["blocks"]
    ]


TEMPLATE_BLOCKS = _template_blocks()


def _ids(blocks: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [f"{i}-{name}" for i, (name, _) in enumerate(blocks)]


def _blank_slide() -> Any:
    prs = Presentation()
    return prs.slides.add_slide(prs.slide_layouts[6])


def test_the_template_exercises_every_block_that_declares_a_floor() -> None:
    kinds = {name for name, _ in TEMPLATE_BLOCKS}
    assert {n for n, b in REGISTRY.items() if b.floor is not None} <= kinds


def _draw_at(
    kind: str, kw: dict[str, Any], height: float, theme: Theme, tmp: Path
) -> tuple[float, list[dict[str, Any]]]:
    """把區塊畫在 `height` 高的空白頁上，回傳（區塊畫出來占多高, 版面檢查的違規）。

    占的高度取回報的高度與字實際畫到的最低處兩者較大者：區塊回報 `min(配到的高度, 內容高度)` 時，
    字仍可能畫出區塊底邊，壓到下一個區塊，這裡要量到。放不下而停在建置的回傳無限高。
    """
    block = REGISTRY[kind]
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    ctx = Context(assets=TEMPLATE, side_min=block.side(theme, kw) if block.side else 0.0)
    try:
        used = block.draw(theme, slide, _Y, height, ctx, **kw)
    except SpecError:
        return float("inf"), []
    cfg, line_em = design.load().lint, design.load().type.line_em
    inks = [
        lint._ink_box(sh, lint._inherited(slide, sh), cfg, line_em)
        for sh in lint._leaves(slide.shapes)
        if sh.has_text_frame
    ]
    reach = max((box[3] - _Y for box in inks if box), default=0.0)
    out = tmp / "floor.pptx"
    prs.save(str(out))
    return max(used, reach), lint.lint_overlap(out)


def _floored_blocks() -> list[tuple[str, dict[str, Any]]]:
    return [(k, kw) for k, kw in TEMPLATE_BLOCKS if REGISTRY[k].floor is not None and REGISTRY[k].placement == "flow"]


@pytest.mark.parametrize(("kind", "kw"), _floored_blocks(), ids=_ids(_floored_blocks()))
def test_every_declared_floor_is_enough_to_draw(kind: str, kw: dict[str, Any], theme: Theme, tmp_path: Path) -> None:
    """契約（夠）：區塊畫在自己宣告的下限高度裡，字不溢出、不壓到別的字；宣告低估了，頁面才會悄悄壓到別人。"""
    floor = floor_height(theme, kind, kw, Context(assets=TEMPLATE, side_min=0.0))
    if floor <= 0.0:
        return  # 撐滿配額的圖在沒有卡片欄時沒有內容下限：縮放不截字，矮了只是圖小
    used, issues = _draw_at(kind, kw, floor, theme, tmp_path)
    assert used <= floor + engine._OVERFLOW_TOLERANCE, f"{kind} 在下限 {floor:.2f} 吋裡畫了 {used:.2f} 吋"
    assert not issues, f"{kind} 在下限 {floor:.2f} 吋裡：{issues[:2]}"


# 圖鑑才有的組合：圖自己的最矮高度要算進下限，不只卡片欄。每筆都曾低估過下限，個案固定在這裡。
_HIST_MARKS = {
    "edges": [0, 2, 4, 6, 8, 10],
    "counts": [3, 8, 14, 9, 4],
    "marks": [{"at": 5.0, "label": "中位數"}, {"at": 5.2, "label": "平均值"}, {"at": 5.4, "label": "門檻"}],
    "side": SIDE3[:1],
}
_DIAG_TICKS = {
    "type": "parity",
    "x_axis": {"title": "預測（m3）"},
    "y_axis": {"title": "實際（m3）"},
    "points": [[0, 1], [5, 6], [10, 9], [15, 16], [20, 19], [25, 24]],
    "side": SIDE3[:1],
}
_ARCH_BADGES = {
    "cols": 2,
    "rows": 2,
    "nodes": [
        {"id": "a", "title": "掃碼終端", "sub": "現場掃機台碼", "col": 0, "row": 0, "badges": ["1", "2"]},
        {"id": "b", "title": "判定服務", "sub": "雲端比對工單", "col": 1, "row": 0, "badge": "必經"},
        {"id": "c", "title": "留存", "sub": "寫入事件", "col": 1, "row": 1},
    ],
    "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}],
    "side_thesis": SIDE3[:1],
}


@pytest.mark.parametrize(
    ("kind", "kw"),
    [("histogram", _HIST_MARKS), ("diagnostic_plot", _DIAG_TICKS), ("arch_graph", _ARCH_BADGES)],
)
def test_floor_counts_the_chart_itself_not_only_the_side_cards(
    kind: str, kw: dict[str, Any], theme: Theme, tmp_path: Path
) -> None:
    """標線標籤錯開成多列、縱軸刻度多、節點帶徽章：這些圖本身的最矮高度大於卡片欄，下限要取較大者。"""
    floor = floor_height(theme, kind, kw, Context(assets=TEMPLATE, side_min=0.0))
    assert floor > 0.0
    used, issues = _draw_at(kind, kw, floor, theme, tmp_path)
    assert used <= floor + engine._OVERFLOW_TOLERANCE, f"{kind} 在下限 {floor:.2f} 吋裡畫了 {used:.2f} 吋"
    assert not issues, f"{kind} 在下限 {floor:.2f} 吋裡：{issues[:2]}"


@pytest.mark.parametrize(("kind", "kw"), _floored_blocks(), ids=_ids(_floored_blocks()))
def test_declared_floors_are_tight(kind: str, kw: dict[str, Any], theme: Theme, tmp_path: Path) -> None:
    """契約（小）：下限不是保守的估計。比下限再矮一點，區塊就放不下（停在建置、畫得比給的高、或字溢出框）；
    下限估大了，同頁能放的內容會被誤判放不下。"""
    floor = floor_height(theme, kind, kw, Context(assets=TEMPLATE, side_min=0.0))
    if floor <= 0.0:
        return
    if kind == "flow" and not kw.get("numbered"):
        return  # 沒有序號徽章時，flow 的下限是留白政策（BOX_AIR_MIN）而非字放不下：再矮一點字仍畫得下
    if kind in ("chart", "scatter"):
        return  # 圖的下限是「讀得清楚」的政策（limits.chart-min-*），不是再矮就畫不下：再矮仍畫得出來，只是壓扁
    squeezed = max(0.1, floor - 0.25)
    used, issues = _draw_at(kind, kw, squeezed, theme, tmp_path)
    assert used > squeezed + engine._OVERFLOW_TOLERANCE or issues, (
        f"{kind} 的下限 {floor:.2f} 吋估大了：{squeezed:.2f} 吋也畫得下"
    )


@pytest.mark.parametrize(("kind", "kw"), TEMPLATE_BLOCKS, ids=_ids(TEMPLATE_BLOCKS))
def test_planned_height_never_shrinks_as_the_share_grows(kind: str, kw: dict[str, Any], theme: Theme) -> None:
    """契約：配到的份額越多，區塊畫得出的高度不會變矮；水位解的唯一性靠這個。"""
    if REGISTRY[kind].placement != "flow":
        return
    heights = [planned_height(theme, kind, kw, 0.5 + step * 0.25) for step in range(40)]
    assert all(b >= a - 1e-9 for a, b in pairwise(heights)), f"{kind} 的 planned_height 隨份額變矮"


def test_only_blocks_that_fill_their_share_declare_no_floor() -> None:
    """依內容取高度、內容不能縮的區塊都宣告最矮高度；只有撐滿配額的圖解、橫幅與釘在頁底的註記不宣告。"""
    assert {n for n, b in REGISTRY.items() if b.floor is None} == {
        "banner",
        "note",
        "swimlane",
        "timeline_diagram",
        "layers",
    }


@pytest.mark.parametrize(
    ("kind", "kw"),
    [
        ("chart", {**CHART, "side": SIDE3}),
        (
            "scatter",
            {
                "x_axis": {"title": "難度", "range": [0, 10]},
                "y_axis": {"title": "效益", "range": [0, 100]},
                "items": [{"label": "甲", "x": 2, "y": 80}],
                "side": SIDE3,
            },
        ),
        ("bench_chart", {"groups": [{"title": "組", "categories": ["甲", "乙"], "values": [1, 2]}], "thesis": SIDE3}),
        ("arch_graph", {"nodes": [{"id": "a", "col": 0, "row": 0, "title": "甲"}], "side_thesis": SIDE3}),
    ],
)
def test_blocks_with_a_side_column_declare_the_stack_as_their_floor(
    kind: str, kw: dict[str, Any], theme: Theme
) -> None:
    ctx = Context(assets=TEMPLATE)
    assert floor_height(theme, kind, kw, ctx) > 0
    bare = {k: v for k, v in kw.items() if k not in ("side", "thesis", "side_thesis")}
    if kind == "bench_chart":
        bare["thesis"] = []
    if kind in ("chart", "scatter", "arch_graph"):  # 沒有卡片欄也有「讀得清楚」的下限，且不高於卡片欄疊起來的下限
        assert 0.0 < floor_height(theme, kind, bare, ctx) <= floor_height(theme, kind, kw, ctx)
    else:
        assert floor_height(theme, kind, bare, ctx) == 0.0


def test_columns_and_steps_floors_follow_their_text(theme: Theme) -> None:
    ctx = Context(assets=TEMPLATE)
    short = floor_height(theme, "columns", {"cols": [{"title": "欄", "items": ["一"]}]}, ctx)
    longer = floor_height(theme, "columns", {"cols": [{"title": "欄", "items": ["一", "二", "三"]}]}, ctx)
    assert 0.72 < short < longer <= theme.limits.columns_max_h
    one = floor_height(theme, "steps", {"items": [{"title": "步", "body": "一行"}]}, ctx)
    two = floor_height(theme, "steps", {"items": [{"title": "步", "body": ["一行", "兩行"]}]}, ctx)
    assert 1.5 < one < two <= theme.limits.steps_max_h


# ---- 圖不被壓扁：讀得清楚的下限與卡片欄寬上限 ----

BARS4 = {
    "type": "bar",
    "categories": ["甲", "乙", "丙", "丁"],
    "series": [{"name": "誤差", "values": [2445, 2429, 2100, 1900]}],
}


def test_bar_chart_floor_gives_every_bar_a_legible_row(theme: Theme) -> None:
    """橫條圖每根長條至少 `chart-min-row-h`：長條多的圖下限跟著長，多系列每多一條再加一條的高。"""
    ctx = Context(assets=TEMPLATE)
    few = floor_height(theme, "chart", BARS4, ctx)
    many = floor_height(
        theme,
        "chart",
        {**BARS4, "categories": list("甲乙丙丁戊己"), "series": [{"name": "誤", "values": [1] * 6}]},
        ctx,
    )
    two = floor_height(
        theme, "chart", {**BARS4, "series": [{"name": "一", "values": [1] * 4}, {"name": "二", "values": [2] * 4}]}, ctx
    )
    assert few >= 4 * theme.limits.chart_min_row_h
    assert many - few == pytest.approx(2 * theme.limits.chart_min_row_h)
    assert two > few


def test_column_and_scatter_floor_keep_the_plot_area_legible(theme: Theme) -> None:
    ctx = Context(assets=TEMPLATE)
    assert floor_height(theme, "chart", CHART, ctx) >= theme.limits.chart_min_plot_h
    scatter = {"x_axis": {"title": "橫"}, "y_axis": {"title": "縱"}, "items": [{"label": "甲", "x": 1, "y": 2}]}
    assert floor_height(theme, "scatter", scatter, ctx) >= theme.limits.chart_min_plot_h


def test_page_that_would_squeeze_a_chart_stops_instead(theme: Theme) -> None:
    """圖與別的區塊搶不到讀得清楚的高度時停在建置、點名圖，不畫出壓成幾條細線的圖。"""
    ctx = Context(assets=TEMPLATE, avail=3.0)
    main: list[tuple[str, dict[str, Any]]] = [("chart", BARS4), ("table", TABLE)]
    with pytest.raises(SpecError, match="區塊疊起來最矮也要"):
        engine._shares(theme, main, 3.0, GAP, engine._floors(theme, main, ctx))


def test_chart_taller_than_the_page_names_the_fix(theme: Theme) -> None:
    ctx = Context(assets=TEMPLATE, avail=3.0)
    many = {**BARS4, "categories": [f"類{i}" for i in range(12)], "series": [{"name": "數", "values": [1] * 12}]}
    with pytest.raises(SpecError, match=r"橫條圖要讀得清楚至少.*減少類別"):
        floor_height(theme, "chart", many, ctx)


def test_side_column_wider_than_the_cap_stops_and_names_the_line(theme: Theme) -> None:
    """卡片欄最寬 `side-max-frac`：寬到把圖擠成一小塊時停下，點名決定欄寬的那一行。"""
    long_line = "這是一行寫得太長太長太長太長太長太長太長太長太長太長的說明"
    side = [{"kind": "blue", "title": "結論", "body": [long_line]}]
    with pytest.raises(SpecError, match=r"超過內容寬.*40%.*這是一行寫得太長"):
        floor_height(theme, "chart", {**CHART, "side": side}, Context(assets=TEMPLATE))
    ok = [{"kind": "blue", "title": "結論", "body": ["短短一行"]}]
    assert floor_height(theme, "chart", {**CHART, "side": ok}, Context(assets=TEMPLATE)) > 0
