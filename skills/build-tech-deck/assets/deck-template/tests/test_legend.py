"""圖例：整份宣告一次，每頁只列那一頁用到的顏色；位置每頁相同，不占內容區。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import one_slide
from pptx import Presentation
from pptx.util import Emu

from deckstyle import engine, lint, outline, schema, template
from deckstyle.spec import SpecError, validate
from deckstyle.theme import Theme

LEGEND = {"blue": "資料", "dark": "規則", "green": "程式", "gray": "外部系統"}


def _graph(*kinds: str, **edge: Any) -> list[tuple[str, dict[str, Any]]]:
    nodes = [{"id": f"n{i}", "col": i, "row": 0, "title": f"方框{i}", "kind": k} for i, k in enumerate(kinds)]
    edges = [{"from": "n0", "to": "n1", **edge}]
    return [("arch_graph", {"cols": len(kinds), "rows": 1, "nodes": nodes, "edges": edges})]


def _spec(*kinds: str, legend: Any = LEGEND, **edge: Any) -> dict[str, Any]:
    return {**one_slide(_graph(*kinds, **edge)), "legend": legend}


def _build(spec: dict[str, Any], tmp_path: Path, theme: Theme) -> Path:
    out = tmp_path / "t.pptx"
    engine.build(spec, out, tmp_path, theme)
    return out


def _labels(path: Path) -> list[Any]:
    """內容頁上的圖例文字框，由左往右。"""
    slide = Presentation(str(path)).slides[1]
    found = [s for s in slide.shapes if s.name.startswith("圖例文字")]
    return sorted(found, key=lambda s: s.left)


def test_a_page_lists_only_the_colors_it_uses_in_declared_order(tmp_path: Path, theme: Theme) -> None:
    path = _build(_spec("green", "blue", "gray"), tmp_path, theme)
    assert [s.text_frame.text for s in _labels(path)] == ["資料", "程式", "外部系統"]
    assert lint.lint_wrap(path) == [] and lint.lint_overlap(path) == []


def test_the_legend_sits_beside_the_section_label_and_takes_no_content_height(tmp_path: Path, theme: Theme) -> None:
    labels = _labels(_build(_spec("blue_fill", "dark"), tmp_path, theme))
    assert all(Emu(s.top + s.height).inches < theme.frame.title_y for s in labels)
    assert Emu(labels[-1].left + labels[-1].width).inches == pytest.approx(theme.layout.right, abs=0.02)


def test_the_section_label_frame_stops_before_the_legend(tmp_path: Path, theme: Theme) -> None:
    """在 PowerPoint 裡改眉標時，框不會蓋到圖例；位置與高度照版面。"""
    slide = Presentation(str(_build(_spec("blue_fill", "dark"), tmp_path, theme))).slides[1]
    ref = next(p for p in slide.placeholders if p.placeholder_format.idx == template.IDX_REF)
    layout = next(p for p in slide.slide_layout.placeholders if p.placeholder_format.idx == template.IDX_REF)
    first = min(s.left for s in slide.shapes if s.name.startswith("圖例色塊"))
    assert ref.left + ref.width < first
    assert (ref.left, ref.top, ref.height) == (layout.left, layout.top, layout.height)


def test_the_swatch_is_drawn_like_the_box_it_explains(tmp_path: Path, theme: Theme) -> None:
    """淡底的方框，圖例也是淡底：照著頁上的樣子認得出來。"""
    slide = Presentation(str(_build(_spec("blue_fill", "dark"), tmp_path, theme))).slides[1]
    swatch = {s.name: s for s in slide.shapes if s.name.startswith("圖例色塊")}
    for kind, name in (("blue_fill", "圖例色塊：資料"), ("dark", "圖例色塊：規則")):
        card = theme.cards[kind]
        assert swatch[name].fill.fore_color.rgb == card.fill and swatch[name].line.color.rgb == card.line


def test_one_color_needs_no_legend(tmp_path: Path, theme: Theme) -> None:
    assert _labels(_build(_spec("blue", "blue"), tmp_path, theme)) == []


def test_an_edge_color_is_not_a_box_color(tmp_path: Path, theme: Theme) -> None:
    assert [s.text_frame.text for s in _labels(_build(_spec("blue_fill", "dark", kind="green"), tmp_path, theme))] == [
        "資料",
        "規則",
    ]


def test_a_semantic_color_without_an_explanation_stops_the_build() -> None:
    with pytest.raises(SpecError, match=r"第 2 頁.*amber.*legend"):
        validate(_spec("blue", "amber"))
    validate(_spec("blue", "white", legend={"blue": "資料", "dark": "規則"}))  # 中性色不強制說明


@pytest.mark.parametrize(
    ("legend", "why"),
    [
        ({"blue": "資料"}, "至少兩種"),
        ({"blue": "資料", "pink": "其他"}, "pink"),
        ({"blue": "資料", "blue_fill": "淡底"}, "blue_fill"),
        ({"blue": "資料", "dark": " "}, "dark"),
        (["blue"], "對應表"),
    ],
)
def test_a_wrong_legend_is_refused(legend: Any, why: str) -> None:
    with pytest.raises(SpecError, match=why):
        validate(_spec("blue_fill", "dark", legend=legend))


def test_a_legend_that_reaches_the_section_label_stops_the_build(tmp_path: Path, theme: Theme) -> None:
    spec = _spec("blue_fill", "dark", legend={"blue": "很長的說明" * 8, "dark": "另一段很長的說明" * 6})
    with pytest.raises(SpecError, match="圖例"):
        _build(spec, tmp_path, theme)


def test_schema_and_outline_carry_the_legend() -> None:
    declared = schema.spec_schema()["properties"]["legend"]
    assert set(LEGEND) <= set(declared["properties"]) and declared["additionalProperties"] is False
    assert "圖例：資料（blue）、規則（dark）" in outline.export(_spec("blue_fill", "dark"))


@pytest.mark.parametrize("pair", [("blue", "dark"), ("gray", "white")])
def test_two_boxes_that_look_alike_stop_the_build(pair: tuple[str, str], tmp_path: Path, theme: Theme) -> None:
    """深海軍藍框和墨框投影出來分不開，圖例寫了也沒用；改成淡底就過。"""
    with pytest.raises(SpecError, match="太像"):
        _build(_spec(*pair, legend={pair[0]: "甲", pair[1]: "乙"}), tmp_path, theme)
    assert len(_labels(_build(_spec("blue_fill", "dark"), tmp_path, theme))) == 2
