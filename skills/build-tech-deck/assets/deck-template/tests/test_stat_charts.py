"""統計圖區塊（區間圖、直方圖、箱形圖、折線帶圖、目標達成圖、熱圖、診斷散佈圖）：位置由數值換算、規格不合就停在建置。

通用的契約（欄位表、大綱、schema、範本涵蓋、下限）由既有的跨區塊測試守；這裡守每種圖自己的承諾：
點與長條的位置對得上數值、算出來的四分位數與組界正確、放不下或資料有誤時說出改法。
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import one_slide
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE

from deckstyle.blocks._plot import Plot, nice_range, nice_step, place_callout, resolve_axis, ticks_of, value_text
from deckstyle.blocks.band_chart import _spread
from deckstyle.blocks.boxplot import five_number
from deckstyle.blocks.histogram import bins_of
from deckstyle.spec import SpecError

Build = Callable[..., Path]
_EMU = 914400

INTERVAL = {
    "items": [
        {"label": "甲", "est": -4.0, "lo": -6.0, "hi": -2.0},
        {"label": "乙", "est": 0.0, "lo": -2.0, "hi": 2.0},
    ],
    "vmin": -10,
    "vmax": 10,
    "baseline": 0,
    "baseline_label": "無差異",
}
HIST = {"edges": [0, 10, 20, 30], "counts": [10, 5, 1], "marks": [{"at": 15, "label": "中位數"}]}
BOX = {
    "groups": [
        {"label": "甲", "low": 1, "q1": 2, "median": 3, "q3": 4, "high": 5},
        {"label": "乙", "values": [1, 2, 3, 4, 5, 6, 7, 30]},
    ],
    "refs": [{"at": 4, "label": "門檻"}],
}
BAND = {
    "x": ["一", "二", "三", "四"],
    "series": [{"name": "實際", "values": [1, 2, None, 4]}, {"name": "預測", "values": [1, 2, 3, 4]}],
    "band": {"name": "帶", "lo": [0.5, 1.5, 2.5, 3.5], "hi": [1.5, 2.5, 3.5, 4.5]},
}
BULLET = {
    "items": [
        {"label": "甲", "actual": 60, "target": 80, "ranges": [50, 75, 100]},
        {"label": "乙", "actual": 90, "target": 80},
    ],
    "vmax": 100,
}
HEAT = {
    "rows": ["甲", "乙"],
    "cols": ["子", "丑"],
    "cells": [[1.0, -0.5], [-0.5, 1.0]],
    "scale": "diverging",
    "fmt": "0.00",
}
DIAG = {
    "type": "parity",
    "x_axis": {"title": "預測", "range": [0, 10]},
    "y_axis": {"title": "實際", "range": [0, 10]},
    "points": [[1, 1.5], [5, 4.5], [9, 9.2]],
}
ALL: dict[str, dict[str, Any]] = {
    "interval_chart": INTERVAL,
    "histogram": HIST,
    "boxplot": BOX,
    "band_chart": BAND,
    "bullet_chart": BULLET,
    "heatmap": HEAT,
    "diagnostic_plot": DIAG,
}


def _shapes(path: Path) -> list[Any]:
    return list(list(Presentation(str(path)).slides)[1].shapes)


def _autos(path: Path, kind: Any) -> list[Any]:
    return [s for s in _shapes(path) if s.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and s.auto_shape_type == kind]


def _cx(shape: Any) -> float:
    return (shape.left + shape.width / 2) / _EMU


# ---- 刻度與數學輔助 ----


def test_nice_ticks_cover_the_range_with_round_steps() -> None:
    lo, hi, step = nice_range(-1856, 323)
    assert step in (500, 250) or step % 100 == 0
    assert lo <= -1856 and hi >= 323
    assert ticks_of(lo, hi, step)[0] == lo and ticks_of(lo, hi, step)[-1] == hi
    assert nice_step(0.7) == 1 and nice_step(1.1) == 2 and nice_step(3) == 5


def test_resolve_axis_pins_explicit_bounds_and_includes_zero_when_asked() -> None:
    assert resolve_axis([3, 9], 0, 12)[:2] == (0, 12)
    lo, hi, _ = resolve_axis([3, 9], None, None, zero=True)
    assert lo <= 0 < hi
    with pytest.raises(SpecError, match="vmin 須小於 vmax"):
        resolve_axis([1, 2], 5, 1)


def test_value_text_uses_a_true_minus_and_an_optional_plus() -> None:
    assert value_text(-321, "#,##0") == "−321"
    assert value_text(323, "+#,##0;−#,##0") == "+323"
    assert value_text(-1856, "+#,##0;−#,##0") == "−1,856"
    assert value_text(0, "+#,##0") == "0" and value_text(-0.001, "0.00") == "0.00"  # 四捨五入成 0 不帶號


def test_five_number_uses_inclusive_quartiles_and_flags_outliers() -> None:
    s = five_number([1, 2, 3, 4, 5, 6, 7, 30])
    assert (s["q1"], s["median"], s["q3"]) == (2.75, 4.5, 6.25)
    assert s["outliers"] == [30] and s["high"] == 7 and s["low"] == 1


def test_bins_of_counts_every_value_once_on_round_edges() -> None:
    values = [1, 2, 2, 3, 8, 9, 14, 15, 15, 29]
    edges, counts = bins_of(values, 3)
    assert sum(counts) == len(values) and len(edges) == len(counts) + 1
    assert all(b > a for a, b in itertools.pairwise(edges))
    assert edges[0] <= min(values) and edges[-1] >= max(values)


def test_spread_separates_crowded_labels_and_leaves_distant_ones() -> None:
    out = _spread([5.0, 5.05, 5.1, 1.0], 0.3, 0.0, 6.0)
    assert out[3] == 1.0  # 遠的不動
    crowded = sorted(out[:3])
    assert all(b - a >= 0.3 - 1e-9 for a, b in itertools.pairwise(crowded))
    assert 4.6 < sum(crowded) / 3 < 5.6  # 以原位置為中心撐開，不是整串往下推
    low = _spread([0.1, 0.15], 0.3, 0.0, 6.0)
    assert min(low) >= 0.0  # 撐開後不出框


# ---- 每種圖都建得出來，且位置由數值換算 ----


@pytest.mark.parametrize("kind", list(ALL))
def test_each_stat_chart_builds_with_a_card_column(kind: str, build_spec: Build) -> None:
    side = [{"kind": "green", "title": "結論甲", "body": ["第一行說明"], "badge": "達標"}]
    path = build_spec(one_slide([(kind, {**ALL[kind], "side": side})]))
    assert any(s.has_text_frame and s.text_frame.text == "達標" for s in _shapes(path))


def test_interval_points_sit_on_the_baseline_when_the_estimate_equals_it(build_spec: Build) -> None:
    path = build_spec(one_slide([("interval_chart", INTERVAL)]))
    dots = sorted(_autos(path, MSO_SHAPE.OVAL), key=lambda s: s.top)
    assert len(dots) == 2
    dashed = [s for s in _shapes(path) if s.shape_type == MSO_SHAPE_TYPE.LINE and s.line.dash_style is not None]
    assert len(dashed) == 1
    assert abs(_cx(dots[1]) - dashed[0].left / _EMU) < 0.01  # est = 0 的那一列，圓點正好壓在 0 的虛線上
    assert _cx(dots[0]) < _cx(dots[1])


def test_histogram_bar_heights_are_proportional_to_counts(build_spec: Build) -> None:
    path = build_spec(one_slide([("histogram", HIST)]))
    rects = _autos(path, MSO_SHAPE.RECTANGLE)
    frame = max(rects, key=lambda s: s.width)
    bars = sorted((s for s in rects if s is not frame), key=lambda s: s.left)
    assert len(bars) == 3
    assert bars[0].height == pytest.approx(2 * bars[1].height, rel=0.01)
    assert bars[0].height == pytest.approx(10 * bars[2].height, rel=0.01)


def test_boxplot_box_spans_the_quartiles(build_spec: Build) -> None:
    kw = {"groups": [{"label": "甲", "low": 0, "q1": 2, "median": 5, "q3": 8, "high": 10}], "vmin": 0, "vmax": 10}
    path = build_spec(one_slide([("boxplot", kw)]))
    boxes = [s for s in _autos(path, MSO_SHAPE.RECTANGLE) if s.width < 2 * _EMU]
    assert len(boxes) == 1
    frame = max(_autos(path, MSO_SHAPE.RECTANGLE), key=lambda s: s.width)
    assert boxes[0].height / frame.height == pytest.approx(0.6, abs=0.01)  # (8 - 2) / (10 - 0)


def test_heatmap_picks_a_readable_text_color_on_every_cell(build_spec: Build, theme: Any) -> None:
    path = build_spec(one_slide([("heatmap", HEAT)]))
    cells = {s.text_frame.text: s for s in _autos(path, MSO_SHAPE.RECTANGLE) if s.has_text_frame and s.text_frame.text}
    dark = cells["1.00"].text_frame.paragraphs[0].runs[0].font.color.rgb
    light = cells["−0.50"].text_frame.paragraphs[0].runs[0].font.color.rgb
    assert dark == theme.white  # 最深的格子（正的極值）反白
    assert light == theme.ink  # 淺的格子用墨色


def test_diagnostic_residual_draws_a_zero_line_through_the_middle(build_spec: Build) -> None:
    kw = {
        "type": "residual",
        "x_axis": {"title": "預測"},
        "y_axis": {"title": "殘差"},
        "points": [[1, 1.0], [2, -2.0], [3, 0.5], [4, -0.5]],
    }
    path = build_spec(one_slide([("diagnostic_plot", kw)]))
    dashed = [s for s in _shapes(path) if s.shape_type == MSO_SHAPE_TYPE.LINE and s.line.dash_style is not None]
    frame = max(_autos(path, MSO_SHAPE.RECTANGLE), key=lambda s: s.width)
    assert len(dashed) == 1 and dashed[0].width > 0.9 * frame.width and dashed[0].height == 0
    assert dashed[0].top == pytest.approx(frame.top + frame.height / 2, abs=_EMU * 0.02)  # 殘差軸對稱，零線在正中


def test_band_chart_breaks_the_line_at_null_and_prints_each_name_once(build_spec: Build) -> None:
    path = build_spec(one_slide([("band_chart", BAND)]))
    texts = [s.text_frame.text for s in _shapes(path) if s.has_text_frame]
    assert all(texts.count(name) == 1 for name in ("實際", "預測", "帶"))
    solid = [s for s in _shapes(path) if s.shape_type == MSO_SHAPE_TYPE.LINE and s.line.dash_style is None]
    assert len(solid) >= 3  # 預測 3 段加實際 1 段（null 兩側各斷開）


# ---- 規格有誤就停在建置並說出改法 ----


@pytest.mark.parametrize(
    ("kind", "edit", "message"),
    [
        ("interval_chart", lambda kw: kw["items"][0].update(lo=0), "lo ≤ est ≤ hi"),
        ("interval_chart", lambda kw: kw.pop("baseline"), "baseline-label 就要寫 baseline"),
        (
            "interval_chart",
            lambda kw: (kw.pop("baseline"), kw.pop("baseline_label"), kw.update(dir_left="← 較準")),
            "dir-left 或 dir-right 就要寫 baseline",
        ),
        ("interval_chart", lambda kw: kw.update(vmin=5, vmax=1), "vmin 須小於 vmax"),
        ("histogram", lambda kw: kw.update(counts=[1, 2]), "多一個"),
        ("histogram", lambda kw: kw.update(edges=[0, 20, 10, 30]), "嚴格遞增"),
        ("histogram", lambda kw: kw["marks"][0].update(at=99), "不在橫軸範圍"),
        ("boxplot", lambda kw: kw["groups"][0].update(values=[1, 2, 3, 4, 5]), "二選一"),
        ("boxplot", lambda kw: kw["groups"][0].pop("q3"), "五項都寫齊"),
        ("boxplot", lambda kw: kw["groups"][0].update(q1=9), "low ≤ q1"),
        ("boxplot", lambda kw: (kw.update(vmax=6), kw["refs"][0].update(at=8)), "不在軸的範圍"),
        ("band_chart", lambda kw: kw["series"][0].update(values=[1, 2]), "一樣長"),
        ("band_chart", lambda kw: kw["band"].update(lo=[9, 9, 9, 9]), "lo ≤ hi"),
        ("band_chart", lambda kw: kw["band"].update(color="red"), "不認得"),
        ("bullet_chart", lambda kw: kw["items"][0].update(ranges=[75, 50]), "由低到高"),
        ("bullet_chart", lambda kw: kw["items"][0].update(ranges=[1, 2, 3, 4]), "最多"),
        ("bullet_chart", lambda kw: kw["items"][0].update(actual=500), "超出軸的範圍"),
        ("heatmap", lambda kw: kw["cells"].pop(), "要是 2 列 × 2 欄"),
        ("heatmap", lambda kw: kw.update(vmin=1, vmax=2), "要跨過 0"),
        ("heatmap", lambda kw: kw.update(cells=[[None, None], [None, None]]), "全是 null"),
        ("diagnostic_plot", lambda kw: kw["points"].append([50, 50]), "超出軸的範圍"),
        ("diagnostic_plot", lambda kw: kw.update(points=[[1, 1]]), "個點"),
        ("diagnostic_plot", lambda kw: kw["points"].append([1, 2, "pink"]), "kind"),
        (
            "band_chart",
            lambda kw: kw.update(annotations=[{"point": 99, "series": "實際", "label": "超界"}]),
            "超出範圍",
        ),
        (
            "band_chart",
            lambda kw: kw.update(annotations=[{"point": 0, "series": "無此線", "label": "錯"}]),
            "不在折線名單",
        ),
        ("band_chart", lambda kw: kw.update(annotations=[{"point": 2, "series": "實際", "label": "缺值"}]), "null"),
        (
            "band_chart",
            lambda kw: kw.update(annotations=[{"point": 0, "series": "實際", "to_series": "實際", "label": "同線"}]),
            "不能相同",
        ),
    ],
)
def test_bad_stat_specs_stop_the_build_with_a_fix(
    kind: str, edit: Callable[[dict[str, Any]], Any], message: str, build_spec: Build
) -> None:
    import copy

    kw = copy.deepcopy(ALL[kind])
    edit(kw)
    with pytest.raises(SpecError, match=message):
        build_spec(one_slide([(kind, kw)]))


def test_heatmap_refuses_cells_too_narrow_for_their_numbers(build_spec: Build) -> None:
    n = 14
    kw = {
        "rows": [f"列{i}" for i in range(2)],
        "cols": [f"欄{i}" for i in range(n)],
        "cells": [[1234.5678] * n for _ in range(2)],
        "fmt": "#,##0.0000",
    }
    with pytest.raises(SpecError, match="格寬"):
        build_spec(one_slide([("heatmap", kw)]))


def test_long_axis_title_stays_on_one_line_when_the_plot_is_narrow(build_spec: Build) -> None:
    """繪圖區窄（列名與數字欄占掉大半）時，橫軸名稱不被繪圖區寬度卡成多行。"""
    title = "誤差差（照抄上週 − 模型，每週立方公尺）"
    kw = {
        **INTERVAL,
        "x_title": title,
        "items": [{**it, "label": "很長很長的列名" * 2 + it["label"]} for it in INTERVAL["items"]],
    }
    path = build_spec(one_slide([("interval_chart", kw)]))
    box = next(s for s in _shapes(path) if s.has_text_frame and s.text_frame.text == title)
    plot = max(_autos(path, MSO_SHAPE.RECTANGLE), key=lambda s: s.width)
    assert box.width > plot.width
    assert abs(_cx(box) - _cx(plot)) < 0.02  # 仍對齊繪圖區中心


def test_place_callout_avoids_data_lines_and_prior_callouts() -> None:
    plot = Plot(1.0, 2.0, 6.0, 4.0)
    segments = [(1.2, 2.5, 6.8, 2.5), (1.2, 3.8, 6.8, 3.8)]  # 兩條橫跨繪圖區的資料線
    bw, bh = 1.4, 0.45
    b1x, b1y = place_callout(plot, bw, bh, (4.0, 2.5), segments=segments)
    for y_line in (2.5, 3.8):
        assert not (b1y - 0.04 <= y_line <= b1y + bh + 0.04)  # 不壓線
    b2x, b2y = place_callout(plot, bw, bh, (4.1, 2.5), segments=segments, occupied=[(b1x, b1y, b1x + bw, b1y + bh)])
    # 與第一個標註框不重疊
    assert b2x + bw <= b1x or b1x + bw <= b2x or b2y + bh <= b1y or b1y + bh <= b2y


def test_place_callout_prefers_near_zero_crossing_over_band_avoidance() -> None:
    """目標下方有淡色帶但上方被多條線擋住時，優先選就近且零穿線的位置，不跨線跑到遠端。"""
    plot = Plot(1.0, 2.0, 6.0, 4.0)
    segments = [(1.2, 4.5, 6.8, 4.5), (1.2, 3.0, 6.8, 3.0)]
    band_spans = [(x, 3.5, 5.8) for x in [1.5, 2.0, 2.5, 3.0]]
    bw, bh = 1.2, 0.45
    _, by = place_callout(plot, bw, bh, (2.2, 5.7), segments=segments, band_spans=band_spans)
    assert by + bh > 4.6  # 留在下區（目標附近），不跨越兩條線跑到 y < 3.0 的上區


def test_place_callout_refuses_a_box_larger_than_the_plot() -> None:
    with pytest.raises(SpecError, match="放不進"):
        place_callout(Plot(1.0, 2.0, 3.0, 2.0), 3.2, 0.5, (2.0, 3.0), segments=[])


def test_place_callout_never_covers_the_target() -> None:
    plot = Plot(1.0, 2.0, 3.0, 2.0)
    assert place_callout(plot, 2.8, 1.5, (2.5, 3.0), segments=[]) is None  # 哪裡放都蓋住點
    pos = place_callout(plot, 1.0, 0.5, (2.5, 3.0), segments=[])
    assert pos is not None
    assert not (pos[0] <= 2.5 <= pos[0] + 1.0 and pos[1] <= 3.0 <= pos[1] + 0.5)


def test_band_chart_makes_headroom_for_a_wide_callout_at_the_peak(build_spec: Build) -> None:
    """最高點上的寬標註：引擎加高縱軸，框留在繪圖區內、不壓資料點。"""
    peak = [6000, 6500, 7000, 9100, 7000, 6500, 6000]
    label = "這一週的實際值超過區間上限很多\n七次裡有三次像這樣超過上限"
    kw = {
        "x": [f"09-{i + 1:02d}" for i in range(7)],
        "series": [{"name": "實際", "values": peak, "kind": "dark"}],
        "annotations": [{"point": 3, "series": "實際", "label": label}],
    }
    path = build_spec(one_slide([("band_chart", kw)]))
    frame = max(_autos(path, MSO_SHAPE.RECTANGLE), key=lambda s: s.width)
    box = next(s for s in _shapes(path) if s.has_text_frame and "超過區間上限" in s.text_frame.text)
    assert box.left >= frame.left and box.left + box.width <= frame.left + frame.width
    assert box.top >= frame.top
    dot = min((s for s in _autos(path, MSO_SHAPE.OVAL)), key=lambda s: s.top)
    assert box.top + box.height < dot.top


def test_band_chart_dense_x_ticks_do_not_overlap_at_edges(build_spec: Build) -> None:
    from deckstyle import lint

    kw = {
        "x": [f"{8 + i // 30:02d}-{i % 30 + 1:02d}" for i in range(53)],
        "series": [{"name": "實際", "values": [5000 + (i % 7) * 200 for i in range(53)], "kind": "dark"}],
        "side": [{"kind": "red", "title": "說明", "body": ["內容文字"]}],
    }
    path = build_spec(one_slide([("band_chart", kw)]))
    assert lint.lint_overlap(path) == []


def test_band_chart_caps_plot_aspect_ratio_when_side_narrows_the_plot(build_spec: Build) -> None:
    """有寬卡片欄縮窄繪圖區時，繪圖區高寬比不超過上限，避免時間序列過度拉高變形。"""
    from deckstyle.blocks.band_chart import _MAX_PLOT_RATIO

    kw = {
        "x": [f"08-{i + 1:02d}" for i in range(30)],
        "series": [{"name": "實際產量", "values": [5000 + (i % 5) * 300 for i in range(30)], "kind": "dark"}],
        "side": [{"kind": "red", "title": "較長的卡片標題用來壓縮左側繪圖區", "body": ["內容說明文字"]}],
    }
    path = build_spec(one_slide([("band_chart", kw)]))
    frame = max(_autos(path, MSO_SHAPE.RECTANGLE), key=lambda s: s.width)
    assert frame.height / frame.width <= _MAX_PLOT_RATIO + 0.02


def test_band_chart_with_x_title_dark_kind_and_annotations_has_no_overlap(build_spec: Build) -> None:
    from deckstyle import lint

    kw = {
        "x": ["08-22", "09-01", "09-08", "09-15", "09-22", "10-01", "10-08"],
        "x_title": "預測起點日期",
        "y_title": "總量",
        "series": [
            {"name": "實際", "values": [5000, 6200, 7100, 5800, 6900, 4200, 5500], "kind": "dark"},
            {"name": "模型", "values": [3200, 3500, 4000, 3600, 2100, 3800, 3700], "kind": "amber"},
            {"name": "照抄", "values": [0, 6000, 6500, 6200, 6000, 5900, 4500], "kind": "blue", "dash": True},
        ],
        "band": {
            "name": "80% 區間",
            "kind": "amber",
            "lo": [2000, 2200, 2400, 2200, 1200, 2400, 2300],
            "hi": [4500, 4800, 5200, 4900, 3500, 5000, 4900],
        },
        "annotations": [
            {
                "point": "09-22",
                "series": "模型",
                "to_series": "實際",
                "label": "實際多高於模型\n平均低估 2,118 m³",
                "kind": "red",
            },
            {"point": 0, "series": "照抄", "label": "前週全停工\n照抄歸 0", "kind": "blue"},
        ],
    }
    path = build_spec(one_slide([("band_chart", kw)]))
    assert lint.lint_wrap(path) == []
    assert lint.lint_overlap(path) == []
    texts = [s.text_frame.text for s in _shapes(path) if s.has_text_frame]
    assert "預測起點日期" in texts
    assert any("實際多高於模型" in t for t in texts)
    assert any("前週全停工" in t for t in texts)


def test_interval_chart_highlight_sub_section_and_dirs_have_no_overlap(build_spec: Build) -> None:
    """區間圖高亮主列、加副標、分區標題與方向提示時，不互壓且虛線分段避開分區標題。"""
    from deckstyle import lint

    kw = {
        "x_title": "誤差差距（m³／週，95% 信賴區間）",
        "fmt": "+#,##0",
        "vmin": -2000,
        "vmax": 2000,
        "baseline": 0,
        "baseline_label": "0（無差異）",
        "dir_left": "← 模型較準",
        "dir_right": "模型較差 →",
        "items": [
            {
                "label": "主要：14 天區塊重抽",
                "sub": "校正相鄰重疊",
                "est": 321,
                "lo": -323,
                "hi": 1856,
                "kind": "amber",
                "highlight": True,
            },
            {
                "label": "換法：7 天區塊重抽",
                "sub": "不同窗長",
                "est": 321,
                "lo": -866,
                "hi": 1508,
                "kind": "gray",
                "section": "敏感度分析：更換重抽法",
            },
            {"label": "對照：獨立假設", "sub": "未校正自相關", "est": 321, "lo": -318, "hi": 943, "kind": "gray"},
        ],
        "side": [
            {"kind": "amber", "title": "區間全跨過 0", "badge": "含 0", "body": ["無法排除隨機波動"]},
        ],
    }
    path = build_spec(one_slide([("interval_chart", kw)]))
    assert lint.lint_wrap(path) == []
    assert lint.lint_overlap(path) == []
    texts = [s.text_frame.text for s in _shapes(path) if s.has_text_frame]
    assert "← 模型較準" in texts and "模型較差 →" in texts
    assert "校正相鄰重疊" in texts and "敏感度分析：更換重抽法" in texts
    dashed = [s for s in _shapes(path) if s.shape_type == MSO_SHAPE_TYPE.LINE and s.line.dash_style is not None]
    assert len(dashed) == 2  # 分區標題上下兩段，不貫穿分區文字


def test_interval_chart_thins_ticks_instead_of_overlapping_them(build_spec: Build) -> None:
    """列名、數字欄與卡片欄把繪圖區擠窄時，橫軸刻度改用較大的間距，相鄰刻度字不互壓（不靠 lint 事後抓）。"""
    from deckstyle import lint

    kw = {
        "x_title": "模型比照抄上週多差幾 m³（每週，95% 信賴區間）",
        "fmt": "+#,##0",
        "vmin": -2000,
        "vmax": 2000,
        "baseline": 0,
        "dir_left": "← 較準",
        "dir_right": "較差 →",
        "items": [
            {"label": "主要：每 14 天一組重抽", "est": 321, "lo": -323, "hi": 1856, "kind": "amber", "highlight": True},
            {"label": "換法檢查：平均 14 天一組", "est": 321, "lo": -874, "hi": 1544, "kind": "gray"},
            {"label": "對照：每週當獨立", "est": 321, "lo": -318, "hi": 943, "kind": "gray"},
        ],
        "side": [
            {
                "kind": "amber",
                "title": "驗收 ②：95% 信賴區間含 0",
                "badge": "無法判定",
                "body": ["模型比照抄上週差 +321 m³（2,429 − 2,108）"],
            },
        ],
    }
    path = build_spec(one_slide([("interval_chart", kw)]))
    assert lint.lint_overlap(path) == []
    texts = {s.text_frame.text for s in _shapes(path) if s.has_text_frame}
    assert "0" in texts  # 參考線的刻度留著
    assert not {"−2,000", "−1,000"} <= texts  # 相鄰兩個擠不下，換成較大的間距
