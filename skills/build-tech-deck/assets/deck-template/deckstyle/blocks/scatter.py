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
from ..flowlayout import Point, Rect, overlaps
from ..measure import text_em
from ..outline import md_parts, md_table
from ..schema import NUM, STR, STRS
from ..spec import SpecError
from ..theme import Theme
from ._base import TXT, Context, check_unique
from ._plot import (
    AXIS,
    Plot,
    box_of,
    chart_block,
    check_axis,
    floor_of,
    format_value,
    frame,
    line_h,
    need_height,
    put_side,
    row_text,
    text_w,
)

_TICK_H = 0.26  # 橫軸起訖值列（英吋）
_TICK_W = 1.2  # 橫軸起訖值的字框：各自靠繪圖區的左右緣
_MIN_PLOT_H = 0.5
_LABEL_TRIES = 5000  # 名稱擺法最多試幾個位置：點擠成一團時也要很快結束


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


def _settle(choices: Sequence[Sequence[Rect]]) -> list[Rect] | None:
    """每個名稱各挑一個位置，兩兩不重疊；排不出來或試太多次回 `None`。"""
    placed: list[Rect] = []
    tries = iter(range(_LABEL_TRIES))

    def place(k: int) -> bool:
        if k == len(choices):
            return True
        for spot in choices[k]:
            if next(tries, None) is None:
                return False
            if not any(overlaps(spot, o) for o in placed):
                placed.append(spot)
                if place(k + 1):
                    return True
                placed.pop()
        return False

    return placed if place(0) else None


def label_boxes(
    plot: Plot,
    dots: Sequence[Point],
    widths: Sequence[float],
    h: float,
    d: float,
    gap: float,
    taken: Sequence[Rect] = (),
) -> list[Rect]:
    """各點名稱的框：依序偏好右、左、上、下，取第一組不超出繪圖區、不壓到點與 `taken`（象限名稱）、也不互壓的擺法。

    左右兩側與點同高，點在軸上時名稱照樣跨出半行。擠到排不出來時先容許蓋到點，再逐一取當下空著的位置，
    剩下的壓疊由建置後的檢查回報。
    """
    points = [(x - d / 2, y - d / 2, d, d) for x, y in dots]
    clear: list[list[Rect]] = []
    free: list[list[Rect]] = []
    for (x, y), w in zip(dots, widths, strict=True):
        reach = d / 2 + gap
        right, left = (x + reach, y - h / 2, w, h), (x - reach - w, y - h / 2, w, h)
        above, below = (x - w / 2, y - d / 2 - h, w, h), (x - w / 2, y + d / 2, w, h)
        spots = [
            right,
            left,
            *([above] if above[1] >= plot.y else []),
            *([below] if below[1] + h <= plot.bottom else []),
        ]
        inside = [s for s in spots if s[0] >= plot.x and s[0] + w <= plot.right]
        free.append(
            [s for s in inside if not any(overlaps(s, o) for o in taken)]
            or [right if right[0] + w <= plot.right else left]
        )
        clear.append([s for s in free[-1] if not any(overlaps(s, p) for p in points)] or free[-1])
    if placed := _settle(clear) or _settle(free):
        return placed
    placed = []
    for options in clear:
        placed.append(next((s for s in options if not any(overlaps(s, o) for o in placed)), options[0]))
    return placed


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
    ticks_w = (
        max(text_em(format_value(v, fmt)) for v in (y0, y1)) * tick / 72 / t.lint.safety + t.plot.pad
    )  # 照 lint 估寬
    plot = Plot(
        t.layout.left + ticks_w, y + t.plot.title_h, area_w - ticks_w, box_h - t.plot.title_h - _TICK_H - t.plot.title_h
    )  # 上方是縱軸名稱，下方是起訖值與橫軸名稱
    need_height("散佈圖", plot.h, _MIN_PLOT_H)

    desc = "；".join(f"{it['label']}（{it['x']}, {it['y']}）" for it in items)
    axes = f"橫軸 {x_axis['title']}（{x0:g}–{x1:g}），縱軸 {y_axis['title']}（{y0:g}–{y1:g}）"
    frame(t, slide, plot, f"{'2×2 矩陣' if split else '散佈圖'}：{axes}；{desc}")
    title = partial(text_box, t, slide, size=axis_fs, color=t.ink, bold=True)
    title(t.layout.left, y, area_w, t.plot.title_h - 0.04, y_axis["title"])
    for v, align, tx, ty, w, h in (  # 四個起訖值：縱軸上下兩端、橫軸左右兩端
        (y1, PP_ALIGN.RIGHT, t.layout.left, plot.y, ticks_w - t.plot.pad / 2, 0.24),
        (y0, PP_ALIGN.RIGHT, t.layout.left, plot.bottom - tick / 72 * t.type.line_em, ticks_w - t.plot.pad / 2, 0.24),
        (x0, PP_ALIGN.LEFT, plot.x, plot.bottom + t.plot.tick_gap, _TICK_W, _TICK_H),
        (x1, PP_ALIGN.RIGHT, plot.right - _TICK_W, plot.bottom + t.plot.tick_gap, _TICK_W, _TICK_H),
    ):
        text_box(t, slide, tx, ty, w, h, format_value(v, fmt), size=tick, color=t.gray, align=align)
    title(plot.x, plot.bottom + _TICK_H, plot.w, t.plot.title_h, x_axis["title"], align=PP_ALIGN.CENTER)

    names: list[Rect] = []  # 象限名稱的字佔的框：點的名稱要避開
    if split:
        sx, sy = plot.px(float(split[0]), x0, x1), plot.py(float(split[1]), y0, y1)
        for ends in ((sx, plot.y, sx, plot.bottom), (plot.x, sy, plot.right, sy)):
            seg(t, slide, *ends, color=t.muted, weight=t.line_hair, dash=True, arrow=False)
        qfs = t.size("scatter", "quadrant")
        qh = qfs / 72 * t.type.line_em + 0.02
        left = (plot.x + t.plot.pad, sx - plot.x - 2 * t.plot.pad, PP_ALIGN.LEFT)
        right = (sx + t.plot.pad, plot.right - sx - 2 * t.plot.pad, PP_ALIGN.RIGHT)
        top, bottom = plot.y + t.plot.pad, plot.bottom - t.plot.pad - qh
        corners = ((left, top), (right, top), (left, bottom), (right, bottom))
        for name, ((qx, qw, align), qy) in zip(quadrants or (), corners, strict=False):
            text_box(t, slide, qx, qy, qw, qh, name, size=qfs, color=t.gray, bold=True, align=align)
            w = min(text_w(t, name, qfs, bold=True), qw)
            names.append((qx + (qw - w if align == PP_ALIGN.RIGHT else 0.0), qy, w, qh))
    else:
        line(t, slide, plot.x, plot.bottom, plot.w)  # 沒有十字時，零軸以外不加格線

    dots = [(plot.px(float(it["x"]), x0, x1), plot.py(float(it["y"]), y0, y1)) for it in items]
    widths = [text_w(t, str(it["label"]), label_fs, bold=True) for it in items]
    boxes = label_boxes(plot, dots, widths, line_h(t, label_fs), t.plot.scatter_d, t.plot.scatter_gap, names)
    for it, (cx, cy) in zip(items, dots, strict=True):
        kind = it.get("kind") or "blue"
        fill = t.muted if kind == "gray" else kind_line(t, kind)  # gray 是退後的點，墨色是強調的點
        badge(t, slide, cx, cy, "", d=t.plot.scatter_d, fs=label_fs, fill=fill, line_color=t.white)
    for it, (cx, _), (bx, by, bw, bh) in zip(items, dots, boxes, strict=True):
        align = PP_ALIGN.LEFT if bx > cx else PP_ALIGN.RIGHT if bx + bw < cx else PP_ALIGN.CENTER
        row_text(t, slide, bx, by + bh / 2, bw, it["label"], label_fs, t.ink, align=align)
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
    return floor_of(t, kw, ctx, t.plot.title_h + t.limits.chart_min_plot_h + _TICK_H + t.plot.title_h)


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
