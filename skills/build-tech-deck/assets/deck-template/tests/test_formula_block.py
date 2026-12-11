"""`formula` 區塊：算式面板的內容、置中、高度依內容、建置時的欄位檢查與大綱、JSON Schema。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import one_slide
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

from deckstyle import lint, outline, schema
from deckstyle.blocks import REGISTRY
from deckstyle.blocks.formula import formula_box_h
from deckstyle.spec import SpecError, validate
from deckstyle.theme import Theme

Build = Callable[..., Path]

FULL: dict[str, Any] = {
    "title": "漏刷率",
    "expr": "漏刷率 ＝ 漏刷次數 ÷ 掃碼總次數",
    "plug": "第 4 週：12 ÷ 1,500 ＝ 0.8%",
    "terms": [
        {"sym": "漏刷次數", "means": "該掃的碼沒掃到的次數"},
        {"sym": "掃碼總次數", "means": "該週所有進站事件"},
    ],
    "kind": "blue_fill",
}


def _shapes(path: Path) -> list[Any]:
    return list(Presentation(str(path)).slides[1].shapes)


def _text(shapes: list[Any], needle: str) -> Any:
    return next(s for s in shapes if s.has_text_frame and needle in s.text_frame.text)


def test_formula_draws_each_part_with_its_own_weight_and_size(build_spec: Build, theme: Theme) -> None:
    """名稱、算式、代入數字、符號與白話各一個文字框：算式粗體大字，代入數字一般字，白話灰字。"""
    path = build_spec(one_slide([("formula", FULL)]))
    assert lint.lint_wrap(path) == []
    shapes = _shapes(path)
    expr_run = _text(shapes, "＝ 漏刷次數 ÷").text_frame.paragraphs[0].runs[0]
    assert expr_run.font.bold and expr_run.font.size == Pt(theme.size("formula", "expr"))
    plug_run = _text(shapes, "12 ÷ 1,500").text_frame.paragraphs[0].runs[0]
    assert not plug_run.font.bold and plug_run.font.size == Pt(theme.size("formula", "plug"))
    sym_run = _text(shapes, "漏刷次數").text_frame.paragraphs[0].runs[0]
    means_run = _text(shapes, "沒掃到").text_frame.paragraphs[0].runs[0]
    assert sym_run.font.bold and not means_run.font.bold
    assert means_run.font.color.rgb == theme.gray


def test_formula_is_centered_and_its_panel_matches_the_content_box(build_spec: Build, theme: Theme) -> None:
    """面板與版心等寬、每段文字置中；符號說明少於三項時整排仍置中，不靠左。"""
    shapes = _shapes(build_spec(one_slide([("formula", FULL)])))
    panel = next(
        s for s in shapes if s.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and not s.has_text_frame or not s.text_frame.text
    )
    assert panel.auto_shape_type == MSO_SHAPE.ROUNDED_RECTANGLE
    assert panel.left == pytest.approx(theme.layout.left * 914400, abs=2)
    assert panel.width == pytest.approx(theme.layout.width * 914400, abs=2)
    for needle in ("漏刷率 ＝", "12 ÷ 1,500", "漏刷次數"):
        assert _text(shapes, needle).text_frame.paragraphs[0].alignment == PP_ALIGN.CENTER
    left = _text(shapes, "該掃的碼")
    right = _text(shapes, "該週所有")
    group_mid = (left.left + right.left + right.width) / 2
    assert group_mid == pytest.approx(panel.left + panel.width / 2, abs=Pt(1))


def test_formula_panel_corners_follow_the_design_radius(build_spec: Build, theme: Theme) -> None:
    """圓角取 geometry.radius-pt，和卡片一致，不是形狀預設的大圓角。"""
    shapes = _shapes(build_spec(one_slide([("formula", FULL)])))
    panel = next(
        s
        for s in shapes
        if s.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and s.auto_shape_type == MSO_SHAPE.ROUNDED_RECTANGLE
    )
    assert panel.adjustments[0] == pytest.approx(theme.radius_pt / 72 / (panel.height / 914400), rel=1e-3)


def test_formula_height_follows_its_content(theme: Theme) -> None:
    """只寫算式就是一行高；每多一段（名稱、代入數字、符號說明）或多一行，面板就高一點。"""
    bare = formula_box_h(theme, {"expr": "甲 ＝ 乙 ÷ 丙"})
    assert bare < 1.0
    assert formula_box_h(theme, {"expr": "甲 ＝ 乙 ÷ 丙", "title": "名稱"}) > bare
    assert formula_box_h(theme, {"expr": "甲 ＝ 乙 ÷ 丙", "plug": "1 ÷ 2"}) > bare
    assert formula_box_h(theme, {"expr": ["甲 ＝ 乙", "乙 ＝ 丙"]}) > bare
    one = formula_box_h(theme, {"expr": "式", "terms": [{"sym": "甲", "means": "一行"}]})
    two = formula_box_h(theme, {"expr": "式", "terms": [{"sym": "甲", "means": ["一行", "兩行"]}]})
    assert two > one > bare
    assert formula_box_h(theme, FULL) < 3.0


def test_formula_panel_only_wraps_the_expression(theme: Theme) -> None:
    """面板是輔助：上下內距只包住算式，不留出和第二張主圖一樣高的空白。"""
    from deckstyle.measure import line_height

    kw = {"expr": ["甲 ＝ 乙", "乙 ＝ 丙"]}
    content = 2 * line_height(theme.size("formula", "expr"), theme.type.line_em, 1.15)
    assert formula_box_h(theme, kw) - content == pytest.approx(0.16, abs=0.01)


def test_formula_stacks_under_a_chart_without_overflowing(build_spec: Build, theme: Theme) -> None:
    """疊在圖下面：面板只拿包住算式的高度，其餘給圖；整頁不超出可用範圍。"""
    chart = {"categories": ["甲", "乙"], "series": [{"name": "數量", "values": [1, 2]}], "type": "column"}
    expr = ["甲 ＝ 乙", "乙 ＝ 丙"]
    path = build_spec(one_slide([("chart", chart), ("formula", {"expr": expr})]))
    assert lint.lint_wrap(path) == []
    shapes = _shapes(path)
    panel = next(
        s
        for s in shapes
        if s.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and s.auto_shape_type == MSO_SHAPE.ROUNDED_RECTANGLE
    )
    assert panel.height == pytest.approx(formula_box_h(theme, {"expr": expr}) * 914400, abs=2000)
    assert panel.height < Inches(theme.layout.bottom - theme.layout.top) / 4


def test_formula_draws_no_connector_lines(build_spec: Build) -> None:
    """面板靠淡底與留白分段，不畫分隔線。"""
    shapes = _shapes(build_spec(one_slide([("formula", FULL)])))
    assert [s for s in shapes if s.shape_type == MSO_SHAPE_TYPE.LINE] == []


def test_formula_expr_may_be_two_lines(build_spec: Build) -> None:
    """分段式或兩式並列：expr 寫成清單，各行各自置中、各自守字數上限。"""
    path = build_spec(one_slide([("formula", {"expr": ["準確率 ＝ 猜對 ÷ 全部", "精確率 ＝ 抓對 ÷ 抓到"]})]))
    assert lint.lint_wrap(path) == []
    box = _text(_shapes(path), "準確率")
    assert [p.text for p in box.text_frame.paragraphs] == ["準確率 ＝ 猜對 ÷ 全部", "精確率 ＝ 抓對 ÷ 抓到"]


@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"title": "名稱"}, "缺必填欄位 expr"),
        ({"expr": "甲", "extra": 1}, "未知欄位 extra"),
        ({"expr": ["一", "二", "三"]}, "expr 最多 2 行，這裡有 3 行"),
        ({"expr": "甲", "plug": ["一", "二", "三"]}, "plug 最多 2 行，這裡有 3 行"),
        ({"expr": "甲", "terms": [{"sym": str(i), "means": "白話"} for i in range(6)]}, "terms 最多 5 項，這裡有 6 項"),
        ({"expr": "甲", "terms": [{"sym": "乙", "means": ["一", "二", "三"]}]}, r"terms\[1\] 的 means 最多 2 行"),
        ({"expr": "甲", "terms": [{"sym": "乙"}]}, "缺必填欄位 means"),
        ({"expr": "甲", "terms": [{"means": "白話"}]}, "缺必填欄位 sym"),
        ({"expr": "甲", "kind": "magenta"}, "kind"),
        ({"expr": 3}, "expr"),
        ({"expr": "甲", "h": 2}, "h"),
    ],
)
def test_formula_spec_errors(kw: dict[str, Any], message: str) -> None:
    spec = one_slide([("formula", kw)])
    with pytest.raises(SpecError, match=message):
        validate(spec)


def test_formula_outline_keeps_every_part() -> None:
    """大綱（給人讀的 Markdown）保留名稱、算式、代入數字與每個符號的白話。"""
    text = REGISTRY["formula"].outline(FULL)
    for part in ("漏刷率", "漏刷率 ＝ 漏刷次數 ÷ 掃碼總次數", "12 ÷ 1,500", "漏刷次數", "該週所有進站事件"):
        assert part in text


def test_formula_is_listed_as_a_text_block_not_an_exhibit() -> None:
    """算式面板是輔助：一頁只有它時，故事線會標「沒有圖或表」。"""
    block = REGISTRY["formula"]
    assert not block.exhibit and not block.data and block.placement == "flow"
    spec = one_slide([("formula", FULL)], "漏刷率以漏刷次數除以掃碼總次數計算")
    assert "沒有圖或表" in outline.storyline(spec)


def test_formula_in_json_schema_uses_kebab_keys_and_kind_enum() -> None:
    block = next(
        b for b in schema.spec_schema()["$defs"]["block"]["oneOf"] if b["properties"]["block"]["const"] == "formula"
    )
    assert set(block["properties"]) == {"block", "expr", "title", "plug", "terms", "kind"}
    assert block["required"] == ["block", "expr"]
    assert block["properties"]["terms"]["items"]["required"] == ["sym", "means"]
    assert "blue_fill" in block["properties"]["kind"]["enum"]
