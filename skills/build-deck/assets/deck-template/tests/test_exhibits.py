"""展圖的規則：瀑布圖勾稽、重點類別高亮、散佈圖與 2×2 的數值定位、資料來源固定位置、故事線的複查標記。"""

from __future__ import annotations

from collections.abc import Callable
from itertools import combinations
from pathlib import Path
from typing import Any

import pytest
from conftest import one_slide
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Emu

from deckstyle import outline
from deckstyle.blocks._plot import Plot
from deckstyle.blocks.chart import waterfall_steps
from deckstyle.blocks.scatter import label_boxes, nice_max
from deckstyle.flowlayout import Rect, overlaps
from deckstyle.spec import SpecError, validate
from deckstyle.theme import Theme

Build = Callable[..., Path]

WATERFALL = {
    "type": "waterfall",
    "categories": ["期初", "增加", "減少", "期末"],
    "series": [{"name": "金額", "values": [100, 30, -50, 80]}],
    "totals": ["期初", "期末"],
}
SCATTER = {
    "x_axis": {"title": "難度（分）", "range": [0, 10]},
    "y_axis": {"title": "效益（萬元）", "range": [0, 100]},
    "items": [{"label": "甲", "x": 2, "y": 80}, {"label": "乙", "x": 8, "y": 20, "kind": "gray"}],
}


def _slide(path: Path, n: int = 2) -> Any:
    return list(Presentation(str(path)).slides)[n - 1]


# ---- 瀑布圖 ----


def test_waterfall_floats_each_change_on_the_running_total() -> None:
    steps = waterfall_steps(["期初", "增加", "減少", "期末"], [100, 30, -50, 80], ["期初", "期末"])
    assert steps == [(0.0, 100.0, "total"), (100.0, 30.0, "up"), (80.0, 50.0, "down"), (0.0, 80.0, "total")]


def test_waterfall_that_does_not_reconcile_names_the_gap() -> None:
    with pytest.raises(SpecError, match=r"不勾稽：「期末」寫 90，前面累加是 80（差 \+10）"):
        waterfall_steps(["期初", "增加", "減少", "期末"], [100, 30, -50, 90], ["期初", "期末"])


@pytest.mark.parametrize(
    ("totals", "message"),
    [(["期初"], "第一個與最後一個"), (["期初", "期末", "其他"], "不在 categories")],
)
def test_waterfall_needs_start_and_end_totals(totals: list[str], message: str) -> None:
    with pytest.raises(SpecError, match=message):
        waterfall_steps(["期初", "增加", "減少", "期末"], [100, 30, -50, 80], totals)


def test_waterfall_running_total_stays_above_zero() -> None:
    with pytest.raises(SpecError, match="≥ 0"):
        waterfall_steps(["期初", "減少", "期末"], [10, -20, -10], ["期初", "期末"])


def test_waterfall_builds_with_signed_labels_and_no_legend(build_spec: Build) -> None:
    chart = next(sh for sh in _slide(build_spec(one_slide([("chart", WATERFALL)]))).shapes if sh.has_chart).chart
    assert not chart.has_legend
    base, bars = chart.plots[0].series
    assert list(base.values) == [0, 100, 80, 0]
    labels = [bars.points[i].data_label.text_frame.text for i in range(4)]
    assert labels == ["100", "+30", "−50", "80"]


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda kw: kw.pop("totals"), "一定要寫 totals"),
        (lambda kw: kw.update(type="column"), "totals 只用在瀑布圖"),
        (lambda kw: kw["series"].append({"name": "又一個", "values": [1, 1, 1, 1]}), "只收一個系列"),
    ],
)
def test_waterfall_spec_errors(edit: Callable[[dict[str, Any]], Any], message: str, build_spec: Build) -> None:
    kw = {**WATERFALL, "series": list(WATERFALL["series"])}
    edit(kw)
    with pytest.raises(SpecError, match=message):
        build_spec(one_slide([("chart", kw)]))


@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"categories": ["甲", "乙"], "series": [{"name": "s", "values": [1]}]}, "系列「s」有 1 個值，但有 2 個類別"),
        ({k: v for k, v in WATERFALL.items() if k != "totals"}, "totals 只用在瀑布圖"),
        ({**WATERFALL, "series": [{"name": "s", "values": [100, 30, -50, 90]}]}, "瀑布圖不勾稽"),
        ({"categories": ["甲"], "series": [{"name": "s", "values": [1]}], "vmin": 5, "vmax": 1}, "vmin（5）須小於"),
    ],
    ids=["值的個數", "沒寫 totals", "不勾稽", "軸範圍顛倒"],
)
@pytest.mark.parametrize("run", [validate, outline.export], ids=["validate", "outline"])
def test_chart_spec_errors_stop_before_drawing(run: Callable[[Any], Any], kw: dict[str, Any], message: str) -> None:
    """不畫圖的指令也擋得下寫錯的圖表，並說出是哪一頁的哪個區塊。"""
    with pytest.raises(SpecError, match=f"^第 2 頁「標題」的 chart 區塊：{message}"):
        run(one_slide([("chart", kw)]))


# ---- 高亮 ----


def test_highlight_keeps_the_series_color_and_mutes_the_rest(build_spec: Build, theme: Theme) -> None:
    kw = {"categories": ["甲", "乙", "丙"], "series": [{"name": "值", "values": [1, 2, 3], "kind": "blue"}]}
    path = build_spec(one_slide([("chart", {**kw, "highlight": ["丙"]})]))
    series = next(sh for sh in _slide(path).shapes if sh.has_chart).chart.plots[0].series[0]
    assert series.points[0].format.fill.fore_color.rgb == theme.dim
    assert series.points[2].format.fill.type is None  # 重點類別不覆寫，沿用系列色
    assert series.format.fill.fore_color.rgb == theme.tones["blue"].line


@pytest.mark.parametrize("kind", ["line", "column"])
def test_gray_series_recedes_behind_the_highlighted_one(kind: str, build_spec: Build, theme: Theme) -> None:
    """`kind: gray` 是對照用的系列：畫成退後的灰，不能比有語義色的那一條更搶眼。"""
    series = [{"name": "對照", "values": [1, 2], "kind": "gray"}, {"name": "本案", "values": [2, 1], "kind": "green"}]
    path = build_spec(one_slide([("chart", {"type": kind, "categories": ["甲", "乙"], "series": series})]))
    drawn = next(sh for sh in _slide(path).shapes if sh.has_chart).chart.plots[0].series
    colors = [(s.format.line.fill if kind == "line" else s.format.fill).fore_color.rgb for s in drawn]
    assert colors == [theme.muted, theme.tones["green"].line]


@pytest.mark.parametrize(
    "kinds",
    [(None, None, None, "gray", None), ("green", None), ("amber", None, None)],
)
def test_a_series_without_a_kind_skips_the_colors_already_taken(
    kinds: tuple[str | None, ...], build_spec: Build, theme: Theme
) -> None:
    series = [{"name": f"系列{k}", "values": [1, 2]} | ({"kind": kind} if kind else {}) for k, kind in enumerate(kinds)]
    path = build_spec(one_slide([("chart", {"categories": ["甲", "乙"], "series": series})]))
    drawn = next(sh for sh in _slide(path).shapes if sh.has_chart).chart.plots[0].series
    colors = [s.format.fill.fore_color.rgb for s in drawn]
    assert len(set(colors)) == len(kinds)
    assert len(kinds) > 3 or theme.tones["red"].line not in colors  # 紅色是警示，三個系列以內不自動用


@pytest.mark.parametrize(("kind", "color"), [("solid_dark", "ink"), ("dark", "ink"), ("gray", "muted")])
def test_scatter_dots_emphasize_in_ink_and_recede_in_gray(
    kind: str, color: str, build_spec: Build, theme: Theme
) -> None:
    items = [{"label": "甲", "x": 2, "y": 80, "kind": kind}, {"label": "乙", "x": 8, "y": 20}]
    path = build_spec(one_slide([("scatter", {**SCATTER, "items": items})]))
    fills = [
        sh.fill.fore_color.rgb
        for sh in _slide(path).shapes
        if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and sh.fill.type
    ]
    assert getattr(theme, color) in fills and theme.tones["blue"].line in fills


@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"type": "line", "highlight": ["甲"]}, "折線圖要突顯一條線"),
        ({"highlight": ["戊"]}, "不在 categories"),
    ],
)
def test_highlight_errors(kw: dict[str, Any], message: str, build_spec: Build) -> None:
    base = {"categories": ["甲", "乙"], "series": [{"name": "值", "values": [1, 2]}]}
    with pytest.raises(SpecError, match=message):
        build_spec(one_slide([("chart", {**base, **kw})]))


# ---- 散佈圖與 2×2 ----


@pytest.mark.parametrize(("v", "want"), [(0.0, 1.0), (7.0, 10.0), (11.0, 20.0), (230.0, 250.0), (0.42, 0.5)])
def test_nice_max_rounds_up_to_a_readable_limit(v: float, want: float) -> None:
    assert nice_max(v) == pytest.approx(want)


def test_scatter_places_points_by_value(build_spec: Build, theme: Theme) -> None:
    path = build_spec(one_slide([("scatter", SCATTER)]))
    dots = [sh for sh in _slide(path).shapes if sh.shape_type == 1 and sh.auto_shape_type == 9]  # 9：橢圓
    xs = sorted(Emu(sh.left + sh.width // 2).inches for sh in dots)
    assert len(dots) == 2 and xs[1] - xs[0] > 3  # 甲（2）與乙（8）相距六成的軸寬


def _label_boxes(dots: list[tuple[float, float]], w: float = 0.6) -> list[Rect]:
    return label_boxes(Plot(0, 0, 6, 3), dots, [w] * len(dots), h=0.2, d=0.16, gap=0.08)


def test_scatter_labels_avoid_dots_and_each_other() -> None:
    """靠在一起的點，名稱各自換邊：兩兩不重疊、不蓋住任何一點，也不超出繪圖區的左右緣。"""
    dots = [(2.0, 1.5), (2.2, 1.55), (2.1, 1.7), (5.9, 1.0), (0.1, 0.5), (3.0, 2.99)]
    boxes = _label_boxes(dots)
    circles = [(x - 0.08, y - 0.08, 0.16, 0.16) for x, y in dots]
    assert not [1 for a, b in combinations(boxes, 2) if overlaps(a, b)]
    assert not [1 for box in boxes for dot in circles if overlaps(box, dot)]
    assert all(0 <= x and x + w <= 6 for x, _, w, _ in boxes)


def test_scatter_labels_make_room_for_a_later_one() -> None:
    """前一個名稱先占了位置、後一個四邊都不空時，前一個要讓開，而不是留下壓疊。"""
    dots = [(3.92, 4.40), (3.62, 4.665), (4.60, 4.665), (5.02, 4.735)]
    boxes = label_boxes(Plot(1, 3, 8, 3), dots, [0.66] * 4, h=0.24, d=0.16, gap=0.08)
    circles = [(x - 0.08, y - 0.08, 0.16, 0.16) for x, y in dots]
    assert not [1 for a, b in combinations(boxes, 2) if overlaps(a, b)]
    assert not [1 for box in boxes for dot in circles if overlaps(box, dot)]


def test_crowded_scatter_still_places_every_label() -> None:
    dots = [(3.0 + 0.01 * k, 1.5) for k in range(40)]
    assert len(_label_boxes(dots)) == 40


def test_scatter_labels_keep_off_the_quadrant_names() -> None:
    """右邊有另一個點、左邊是象限名稱：名稱改放上下，兩者都不壓。"""
    dots, name = [(1.0, 0.25), (1.3, 0.25)], (0.1, 0.1, 0.6, 0.25)
    boxes = label_boxes(Plot(0, 0, 6, 3), dots, [0.6, 0.6], h=0.2, d=0.16, gap=0.08, taken=[name])
    circles = [(x - 0.08, y - 0.08, 0.16, 0.16) for x, y in dots]
    assert not [1 for box in boxes for other in (name, *circles) if overlaps(box, other)]


def test_scatter_labels_cover_a_dot_rather_than_a_quadrant_name() -> None:
    """四邊都不空時寧可蓋到點：壓到象限名稱是兩段字疊在一起，讀不出來。"""
    dots = [(1.0, 0.25), (1.3, 0.25), (1.0, 0.5)]
    name = (0.1, 0.1, 0.6, 0.25)
    box = label_boxes(Plot(0, 0, 6, 3), dots, [0.6] * 3, h=0.2, d=0.16, gap=0.08, taken=[name])[0]
    assert not overlaps(box, name)


def test_scatter_labels_stay_on_the_right_when_nothing_is_in_the_way() -> None:
    dots = [(1.0, 1.0), (3.0, 2.0), (2.0, 3.0)]
    assert all(box[0] > x for box, (x, _) in zip(_label_boxes(dots), dots, strict=True))


def test_scatter_with_split_draws_a_two_by_two(build_spec: Build) -> None:
    kw = {**SCATTER, "split": [5, 50], "quadrants": ["優先", "規劃", "順手", "暫緩"]}
    text = "\n".join(
        sh.text_frame.text for sh in _slide(build_spec(one_slide([("scatter", kw)]))).shapes if sh.has_text_frame
    )
    assert {"優先", "規劃", "順手", "暫緩", "甲", "乙"} <= set(text.split("\n"))


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda kw: kw.update(y_axis={"title": "難度（分）"}), "兩軸的名稱相同"),
        (
            lambda kw: kw.update(items=[{"label": "甲", "x": 12, "y": 1}, {"label": "乙", "x": 1, "y": 1}]),
            "超出軸的範圍",
        ),
        (lambda kw: kw.update(items=[{"label": "甲", "x": 1, "y": 1}, {"label": "甲", "x": 2, "y": 2}]), "名稱重複"),
        (lambda kw: kw.update(quadrants=["一", "二", "三", "四"]), "要搭配 split"),
        (lambda kw: kw.update(split=[20, 50]), "須在軸的範圍"),
        (lambda kw: kw.update(items=[{"label": "甲", "x": 1, "y": 1}]), "至少兩個點"),
        (lambda kw: kw.update(x_axis={"name": "錯的鍵"}), "x-axis 須寫成"),
    ],
)
def test_scatter_spec_errors(edit: Callable[[dict[str, Any]], Any], message: str) -> None:
    kw = dict(SCATTER)
    edit(kw)
    with pytest.raises(SpecError, match=message):
        validate(one_slide([("scatter", kw)]))


# ---- 資料來源 ----


def test_source_sits_at_the_same_place_on_every_page(build_spec: Build, theme: Theme) -> None:
    spec = one_slide([("note", {"lines": ["結論"]})])
    spec["slides"][0]["source"] = "資料來源：甲"
    spec["slides"].append(
        {"title": "第二頁", "blocks": [{"block": "cards", "items": [{"title": "卡"}]}], "source": "資料來源：乙"}
    )
    path = build_spec(spec)
    boxes = [next(sh for sh in _slide(path, n).shapes if sh.name == "資料來源") for n in (2, 3)]
    assert [b.text_frame.text for b in boxes] == ["資料來源：甲", "資料來源：乙"]
    assert boxes[0].top == boxes[1].top
    lay = theme.layout
    assert Emu(boxes[0].top + boxes[0].height).inches == pytest.approx(lay.bottom, abs=0.01)
    note = next(sh for sh in _slide(path).shapes if sh.has_text_frame and sh.text_frame.text == "結論")
    assert Emu(note.top).inches < lay.bottom - lay.source_h - lay.note_h + 0.1  # note 上移，讓出來源列


def test_source_appears_in_the_outline() -> None:
    spec = one_slide([("note", {"lines": ["結論"]})])
    spec["slides"][0]["source"] = "資料來源：甲"
    assert "<small>資料來源：甲</small>" in outline.export(spec)


# ---- 標題下資料列 ----


def test_lede_sits_under_the_title_and_pushes_content_down(build_spec: Build, theme: Theme) -> None:
    plain = one_slide([("cards", {"items": [{"title": "卡"}]})])
    withl = one_slide([("cards", {"items": [{"title": "卡"}]})])
    withl["slides"][0]["lede"] = "資料劃分：日報 292 天"
    box = next(sh for sh in _slide(build_spec(withl)).shapes if sh.name == "標題下資料列")
    assert box.text_frame.text == "資料劃分：日報 292 天"
    assert Emu(box.top).inches == pytest.approx(theme.frame.lede_y, abs=0.01)
    assert not any(sh.name == "標題下資料列" for sh in _slide(build_spec(plain)).shapes)

    def top_of_cards(spec: dict[str, Any]) -> float:
        shapes = [sh for sh in _slide(build_spec(spec)).shapes if sh.has_text_frame and sh.text_frame.text == "卡"]
        return Emu(shapes[0].top).inches

    assert top_of_cards(withl) >= top_of_cards(plain)  # 內容區上緣不會比沒有資料列時高


def test_lede_must_be_text_and_appears_in_the_outline() -> None:
    spec = one_slide([("note", {"lines": ["結論"]})])
    spec["slides"][0]["lede"] = "前提：只看訓練期"
    assert "前提：只看訓練期" in outline.export(spec)
    spec["slides"][0]["lede"] = 5
    with pytest.raises(SpecError, match="lede 須為字串"):
        validate(spec)


def test_lede_only_on_content_pages() -> None:
    spec = {**one_slide([("note", {"lines": ["結論"]})])}
    spec["slides"].append({"type": "divider", "title": "章", "lede": "不收"})
    with pytest.raises(SpecError, match="未知欄位 lede"):
        validate(spec)


def test_figure_slot_shrinks_by_the_lede_height(theme: Theme) -> None:
    from deckstyle.blocks.shots import figure_slot

    w0, h0 = figure_slot(theme)
    w1, h1 = figure_slot(theme, lede=True)
    assert w0 == w1 and h0 - h1 == pytest.approx(theme.layout.lede_h)


# ---- 故事線 ----


@pytest.mark.parametrize(
    ("title", "topic"),
    [
        ("市場成長", True),
        ("參考文獻", True),
        ("探討三種通路的優缺點與適用情境", True),
        ("經銷商模式可保留接觸管道並縮短上線時間", False),
        ("兩週試點，三項指標都達標", False),
        ("營收成長 12%", False),
    ],
)
def test_topic_like_titles(title: str, topic: bool) -> None:
    assert outline.topic_like(title) is topic


def test_storyline_flags_topic_cover_title() -> None:
    spec = one_slide([("table", {"rows": [["甲", "乙"], ["1", "2"]], "col_w": [1, 1]})], title="乙是甲的兩倍")
    spec["title"] = "雙碼掃描導入提案"
    assert "封面標題像主題" in outline.storyline(spec)
    spec["title"] = "工時、防錯與追溯\n都由雙碼掃描把關"
    assert "封面標題像主題" not in outline.storyline(spec)


def test_storyline_flags_data_without_source() -> None:
    kw = {"categories": ["甲", "乙"], "series": [{"name": "值", "values": [1, 2]}]}
    spec = one_slide([("chart", kw)], title="乙是甲的兩倍")
    assert "沒寫資料來源" in outline.storyline(spec)
    spec["slides"][0]["source"] = "資料來源：甲"
    spec["title"] = "乙比甲多一倍"
    assert "⚠" not in outline.storyline(spec)


def test_storyline_flags_filler_pages() -> None:
    """分隔頁與結語頁不帶資訊：段落靠 ref 標示，請求寫進摘要與最後一頁。"""
    spec = one_slide([("table", {"col_w": [1, 1], "rows": [["甲", "乙"], ["1", "2"]]})], title="乙是甲的兩倍")
    spec["slides"] += [
        {"type": "divider", "ref": "附錄", "title": "附錄", "sub": "明細"},
        {"type": "closing", "title": "謝謝，歡迎提問"},
    ]
    text = outline.storyline(spec)
    assert "## 附錄　明細　⚠ 分隔頁不帶資訊" in text
    assert "4. （結語）謝謝，歡迎提問　⚠ 結語頁不帶資訊" in text


@pytest.mark.parametrize(
    ("blocks", "hollow"),
    [
        ([("cards", {"items": [{"title": "甲", "body": "說明"}]})], True),
        ([("columns", {"cols": [{"title": "甲", "items": ["一"]}]}), ("note", {"lines": ["結論"]})], True),
        ([("kpi", {"items": [{"value": "1", "label": "甲"}]})], True),
        (
            [("kpi", {"items": [{"value": "1", "label": "甲"}]}), ("table", {"col_w": [1], "rows": [["甲"], ["1"]]})],
            False,
        ),
        ([("references", {"items": ["作者（2020）。書名。出版社。"]})], False),
    ],
)
def test_storyline_flags_pages_without_a_figure_or_table(
    blocks: list[tuple[str, dict[str, Any]]], hollow: bool
) -> None:
    """主圖要是圖、表或圖解；只有文字區塊（含大數字）的頁標出來，參考文獻頁不算。"""
    spec = one_slide(blocks, title="乙是甲的兩倍")
    spec["slides"][0]["source"] = "資料來源：甲"
    assert ("沒有圖或表" in outline.storyline(spec)) is hollow


# ---- 橫條圖的參考線 ----

BAR = {
    "type": "bar",
    "categories": ["甲", "乙", "丙"],
    "series": [{"name": "值", "values": [2400, 2100, 1900]}],
    "vmax": 3000,
}


def _ref_lines(path: Path) -> list[Any]:
    """投影片上的虛線連接線（參考線）。"""
    return [sh for sh in _slide(path).shapes if sh.shape_type is not None and sh.shape_type == 9 and sh.line.dash_style]


def test_bar_ref_lines_sit_at_their_value_on_the_pinned_axis(build_spec: Build) -> None:
    """軸 0–3000 釘死：1500 的線在 0 與 3000 的正中間；線垂直、虛線，標籤印在線頂。"""
    refs = [{"at": v, "label": f"線{v}"} for v in (0, 1500, 3000)]
    path = build_spec(one_slide([("chart", {**BAR, "refs": refs})]))
    lines = sorted(_ref_lines(path), key=lambda sh: sh.left)
    assert len(lines) == 3
    assert all(sh.width == 0 and sh.height > 0 for sh in lines)  # 垂直
    assert lines[1].left - lines[0].left == pytest.approx(lines[2].left - lines[1].left, abs=2)
    texts = [sh.text_frame.text for sh in _slide(path).shapes if sh.has_text_frame]
    assert {"線0", "線1500", "線3000"} <= set(texts)


def test_bar_ref_line_defaults_to_red_and_follows_kind(build_spec: Build, theme: Theme) -> None:
    path = build_spec(
        one_slide(
            [
                (
                    "chart",
                    {
                        **BAR,
                        "refs": [{"at": 1800, "label": "門檻"}, {"at": 900, "label": "目標", "kind": "green"}],
                    },
                )
            ]
        )
    )
    colors = {sh.line.color.rgb for sh in _ref_lines(path)}
    assert colors == {theme.tones["red"].line, theme.tones["green"].line}


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda kw: kw.update(type="line"), "只用在橫條圖與直條圖"),
        (lambda kw: kw.update(type="column", labels=False), "labels 不可關"),
        (lambda kw: kw.pop("vmax"), "要寫 vmax"),
        (lambda kw: kw["refs"][0].update(at=3500), "不在軸的範圍"),
        (lambda kw: kw["refs"][0].update(at=-1), "不在軸的範圍"),
    ],
)
def test_bar_refs_reject_what_cannot_be_placed(
    edit: Callable[[dict[str, Any]], Any], message: str, build_spec: Build
) -> None:
    kw = {**BAR, "refs": [{"at": 1800, "label": "門檻"}]}
    edit(kw)
    with pytest.raises(SpecError, match=message):
        build_spec(one_slide([("chart", kw)]))


# ---- 卡片的判定徽章 ----


def _badges(path: Path, text: str) -> list[Any]:
    return [sh for sh in _slide(path).shapes if sh.has_text_frame and sh.text_frame.text == text and sh.shape_type == 1]


def test_card_badge_sits_at_the_right_edge_of_its_card_and_clear_of_the_title(build_spec: Build) -> None:
    items = [
        {"kind": "red", "title": "① 及格門檻檢定", "body": ["及格標準：1,792 m³ 以下"], "badge": "未達標"},
        {"kind": "blue", "title": "② 誤差幅度評估", "body": ["誤差占比：43%"], "badge": "偏高：占 43%"},
    ]
    path = build_spec(one_slide([("cards", {"items": items})]))
    slide = _slide(path)
    for it in items:
        (pill,) = _badges(path, it["badge"])
        title = next(sh for sh in slide.shapes if sh.has_text_frame and sh.text_frame.paragraphs[0].text == it["title"])
        assert pill.left + pill.width == pytest.approx(title.left + title.width, abs=2)  # 靠卡片右緣
        reserve = int(title.text_frame.paragraphs[0]._p.pPr.get("marR"))
        assert title.left + title.width - reserve >= title.left  # 標題讓出徽章，沒有負寬
        assert pill.left >= title.left + title.width - reserve - 2  # 徽章不進標題的文字區
        assert pill.top >= title.top and pill.top + pill.height <= title.top + title.height + 2


def test_card_badge_takes_the_semantic_color(build_spec: Build, theme: Theme) -> None:
    path = build_spec(
        one_slide([("cards", {"items": [{"kind": "amber", "title": "③ 統計顯著檢定", "badge": "未通過"}]})])
    )
    (pill,) = _badges(path, "未通過")
    assert pill.fill.fore_color.rgb == theme.cards["amber_fill"].fill


def test_side_column_widens_for_the_badge(theme: Theme) -> None:
    from deckstyle.blocks._base import side_width

    plain = [{"title": "及格門檻檢定及格門檻檢定及格門檻檢定", "kind": "red"}]
    badged = [{**plain[0], "badge": "未達標"}]
    assert side_width(theme, badged) > side_width(theme, plain)


def test_chart_side_cards_accept_a_badge(build_spec: Build) -> None:
    kw = {
        **BAR,
        "refs": [{"at": 1800, "label": "門檻"}],
        "side": [{"kind": "red", "title": "未過關", "badge": "未達標"}],
    }
    path = build_spec(one_slide([("chart", kw)]))
    assert _badges(path, "未達標")


def test_column_ref_line_is_horizontal_at_its_height_with_a_tag_at_the_right_end(build_spec: Build) -> None:
    """直條圖：軸 0–3000 釘死，1500 的線在 0 與 3000 的正中間高度；線橫向、虛線，右端接徽章寫標籤。"""
    kw = {**BAR, "type": "column", "refs": [{"at": v, "label": f"線{v}"} for v in (0, 1500, 3000)]}
    path = build_spec(one_slide([("chart", kw)]))
    lines = sorted(_ref_lines(path), key=lambda sh: sh.top)
    assert len(lines) == 3
    assert all(sh.height == 0 and sh.width > 0 for sh in lines)  # 水平
    assert lines[1].top - lines[0].top == pytest.approx(lines[2].top - lines[1].top, abs=2)
    for v in (0, 1500, 3000):
        (tag,) = _badges(path, f"線{v}")
        line = next(sh for sh in lines if abs((sh.top) - (tag.top + tag.height / 2)) < 3)
        assert tag.left >= line.left + line.width - 2  # 徽章接在線的右端
