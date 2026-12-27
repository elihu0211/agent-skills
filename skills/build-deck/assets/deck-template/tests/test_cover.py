"""分割封面與架構縮影：版面、驗證與依內容決定的長相。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import one_slide
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Emu

from deckstyle import cover, lint, outline, template
from deckstyle.spec import SpecError
from deckstyle.theme import Theme

Build = Callable[..., Path]

FIGURE: dict[str, Any] = {
    "caption": "FIG. 01 — TOPOLOGY",
    "layers": [
        {"tag": "L4 · CLOUD", "note": "ERP", "title": "雲端集中管理", "sub": "跨廠派工"},
        {"title": "IDMZ · 隔離區", "style": "boundary"},
        {
            "tag": "L3 · EDGE",
            "note": "CORE",
            "title": "邊緣自治執行層",
            "style": "focus",
            "items": [{"title": "斷網過站", "sub": "Store & Forward"}, {"title": "外掛層", "sub": "Plugins"}],
        },
        {"tag": "L1 / L0", "title": "產線設備"},
    ],
}


def _cover(build_spec: Build, figure: dict[str, Any] | None = FIGURE) -> Any:
    spec = one_slide([("note", {"lines": ["x"]})])
    if figure is not None:
        spec["cover_figure"] = figure
    return Presentation(str(build_spec(spec))).slides[0]


def _inches(v: int) -> float:
    return Emu(v).inches


def test_split_cover_layout_keeps_text_left_and_panel_right(theme: Theme) -> None:
    """分割封面版面：佔位符都在 cover-split 左側，右側是品牌淡底面板，交界不畫線。"""
    layout = next(la for la in template.build(theme).slide_layouts if la.name == "Split Cover")
    split_x = theme.layout.slide_w * theme.frame.cover_split
    for ph in layout.placeholders:
        assert _inches(ph.left + ph.width) <= split_x - theme.frame.cover_margin + 1e-3
    (panel,) = [s for s in layout.shapes if not s.is_placeholder]
    assert _inches(panel.left) == pytest.approx(split_x, abs=1e-3)
    assert str(panel.fill.fore_color.rgb) == theme.brand.hex("slate-lite")
    assert [s for s in layout.shapes if s.shape_type == MSO_SHAPE_TYPE.LINE] == []


def test_cover_figure_switches_to_the_split_layout(build_spec: Build) -> None:
    assert _cover(build_spec).slide_layout.name == "Split Cover"
    assert _cover(build_spec, None).slide_layout.name == "Title Slide"


def test_figure_stays_inside_the_panel(build_spec: Build, theme: Theme) -> None:
    slide = _cover(build_spec)
    x0 = theme.layout.slide_w * theme.frame.cover_split + theme.frame.cover_margin - 1e-3
    x1 = theme.layout.slide_w - theme.frame.cover_margin + 1e-3
    drawn = [s for s in slide.shapes if not s.is_placeholder]
    assert drawn
    for s in drawn:
        assert x0 <= _inches(s.left) and _inches(s.left + s.width) <= x1, s.name


def test_layers_are_joined_by_double_arrows_aligned_to_focus_items(build_spec: Build) -> None:
    """相鄰兩層一組雙向箭頭；焦點層有兩個子方塊，往下一層就是兩支箭頭。"""
    arrows = [s for s in _cover(build_spec).shapes if "tailEnd" in s._element.xml and "headEnd" in s._element.xml]
    assert len(arrows) == 1 + 1 + 2


def test_text_and_labels_follow_the_spec(build_spec: Build) -> None:
    texts = {s.text_frame.text for s in _cover(build_spec).shapes if s.has_text_frame}
    for word in ("L4 · CLOUD", "ERP", "雲端集中管理", "跨廠派工", "IDMZ · 隔離區", "邊緣自治執行層", "Store & Forward",
                 "L1 / L0", "產線設備", "FIG. 01 — TOPOLOGY"):  # fmt: skip
        assert word in texts


def test_tags_use_the_brand_monospace_font(build_spec: Build, theme: Theme) -> None:
    tag = next(s for s in _cover(build_spec).shapes if s.has_text_frame and s.text_frame.text == "L4 · CLOUD")
    latin = tag.text_frame.paragraphs[0].runs[0]._r.find(".//{*}latin")
    assert latin.get("typeface") == theme.font_mono
    assert tag.text_frame.word_wrap is False


def test_long_sub_moves_below_the_title(theme: Theme) -> None:
    short = {"tag": "L4", "note": "x", "title": "雲端", "sub": "短"}
    long = {**short, "sub": "跨廠派工與主檔同步再加上很長很長的一段補充說明"}
    inner = 3.5
    assert cover._height(theme, long, inner) > cover._height(theme, short, inner)


def _arrows(slide: Any) -> list[str]:
    """每支連線的箭頭端：`head` 是起點、`tail` 是終點。"""
    ends = ["".join(e for e in ("head", "tail") if f"{e}End" in s._element.xml) for s in slide.shapes]
    return [e for e in ends if e]


def _texts(slide: Any) -> dict[str, Any]:
    return {s.text_frame.text: s for s in slide.shapes if s.has_text_frame and not s.is_placeholder}


def _layer(n: int, **extra: Any) -> dict[str, Any]:
    return {"tag": f"L{n}", "note": "x", "title": f"第{n}層", "sub": "短", **extra}


@pytest.mark.parametrize(
    ("figure_link", "layer_link", "ends"),
    [
        (None, None, ["headtail", "headtail"]),
        ("down", None, ["tail", "tail"]),
        ("down", "up", ["head", "tail"]),
        (None, "none", ["headtail"]),
        ("none", "both", ["headtail"]),
    ],
)
def test_link_sets_the_arrow_direction(
    build_spec: Build, figure_link: str | None, layer_link: str | None, ends: list[str]
) -> None:
    """圖層級的 link 是預設，單層的 link 只改它與下一層之間。"""
    figure: dict[str, Any] = {"layers": [_layer(1), _layer(2), _layer(3)]}
    if figure_link:
        figure["link"] = figure_link
    if layer_link:
        figure["layers"][0]["link"] = layer_link
    assert _arrows(_cover(build_spec, figure)) == ends


def test_boundary_tag_sits_left_of_the_centered_title(build_spec: Build) -> None:
    figure = {"layers": [_layer(1), {"tag": "第二層", "title": "內外網隔離", "style": "boundary"}]}
    texts = _texts(_cover(build_spec, figure))
    tag, title = texts["第二層"], texts["內外網隔離"]
    assert tag.top == title.top
    assert tag.left + tag.width < title.left + title.width / 2


def test_boundary_tag_that_would_cover_the_title_stops_the_build(build_spec: Build) -> None:
    long = {"tag": "很長很長的層級代號", "title": "很長很長很長的邊界名稱說明文字", "style": "boundary"}
    with pytest.raises(SpecError, match="重疊"):
        _cover(build_spec, {"layers": [_layer(1), long]})


def _focus(*items: dict[str, str]) -> dict[str, Any]:
    return {"layers": [{"title": "焦點", "style": "focus", "items": list(items)}, _layer(2)]}


def test_items_that_fit_stay_side_by_side(build_spec: Build) -> None:
    slide = _cover(build_spec, _focus({"title": "甲類"}, {"title": "乙類"}, {"title": "丙類"}))
    texts = _texts(slide)
    assert len({texts[k].top for k in ("甲類", "乙類", "丙類")}) == 1
    assert len(_arrows(slide)) == 3


@pytest.mark.parametrize("sub", [None, "短補充", "很長很長很長很長很長很長很長很長很長很長的補充"])
def test_items_too_narrow_stack_into_rows_and_pass_lint(build_spec: Build, sub: str | None) -> None:
    """三格放不下長名稱就一個一列：子方塊上下排、往下只有一支箭頭，零折行檢查不再回報子方塊標題。"""
    names = ("表面處理與熱處理線", "射出成型線", "其他產線")
    spec = one_slide([("note", {"lines": ["x"]})])
    spec["cover_figure"] = _focus(*({"title": n, **({"sub": sub} if sub else {})} for n in names))
    path = build_spec(spec)
    slide = Presentation(str(path)).slides[0]
    tops = [_texts(slide)[n].top for n in names]
    assert tops == sorted(tops) and len(set(tops)) == 3
    assert len(_arrows(slide)) == 1
    assert [i for i in lint.lint_wrap(path) if i["slide"] == 1 and i["text"] in names] == []


def _spans(slide: Any) -> list[tuple[float, float]]:
    return [(_inches(s.top), _inches(s.top + s.height)) for s in slide.shapes if not s.is_placeholder]


@pytest.mark.parametrize("caption", [None, "圖說"])
def test_a_tall_figure_tightens_the_gaps_and_stays_on_the_page(
    build_spec: Build, theme: Theme, caption: str | None
) -> None:
    """五層照原層距超出頁面：縮層距後整張圖在頁內，有圖說時不壓到圖說。"""
    figure: dict[str, Any] = {"layers": [_layer(n) for n in range(1, 6)]}
    if caption:
        figure["caption"] = caption
    slide = _cover(build_spec, figure)
    spans = _spans(slide)
    assert min(top for top, _ in spans) >= 0.25 - 1e-3
    if caption:
        note = _texts(slide)[caption]
        others = [b for t, b in spans if t != _inches(note.top)]
        assert max(others) <= _inches(note.top) + 1e-3
    else:
        assert max(b for _, b in spans) <= theme.layout.slide_h - 0.25 + 1e-3


def test_a_figure_that_cannot_fit_stops_the_build(build_spec: Build) -> None:
    with pytest.raises(SpecError, match="放不下"):
        _cover(build_spec, {"layers": [_layer(n) for n in range(1, 8)]})


MAPPING: dict[str, Any] = {
    "layout": "mapping",
    "caption": "對照",
    "headers": ["現場資料", "判定項目"],
    "rows": [
        {"left": "機台碼", "right": "站別核對"},
        {"left": "工單碼", "left_sub": "一單一碼", "right": "撞單攔截", "style": "focus"},
        {"left": "完工時間", "right": "工時結算", "link": "both"},
        {"left": "現場照片", "right": "缺件提醒", "link": "none"},
    ],
}


def test_mapping_draws_paired_columns_with_row_arrows(build_spec: Build, theme: Theme) -> None:
    slide = _cover(build_spec, MAPPING)
    texts = _texts(slide)
    for row in MAPPING["rows"]:
        left, right = texts[row["left"]], texts[row["right"]]
        assert left.top == right.top
        assert left.left + left.width < right.left
    assert {"現場資料", "判定項目", "一單一碼", "對照"} <= set(texts)
    assert _arrows(slide) == ["tail", "tail", "headtail"]  # 預設向右；none 的列不畫
    x0 = theme.layout.slide_w * theme.frame.cover_split + theme.frame.cover_margin - 1e-3
    for s in slide.shapes:
        if not s.is_placeholder:
            assert x0 <= _inches(s.left) and _inches(s.left + s.width) <= theme.layout.slide_w, s.name


def test_mapping_rows_that_cannot_fit_stop_the_build(build_spec: Build) -> None:
    with pytest.raises(SpecError, match="放不下"):
        _cover(build_spec, {"layout": "mapping", "rows": [{"left": "甲", "right": "乙"}] * 14})


def test_outline_carries_the_cover_figure() -> None:
    spec = one_slide([("note", {"lines": ["x"]})])
    spec["cover_figure"] = FIGURE
    text = outline.export(spec)
    for word in ("FIG. 01 — TOPOLOGY", "雲端集中管理", "跨廠派工", "IDMZ · 隔離區", "Store & Forward", "產線設備"):
        assert word in text
    spec["cover_figure"] = {**FIGURE, "link": "down"}
    assert "往下一層 ↓" in outline.export(spec)
    spec["cover_figure"] = MAPPING
    text = outline.export(spec)
    assert "| 現場資料 | 連線 | 判定項目 |" in text
    assert "| **工單碼（一單一碼）** | → | **撞單攔截** |" in text


_ROW = {"left": "a", "right": "b"}


@pytest.mark.parametrize(
    ("figure", "message"),
    [
        ([], "對應表"),
        ({"layers": [{"title": "a"}]}, "至少 2 層"),
        ({"layers": [{"title": "a"}, {"tag": "x"}]}, "title"),
        ({"layers": [{"title": "a"}, {"title": "b", "color": "red"}]}, "未知欄位 color"),
        ({"layers": [{"title": "a"}, {"title": "b", "style": "glow"}]}, "style"),
        ({"layers": [{"title": "a"}, {"title": "b", "items": [{"title": "c"}]}]}, "focus"),
        ({"layers": [{"title": "a"}, {"title": "b", "style": "boundary", "sub": "c"}]}, "邊界只放 title"),
        ({"layers": [{"title": "a"}, {"title": "b"}], "theme": "x"}, "未知欄位 theme"),
        ({"layers": [{"title": "a"}, {"title": "b", "link": "down"}]}, "最後一層"),
        ({"layers": [{"title": "a", "link": "right"}, {"title": "b"}]}, "link"),
        ({"layout": "grid", "layers": []}, "layout"),
        ({"layout": "mapping", "rows": [_ROW]}, "至少 2 列"),
        ({"layout": "mapping", "rows": [_ROW, {"left": "a"}]}, "right"),
        ({"layout": "mapping", "rows": [_ROW, {**_ROW, "left_sub": " "}]}, "left-sub"),
        ({"layout": "mapping", "rows": [_ROW, _ROW], "headers": ["只有一欄"]}, "headers"),
        ({"layout": "mapping", "rows": [_ROW, _ROW], "link": "down"}, "link"),
        ({"layout": "mapping", "layers": []}, "rows"),
    ],
)
def test_invalid_figure_is_rejected(figure: Any, message: str) -> None:
    with pytest.raises(SpecError, match=message):
        cover.check(figure)
