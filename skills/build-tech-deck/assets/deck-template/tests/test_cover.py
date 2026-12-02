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

from deckstyle import cover, template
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
    assert cover._height(long, inner, theme.lint.safety) > cover._height(short, inner, theme.lint.safety)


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
    ],
)
def test_invalid_figure_is_rejected(figure: Any, message: str) -> None:
    with pytest.raises(SpecError, match=message):
        cover.check(figure)
