"""`scatter`：散佈圖；寫 `split` 就畫十字分成四象限，成為 2×2 矩陣。

每個點的位置都由規格裡的數值算出（`x`、`y`），不手擺：2×2 矩陣的座標軸因此必須是量得到的兩個維度，
每個項目落在哪一格都經得起追問。軸只標起訖值與軸名，點旁直接寫名稱，不用圖例。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import PP_ALIGN

from ..draw import badge, line, seg, text_box
from ..measure import one_line_w
from ..ortho import Point, Rect, overlaps
from ..outline import md_table, md_titled
from ..schema import NUM, STR, STRS
from ..spec import SpecError
from ..theme import Theme
from ._base import TXT, Block, Context, check_unique, side_need
from ._plot import (
    AXIS,
    Plot,
    axis_title,
    box_of,
    check_axis,
    check_numbers,
    color_of,
    floor_of,
    frame,
    height_of,
    label_text,
    line_h,
    need_height,
    put_side,
    row_text,
    text_w,
)

_TICK_H = 0.26  # 橫軸起訖值列（英吋）
_TICK_W = 1.2  # 橫軸起訖值的字框：各自靠繪圖區的左右緣
_LABEL_TRIES = 5000  # 名稱擺法最多試幾個位置：點擠成一團時也要很快結束


def nice_max(v: float) -> float:
    """不小於 v 的「好讀」上限：1、2、2.5、5 乘 10 的次方。"""
    if v <= 0:
        return 1.0
    mag = 10 ** math.floor(math.log10(v))
    return next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= v)


def _range(axis: Mapping[str, Any], values: Sequence[float]) -> tuple[float, float]:
    if "range" in axis:
        lo, hi = (float(v) for v in axis["range"])
        return lo, hi
    return 0.0, nice_max(max(values) * 1.1)


def _check(where: str, kw: Mapping[str, Any]) -> None:
    items = kw["items"]
    if len(items) < 2:
        raise SpecError(f"{where}：items 至少兩個點；只有一個數字用 kpi")
    for key in ("x_axis", "y_axis"):
        check_axis(where, kw, key)
    if kw["x_axis"]["title"] == kw["y_axis"]["title"]:
        raise SpecError(f"{where}：兩軸的名稱相同；橫軸與縱軸須是兩個不同、可分別量測的維度")
    check_unique(where, "點的", [it["label"] for it in items])
    for key in ("x", "y"):
        axis = kw[f"{key}_axis"]
        values = [it[key] for it in items]
        check_numbers(where, f"每個點的 {key}", values)
        lo, hi = _range(axis, [float(v) for v in values])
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


def label_boxes(
    plot: Plot, dots: Sequence[Point], widths: Sequence[float], h: float, d: float, gap: float
) -> list[Rect]:
    """各點名稱的框：依序偏好右、左、上、下，取第一組不超出繪圖區、不壓到任何點、也不互壓的擺法。

    左右兩側與點同高，點在軸上時名稱照樣跨出半行。點擠到找不到這樣的擺法時，逐一取當下空著的位置，
    剩下的壓疊由建置後的檢查回報。
    """
    points = [(x - d / 2, y - d / 2, d, d) for x, y in dots]
    choices: list[list[Rect]] = []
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
        clear = [
            s for s in spots if s[0] >= plot.x and s[0] + w <= plot.right and not any(overlaps(s, p) for p in points)
        ]
        choices.append(clear or [right if right[0] + w <= plot.right else left])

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

    if not place(0):
        placed.clear()
        for options in choices:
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
    x, ya = x_axis, y_axis
    p = t.plot
    box_h, area_w, side_w = box_of(t, height, ctx, side)
    tick, axis_fs, label_fs = t.size("scatter", "tick"), t.size("scatter", "axis"), t.size("scatter", "label")
    xs, ys = [float(it["x"]) for it in items], [float(it["y"]) for it in items]
    (x0, x1), (y0, y1) = _range(x, xs), _range(ya, ys)
    ticks_w = max(one_line_w(t, label_text(v, fmt), tick) for v in (y0, y1)) + p.pad
    plot = Plot(t.layout.left + ticks_w, y + p.title_h, area_w - ticks_w, box_h - 2 * p.title_h - _TICK_H)
    need_height("散佈圖", plot.h)
    desc = "；".join(f"{it['label']}（{it['x']}, {it['y']}）" for it in items)
    kind = "2×2 矩陣" if split else "散佈圖"
    frame(t, slide, plot, f"{kind}：橫軸 {x['title']}（{x0:g}–{x1:g}），縱軸 {ya['title']}（{y0:g}–{y1:g}）；{desc}")
    axis_title(t, slide, t.layout.left, y, area_w, ya["title"], size=axis_fs)
    axis_title(t, slide, plot.x, plot.bottom + _TICK_H, plot.w, x["title"], PP_ALIGN.CENTER, size=axis_fs)
    tick_h = line_h(t, tick)
    for v, ty in ((y1, plot.y), (y0, plot.bottom - tick_h)):
        text_box(
            t, slide, t.layout.left, ty, ticks_w - p.pad / 2, tick_h, label_text(v, fmt),
            size=tick, color=t.gray, align=PP_ALIGN.RIGHT,
        )  # fmt: skip
    for v, align, tx in ((x0, PP_ALIGN.LEFT, plot.x), (x1, PP_ALIGN.RIGHT, plot.right - _TICK_W)):
        text_box(
            t, slide, tx, plot.bottom + p.tick_gap, _TICK_W, tick_h, label_text(v, fmt),
            size=tick, color=t.gray, align=align,
        )  # fmt: skip

    if split:
        sx, sy = plot.px(float(split[0]), x0, x1), plot.py(float(split[1]), y0, y1)
        for ends in ((sx, plot.y, sx, plot.bottom), (plot.x, sy, plot.right, sy)):
            seg(t, slide, *ends, color=t.muted, weight=t.line_hair, dash=True, arrow=False)
        qfs = t.size("scatter", "quadrant")
        qh = line_h(t, qfs)
        left, right = (plot.x + p.pad, sx - plot.x - 2 * p.pad), (sx + p.pad, plot.right - sx - 2 * p.pad)
        for k, name in enumerate(quadrants or ()):  # 依序是左上、右上、左下、右下
            qx, qw = right if k % 2 else left
            qy = plot.bottom - p.pad - qh if k >= 2 else plot.y + p.pad
            align = PP_ALIGN.RIGHT if k % 2 else PP_ALIGN.LEFT
            text_box(t, slide, qx, qy, qw, qh, name, size=qfs, color=t.gray, bold=True, align=align)
    else:
        line(t, slide, plot.x, plot.bottom, plot.w)  # 沒有十字時，零軸以外不加格線

    dots = [(plot.px(vx, x0, x1), plot.py(vy, y0, y1)) for vx, vy in zip(xs, ys, strict=True)]
    names = [str(it["label"]) for it in items]
    widths = [text_w(t, name, label_fs, bold=True) for name in names]
    boxes = label_boxes(plot, dots, widths, line_h(t, label_fs), p.scatter_d, p.scatter_gap)
    for it, (cx, cy) in zip(items, dots, strict=True):
        fill = color_of(t, it.get("kind") or "blue")
        badge(t, slide, cx, cy, "", d=p.scatter_d, fs=label_fs, fill=fill, line_color=t.white)
    for name, (cx, _), (bx, by, bw, bh) in zip(names, dots, boxes, strict=True):
        side_of = PP_ALIGN.LEFT if bx > cx else PP_ALIGN.RIGHT if bx + bw < cx else PP_ALIGN.CENTER
        row_text(t, slide, bx, by + bh / 2, bw, name, label_fs, align=side_of)
    put_side(t, slide, y, box_h, area_w, side_w, side)
    return box_h


def _outline(kw: Mapping[str, Any]) -> str:
    rows = [["項目", kw["x_axis"]["title"], kw["y_axis"]["title"]]] + [
        [it["label"], str(it["x"]), str(it["y"])] for it in kw["items"]
    ]
    out = [md_table(rows)]
    if kw.get("split"):
        quad = "、".join(kw.get("quadrants") or ())
        xt, yt = kw["x_axis"]["title"], kw["y_axis"]["title"]
        out.append(f"分界：{xt} = {kw['split'][0]}，{yt} = {kw['split'][1]}" + (f"（{quad}）" if quad else ""))
    if kw.get("side"):
        out.append(md_titled(kw["side"]))
    return "\n\n".join(out)


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    """卡片欄疊起來的高度與繪圖區至少 `chart-min-plot-h` 的圖高取大者。"""
    return floor_of(t, kw, ctx, 2 * t.plot.title_h + t.limits.chart_min_plot_h + _TICK_H)


BLOCK = Block(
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
        "fmt": STR,
        "quadrants": {**STRS, "minItems": 4, "maxItems": 4},
        "split": {"type": "array", "items": NUM, "minItems": 2, "maxItems": 2},
    },
    draw=draw,
    outline=_outline,
    check=_check,
    height=height_of,
    side=side_need,
    floor=_floor,
    data=True,
    exhibit=True,
)
