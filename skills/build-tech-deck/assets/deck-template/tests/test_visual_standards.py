"""主流圖表與表格規則（IBCS、Schwabish、英國政府 Analysis Function、Few、Knaflic）與生成式套路的檢查。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import one_slide
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn

from deckstyle import lint
from deckstyle.blocks.table import numeric_column
from deckstyle.spec import SpecError

Build = Callable[..., Path]

BAR = {"type": "bar", "categories": ["甲", "乙"], "series": [{"name": "件數", "values": [9, 4]}]}
BENCH = {
    "groups": [
        {"title": "延遲（分鐘，越低越好）", "categories": ["改善前", "改善後"], "values": [480, 0.8]},
        {"title": "漏刷率（越低越好）", "categories": ["改善前", "改善後"], "values": [0.06, 0.008], "fmt": "0.0%"},
    ],
    "thesis": [{"kind": "green", "title": "已驗證", "body": ["單線兩週試點"]}],
}


def _charts(path: Path) -> list[Any]:
    return [sh.chart for sh in Presentation(str(path)).slides[1].shapes if sh.has_chart]


def _val_ax(chart: Any) -> Any:
    return chart._chartSpace.find(".//" + qn("c:valAx"))


# ---- 圖表：資料標籤取代數值軸、長條從 0 起算、圓餅有上限 ----


def test_labeled_bars_drop_value_axis_and_gridlines(build_spec: Build) -> None:
    """IBCS SI 3.1：每根長條都標了數值，數值軸與格線只是重複。"""
    (chart,) = _charts(build_spec(one_slide([("chart", BAR)])))
    ax = _val_ax(chart)
    assert ax.find(qn("c:tickLblPos")).get("val") == "none"
    assert ax.find(qn("c:majorGridlines")) is None


def test_unlabeled_and_line_charts_keep_the_value_axis(build_spec: Build) -> None:
    line = {**BAR, "type": "line"}
    plain = {**BAR, "labels": False}
    for kw in (line, plain):
        (chart,) = _charts(build_spec(one_slide([("chart", kw)])))
        assert _val_ax(chart).find(qn("c:tickLblPos")).get("val") != "none"


def test_bar_category_labels_do_not_wrap(build_spec: Build) -> None:
    (chart,) = _charts(build_spec(one_slide([("chart", BAR)])))
    body = chart._chartSpace.find(".//" + qn("c:catAx")).find(qn("c:txPr")).find(qn("a:bodyPr"))
    assert body.get("wrap") == "none"


@pytest.mark.parametrize("kind", ["column", "bar"])
def test_bars_start_at_zero(build_spec: Build, kind: str) -> None:
    with pytest.raises(SpecError, match="從 0 起算"):
        build_spec(one_slide([("chart", {**BAR, "type": kind, "vmin": 3})]))


def test_line_chart_may_start_above_zero(build_spec: Build) -> None:
    build_spec(one_slide([("chart", {**BAR, "type": "line", "vmin": 3})]))


def test_pie_is_capped_at_five_slices(build_spec: Build) -> None:
    cats = list("甲乙丙丁戊己")
    pie = {"type": "pie", "categories": cats, "series": [{"name": "占比", "values": [1] * 6}]}
    with pytest.raises(SpecError, match="橫條圖"):
        build_spec(one_slide([("chart", pie)]))


# ---- bench-chart：原生橫條圖，長度由數值算出 ----


def test_bench_chart_draws_one_native_bar_chart_per_group(build_spec: Build) -> None:
    charts = _charts(build_spec(one_slide([("bench_chart", BENCH)])))
    assert len(charts) == 2
    values = [list(c.plots[0].series[0].values) for c in charts]
    assert values == [[480, 0.8], [0.06, 0.008]]


def test_bench_chart_rejects_hand_written_ratios(build_spec: Build) -> None:
    legacy = {"groups": [{"title": "延遲", "bars": [{"label": "前", "ratio": 1, "value": "480"}]}], "thesis": []}
    with pytest.raises(SpecError, match="categories"):
        build_spec(one_slide([("bench_chart", legacy)]))


def test_bench_chart_values_match_categories(build_spec: Build) -> None:
    bad = {**BENCH, "groups": [{"title": "延遲", "categories": ["前", "後"], "values": [1]}]}
    with pytest.raises(SpecError, match="一樣多"):
        build_spec(one_slide([("bench_chart", bad)]))


# ---- 右側論證欄：註記不畫外框 ----


def test_side_notes_are_text_not_boxes(build_spec: Build) -> None:
    side = [{"kind": "green", "title": "怎麼看", "body": "每根長條是一週平均"}]
    slide = Presentation(str(build_spec(one_slide([("chart", {**BAR, "side": side})])))).slides[1]
    autoshapes = [sh for sh in slide.shapes if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE]
    assert autoshapes == []
    assert any(sh.has_text_frame and sh.text_frame.text.startswith("怎麼看") for sh in slide.shapes)


# ---- 表格：表頭下緣線、只畫橫線、數字靠右 ----


def test_table_has_no_vertical_rules_or_header_band(build_spec: Build) -> None:
    rows = [["項目", "件數"], ["撞單", "52"], ["跳站", "31"]]
    slide = Presentation(str(build_spec(one_slide([("table", {"rows": rows, "col_w": [2, 1]})])))).slides[1]
    (frame,) = [sh for sh in slide.shapes if sh.has_table]
    for row in frame.table.rows:
        for cell in row.cells:
            tc_pr = cell._tc.tcPr
            for side in ("a:lnL", "a:lnR"):
                assert tc_pr.find(qn(side)).find(qn("a:noFill")) is not None
            assert tc_pr.find(qn("a:solidFill")) is None  # 不填底色、不做斑馬紋
    head = frame.table.cell(0, 1).text_frame.paragraphs[0]
    assert head.alignment is not None and head.alignment.name == "RIGHT"  # 數字欄連同表頭靠右


@pytest.mark.parametrize(
    ("body", "numeric"),
    [(["52", "1,200", "6.0%"], True), (["< 1 分", "約 480", "−3"], True), (["撞單", "52"], False)],
)
def test_numeric_column_detection(body: list[str], numeric: bool) -> None:
    rows = [["欄"], *([v] for v in body)]
    assert numeric_column(rows, 0) is numeric


# ---- 生成式套路 ----


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("這不是工具，而是夥伴", "否定對比"),
        ("不只是看板，更是決策依據", "否定對比"),
        ("綜上所述，導入可行", "總結套語"),
        ("全廠閉環管理", "口號用語"),
        ("上線完成 🚀", "表情符號"),
        ("驗收通過 ✅", "表情符號"),
    ],
)
def test_scan_flags_generated_patterns(text: str, label: str) -> None:
    assert any(found == label for found, _ in lint.scan_names(text))


@pytest.mark.parametrize("text", ["不是每台機台都要改造", "通過 ✓ 未過 ✗", "撞單在雲端判定當下攔截"])
def test_scan_leaves_plain_statements(text: str) -> None:
    assert lint.scan_names(text) == []


def test_spoken_patterns_are_fine_in_notes(build_spec: Build) -> None:
    path = build_spec(one_slide([("note", {"lines": ["x"]})], notes="總而言之，這不是成本，而是投資"))
    assert lint.lint_names(path) == []


def test_bold_label_lists_are_flagged(build_spec: Build) -> None:
    card = {"title": "現況", "body": ["**時效**：隔天才發現", "**防錯**：事後才檢核"]}
    issues = lint.lint_names(build_spec(one_slide([("cards", {"items": [card]})])))
    assert [i["type"] for i in issues] == ["粗體標頭條列"]
    assert "表格" in lint.format_names(issues[0])


def test_single_bold_lead_is_fine(build_spec: Build) -> None:
    assert lint.lint_names(build_spec(one_slide([("note", {"lines": ["**結論**：可以上線"]})]))) == []
