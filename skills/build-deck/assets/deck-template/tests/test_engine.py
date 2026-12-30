"""引擎：範本建得出來、每個區塊都畫得出東西、版面錯誤停在建置時。"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from conftest import TEMPLATE, one_slide
from pptx import Presentation
from pptx.enum.dml import MSO_LINE
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.enum.text import PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

from deckstyle import blocks, design, engine, lint
from deckstyle.blocks import Context, floor_height
from deckstyle.blocks._base import side_width
from deckstyle.blocks._plot import format_value
from deckstyle.draw import stack_need
from deckstyle.measure import line_height, text_em
from deckstyle.spec import SpecError
from deckstyle.theme import Theme

Build = Callable[..., Path]


def _texts(path: Path, slide_no: int) -> str:
    slide = list(Presentation(str(path)).slides)[slide_no - 1]
    return "\n".join(sh.text_frame.text for sh in slide.shapes if sh.has_text_frame)


def _without(theme: Theme, **page: Any) -> Theme:
    """同一個品牌，換掉頁面行為（轉場、頁尾）的 Theme；不動任何全域設定。"""
    d = design.load()
    return Theme.build(theme.brand, dataclasses.replace(d, page=dataclasses.replace(d.page, **page)))


def test_template_builds_all_pages(template_pptx: Path, template_spec: dict[str, Any], theme: Theme) -> None:
    prs = Presentation(str(template_pptx))
    assert len(prs.slides) == len(template_spec["slides"]) + 1  # 加封面
    assert prs.slide_width == Inches(theme.layout.slide_w)


def test_every_page_has_a_title_and_notes_survive(template_pptx: Path) -> None:
    prs = Presentation(str(template_pptx))
    assert all(any(sh.has_text_frame and sh.text_frame.text.strip() for sh in s.shapes) for s in prs.slides)
    assert any(s.has_notes_slide and s.notes_slide.notes_text_frame.text for s in prs.slides)


def test_footer_has_short_title_and_page_number(template_pptx: Path) -> None:
    text = _texts(template_pptx, 3)
    assert "現場雙碼掃描 · 技術提案" in text
    assert "3" in text


def test_cover_signs_name_then_affiliation(template_pptx: Path) -> None:
    """封面左下預設署名：姓名一段（版面第一層），單位一段（第二層）。"""
    assert "範例作者\n範例單位" in _texts(template_pptx, 1)
    meta = next(ph for ph in Presentation(str(template_pptx)).slides[0].placeholders if ph.placeholder_format.idx == 14)
    assert [p.level for p in meta.text_frame.paragraphs] == [0, 1]


def test_cover_meta_can_be_overridden(build_spec: Build) -> None:
    spec = one_slide([("note", {"lines": ["x"]})])
    spec["meta"] = "自訂的底部說明"
    assert "自訂的底部說明" in _texts(build_spec(spec), 1)


def test_cover_has_no_footer(template_pptx: Path) -> None:
    assert "現場雙碼掃描 · 技術提案" not in _texts(template_pptx, 1)


def test_core_properties_follow_spec(build_spec: Build) -> None:
    spec = one_slide([("note", {"lines": ["x"]})])
    spec.update(title="第一行\n第二行", date="2026-01-01", author=[{"name": "甲"}, {"name": "乙"}])
    props = Presentation(str(build_spec(spec))).core_properties
    assert props.title == "第一行第二行"
    assert props.author == "甲、乙"
    assert props.created == datetime(2026, 1, 1)
    assert props.language == "zh-TW"


def test_bad_date_is_rejected(build_spec: Build) -> None:
    spec = one_slide([("note", {"lines": ["x"]})])
    spec["date"] = "昨天"
    with pytest.raises(SpecError, match="YYYY-MM-DD"):
        build_spec(spec)


def test_divider_and_closing_pages(build_spec: Build) -> None:
    spec = one_slide([("note", {"lines": ["x"]})])
    spec["slides"] += [
        {"type": "divider", "ref": "第二部分", "title": "章名", "sub": "一句說明"},
        {"type": "closing", "title": "謝謝", "sub": "下一步", "meta": "單位"},
    ]
    path = build_spec(spec)
    assert {"章名", "一句說明", "第二部分"} <= set(_texts(path, 3).split("\n"))
    closing = _texts(path, 4)
    assert "謝謝" in closing
    assert "單位" in closing


def test_ref_is_optional(build_spec: Build) -> None:
    spec = one_slide([("note", {"lines": ["x"]})])
    spec["slides"] = [{"title": "只有標題", "blocks": [{"block": "note", "lines": ["x"]}]}]
    assert "只有標題" in _texts(build_spec(spec), 2)


def test_footer_can_be_turned_off_without_global_state(theme: Theme, build_spec: Build) -> None:
    spec = one_slide([("note", {"lines": ["x"]})])
    spec["short_title"] = "唯一的簡報短名"
    assert "唯一的簡報短名" in _texts(build_spec(spec), 2)
    assert "唯一的簡報短名" not in _texts(build_spec(spec, _without(theme, footer=False)), 2)
    assert "唯一的簡報短名" in _texts(build_spec(spec), 2)  # 原 theme 不受影響


def test_default_has_no_transition_and_fade_is_opt_in(theme: Theme, build_spec: Build) -> None:
    spec = one_slide([("note", {"lines": ["x"]})])
    default = list(Presentation(str(build_spec(spec))).slides)[1]
    assert "transition" not in default._element.xml
    fade = list(Presentation(str(build_spec(spec, _without(theme, transition="fade")))).slides)[1]
    assert "transition" in fade._element.xml


# ---- 區塊與版面 ----


@pytest.mark.parametrize(
    "blocks",
    [
        [("kpi", {"items": [{"value": "9", "label": "指標"}]})],
        [("kpi", {"items": [{"value": str(i), "label": f"指標{i}", "sub": "說明"} for i in range(5)]})],
        [("chart", {"categories": ["甲", "乙"], "series": [{"name": "數量", "values": [1, 2]}], "type": "line"})],
        [("chart", {"categories": ["甲", "乙"], "series": [{"name": "數量", "values": [1, 2]}], "type": "bar"})],
        [("chart", {"categories": ["甲", "乙"], "series": [{"name": "數量", "values": [1, 2]}], "type": "pie"})],
        [
            (
                "chart",
                {
                    "categories": ["甲", "乙"],
                    "series": [{"name": "a", "values": [1, 2]}, {"name": "b", "values": [2, 1]}],
                },
            )
        ],
        [("columns", {"cols": [{"title": "一", "items": ["x"]}, {"title": "二", "items": ["y"]}]})],
        [("cards", {"items": [{"title": "無 kind", "body": "預設灰底"}]})],
        [
            (
                "table",
                {
                    "rows": [["a", "b"], ["1", ["2", "red"]]],
                    "col_w": [1, 1],
                    "aligns": ["left", "right"],
                    "highlight": [1],
                },
            )
        ],
    ],
)
def test_block_variants_render(build_spec: Build, blocks: list[tuple[str, dict[str, Any]]]) -> None:
    build_spec(one_slide(blocks))


def test_chart_series_length_must_match_categories(build_spec: Build) -> None:
    spec = one_slide([("chart", {"categories": ["甲", "乙"], "series": [{"name": "s", "values": [1]}]})])
    with pytest.raises(SpecError, match="1 個值"):
        build_spec(spec)


def test_pie_takes_one_series(build_spec: Build) -> None:
    series = [{"name": "a", "values": [1]}, {"name": "b", "values": [2]}]
    with pytest.raises(SpecError, match="圓餅圖只收一個系列"):
        build_spec(one_slide([("chart", {"categories": ["甲"], "series": series, "type": "pie"})]))


def test_chart_axis_range_must_be_ordered(build_spec: Build) -> None:
    spec = one_slide(
        [("chart", {"categories": ["甲"], "series": [{"name": "s", "values": [1]}], "vmin": 5, "vmax": 1})]
    )
    with pytest.raises(SpecError, match="vmin"):
        build_spec(spec)


def test_edge_to_unknown_node_names_the_page(build_spec: Build) -> None:
    graph = {"nodes": [{"id": "a", "col": 0, "row": 0, "title": "A"}], "edges": [{"from": "a", "to": "zzz"}]}
    with pytest.raises(SpecError, match=r"第 2 頁「標題」的 arch_graph 區塊.*zzz"):
        build_spec(one_slide([("arch_graph", graph)]))


def test_zone_dash_outlines_a_grouping_box(build_spec: Build, theme: Theme) -> None:
    """無狀態節點池這類分組框：`dash: true` 改虛線；灰框線色等於底色本來不可見，一併換成備用色才畫得出來。"""
    graph = {
        "nodes": [{"id": "a", "col": 0, "row": 1, "title": "節點"}],
        "zones": [{"col": 0, "row": 0, "title": "分組", "dash": True}],
    }
    box = _boxes(build_spec(one_slide([("arch_graph", graph)])), {"分組"})[0]
    assert box.line.dash_style == MSO_LINE.DASH
    assert box.line.color.rgb == theme.muted


def test_zone_without_dash_keeps_a_solid_invisible_line(build_spec: Build) -> None:
    """沒寫 `dash` 時行為不變：灰框線色仍等於底色（視覺上不可見），不被誤改成虛線或換色。"""
    graph = {
        "nodes": [{"id": "a", "col": 0, "row": 1, "title": "節點"}],
        "zones": [{"col": 0, "row": 0, "title": "分組"}],
    }
    box = _boxes(build_spec(one_slide([("arch_graph", graph)])), {"分組"})[0]
    assert box.line.dash_style != MSO_LINE.DASH
    assert box.line.color.rgb == box.fill.fore_color.rgb


def test_swimlane_step_outside_lanes(build_spec: Build) -> None:
    sw = {"lanes": [{"name": "甲"}], "steps": [{"lane": 3, "title": "越界"}]}
    with pytest.raises(SpecError, match="超出泳道範圍"):
        build_spec(one_slide([("swimlane", sw)]))


def test_overflow_is_reported(build_spec: Build) -> None:
    banners = [("banner", {"kind": "gray", "title": f"橫幅 {i}"}) for i in range(8)]
    with pytest.raises(SpecError, match="超出可用範圍"):
        build_spec(one_slide(banners))


@pytest.mark.parametrize(
    ("kind", "kw", "key"),
    [
        ("swimlane", {"lanes": [{"name": "甲"}], "steps": [{"lane": 0, "title": "一"}], "h": 3.0}, "h"),
        ("banner", {"kind": "gray", "title": "主張", "h": 1.0}, "h"),
        ("shots", {"items": [{"image": "screens/sample.png", "title": "圖"}], "figure": True, "side_w": 3.0}, "side-w"),
    ],
)
def test_hand_set_sizes_are_rejected(build_spec: Build, kind: str, kw: dict[str, Any], key: str) -> None:
    """高度與卡片欄寬由引擎依內容計算：規格寫了 h、side-w 就停下，指出要刪的欄位。"""
    with pytest.raises(SpecError, match=rf"{key} 不用寫.*刪掉 {key}"):
        build_spec(one_slide([(kind, kw)]))


def test_banner_grows_with_its_body(build_spec: Build) -> None:
    """橫幅依內容取高度：只有主張是一行高，帶兩行內文就加高到放得下，不必寫 h。"""
    one = _boxes(build_spec(one_slide([("banner", {"kind": "gray", "title": "主張"})])), {"主張"})[0]
    body = {"kind": "gray", "title": "主張", "body": ["第一行說明", "第二行說明"]}
    two = _boxes(build_spec(one_slide([("banner", body)])), {"主張"})[0]
    assert two.height > one.height


def test_banner_font_overrides_get_the_height_they_need(build_spec: Build, theme: Theme) -> None:
    """頁面依排版前估的高度配置橫幅：估高要算進字級覆寫，不然加大的內文被壓在預設字級的高度裡。"""
    kw = {"kind": "gray", "title": "主張", "body": ["第一行說明", "第二行說明"]}
    plain = _boxes(build_spec(one_slide([("banner", kw)])), {"主張"})[0].height
    big = _boxes(build_spec(one_slide([("banner", {**kw, "bfs": 20.0})])), {"主張"})[0].height
    assert big > plain
    assert big / 914400 == pytest.approx(blocks.banner.banner_box_h(theme, kw["title"], kw["body"], bfs=20.0), abs=1e-3)


def test_missing_screenshot_stops_the_build(build_spec: Build) -> None:
    shots = {"items": [{"image": "screens/not-there.png", "title": "缺圖"}]}
    with pytest.raises(SpecError, match="not-there"):
        build_spec(one_slide([("shots", shots)]))


def test_shots_crop_and_side(build_spec: Build) -> None:
    shots = {
        "items": [{"image": "screens/sample.png", "title": "圖", "body": "說明", "crop": 0.3}],
        "side": [{"kind": "blue", "title": "怎麼看", "body": "x"}],
    }
    build_spec(one_slide([("shots", shots)]))


def _figure_slide(build_spec: Build, item: dict[str, Any] | None = None, **shots: Any) -> Any:
    image = {"image": "screens/sample.png", "title": "圖", "body": "說明", **(item or {})}
    spec = {"items": [image], "figure": True, **shots}
    slide = Presentation(str(build_spec(one_slide([("shots", spec)])))).slides[1]
    pic = next(s for s in slide.shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE)
    return slide, pic


def _near(a: float, b: float) -> bool:
    return abs(a - b) < Inches(0.01)


def test_shots_trim_crops_top_and_bottom_and_keeps_the_aspect(build_spec: Build) -> None:
    """trim：依原圖高度比例裁上下緣；畫出的框長寬比等於留下的畫面，圖不變形。"""
    _, plain = _figure_slide(build_spec)
    _, pic = _figure_slide(build_spec, {"trim": [0.1, 0.05]})
    assert abs(pic.crop_top - 0.1) < 1e-6 and abs(pic.crop_bottom - 0.05) < 1e-6
    shown = pic.height / pic.width
    assert abs(shown - (plain.height / plain.width) * 0.85) < 0.01


@pytest.mark.parametrize("trim", [[0.6, 0.5], [0.1], [-0.1, 0.0]])
def test_shots_trim_rejects_bad_fractions(build_spec: Build, trim: list[float]) -> None:
    with pytest.raises(SpecError, match=r"trim 要寫成"):
        _figure_slide(build_spec, {"trim": trim})


def test_shots_figure_fills_the_height_and_side_takes_the_rest(build_spec: Build, theme: Theme) -> None:
    """figure：圖撐滿區塊高度；卡片欄接在圖右緣、延伸到內容區右緣，圖說在卡片欄底部、與圖底對齊。"""
    lay = theme.layout
    side = [{"kind": "blue", "title": "怎麼看", "body": "x"}]
    slide, pic = _figure_slide(build_spec, side=side)  # 範例圖 5:3，卡片欄只取文字所需的寬度，圖受高度限制
    assert _near(pic.top, Inches(lay.top)) and _near(pic.height, Inches(lay.bottom - lay.top))
    sx = pic.left + pic.width + Inches(lay.side_gap)
    caption = next(s for s in slide.shapes if s.has_text_frame and s.text_frame.text.startswith("圖"))
    assert _near(caption.left, sx) and _near(caption.left + caption.width, Inches(lay.right))
    assert _near(caption.top + caption.height, pic.top + pic.height)
    cards = [s for s in slide.shapes if _near(s.left, sx) and s.shape_id != caption.shape_id]
    assert cards and all(s.top + s.height < caption.top for s in cards)


def test_figure_caption_is_set_apart_from_the_last_card(
    build_spec: Build, theme: Theme, monkeypatch: pytest.MonkeyPatch
) -> None:
    """圖說與卡片欄之間固定隔一個卡片間距加一行圖說高（圖說沒有上緣線，只隔卡片間距會被讀成最後一張卡片的內文）；
    這段距離同時算進區塊下限，卡片欄放不下時建置停下，不是把圖說擠到貼著卡片。"""
    from deckstyle.blocks import shots

    lay = theme.layout
    one_line = theme.size("shots", "caption") * theme.type.line_em * 1.15 / 72
    side = [{"kind": "blue", "title": f"結論{i}", "body": ["說明一", "說明二"]} for i in range(3)]
    item = {"image": "screens/sample.png", "title": "圖", "body": "說明"}
    kw = {"items": [item], "figure": True, "side": side}

    floor = floor_height(theme, "shots", kw, Context(assets=Path(".")))
    need = stack_need(theme, side_width(theme, side, item), side, False)
    cap = 2 * line_height(theme.size("shots", "caption"), theme.type.line_em, 1.15) + 4.0 / 72
    assert floor == pytest.approx(need + cap + lay.stack_gap + one_line)

    heights = []
    real = shots.card_stack
    monkeypatch.setattr(shots, "card_stack", lambda *a, **k: heights.append(a[5]) or real(*a, **k))
    slide, _ = _figure_slide(build_spec, side=side)
    caption = next(s for s in slide.shapes if s.has_text_frame and s.text_frame.text.startswith("圖"))
    stack_bottom = Inches(lay.top) + Inches(heights[0])
    assert caption.top - stack_bottom == pytest.approx(Inches(lay.stack_gap + one_line), abs=Inches(0.01))


def test_figure_side_column_takes_only_what_its_text_needs(build_spec: Build, theme: Theme) -> None:
    """沒寫 side-w：卡片欄依字數取最小寬度，大圖拿走其餘；字少時圖撐滿整個高度，不必逐頁手調 side-w。"""
    lay = theme.layout
    _, pic = _figure_slide(build_spec, side=[{"kind": "blue", "title": "怎麼看", "body": "x"}])
    assert _near(pic.height, Inches(lay.bottom - lay.top))


def test_figure_side_column_grows_to_fit_long_text(build_spec: Build, theme: Theme) -> None:
    """卡片字多時卡片欄跟著加寬，卡片一行放得下；建置的零折行檢查通過。"""
    lay = theme.layout
    long = {"kind": "blue", "title": "怎麼看", "body": "這一行卡片說明刻意寫得很長很長很長很長很長很長"}
    _, pic = _figure_slide(build_spec, side=[long])
    assert pic.width < Inches(lay.width - lay.side_gap - lay.side_w)


def test_figure_slot_leaves_the_formula_its_panel_and_one_caption_line(theme: Theme) -> None:
    """程式畫的大圖依這個格子畫，才會以版心寬放進投影片，不會被縮小。"""
    from deckstyle.blocks.formula import formula_box_h
    from deckstyle.blocks.shots import figure_caption_h, figure_slot

    expr = {"expr": ["甲 ＝ 乙", "乙 ＝ 丙"]}
    w, h = figure_slot(theme, expr)
    lay = theme.layout
    assert w == pytest.approx(lay.width)
    assert h == pytest.approx(
        lay.bottom - lay.top - lay.gap - formula_box_h(theme, expr) - figure_caption_h(theme) - 0.02
    )
    assert h > lay.bottom - lay.top - lay.gap - formula_box_h(theme, expr) - 0.56


def test_figure_caption_is_one_line_so_the_picture_keeps_the_height(build_spec: Build, theme: Theme) -> None:
    """沒有側欄的大圖，圖說只留一行；預留半吋會把圖壓矮。"""
    from deckstyle.blocks.shots import figure_caption_h
    from deckstyle.measure import line_height

    slide, pic = _figure_slide(build_spec)
    cap = next(s for s in slide.shapes if s.has_text_frame and s.text_frame.text.startswith("圖"))
    line = line_height(theme.size("shots", "caption"), theme.type.line_em, 1.15)
    assert figure_caption_h(theme) == pytest.approx(0.08 + line)
    assert cap.top - (pic.top + pic.height) == pytest.approx(Inches(0.08), abs=Inches(0.02))
    assert cap.height == pytest.approx(Inches(line), rel=0.08)
    assert pic.height > Inches(theme.layout.bottom - theme.layout.top - 0.56)


def test_figure_cap_below_centers_the_caption_under_the_picture_and_frees_the_card_column(
    build_spec: Build, theme: Theme
) -> None:
    """cap-below：有卡片欄的大圖，圖說在圖下置中；卡片欄與圖等高，圖說不再撐寬卡片欄。"""
    lay = theme.layout
    side = [{"kind": "blue", "title": "怎麼看", "body": "x"}]
    long_cap = {"title": "圖 9", "body": "很長很長很長很長很長很長很長很長很長很長的說明"}
    slide, pic = _figure_slide(build_spec, long_cap, side=side, cap_below=True)
    cap = next(s for s in slide.shapes if s.has_text_frame and s.text_frame.text.startswith("圖 9"))
    assert _near(cap.left, pic.left) and _near(cap.width, pic.width)  # 圖說對齊圖的左右緣、文字置中
    assert cap.text_frame.paragraphs[0].alignment == PP_ALIGN.CENTER
    assert cap.top - (pic.top + pic.height) == pytest.approx(Inches(0.08), abs=Inches(0.02))
    assert cap.top + cap.height <= Inches(lay.bottom) + Inches(0.01)
    sx = pic.left + pic.width + Inches(lay.side_gap)
    cards = [s for s in slide.shapes if _near(s.left, sx)]
    assert cards and max(s.top + s.height for s in cards) <= pic.top + pic.height + Inches(0.01)
    # 圖說在卡片欄之外：同樣的卡片，圖比 caption 在卡片欄底部的版面更寬
    _, side_pic = _figure_slide(build_spec, long_cap, side=side)
    assert pic.width >= side_pic.width


def test_figure_cap_below_needs_figure_and_side(build_spec: Build) -> None:
    item = {"image": "screens/sample.png", "title": "圖"}
    with pytest.raises(SpecError, match="cap-below"):
        build_spec(one_slide([("shots", {"items": [item], "figure": True, "cap_below": True})]))
    with pytest.raises(SpecError, match="cap-below"):
        build_spec(
            one_slide([("shots", {"items": [item], "cap_below": True, "side": [{"kind": "blue", "title": "甲"}]})])
        )


def test_shots_figure_without_side_is_centered(build_spec: Build, theme: Theme) -> None:
    lay = theme.layout
    _, pic = _figure_slide(build_spec)
    assert _near(pic.left + pic.width / 2, Inches(lay.left + lay.width / 2))


def test_shots_figure_takes_one_image(build_spec: Build) -> None:
    item = {"image": "screens/sample.png", "title": "圖"}
    with pytest.raises(SpecError, match="figure"):
        build_spec(one_slide([("shots", {"items": [item, item], "figure": True})]))


def test_images_resolve_relative_to_deck_dir(tmp_path: Path, theme: Theme) -> None:
    deck = tmp_path / "deck"
    (deck / "screens").mkdir(parents=True)
    (deck / "screens" / "s.png").write_bytes((TEMPLATE / "screens" / "sample.png").read_bytes())
    spec = one_slide([("shots", {"items": [{"image": "screens/s.png", "title": "圖"}]})])
    assert engine.build(spec, tmp_path / "o.pptx", deck, theme) == 2


def test_build_creates_parent_dirs(tmp_path: Path, theme: Theme) -> None:
    out = tmp_path / "a" / "b" / "o.pptx"
    engine.build(one_slide([("note", {"lines": ["x"]})]), out, TEMPLATE, theme)
    assert out.is_file()


def test_theme_defaults_to_the_brand_found_from_base_dir(repo: Path) -> None:
    """沒給 Theme 就由簡報目錄往上找 _brand.yml；找不到的目錄會明確報錯。"""
    deck = repo / "deck"
    deck.mkdir()
    assert engine.build(one_slide([("note", {"lines": ["x"]})]), repo / "o.pptx", deck) == 2
    bare = repo / "bare"
    (bare / ".git").mkdir(parents=True)
    with pytest.raises(ValueError, match="找不到 _brand.yml"):
        engine.build(one_slide([("note", {"lines": ["x"]})]), bare / "o.pptx", bare)


def test_build_is_deterministic_in_content(tmp_path: Path, template_spec: dict[str, Any], theme: Theme) -> None:
    a, b = tmp_path / "a.pptx", tmp_path / "b.pptx"
    engine.build(template_spec, a, TEMPLATE, theme)
    engine.build(template_spec, b, TEMPLATE, theme)
    n = len(template_spec["slides"]) + 1
    assert [_texts(a, i) for i in range(1, n + 1)] == [_texts(b, i) for i in range(1, n + 1)]


def test_no_hardcoded_color_literals_in_engine_sources() -> None:
    """色碼只在 _brand.yml：引擎原始碼不得出現六位十六進位色碼，也不用 RGBColor(...) 直接寫值。"""
    src = Path(engine.__file__).parent
    for path in [
        *(src / "blocks").glob("*.py"),
        *(src / n for n in ("draw.py", "engine.py", "outline.py", "lint.py", "wording.py", "template.py", "theme.py")),
    ]:
        text, name = path.read_text(encoding="utf-8"), path.name
        assert not re.search(r"""["'#][0-9A-Fa-f]{6}["']""", text), f"{name} 寫死了色碼"
        assert "RGBColor(" not in text


def test_no_module_level_theme_state() -> None:
    """繪圖與區塊不靠模組層級的設定：每個公開函式都明確收 Theme（沒有 `import theme as T` 之類的全域）。"""
    src = Path(engine.__file__).parent
    for path in [*(src / "blocks").glob("*.py"), *(src / n for n in ("draw.py", "engine.py", "template.py"))]:
        text = path.read_text(encoding="utf-8")
        assert "import theme as T" not in text
        assert not re.search(r"^[A-Z_]+ = T\.", text, re.MULTILINE)


# ---- 依內容估算的高度：表格列高、參考文獻 ----


def _shape(path: Path, slide_no: int, pred: Callable[[Any], bool]) -> Any:
    slide = list(Presentation(str(path)).slides)[slide_no - 1]
    return next(sh for sh in slide.shapes if pred(sh))


def test_table_rows_grow_to_fit_multi_line_cells(build_spec: Build, theme: Theme) -> None:
    """兩三行的儲存格撐高該列、單行的列維持等高；表格總高等於列高加總，單一區塊依實際高度置中。"""
    rows = [["欄名", "說明"]] + [["一行", "一行"]] * 3 + [["三行", "第一行\n第二行\n第三行"]] + [["一行", "一行"]] * 3
    out = build_spec(one_slide([("table", {"rows": rows, "col_w": [1, 3]})]))
    gf = _shape(out, 2, lambda sh: sh.has_table)
    hs = [r.height for r in gf.table.rows]
    assert len({hs[i] for i in (1, 2, 3, 5, 6, 7)}) == 1 and hs[1] < hs[4]
    assert abs(gf.height - sum(hs)) <= 4  # EMU 進位誤差
    lay = theme.layout
    centered = Inches(lay.top + (lay.bottom - lay.top - gf.height / 914400) / 2)
    assert abs(gf.top - centered) < Inches(0.01)


def test_header_row_stays_compact(build_spec: Build) -> None:
    """首列只留字高加少許空白，不跟內容列一起被拉高；省下的高度給內容列。"""
    rows = [["欄名", "說明"]] + [["一行", "一行"]] * 4
    out = build_spec(one_slide([("table", {"rows": rows, "col_w": [1, 3]})]))
    hs = [r.height for r in _shape(out, 2, lambda sh: sh.has_table).table.rows]
    assert hs[0] < Inches(0.5) < hs[1]
    assert len(set(hs[1:])) == 1


def test_header_only_table_renders(build_spec: Build) -> None:
    build_spec(one_slide([("table", {"rows": [["只有欄名"]], "col_w": [1]})]))


def test_table_rows_shrink_to_stay_within_the_page(build_spec: Build, theme: Theme) -> None:
    """列多到照最高列高排會超出頁面時，列高縮到放進頁面配給的高度；多行的列仍比單行的列高。"""
    lay = theme.layout
    rows = [["欄"]] + [[f"第 {i} 列"] for i in range(10)] + [["甲\n乙\n丙"]]
    out = build_spec(one_slide([("table", {"rows": rows, "col_w": [1]})]))
    gf = _shape(out, 2, lambda sh: sh.has_table)
    hs = [r.height for r in gf.table.rows]
    assert sum(hs) <= Inches(lay.bottom - lay.top) + 8 and hs[1] < hs[-1]


def test_table_too_tall_for_the_page_is_reported(build_spec: Build) -> None:
    rows = [["欄"]] + [["一\n二\n三\n四"] for _ in range(8)]
    with pytest.raises(SpecError, match="超出可用範圍"):
        build_spec(one_slide([("table", {"rows": rows, "col_w": [1]})]))


def test_node_en_is_a_smaller_line_under_the_title(build_spec: Build) -> None:
    node = {"id": "g", "col": 0, "row": 0, "title": "生產系譜", "en": "Production Genealogy", "sub": "封裝紀錄"}
    out = build_spec(one_slide([("arch_graph", {"nodes": [node], "cols": 1, "rows": 1})]))
    card = _shape(out, 2, lambda sh: sh.has_text_frame and "Production Genealogy" in sh.text_frame.text)
    title, en, sub = card.text_frame.paragraphs
    assert (title.text, en.text, sub.text) == ("生產系譜", "Production Genealogy", "封裝紀錄")
    assert en.runs[0].font.size < title.runs[0].font.size
    assert not en.runs[0].font.bold


def _badged_node(**kw: Any) -> dict[str, Any]:
    """帶徽章的節點，放進 `_tight` 的圖裡。"""
    return {"id": "n", "col": 0, "row": 0, "title": "現場系統與閘道", "badge": "第二期", "kind": "blue", **kw}


def _graph(node: dict[str, Any]) -> dict[str, Any]:
    return {"nodes": [node], "cols": 4, "rows": 3, "col_headers": ["甲", "乙", "丙", "丁"]}


def _tight(node: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """上方一條橫幅、四欄三列有欄標題的圖：卡片高約 1.06 吋，是最緊的常見尺寸。"""
    return [("banner", {"kind": "gray", "title": "橫幅"}), ("arch_graph", _graph(node))]


def _card_of(out: Path, node: dict[str, Any]) -> Any:
    return _shape(out, 2, lambda sh: sh.has_text_frame and sh.text_frame.text.startswith(node["title"]))


def test_crowded_badged_card_is_laid_out_below_its_badge(build_spec: Build) -> None:
    """標題、英文名稱與兩行說明共四行，一般排法放不下：引擎收緊列距、把英文名稱併到標題旁，徽章仍不蓋住標題。"""
    for badge in ({"badge": "第二期"}, {"badge": None, "badges": [["雲", "blue"], ["邊", "green"]]}):
        node = _badged_node(en="Field Systems & Gateway", sub="具 REST 的系統直連\n其餘經 nDAS 6000", **badge)
        node = {k: v for k, v in node.items() if v is not None}
        out = build_spec(one_slide(_tight(node)))
        assert lint.lint_overlap(out) == []
        assert lint.lint_wrap(out) == []


def test_badge_leaves_a_card_with_room_untouched(build_spec: Build) -> None:
    """文字離上緣夠遠，徽章不影響排版：上邊界維持原本的內縮。"""
    node = _badged_node(sub="具 REST 的系統直連\n其餘經 nDAS 6000")
    out = build_spec(one_slide(_tight(node)))
    tf = _card_of(out, node).text_frame
    assert tf.margin_top == tf.margin_bottom


def test_badge_pushes_tight_text_below_itself(build_spec: Build) -> None:
    """文字放得下、但置中時會碰到徽章：整塊往下推到剛好離開徽章，下方仍留在卡片內。"""
    node = _badged_node(sub="具 REST 的系統直連\n其餘經 nDAS 6000", bfs=13)
    out = build_spec(one_slide(_tight(node)))
    tf = _card_of(out, node).text_frame
    assert tf.margin_top > tf.margin_bottom


def _dots(out: Path) -> list[Any]:
    """第 2 頁所有圓形徽章，由左往右。"""
    slide = list(Presentation(str(out)).slides)[1]
    ovals = [sh for sh in slide.shapes if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and "ellipse" in sh._element.xml]
    return sorted(ovals, key=lambda sh: sh.left)


def test_badges_draw_side_by_side_in_their_own_colors(build_spec: Build, theme: Theme) -> None:
    """`badges` 每項一個圓形徽章：由左往右並排，[文字, kind] 取該 kind 的線色，只寫文字的沿用節點顏色。"""
    node = {
        "id": "n",
        "col": 0,
        "row": 0,
        "title": "品質模組",
        "kind": "solid_dark",
        "badges": [["雲", "blue"], ["邊", "green"], "共"],
    }
    out = build_spec(one_slide([("arch_graph", {"nodes": [node], "cols": 2, "rows": 2})]))
    dots = _dots(out)
    assert [d.text_frame.text for d in dots] == ["雲", "邊", "共"]
    assert dots[0].left + dots[0].width < dots[1].left
    assert dots[0].top == dots[1].top == dots[2].top
    fills = [d.fill.fore_color.rgb for d in dots]
    assert fills == [theme.tones["blue"].text, theme.tones["green"].text, theme.white]  # 白字要 4.5:1：取 -text 深色


def test_a_pill_and_dots_share_the_top_edge(build_spec: Build) -> None:
    """膠囊 `badge` 在左上、圓形 `badges` 靠右上，兩者不相碰，也不蓋住緊貼上緣的標題。"""
    node = _badged_node(en="Field Systems & Gateway", sub="具 REST 的系統直連\n其餘經 nDAS 6000", badge="第二期")
    node["badges"] = [["雲", "blue"], ["邊", "green"]]
    out = build_spec(one_slide(_tight(node)))
    card = _card_of(out, node)
    shapes = list(Presentation(str(out)).slides)[1].shapes
    (pill,) = [sh for sh in shapes if sh.has_text_frame and sh.text_frame.text == "第二期"]
    dots = _dots(out)
    assert [d.text_frame.text for d in dots] == ["雲", "邊"]
    assert card.left < pill.left and pill.left + pill.width < dots[0].left
    assert dots[-1].left + dots[-1].width <= card.left + card.width
    assert lint.lint_overlap(out) == []


def test_two_chinese_characters_become_a_pill_instead_of_overflowing_the_dot(build_spec: Build) -> None:
    """圓形只放得下一個中文字：「推論」畫成膠囊，單獨寫或和 `badge` 並用都不折行、不互壓。"""
    for extra in ({}, {"badge": "階段二"}):
        node = {"id": "n", "col": 0, "row": 0, "title": "語意互通", "kind": "green", "badges": [["推論", "indigo"]]}
        out = build_spec(one_slide([("arch_graph", {"nodes": [{**node, **extra}], "cols": 3, "rows": 2})]))
        assert _dots(out) == []
        assert "推論" in [
            sh.text_frame.text for sh in list(Presentation(str(out)).slides)[1].shapes if sh.has_text_frame
        ]
        assert lint.lint_wrap(out) == [] and lint.lint_overlap(out) == []


def test_a_pill_and_dots_that_would_touch_stop_the_build(build_spec: Build) -> None:
    node = {"id": "n", "col": 0, "row": 0, "title": "模組", "badge": "第二期試營運", "badges": ["雲", "邊", "端", "廠"]}
    with pytest.raises(SpecError, match="排不下徽章"):
        build_spec(one_slide([("arch_graph", {"nodes": [node], "cols": 8, "rows": 1})]))


def test_badges_have_a_white_ring_to_stand_off_same_colored_cards(build_spec: Build, theme: Theme) -> None:
    """深色徽章壓在深色卡片上也看得出圓形：每個徽章都有白色外圈。"""
    node = {"id": "n", "col": 0, "row": 0, "title": "品質模組", "kind": "solid_dark", "badges": [["共", "dark"]]}
    out = build_spec(one_slide([("arch_graph", {"nodes": [node], "cols": 2, "rows": 2})]))
    (dot,) = _dots(out)
    assert dot.line.color.rgb == theme.white
    assert dot.line.width == Pt(theme.line_strong)


def _dark(**extra: Any) -> dict[str, Any]:
    return {"id": "n", "title": "品質", "kind": "solid_dark", **extra}


@pytest.mark.parametrize(
    "block",
    [
        ("arch_graph", {"nodes": [_dark(col=0, row=0, badge="1")], "cols": 2, "rows": 2}),
        ("arch_graph", {"nodes": [_dark(col=0, row=0, badges=["1"])], "cols": 2, "rows": 2}),
        ("arch_graph", {"nodes": [_dark(col=0, row=0, shape="decision", badge="1")], "cols": 2, "rows": 2}),
        ("arch_graph", {"nodes": [_dark(col=0, row=0, shape="decision", badges=["1"])], "cols": 2, "rows": 2}),
        ("flowchart", {"nodes": [_dark(badge="1"), {"id": "m", "title": "結束"}], "edges": [{"from": "n", "to": "m"}]}),
    ],
    ids=["方塊", "方塊多枚", "菱形", "菱形多枚", "流程圖"],
)
def test_badge_on_a_solid_dark_node_is_readable(
    build_spec: Build, theme: Theme, block: tuple[str, dict[str, Any]]
) -> None:
    """實心墨底節點的圓形徽章反白：白底墨字加墨色外框，壓在節點上或露在頁面底色上都看得到數字。"""
    (dot,) = _dots(build_spec(one_slide([block])))
    ink = dot.text_frame.paragraphs[0].runs[0].font.color.rgb
    assert (dot.fill.fore_color.rgb, ink, dot.line.color.rgb) == (theme.white, theme.ink, theme.ink)


@pytest.mark.parametrize(
    ("extra", "match"),
    [
        ({"badges": ["雲"], "badge": "邊"}, "三個字以上"),
        ({"badges": ["雲"], "badge": "第二期", "shape": "decision"}, "擇一"),
        ({"badges": ["第二期"]}, "超過 2 個字"),
        ({"badges": [["雲", "sky"]]}, r"\[文字, kind\] 不合法"),
        ({"badges": []}, "非空清單"),
    ],
)
def test_badges_reject_what_a_dot_cannot_show(build_spec: Build, extra: dict[str, Any], match: str) -> None:
    """與 badge 並寫、超過兩個字、kind 拼錯或空清單，都停在建置時。"""
    node = {"id": "n", "col": 0, "row": 0, "title": "品質模組", **extra}
    with pytest.raises(SpecError, match=match):
        build_spec(one_slide([("arch_graph", {"nodes": [node], "cols": 1, "rows": 1})]))


def _blocked_pair(rows: int, upward: bool = False, horizontal: bool = False) -> dict[str, Any]:
    """上下（或左右）相鄰的兩個節點與一條阻斷邊；三列以上的列距最窄。"""
    second = {"col": 1, "row": 0} if horizontal else {"col": 0, "row": 1}
    nodes = [{"id": "a", "col": 0, "row": 0, "title": "事件檢核"}, {"id": "b", **second, "title": "阻斷"}]
    ends = ("b", "a") if upward else ("a", "b")
    edge = {"from": ends[0], "to": ends[1], "kind": "blocked", "label": "違規"}
    return {"nodes": nodes, "edges": [edge], "cols": 2 if horizontal else 1, "rows": rows}


def _arrow_and_mark(out: Path) -> tuple[Any, Any]:
    shapes = list(Presentation(str(out)).slides[1].shapes)
    arrow = next(sh for sh in shapes if sh.shape_type == MSO_SHAPE_TYPE.LINE and "tailEnd" in sh._element.xml)
    mark = next(sh for sh in shapes if sh.has_text_frame and sh.text_frame.text == "✕")
    return arrow, mark


@pytest.mark.parametrize("rows", [2, 3, 4])
@pytest.mark.parametrize("upward", [False, True])
def test_vertical_blocked_edge_has_room_for_mark_and_arrowhead(build_spec: Build, rows: int, upward: bool) -> None:
    """直向阻斷邊：列距留得出位置，「✕」維持原尺寸、在連線正中，兩側的連線與箭頭都露出來。"""
    arrow, mark = _arrow_and_mark(build_spec(one_slide([("arch_graph", _blocked_pair(rows, upward))])))
    top, bottom = sorted((arrow.begin_y, arrow.end_y))
    assert abs(mark.height - Inches(0.22)) <= Inches(0.001)
    assert abs(mark.top + mark.height / 2 - (top + bottom) / 2) <= Inches(0.005)
    assert mark.top - top >= Inches(0.099)
    assert bottom - (mark.top + mark.height) >= Inches(0.099)


@pytest.mark.parametrize(("kind", "gap"), [("forward", 0.34), ("blocked", 0.48)])
def test_row_gap_grows_only_for_a_vertical_blocked_edge(build_spec: Build, kind: str, gap: float) -> None:
    """對照組：沒有直向阻斷邊的圖，列距不變。"""
    graph = _blocked_pair(3)
    graph["edges"][0]["kind"] = kind
    shapes = list(Presentation(str(build_spec(one_slide([("arch_graph", graph)])))).slides[1].shapes)
    upper, lower = (
        next(sh for sh in shapes if sh.has_text_frame and sh.text_frame.text.startswith(title))
        for title in ("事件檢核", "阻斷")
    )
    assert abs(lower.top - (upper.top + upper.height) - Inches(gap)) <= Inches(0.002)


def test_blocked_mark_stays_at_the_middle_of_a_long_edge(build_spec: Build) -> None:
    """對照組：夠長的橫向阻斷邊，「✕」仍在正中、維持原尺寸。"""
    arrow, mark = _arrow_and_mark(build_spec(one_slide([("arch_graph", _blocked_pair(1, horizontal=True))])))
    middle = (arrow.begin_x + arrow.end_x) / 2
    assert abs(mark.left + mark.width / 2 - middle) <= Inches(0.005)
    assert abs(mark.width - Inches(0.22)) <= Inches(0.001)


def _arrow_ends(out: Path) -> list[tuple[bool, bool]]:
    """每段連線的（起點有箭頭, 終點有箭頭）。"""
    lines = [sh for sh in Presentation(str(out)).slides[1].shapes if sh.shape_type == MSO_SHAPE_TYPE.LINE]
    return [("headEnd" in sh._element.xml, "tailEnd" in sh._element.xml) for sh in lines]


@pytest.mark.parametrize(("arrow", "ends"), [(None, (False, True)), ("forward", (False, True)), ("both", (True, True))])
def test_straight_edge_draws_the_requested_arrowheads(build_spec: Build, arrow: str | None, ends) -> None:
    """同一對節點的來回（寫入與讀回）畫成一條雙向箭頭；沒寫 `arrow` 時只有終點箭頭。"""
    graph = _blocked_pair(1, horizontal=True)
    graph["edges"] = [{"from": "a", "to": "b", **({} if arrow is None else {"arrow": arrow})}]
    assert _arrow_ends(build_spec(one_slide([("arch_graph", graph)]))) == [ends]


def test_bent_edge_puts_one_arrowhead_at_each_end(build_spec: Build) -> None:
    """折線的雙向箭頭落在兩端：起點段只有起點箭頭，終點段只有終點箭頭，轉角不畫。"""
    graph = _blocked_pair(2)
    graph["cols"] = 2
    graph["nodes"][1]["col"] = 1
    graph["edges"] = [{"from": "a", "to": "b", "arrow": "both"}]
    assert sorted(_arrow_ends(build_spec(one_slide([("arch_graph", graph)])))) == [(False, True), (True, False)]


@pytest.mark.parametrize("tall_first", [True, False])
def test_edges_beside_a_row_spanning_node_stay_level_with_each_neighbor(build_spec: Build, tall_first: bool) -> None:
    """跨列節點接左右鄰居：每條線畫在鄰居的中心高度、是一段水平線，不折過其他節點。"""
    nodes = [{"id": "box", "col": 0, "row": 0, "row_span": 3, "title": "電控箱"}]
    nodes += [{"id": f"n{r}", "col": 1, "row": r, "title": f"鄰居{r}"} for r in range(3)]
    ends = [("box", f"n{r}") if tall_first else (f"n{r}", "box") for r in range(3)]
    graph = {"nodes": nodes, "edges": [{"from": a, "to": b} for a, b in ends], "cols": 2, "rows": 3}
    shapes = list(Presentation(str(build_spec(one_slide([("arch_graph", graph)])))).slides[1].shapes)
    lines = sorted((sh for sh in shapes if sh.shape_type == MSO_SHAPE_TYPE.LINE), key=lambda sh: sh.begin_y)
    neighbors = [
        next(sh for sh in shapes if sh.has_text_frame and sh.text_frame.text.startswith(f"鄰居{r}")) for r in range(3)
    ]
    assert len(lines) == 3
    for ln, node in zip(lines, neighbors, strict=True):
        assert ln.begin_y == ln.end_y
        assert abs(ln.begin_y - (node.top + node.height / 2)) <= Inches(0.005)


@pytest.mark.parametrize("label", ["事件", "事件・稽核", "POST JSON", "查詢結果與稽核紀錄"])
def test_column_gap_fits_the_label_of_a_horizontal_edge(build_spec: Build, theme: Theme, label: str) -> None:
    """橫向邊的標籤放在兩節點之間：欄距依標籤寬度推算，標籤不壓到方框；短標籤維持原本的欄距。"""
    graph = _blocked_pair(1, horizontal=True)
    graph["edges"] = [{"from": "a", "to": "b", "label": label}]
    shapes = list(Presentation(str(build_spec(one_slide([("arch_graph", graph)])))).slides[1].shapes)
    left, right = (
        next(sh for sh in shapes if sh.has_text_frame and sh.text_frame.text.startswith(title))
        for title in ("事件檢核", "阻斷")
    )
    gap = right.left - (left.left + left.width)
    width = Inches(text_em(label) * theme.type.label / 72)
    assert gap >= width
    if label == "事件":
        assert abs(gap - Inches(0.68)) <= Inches(0.002)


def test_edge_label_over_a_node_stops_the_build(build_spec: Build) -> None:
    """折線的標籤放不進線段、會壓到節點時停在建置時，不讓字被方框擋住。"""
    graph = _blocked_pair(2)
    graph["cols"] = 2
    graph["nodes"][1]["col"] = 1
    graph["edges"] = [{"from": "a", "to": "b", "label": "這是一段長到放不進折線橫段而一定會壓到起點方框的邊標籤文字"}]
    with pytest.raises(SpecError, match=r"標籤.*壓到節點「事件檢核」"):
        build_spec(one_slide([("arch_graph", graph)]))


def test_edge_running_through_a_node_stops_the_build(build_spec: Build) -> None:
    """跨過中間節點的連線會蓋住它的字，停在建置時。"""
    nodes = [
        {"id": k, "col": i, "row": 0, "title": name}
        for i, (k, name) in enumerate([("a", "甲"), ("b", "乙"), ("c", "丙")])
    ]
    graph = {"nodes": nodes, "edges": [{"from": "a", "to": "c"}], "cols": 3, "rows": 1}
    with pytest.raises(SpecError, match=r"連線穿過節點「乙」"):
        build_spec(one_slide([("arch_graph", graph)]))


def test_numbered_flow_step_reports_text_under_its_badge(build_spec: Build) -> None:
    """流程圖的圓形序號壓在方塊左上角，方塊太矮放不下文字時一樣停在建置時。"""
    items = [{"title": "一二三四五六", "body": [f"第 {i} 行" for i in range(8)], "kind": "blue"}]
    with pytest.raises(SpecError, match="徽章"):  # 八行說明超過 flow-max-h，方框高度到頂仍放不下
        build_spec(one_slide([("flow", {"items": items, "numbered": True})]))


def _diagram(kind: str) -> dict[str, Any]:
    box = {"title": "甲節點", "body": "一行說明", "kind": "blue"}
    return {
        "flow": {"items": [box, {**box, "title": "乙節點"}]},
        "arch_graph": {
            "cols": 2,
            "rows": 1,
            "nodes": [
                {"id": "a", "col": 0, "row": 0, "title": "甲節點", "en": "Node A", "sub": "一行說明"},
                {"id": "b", "col": 1, "row": 0, "title": "乙節點", "sub": "一行說明"},
            ],
        },
        "timeline_diagram": {"tracks": [{"title": "期程", "phases": [{**box, "time": "第 1 週"}]}]},
    }[kind]


@pytest.mark.parametrize("kind", ["flow", "arch_graph", "timeline_diagram"])
@pytest.mark.parametrize(("align", "expected"), [(None, PP_ALIGN.LEFT), ("center", PP_ALIGN.CENTER)])
def test_diagram_boxes_align_left_unless_centered(build_spec: Build, kind: str, align: str | None, expected) -> None:
    """圖框區塊的 `align` 管方框內每一段（標題、英文名、內文）；沒寫時維持靠左。"""
    block = _diagram(kind) | ({} if align is None else {"align": align})
    out = build_spec(one_slide([(kind, block)]))
    boxes = [
        sh
        for sh in Presentation(str(out)).slides[1].shapes
        if sh.has_text_frame and sh.text_frame.text.startswith("甲節點")
    ]
    assert boxes
    assert {p.alignment for sh in boxes for p in sh.text_frame.paragraphs} == {expected}


def test_unknown_diagram_align_is_rejected(build_spec: Build) -> None:
    with pytest.raises(SpecError, match="align"):
        build_spec(one_slide([("flow", _diagram("flow") | {"align": "right"})]))


_REFS = [  # 示例書目：夠長，在版心寬裡會折成兩行
    (
        "Example, A., & Sample, B. (2026). A deliberately long reference title that runs past the right margin "
        "so that the hanging indent shows on the second line. Example Press."
    ),
    (
        "Noy, N. F., & McGuinness, D. L. (2001). Ontology development 101: A guide to creating your first "
        "ontology (Technical Report KSL-01-05). Stanford Knowledge Systems Laboratory."
    ),
]


def test_references_hang_and_wrap_without_lint_violations(build_spec: Build) -> None:
    from deckstyle.lint import lint_wrap
    from deckstyle.measure import REFLOW

    out = build_spec(one_slide([("references", {"title": "APA 第 7 版", "items": _REFS})]))
    box = _shape(out, 2, lambda sh: sh.name == REFLOW)
    head, *entries = box.text_frame.paragraphs
    assert head.text == "APA 第 7 版" and [p.text for p in entries] == _REFS
    for p in entries:
        ppr = p._p.pPr
        assert int(ppr.get("marL")) == -int(ppr.get("indent")) > 0  # 懸掛縮排：續行內縮、首行齊左
    assert box.text_frame.word_wrap
    assert lint_wrap(out) == []


def test_references_height_grows_with_wrapped_lines(theme: Theme) -> None:
    from deckstyle.blocks import planned_height

    one = planned_height(theme, "references", {"items": ["短書目。"]}, 4.0)
    two = planned_height(theme, "references", {"items": [_REFS[0] * 2]}, 4.0)
    assert 0 < one < two


def test_too_many_references_are_reported(build_spec: Build) -> None:
    with pytest.raises(SpecError, match="超出可用範圍"):
        build_spec(one_slide([("references", {"items": _REFS * 8})]))


def test_empty_references_are_reported(build_spec: Build) -> None:
    with pytest.raises(SpecError, match="沒有書目"):
        build_spec(one_slide([("references", {"items": []})]))


def test_column_gap_clears_zone_borders_around_horizontal_edge_label(build_spec: Build, theme: Theme) -> None:
    """相鄰兩欄各自包在 zone 內時，欄距加計兩側 zone 外擴並置中於淨空區間，標籤不壓到區域邊框。"""
    label = "主動拉取"
    graph = {
        "cols": 3,
        "rows": 2,
        "zones": [
            {"col": 0, "row": 0, "row_span": 2, "kind": "gray"},
            {"col": 1, "row": 0, "col_span": 2, "row_span": 2, "kind": "amber_fill"},
        ],
        "nodes": [
            {"id": "a", "col": 0, "row": 0, "row_span": 2, "title": "版本鏡像"},
            {"id": "b", "col": 1, "row": 0, "title": "測試箱", "badges": [["4b", "dark"]]},
            {"id": "c", "col": 2, "row": 0, "title": "試點箱"},
        ],
        "edges": [{"from": "a", "to": "b", "kind": "green", "label": label}],
    }
    shapes = list(Presentation(str(build_spec(one_slide([("arch_graph", graph)])))).slides[1].shapes)
    left_node, right_node, third_node = (
        next(sh for sh in shapes if sh.has_text_frame and sh.text_frame.text.startswith(t))
        for t in ("版本鏡像", "測試箱", "試點箱")
    )
    label_sh = next(sh for sh in shapes if sh.has_text_frame and sh.text_frame.text == label)
    node_gap = right_node.left - (left_node.left + left_node.width)
    plain_gap = third_node.left - (right_node.left + right_node.width)
    min_width = Inches(text_em(label) * theme.type.label * (1 + theme.lint.bold_extra) / 72)
    assert node_gap >= min_width + Inches(0.20 + 0.10 - 0.002)
    assert plain_gap < node_gap  # 未夾邊標籤的欄間隙不會跟著等幅膨脹
    label_center = label_sh.left + label_sh.width / 2
    expected_center = (left_node.left + left_node.width + Inches(0.10) + right_node.left - Inches(0.10)) / 2
    assert abs(label_center - expected_center) <= Inches(0.002)


def test_cross_row_span_edge_with_single_side_zone_shifts_label_away_from_zone(build_spec: Build) -> None:
    """跨列節點連向單側 zone 節點時，欄距納入該側 zone 並將標籤往無 zone 一側置中，避免壓框。"""
    graph = {
        "cols": 3,
        "rows": 3,
        "zones": [{"col": 1, "row": 1, "row_span": 2, "kind": "gray"}],
        "nodes": [
            {"id": "src", "col": 0, "row": 0, "row_span": 3, "title": "雲端倉庫"},
            {"id": "mirror", "col": 1, "row": 1, "row_span": 2, "title": "版本鏡像"},
            {"id": "stg", "col": 2, "row": 1, "title": "測試箱"},
        ],
        "edges": [{"from": "src", "to": "mirror", "kind": "green", "label": "定期拉取同步"}],
    }
    shapes = list(Presentation(str(build_spec(one_slide([("arch_graph", graph)])))).slides[1].shapes)
    left_node, right_node = (
        next(sh for sh in shapes if sh.has_text_frame and sh.text_frame.text.startswith(t))
        for t in ("雲端倉庫", "版本鏡像")
    )
    label_sh = next(sh for sh in shapes if sh.has_text_frame and sh.text_frame.text == "定期拉取同步")
    expected_center = (left_node.left + left_node.width + right_node.left - Inches(0.10)) / 2
    assert abs((label_sh.left + label_sh.width / 2) - expected_center) <= Inches(0.002)


def test_edge_label_crossing_zone_border_stops_the_build(build_spec: Build) -> None:
    """跨多欄水平邊的標籤若會壓到中間 zone 邊框，停在建置時。"""
    graph = {
        "cols": 4,
        "rows": 1,
        "zones": [{"col": 1, "row": 0, "kind": "gray"}],
        "nodes": [
            {"id": "a", "col": 0, "row": 0, "title": "起點"},
            {"id": "b", "col": 2, "row": 0, "title": "終點"},
        ],
        "edges": [{"from": "a", "to": "b", "label": "一段很長會跨越區域邊框線導致被遮擋的標籤文字"}],
    }
    with pytest.raises(SpecError, match=r"標籤.*壓到區域邊框"):
        build_spec(one_slide([("arch_graph", graph)]))


# 依內容取高度與整組置中：方框不撐到上限、用不完的高度給會撐滿的區塊、整頁內容矮就垂直置中
_ONE_LINE = [{"kind": "blue", "title": f"步驟{i}", "body": "一行說明"} for i in range(3)]
_THREE_LINES = [{"kind": "blue", "title": f"步驟{i}", "body": "第一行\n第二行\n第三行"} for i in range(3)]


def _boxes(path: Path, titles: set[str]) -> list[Any]:
    slide = Presentation(str(path)).slides[1]
    return [sh for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text.split("\n")[0] in titles]


def _titles(items: list[dict[str, Any]]) -> set[str]:
    return {it["title"] for it in items}


def test_flow_box_height_follows_its_text(build_spec: Build, theme: Theme) -> None:
    """沒寫 h 的流程方框依字數取高度：一行說明的方框比上限矮，三行說明的更高，都不超過上限。"""
    short = _boxes(build_spec(one_slide([("flow", {"items": _ONE_LINE})])), _titles(_ONE_LINE))
    tall = _boxes(build_spec(one_slide([("flow", {"items": _THREE_LINES})])), _titles(_THREE_LINES))
    cap = Inches(theme.limits.flow_max_h)
    assert short and tall and short[0].height < tall[0].height <= cap
    assert short[0].height < cap - Inches(0.3)


def test_auto_sized_cards_keep_the_large_type(build_spec: Build, theme: Theme) -> None:
    """卡片依內容取高度後放得下第一階字級，不因高度變矮而改小字。"""
    items = [{"kind": "blue", "title": "甲卡", "body": "一行"}, {"kind": "green", "title": "乙卡", "body": "一行"}]
    box = _boxes(build_spec(one_slide([("cards", {"items": items})])), {"甲卡"})[0]
    assert box.height < Inches(2.2)
    assert box.text_frame.paragraphs[0].runs[0].font.size == Pt(theme.size("cards", "title"))
    assert box.text_frame.paragraphs[1].runs[0].font.size == Pt(theme.size("cards", "body"))


def test_stack_shorter_than_the_page_is_centered(build_spec: Build, theme: Theme) -> None:
    """流程加小表格比可用高度矮：整組垂直置中，上下留白相等。"""
    table = {"rows": [["欄", "值"], ["一", "1"], ["二", "2"]], "col_w": [1, 1]}
    out = build_spec(one_slide([("flow", {"items": _ONE_LINE}), ("table", table)]))
    box = _boxes(out, _titles(_ONE_LINE))[0]
    gf = _shape(out, 2, lambda sh: sh.has_table)
    lay = theme.layout
    top_gap = box.top - Inches(lay.top)
    bottom_gap = Inches(lay.bottom) - (gf.top + gf.height)
    assert top_gap > Inches(0.3) and abs(top_gap - bottom_gap) < Inches(0.02)


def test_sparse_graph_nodes_follow_their_text_and_the_stack_centers(build_spec: Build, theme: Theme) -> None:
    """流程只拿需要的高度，剩下的給架構圖；架構圖節點也依字數取高度，不撐成大方塊，整組垂直置中。"""
    graph = {
        "cols": 2,
        "rows": 1,
        "nodes": [
            {"id": "a", "col": 0, "row": 0, "title": "甲節點"},
            {"id": "b", "col": 1, "row": 0, "title": "乙節點"},
        ],
        "edges": [{"from": "a", "to": "b"}],
    }
    out = build_spec(one_slide([("flow", {"items": _ONE_LINE}), ("arch_graph", graph)]))
    box = _boxes(out, _titles(_ONE_LINE))[0]
    node = _boxes(out, {"甲節點"})[0]
    lay = theme.layout
    assert box.height < Inches(theme.limits.flow_max_h) - Inches(0.3)
    assert node.height < Inches(1.2)
    top_gap = box.top - Inches(lay.top)
    bottom_gap = Inches(lay.bottom) - (node.top + node.height)
    assert top_gap > Inches(0.3) and abs(top_gap - bottom_gap) < Inches(0.02)


def test_dense_graph_keeps_filling_the_page(build_spec: Build, theme: Theme) -> None:
    """節點多行、列數多的架構圖照舊撐滿可用高度：內容需要的列高大於均分的列高時不縮。"""
    sub = "第一行說明\n第二行說明"
    nodes = [
        {"id": f"n{r}{c}", "col": c, "row": r, "title": f"節點{r}{c}", "sub": sub} for r in range(3) for c in range(3)
    ]
    out = build_spec(one_slide([("arch_graph", {"cols": 3, "rows": 3, "nodes": nodes})]))
    last = _boxes(out, {"節點22"})[0]
    assert _near(last.top + last.height, Inches(theme.layout.bottom))


def test_single_line_table_rows_stay_compact(build_spec: Build, theme: Theme) -> None:
    """一行字的表格列最高到 row-max-h，不因頁面空而拉成稀疏的大格子；整張表垂直置中。"""
    rows = [["欄", "值"]] + [["一", "1"]] * 3
    gf = _shape(build_spec(one_slide([("table", {"rows": rows, "col_w": [1, 1]})])), 2, lambda sh: sh.has_table)
    assert all(r.height < Inches(0.8) for r in list(gf.table.rows)[1:])  # 版面空也不拉高：約三倍字高


def test_figure_shorter_than_the_page_is_centered(build_spec: Build, theme: Theme) -> None:
    """寬圖受卡片欄寬度限制、撐不滿高度時，圖與卡片欄整組垂直置中，不把空白全留在下方。"""
    lay = theme.layout
    long = {
        "kind": "blue",
        "title": "怎麼看",
        "body": "這一行卡片說明刻意寫得很長很長很長很長很長很長很長很長很長很長很長很長很長",
    }
    _, pic = _figure_slide(build_spec, side=[long])  # 卡片欄依長句加寬，圖受寬度限制
    top_gap = pic.top - Inches(lay.top)
    bottom_gap = Inches(lay.bottom) - (pic.top + pic.height)
    assert top_gap > Inches(0.05) and abs(top_gap - bottom_gap) < Inches(0.02)


def test_cover_and_closing_draw_no_lines(build_spec: Build) -> None:
    """封面與結語頁只有文字：沒有標題下的主色短線，也沒有署名上方的分隔線。"""
    spec = one_slide([("note", {"lines": ["x"]})])
    spec["meta"] = "作者甲\n指導教授　教授甲"
    spec["slides"].append({"type": "closing", "title": "謝謝", "sub": "下一步", "meta": "作者甲\n聯絡方式"})
    prs = Presentation(str(build_spec(spec)))
    for slide in (prs.slides[0], prs.slides[-1]):
        shapes = [*slide.shapes, *slide.slide_layout.shapes]
        assert [s.name for s in shapes if s.shape_type == MSO_SHAPE_TYPE.LINE] == []


def test_note_draws_no_rule(build_spec: Build) -> None:
    """頁底總結列和上方內容只靠留白分開。"""
    slide = Presentation(str(build_spec(one_slide([("note", {"lines": ["總結"]})])))).slides[1]
    assert [s for s in slide.shapes if s.shape_type == MSO_SHAPE_TYPE.LINE] == []


def test_kpi_row_takes_only_what_its_content_needs(build_spec: Build, theme: Theme) -> None:
    """大數字列依內容取高度：字少不撐成大方塊，副說明多一行就高一行，不被上限截斷而壓到下一個區塊。"""
    items = [{"value": "3", "label": "通過", "kind": "green"}, {"value": "4", "label": "持平", "sub": "一行副說明"}]
    one = blocks.kpi.kpi_box_h(theme, items)
    three = blocks.kpi.kpi_box_h(theme, [{**items[1], "sub": ["第一行", "第二行", "第三行"]}])
    assert one < 2.0 < three


def test_chart_side_column_takes_only_what_its_text_needs(build_spec: Build, theme: Theme) -> None:
    """圖表右側卡片欄依文字取寬度：字少時比預設 side-w 窄，圖表拿走其餘。"""
    side = [{"kind": "blue", "title": "怎麼看", "body": "x"}]
    assert blocks._base.side_width(theme, side) < theme.layout.side_w


def _bar(cats: list[str], side_body: str) -> tuple[str, dict[str, Any]]:
    return (
        "chart",
        {
            "type": "bar",
            "categories": cats,
            "series": [{"name": "s", "values": [0.5] * len(cats)}],
            "fmt": "0.000",
            "side": [{"kind": "blue", "title": "怎麼看", "body": side_body}],
        },
    )


def test_stacked_charts_share_side_and_label_columns(build_spec: Build) -> None:
    """同頁疊放的兩張橫條圖：卡片欄取兩者最寬、類別標籤欄取兩者最寬，卡片左緣與長條起點上下對齊。"""
    spec = one_slide(
        [
            _bar(["短", "標籤"], "x"),
            _bar(["長得多的類別標籤 Category", "乙"], "這一張的卡片說明比較長，卡片欄要更寬"),
        ]
    )
    slide = list(Presentation(str(build_spec(spec))).slides)[1]
    frames = [sh for sh in slide.shapes if sh.has_chart]
    assert len(frames) == 2
    assert frames[0].width == frames[1].width  # 圖框同寬＝卡片欄同寬、卡片左緣對齊
    starts = []
    for gf in frames:
        manual = gf.chart._chartSpace.chart.plotArea.find(qn("c:layout")).find(qn("c:manualLayout"))
        x = float(manual.find(qn("c:x")).get("val"))
        starts.append(gf.left + x * gf.width)
    assert abs(starts[0] - starts[1]) < Inches(0.01)  # 長條起點對齊
    need = blocks.chart.bar_label_need(Theme.load(), ["長得多的類別標籤 Category", "乙"])
    assert abs(starts[0] - frames[0].left - Inches(need)) < Inches(0.01)


def test_bar_chart_reserves_room_for_value_labels() -> None:
    """資料標籤的估寬看數字格式：小數位、千分位、百分比。"""
    assert format_value(0.788, "0.000") == "0.788"
    assert format_value(1234.5, "#,##0.0") == "1,234.5"
    assert format_value(0.452, "0.0%") == "45.2%"
    assert format_value(3.0, "General") == "3"
