"""區塊的最矮高度（`Block.floor`）：引擎先保證下限再均分，右側卡片不壓疊；放不下就停在建置，不畫出重疊的頁面。"""

from __future__ import annotations

from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from conftest import one_slide
from pptx import Presentation
from pptx.util import Emu

from deckstyle import engine
from deckstyle.blocks import REGISTRY, Context, floor_height, planned_height
from deckstyle.draw import _NOTE_GAP_MIN, stack_need
from deckstyle.spec import SpecError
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


def _side_boxes(path: Path, theme: Theme) -> list[Any]:
    """右側卡片欄的文字框，由上而下。"""
    slide = list(Presentation(str(path)).slides)[1]
    edge = Emu(int((theme.layout.right - theme.layout.side_w - 0.5) * 914400))
    boxes = [s for s in slide.shapes if s.has_text_frame and s.left >= edge and s.text_frame.text.startswith("結論")]
    return sorted(boxes, key=lambda s: s.top)


def test_stack_need_is_the_notes_plus_the_minimum_gaps(theme: Theme) -> None:
    items = SIDE3
    one = stack_need(theme, 3.0, items[:1], False)
    three = stack_need(theme, 3.0, items, False)
    assert three == pytest.approx(3 * one + 2 * _NOTE_GAP_MIN)
    assert stack_need(theme, 3.0, [], False) == 0.0


def test_card_stack_that_cannot_fit_stops_instead_of_overlapping(build_spec: Build) -> None:
    """卡片太多、圖又被擠到放不下：建置停下並說明怎麼改，不畫出互相壓到的卡片。"""
    many = [{"kind": "blue", "title": f"結論{i}", "body": ["說明一", "說明二", "說明三"]} for i in range(8)]
    with pytest.raises(SpecError, match="放不下|超出可用範圍"):
        build_spec(one_slide([("chart", {**CHART, "side": many})]))


def test_engine_reserves_the_side_stack_before_sharing_the_rest(build_spec: Build, theme: Theme) -> None:
    """圖與欄位區塊同頁：均分的份額放不下卡片時，圖先拿到卡片所需的高度，讓得出來的欄位區塊讓，卡片互不壓疊。"""
    path = build_spec(one_slide([("chart", {**CHART, "side": SIDE3}), ("columns", COLS)]))
    boxes = _side_boxes(path, theme)
    assert len(boxes) == 3
    for upper, lower in pairwise(boxes):
        assert lower.top >= upper.top + upper.height - Emu(10), "卡片壓到下一張"


def test_a_block_held_at_its_floor_takes_back_the_height_nobody_else_uses(theme: Theme) -> None:
    """圖表拿下限、同頁的公式區塊依內容取高度後，剩下的高度還給撐得開的圖表，不讓頁面空著。"""
    main = [("chart", {**CHART, "side": SIDE3}), ("formula", FORMULA)]
    ctx = Context(assets=Path("."))
    avail = 5.15
    chart_h, formula_h = engine._shares(theme, main, avail, 0.18, ctx)
    assert chart_h >= floor_height(theme, "chart", main[0][1], ctx) - 1e-6
    assert chart_h + formula_h + 0.18 == pytest.approx(avail)


def test_shares_give_a_block_its_floor_and_split_the_rest(theme: Theme) -> None:
    main = [("chart", {**CHART, "side": SIDE3}), ("columns", COLS)]
    ctx = Context(assets=Path("."), side_min=0.0)
    avail = 5.15  # 內容區全高：圖與欄位區塊均分各 2.49 吋，圖放不下三張卡片（3.0 吋）
    shares = engine._shares(theme, main, avail, 0.18, ctx)
    floors = [floor_height(theme, k, kw, ctx) for k, kw in main]
    assert floors[0] > 0 and floors[1] > 0
    assert all(s >= f - 1e-6 for s, f in zip(shares, floors, strict=True))
    assert sum(shares) + 0.18 == pytest.approx(avail)
    assert (avail - 0.18) / 2 < floors[0]
    assert shares[1] < theme.limits.columns_max_h


def _legacy_shares(theme: Theme, main: list[tuple[str, dict[str, Any]]], avail: float, gap: float) -> list[float]:
    """下限功能之前的分配演算法：沒有下限的頁面，新演算法必須與它逐位相同。"""
    fixed = {
        i: planned_height(theme, k, kw, avail) for i, (k, kw) in enumerate(main) if REGISTRY[k].placement == "fixed"
    }
    rem = max(0.5, avail - sum(fixed.values()) - gap * max(0, len(main) - 1))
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


TABLE = {"col_w": [1, 1], "rows": [["項目", "數值"], ["甲", "1"], ["乙", "2"], ["丙", "3"], ["丁", "4"]]}
FORMULA = {"expr": "誤差 ＝ 實際 − 預測", "terms": [{"sym": "實際", "means": "日報"}, {"sym": "預測", "means": "模型"}]}
FLOOR_FREE_PAGES = [
    [("chart", CHART), ("chart", CHART)],
    [("chart", CHART), ("formula", FORMULA)],
    [("table", TABLE), ("formula", FORMULA)],
    [("chart", CHART), ("table", TABLE), ("formula", FORMULA)],
    [("table", TABLE), ("table", TABLE), ("table", TABLE)],
    [("chart", CHART), ("note", {"lines": ["結語"]})],
]


@pytest.mark.parametrize("main", FLOOR_FREE_PAGES)
@pytest.mark.parametrize("avail", [3.0, 4.4, 5.15])
def test_shares_without_floors_match_the_previous_allocation(
    main: list[tuple[str, dict[str, Any]]], avail: float, theme: Theme
) -> None:
    """沒有下限的頁面，高度分配和從前逐位相同：只有內容用不完份額的區塊先拿自己要的、其餘均分；
    內容比份額高的區塊（如放不下的表格）不提前結算，維持留在均分裡。"""
    ctx = Context(assets=Path("."))
    new = engine._shares(theme, main, avail, 0.18, ctx)
    assert new == pytest.approx(_legacy_shares(theme, main, avail, 0.18))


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
        ("shots", {"items": [{"image": "screens/sample.png", "title": "畫面"}], "side": SIDE3}),
        ("shots", {"items": [{"image": "screens/sample.png", "title": "畫面"}], "side": SIDE3, "figure": True}),
    ],
)
def test_blocks_with_a_side_column_declare_the_stack_as_their_floor(
    kind: str, kw: dict[str, Any], theme: Theme
) -> None:
    ctx = Context(assets=Path("."))
    assert REGISTRY[kind].floor is not None
    assert (
        floor_height(theme, kind, kw, ctx) >= stack_need(theme, 2.0, SIDE3, kind in ("bench_chart", "arch_graph")) * 0.5
    )
    without = {k: v for k, v in kw.items() if k not in ("side", "thesis", "side_thesis")}
    if kind == "bench_chart":
        without["thesis"] = []
    assert floor_height(theme, kind, without, ctx) == 0.0


def test_columns_and_steps_floors_follow_their_text(theme: Theme) -> None:
    ctx = Context(assets=Path("."))
    short = floor_height(theme, "columns", {"cols": [{"title": "欄", "items": ["一"]}]}, ctx)
    longer = floor_height(theme, "columns", {"cols": [{"title": "欄", "items": ["一", "二", "三"]}]}, ctx)
    assert 0.72 < short < longer <= theme.limits.columns_max_h
    one = floor_height(theme, "steps", {"items": [{"title": "步", "body": "一行"}]}, ctx)
    two = floor_height(theme, "steps", {"items": [{"title": "步", "body": ["一行", "兩行"]}]}, ctx)
    assert 1.5 < one < two <= theme.limits.steps_max_h


def test_blocks_without_a_floor_declare_none() -> None:
    """文字區塊與表格依內容取高度、沒有壓疊的風險：不宣告下限。"""
    for name in ("banner", "cards", "kpi", "formula", "note", "table", "flow", "references"):
        assert REGISTRY[name].floor is None, name
