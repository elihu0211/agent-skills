"""圖表與表格規則（依據見 sources.md〈用色、圖表與用語〉）、字級表、WCAG 對比、無框註記與生成式套路的檢查。"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import fields
from pathlib import Path
from typing import Any

import pytest
from conftest import one_slide
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches

from deckstyle import brand, design, lint
from deckstyle.blocks.table import numeric_column
from deckstyle.measure import text_width_in
from deckstyle.spec import SEMANTIC, SpecError
from deckstyle.theme import Theme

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
    """每根長條都標了數值，數值軸與格線只是重複。"""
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
    assert lint.lint_names(build_spec(one_slide([("note", {"lines": ["**撞單**：試點四週攔下 37 次"]})]))) == []


# ---- 標題寫成論點：問句、自問自答、後設描述、佔位文字與標籤式標題 ----


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("為什麼工時總是對不上？", "問句"),
        ("工時對不上?", "問句"),
        ("怎麼看：每列一張工單", "自問自答"),
        ("答案是缺少即時回報", "自問自答"),
        ("本頁說明試點成效", "後設描述"),
        ("下圖顯示工時誤報最多", "後設描述"),
        ("換成實際程式的截圖", "佔位文字"),
        ("TODO 補數字", "佔位文字"),
    ],
)
def test_scan_flags_unargued_text(text: str, label: str) -> None:
    assert any(found == label for found, _ in lint.scan_names(text))


@pytest.mark.parametrize(
    "text",
    ["Do slides hurt learning? A review", "https://example.com/?q=1", "分波如何決定由兩軸的數值算出"],
)
def test_scan_leaves_english_questions_and_mid_sentence_words(text: str) -> None:
    """英文書目與網址裡的問號不算問句；「如何」只在行首才算自問自答。"""
    assert lint.scan_names(text) == []


def test_placeholder_is_flagged_in_notes(build_spec: Build) -> None:
    path = build_spec(one_slide([("note", {"lines": ["x"]})], notes="待補：試點數字"))
    assert [i["type"] for i in lint.lint_names(path)] == ["佔位文字"]


def test_questions_are_fine_in_notes(build_spec: Build) -> None:
    path = build_spec(one_slide([("note", {"lines": ["x"]})], notes="為什麼要先推 A 線？因為改造最少。"))
    assert lint.lint_names(path) == []


@pytest.mark.parametrize(
    ("blocks", "title", "found"),
    [
        ([("note", {"lines": ["已驗證"]})], "標題", "已驗證"),
        ([("cards", {"items": [{"title": "選它的理由", "body": "唯一能進站攔截"}]})], "標題", "選它的理由"),
        ([("banner", {"kind": "green", "title": "請求：核准試點預算"})], "標題", "請求：核准試點預算"),
        ([("note", {"lines": ["x"]})], "三案比較：只有雙碼能攔截", "三案比較：只有雙碼能攔截"),
    ],
)
def test_label_titles_are_flagged(build_spec: Build, blocks: Any, title: str, found: str) -> None:
    issues = lint.lint_names(build_spec(one_slide(blocks, title=title)))
    assert [(i["type"], i["text"]) for i in issues] == [("標籤式標題", found)]
    assert "短結論" in lint.format_names(issues[0])


def test_table_headers_are_not_label_titles(build_spec: Build) -> None:
    """表頭本來就是分類詞：「結論」「理由」寫在表格裡不算標籤式標題。"""
    rows = [["段落", "結論", "理由"], ["做法", "雙碼掃描", "唯一能進站攔截"]]
    assert lint.lint_names(build_spec(one_slide([("table", {"rows": rows, "col_w": [1, 2, 2]})]))) == []


# ---- 字級表：整份簡報只用幾階，相差零點幾 pt 的字級不再出現 ----

#: `type` 裡不是字級的值：行高與行距的倍數、字距、段距
_MULTIPLIERS = {
    *("title_line", "title_tracking", "subtitle_line", "line_em", "para_gap"),
    *("line_spacing", "title_spacing", "en_spacing", "body_spacing"),
}


def _walk(shapes: Any) -> Iterator[Any]:
    for sh in shapes:
        yield sh
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _walk(sh.shapes)


def test_every_design_size_is_a_scale_step(theme: Theme) -> None:
    """design.yml 的字級都落在字級表上；封面的架構縮影是縮小的圖，例外。"""
    steps = set(theme.design.scale.values())
    sizes = {f.name: getattr(theme.type, f.name) for f in fields(theme.type) if f.name not in _MULTIPLIERS}
    for block, table in theme.design.blocks.items():
        if block == "cover-figure":
            continue
        for name, value in table.items():
            for i, pt in enumerate(value if isinstance(value, tuple) else (value,)):
                sizes[f"{block}.{name}[{i}]"] = pt
    assert {k: v for k, v in sizes.items() if v not in steps} == {}


@pytest.mark.parametrize("deck", ["template_pptx", "gallery_pptx"])
def test_template_content_pages_use_only_scale_steps(deck: str, request: pytest.FixtureRequest, theme: Theme) -> None:
    """範本內容頁實際寫進 PPTX 的字級（文字框與表格）都在字級表上；圖鑑的字級覆寫也不例外。"""
    pptx: Path = request.getfixturevalue(deck)
    found: set[float] = set()
    for slide in list(Presentation(str(pptx)).slides)[1:]:  # 封面的架構縮影不跟字級表
        for sh in _walk(slide.shapes):
            frames = [c.text_frame for row in sh.table.rows for c in row.cells] if sh.has_table else []
            frames += [sh.text_frame] if sh.has_text_frame else []
            found |= {r.font.size.pt for tf in frames for p in tf.paragraphs for r in p.runs if r.font.size}
    assert found <= set(theme.design.scale.values())


# ---- WCAG 2.2 對比：小字 4.5:1；淡化資料看得見又不和強調色搶 ----

_SEVEN = {
    "ink": "#0F172A",
    "white": "#FFFFFF",
    "slate": "#475569",
    "blue": "#1E3A5F",
    "green": "#059669",
    "amber": "#D97706",
    "rose": "#E11D48",
}


def _brand(**extra: str) -> brand.Brand:
    return brand.parse({"color": {"palette": {**_SEVEN, **extra}}, "typography": {"base": "Source Sans 3"}})


def test_template_brand_meets_contrast(theme: Theme) -> None:
    assert brand.contrast_issues(theme.brand) == []


def test_derived_palette_meets_contrast() -> None:
    """只寫七個基準色時推導出的頁尾灰、淡化灰與 -text 都達標（舊的 72% 混色只有 3.5:1）。"""
    assert brand.contrast_issues(_brand()) == []


def test_written_low_contrast_colors_are_reported() -> None:
    issues = brand.contrast_issues(_brand(**{"slate-mute": "#64748B", "slate-dim": "#CBD5E1"}))
    assert {i.split()[0] for i in issues} == {"slate-mute", "slate-dim"}


def test_dim_stays_lighter_than_every_accent(theme: Theme) -> None:
    """淡化的長條比每個語義色都淺，強調靠亮度就跳得出來，不只靠色相。"""
    dim = f"#{theme.dim}"
    for kind in SEMANTIC:
        assert brand._brand_common.contrast_ratio(dim, f"#{theme.tones[kind].line}") > 1.0
        assert _luminance(dim) > _luminance(f"#{theme.tones[kind].line}")


def _luminance(color: str) -> float:
    return brand._brand_common.contrast_ratio(color, "#000000")


def test_badge_digits_reach_text_contrast(theme: Theme) -> None:
    from deckstyle.draw import badge_look

    for kind in (*SEMANTIC, "dark", "solid_dark", "gray", None):
        look = badge_look(theme, kind)
        assert brand._brand_common.contrast_ratio(f"#{look['ink']}", f"#{look['fill']}") >= 4.5, kind


# ---- 文字卡片畫成無框註記；墨底只留給一頁唯一的終點 ----


def _autoshapes(path: Path) -> list[Any]:
    return [sh for sh in _walk(Presentation(str(path)).slides[1].shapes) if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE]


def test_cards_are_notes_without_boxes(build_spec: Build) -> None:
    items = [{"kind": "red", "title": "甲", "body": "一行"}, {"kind": "gray", "title": "乙", "body": "一行"}]
    assert _autoshapes(build_spec(one_slide([("cards", {"items": items})]))) == []


def test_swimlane_thesis_has_no_boxes(build_spec: Build) -> None:
    lanes = [{"name": "現場"}, {"name": "雲端"}]
    steps = [{"lane": 0, "title": "掃碼"}, {"lane": 1, "title": "判定"}]
    thesis = [{"kind": "green", "title": "系統判", "body": "同輸入同結果"}]
    shapes = _autoshapes(build_spec(one_slide([("swimlane", {"lanes": lanes, "steps": steps, "thesis": thesis})])))
    assert not [sh for sh in shapes if sh.has_text_frame and "系統判" in sh.text_frame.text]


def test_timeline_keeps_ink_fill_for_the_named_endpoint_only(build_spec: Build, theme: Theme) -> None:
    phases = [{"time": "第 1 月", "title": "盤點"}, {"time": "第 2 月", "title": "定版", "kind": "solid_dark"}]
    shapes = _autoshapes(
        build_spec(one_slide([("timeline_diagram", {"tracks": [{"title": "上線", "phases": phases}]})]))
    )
    inked = [sh.text_frame.text for sh in shapes if sh.fill.type == 1 and sh.fill.fore_color.rgb == theme.ink]
    assert inked == ["定版"]


# ---- 置中：不靠開檔程式怎麼算內距 ----


def _centered(path: Path) -> Iterator[Any]:
    """整份簡報裡水平與垂直都置中的方框文字。"""
    for slide in Presentation(str(path)).slides:
        for sh in slide.shapes:
            if sh.is_placeholder or not sh.has_text_frame or not sh.text_frame.text.strip():
                continue
            tf = sh.text_frame
            if tf.vertical_anchor == MSO_ANCHOR.MIDDLE and tf.paragraphs[0].alignment == PP_ALIGN.CENTER:
                yield sh


def test_centered_text_carries_no_insets_of_its_own(gallery_pptx: Path, template_pptx: Path) -> None:
    """macOS 預覽把內距算兩次，置中的字會偏右下：左右不寫內距，上下至多留徽章往下推的差額。"""
    boxes = [*_centered(gallery_pptx), *_centered(template_pptx)]
    assert len(boxes) > 20
    for sh in boxes:
        tf = sh.text_frame
        assert tf.margin_left == tf.margin_right == 0, tf.text
        assert min(tf.margin_top, tf.margin_bottom) == 0, tf.text


@pytest.mark.parametrize(("sides", "kept"), [(1, False), (2, True)])
def test_centered_box_text_still_keeps_clear_of_the_border(build_spec: Build, sides: int, kept: bool) -> None:
    """不寫內距之後，零折行檢查仍要替框線留空白：只夠留一側就擋下，左右各留 `box-pad` 才通過。"""
    title, cfg = "已全數扣留案件", design.load().lint
    graph = {"nodes": [{"id": "n", "col": 0, "row": 0, "title": title}], "cols": 4, "rows": 2, "align": "center"}
    out = build_spec(one_slide([("arch_graph", graph)]))
    prs = Presentation(str(out))
    (box,) = [sh for sh in prs.slides[1].shapes if sh.has_text_frame and sh.text_frame.text == title]
    size = box.text_frame.paragraphs[0].runs[0].font.size.pt * (1 + cfg.bold_extra)
    box.width = Inches(text_width_in(title, size) + sides * cfg.box_pad + 0.001)
    prs.save(str(out))
    assert (lint.lint_wrap(out, safety=1.0) == []) is kept
