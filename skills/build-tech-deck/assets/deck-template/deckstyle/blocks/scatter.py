"""`scatter`：散佈圖；寫 `split` 就畫十字分成四象限，成為 2×2 矩陣。

每個點的位置都由規格裡的數值算出（`x`、`y`），不手擺：2×2 矩陣的座標軸因此必須是量得到的兩個維度，
每個項目落在哪一格都經得起追問。軸只標起訖值與軸名，點旁直接寫名稱，不用圖例。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from functools import partial
from typing import Any

from pptx.enum.text import PP_ALIGN

from ..draw import badge, kind_line, line, seg, text_box
from ..measure import text_em
from ..outline import md_parts, md_table
from ..schema import NUM, STR, STRS
from ..spec import SpecError
from ..theme import Theme
from ._base import TXT, Context, check_unique
from ._plot import (
    AXIS,
    PAD,
    TITLE_H,
    Plot,
    box_of,
    chart_block,
    check_axis,
    floor_of,
    format_value,
    frame,
    need_height,
    put_side,
    row_text,
)

_DOT = 0.16  # 點的直徑（英吋）
_GAP = 0.08  # 點與名稱之間
_TICK_H = 0.26  # 橫軸起訖值列
_MIN_PLOT_H = 0.5


def nice_max(v: float) -> float:
    """不小於 v 的「好讀」上限：1、2、2.5、5 乘 10 的次方。"""
    if v <= 0:
        return 1.0
    mag = 10 ** math.floor(math.log10(v))
    return next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= v)


def _range(axis: Mapping[str, Any], values: Sequence[float]) -> tuple[float, float]:
    """軸的範圍；省略時從 0 到不小於最大值 1.1 倍的好讀上限。"""
    if "range" in axis:
        lo, hi = (float(v) for v in axis["range"])
        return lo, hi
    return 0.0, nice_max(max(values) * 1.1)


def _check(where: str, kw: Mapping[str, Any]) -> None:
    items = kw["items"]
    if len(items) < 2:
        raise SpecError(f"{where}：items 至少兩個點；只有一個數字用 kpi")
    for key in ("x_axis", "y_axis"):
        check_axis(where, key, kw[key])
    if kw["x_axis"]["title"] == kw["y_axis"]["title"]:
        raise SpecError(f"{where}：兩軸的名稱相同；橫軸與縱軸須是兩個不同、可分別量測的維度")
    check_unique(f"{where}：點的名稱", [it["label"] for it in items])
    for key in ("x", "y"):
        values = [it[key] for it in items]
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
            raise SpecError(f"{where}：每個點的 {key} 須為數字（位置由數值算出，不手擺）")
        lo, hi = _range(kw[f"{key}_axis"], [float(v) for v in values])
        if out := [it["label"] for it in items if not lo <= float(it[key]) <= hi]:
            raise SpecError(f"{where}：{'、'.join(map(str, out))} 的 {key} 超出軸的範圍 {lo:g}–{hi:g}")
    split = kw.get("split")
    if kw.get("quadrants") and not split:
        raise SpecError(f"{where}：quadrants 要搭配 split（兩條分界線的位置）")
    if split is not None:
        if len(split) != 2:
            raise SpecError(f"{where}：split 須為 [橫軸分界, 縱軸分界]：{split!r}")
        for key, at in zip(("x", "y"), split, strict=True):
            lo, hi = _range(kw[f"{key}_axis"], [float(it[key]) for it in items])
            if not lo < float(at) < hi:
                raise SpecError(f"{where}：split 的 {key} 分界 {at} 須在軸的範圍 {lo:g}–{hi:g} 之內")
    if (q := kw.get("quadrants")) is not None and len(q) != 4:
        raise SpecError(f"{where}：quadrants 須為四個，依序是左上、右上、左下、右下")


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    x_axis: Mapping[str, Any],
    y_axis: Mapping[str, Any],
    items: Sequence[dict[str, Any]],
    split: Sequence[float] | None = None,
    quadrants: Sequence[str] | None = None,
    fmt: str = "General",
    side: Sequence[dict[str, Any]] | None = None,
) -> float:
    """散佈圖或 2×2 矩陣：白底繪圖區、起訖值與軸名、點加名稱；`split` 畫虛線十字，`quadrants` 標四格名稱。"""
    box_h, area_w, side_w = box_of(t, height, ctx, side)
    tick, axis_fs, label_fs = (t.size("scatter", k) for k in ("tick", "axis", "label"))
    (x0, x1), (y0, y1) = (_range(ax, [float(it[k]) for it in items]) for ax, k in ((x_axis, "x"), (y_axis, "y")))
    ticks_w = max(text_em(format_value(v, fmt)) for v in (y0, y1)) * tick / 72 / t.lint.safety + PAD  # 照 lint 估寬
    plot = Plot(
        t.layout.left + ticks_w, y + TITLE_H, area_w - ticks_w, box_h - TITLE_H - _TICK_H - TITLE_H
    )  # 上方是縱軸名稱，下方是起訖值與橫軸名稱
    need_height("散佈圖", plot.h, _MIN_PLOT_H)

    desc = "；".join(f"{it['label']}（{it['x']}, {it['y']}）" for it in items)
    axes = f"橫軸 {x_axis['title']}（{x0:g}–{x1:g}），縱軸 {y_axis['title']}（{y0:g}–{y1:g}）"
    frame(t, slide, plot, f"{'2×2 矩陣' if split else '散佈圖'}：{axes}；{desc}")
    title = partial(text_box, t, slide, size=axis_fs, color=t.ink, bold=True)
    title(t.layout.left, y, area_w, TITLE_H - 0.04, y_axis["title"])
    for v, align, tx, ty, w, h in (  # 四個起訖值：縱軸上下兩端、橫軸左右兩端
        (y1, PP_ALIGN.RIGHT, t.layout.left, plot.y, ticks_w - PAD / 2, 0.24),
        (y0, PP_ALIGN.RIGHT, t.layout.left, plot.bottom - tick / 72 * t.type.line_em, ticks_w - PAD / 2, 0.24),
        (x0, PP_ALIGN.LEFT, plot.x, plot.bottom + 0.04, 1.2, _TICK_H),
        (x1, PP_ALIGN.RIGHT, plot.right - 1.2, plot.bottom + 0.04, 1.2, _TICK_H),
    ):
        text_box(t, slide, tx, ty, w, h, format_value(v, fmt), size=tick, color=t.gray, align=align)
    title(plot.x, plot.bottom + _TICK_H, plot.w, TITLE_H, x_axis["title"], align=PP_ALIGN.CENTER)

    if split:
        sx, sy = plot.px(float(split[0]), x0, x1), plot.py(float(split[1]), y0, y1)
        for ends in ((sx, plot.y, sx, plot.bottom), (plot.x, sy, plot.right, sy)):
            seg(t, slide, *ends, color=t.muted, weight=t.line_hair, dash=True, arrow=False)
        qfs = t.size("scatter", "quadrant")
        qh = qfs / 72 * t.type.line_em + 0.02
        left = (plot.x + PAD, sx - plot.x - 2 * PAD, PP_ALIGN.LEFT)
        right = (sx + PAD, plot.right - sx - 2 * PAD, PP_ALIGN.RIGHT)
        top, bottom = plot.y + PAD, plot.bottom - PAD - qh
        corners = ((left, top), (right, top), (left, bottom), (right, bottom))
        for name, ((qx, qw, align), qy) in zip(quadrants or (), corners, strict=False):
            text_box(t, slide, qx, qy, qw, qh, name, size=qfs, color=t.gray, bold=True, align=align)
    else:
        line(t, slide, plot.x, plot.bottom, plot.w)  # 沒有十字時，零軸以外不加格線

    for it in items:
        cx, cy = plot.px(float(it["x"]), x0, x1), plot.py(float(it["y"]), y0, y1)
        kind = it.get("kind") or "blue"
        color = t.muted if kind == "gray" else kind_line(t, kind)  # gray 是淡化的點：讓上色的點成為焦點
        badge(t, slide, cx, cy, "", d=_DOT, fs=label_fs, fill=color, line_color=t.white)
        width = text_em(str(it["label"])) * label_fs / 72 * (1 + t.lint.bold_extra) / t.lint.safety + 0.02
        left_side = cx + _DOT / 2 + _GAP + width > plot.right  # 靠右緣的點，名稱改寫在左邊
        lx = cx - _DOT / 2 - _GAP - width if left_side else cx + _DOT / 2 + _GAP
        align = PP_ALIGN.RIGHT if left_side else PP_ALIGN.LEFT
        row_text(t, slide, lx, cy, width, it["label"], label_fs, t.ink, align=align)
    put_side(t, slide, y, box_h, area_w, side_w, side)
    return box_h


def _outline(kw: Mapping[str, Any]) -> str:
    xt, yt = kw["x_axis"]["title"], kw["y_axis"]["title"]
    rows = [["項目", xt, yt], *([it["label"], str(it["x"]), str(it["y"])] for it in kw["items"])]
    split = ""
    if kw.get("split"):
        quad = f"（{'、'.join(kw['quadrants'])}）" if kw.get("quadrants") else ""
        split = f"分界：{xt} = {kw['split'][0]}，{yt} = {kw['split'][1]}{quad}"
    return md_parts(md_table(rows), split, side=kw.get("side"))


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    return floor_of(t, kw, ctx, TITLE_H + t.limits.chart_min_plot_h + _TICK_H + TITLE_H)


BLOCK = chart_block(
    name="scatter",
    fields={
        "req": ("x_axis", "y_axis", "items"),
        "opt": ("split", "quadrants", "fmt", "side"),
        "lists": {"items": {"req": ("label", "x", "y"), "opt": ("kind",), "kinds": ("kind",)}, "side": TXT},
    },
    types={
        "x_axis": AXIS,
        "y_axis": AXIS,
        "label": STR,
        "quadrants": {**STRS, "minItems": 4, "maxItems": 4},
        "split": {"type": "array", "items": NUM, "minItems": 2, "maxItems": 2},
    },
    draw=draw,
    outline=_outline,
    check=_check,
    floor=_floor,
)
