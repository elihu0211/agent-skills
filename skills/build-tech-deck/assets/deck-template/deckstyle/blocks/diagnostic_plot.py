"""`diagnostic_plot`：模型診斷散佈圖；`parity` 是預測對實際加 y = x 對角線，`residual` 是殘差對預測加零線。

一個看「準不準」，一個看「錯得有沒有規律」：點貼著對角線、殘差隨機散在零線兩側才是好模型；點成一條斜線或喇叭形，
就是系統性偏差或誤差隨量級放大。每個點的位置由 `[x, y]` 換算；點數上限 600，更多請先抽樣。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from ..draw import badge, seg, text_box
from ..outline import md_parts, md_table
from ..schema import STR
from ..spec import SEMANTIC, SpecError
from ..theme import Theme
from ._base import TXT, Context
from ._plot import (
    AXIS,
    Plot,
    axis_title,
    box_of,
    chart_block,
    check_axis,
    check_numbers,
    color_of,
    floor_of,
    frame,
    line_h,
    need_height,
    nice_range,
    plot_min_h,
    put_side,
    resolve_axis,
    text_w,
    tick_label_w,
    ticks_h,
    x_axis_title,
)
from ._plot import x_axis as draw_x_axis
from ._plot import y_axis as draw_y_axis

_MAX_POINTS = 600
_MIN_POINTS = 3
_NAMES = {"parity": "預測對實際", "residual": "殘差對預測"}
_REF_DEFAULT = {"parity": "完美預測 y = x", "residual": "零誤差"}


def _axes(kw: Mapping[str, Any]) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    xs = [float(p[0]) for p in kw["points"]]
    ys = [float(p[1]) for p in kw["points"]]
    xr, yr = kw["x_axis"].get("range"), kw["y_axis"].get("range")
    if kw["type"] == "parity":
        # 預測與實際同單位：兩軸取同一個範圍，對角線才是 45 度
        lo, hi, _step = resolve_axis([*xs, *ys], None, None)
        fx = resolve_axis([lo, hi], *(xr or (None, None)))
        fy = resolve_axis([lo, hi], *(yr or (None, None)))
        return fx, fy
    edge = max(abs(v) for v in ys)
    _, top, _ = nice_range(0.0, edge * 1.1)
    return (
        resolve_axis(xs, *(xr or (None, None))),
        resolve_axis([-top, top], *(yr or (None, None))),
    )


def _plot_min(t: Theme, kw: Mapping[str, Any]) -> float:
    _, (y0, y1, ystep) = _axes(kw)
    return plot_min_h(t, y0, y1, ystep)


def _check(where: str, kw: Mapping[str, Any]) -> None:
    points = kw["points"]
    if not _MIN_POINTS <= len(points) <= _MAX_POINTS:
        raise SpecError(f"{where}：points 須有 {_MIN_POINTS}–{_MAX_POINTS} 個點（{len(points)} 個）；太多先抽樣")
    for p in points:
        if len(p) not in (2, 3):
            raise SpecError(f"{where}：每個點寫成 [x, y] 或 [x, y, kind]：{p!r}")
        check_numbers(where, "x、y", p[:2])
        if len(p) == 3 and p[2] not in (*SEMANTIC, "gray"):
            raise SpecError(f"{where}：點的 kind 須是 gray 或語義色（{'、'.join(SEMANTIC)}）：{p[2]!r}")
    for key in ("x_axis", "y_axis"):
        check_axis(where, key, kw[key])
    (x0, x1, _), (y0, y1, _) = _axes(kw)
    for p in points:
        if not (x0 <= p[0] <= x1 and y0 <= p[1] <= y1):
            raise SpecError(f"{where}：點 {p[:2]} 超出軸的範圍（x {x0:g}–{x1:g}、y {y0:g}–{y1:g}）；調 range")


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    type: str,
    x_axis: Mapping[str, Any],
    y_axis: Mapping[str, Any],
    points: Sequence[Sequence[Any]],
    fmt: str = "General",
    kind: str = "blue",
    baseline_label: str | None = None,
    side: Sequence[dict[str, Any]] | None = None,
) -> float:
    """診斷散佈圖：點加一條基準線（對角線或零線），線尾寫名稱；兩軸都有刻度與格線。"""
    kw = {"type": type, "x_axis": x_axis, "y_axis": y_axis, "points": points}
    (x0, x1, xstep), (y0, y1, ystep) = _axes(kw)
    box_h, area_w, side_w = box_of(t, height, ctx, side)
    label_fs = t.size("stat", "label")
    ylab_w = tick_label_w(t, [y0, y1], fmt)
    top = y + t.plot.title_h
    plot = Plot(
        t.layout.left + ylab_w + t.plot.pad, top, area_w - ylab_w - t.plot.pad, box_h - t.plot.title_h - ticks_h(t)
    )
    need_height("診斷散佈圖", plot.h, _plot_min(t, kw))
    axes = f"橫軸 {x_axis['title']}（{x0:g}–{x1:g}），縱軸 {y_axis['title']}（{y0:g}–{y1:g}）"
    frame(t, slide, plot, f"{_NAMES[type]}散佈圖：{axes}，{len(points)} 個點")
    axis_title(t, slide, t.layout.left, y, area_w, y_axis["title"])
    draw_y_axis(t, slide, plot, y0, y1, ystep, fmt, ylab_w)
    draw_x_axis(t, slide, plot, x0, x1, xstep, fmt)
    x_axis_title(t, slide, plot, x_axis["title"], area_w)
    # 基準線：parity 取兩軸範圍的交集畫對角線，residual 畫 y = 0
    if type == "parity":
        a, b = max(x0, y0), min(x1, y1)
        p0, p1 = (plot.px(a, x0, x1), plot.py(a, y0, y1)), (plot.px(b, x0, x1), plot.py(b, y0, y1))
    else:
        p0, p1 = (plot.x, plot.py(0.0, y0, y1)), (plot.right, plot.py(0.0, y0, y1))
    seg(t, slide, *p0, *p1, color=t.ink, weight=t.plot.ref_pt, dash=True, arrow=False)
    for p in points:
        cx, cy, fill = plot.px(float(p[0]), x0, x1), plot.py(float(p[1]), y0, y1), color_of(t, [*p, kind][2])
        badge(t, slide, cx, cy, "", d=t.plot.point_d, fs=label_fs, fill=fill, line_color=t.white)
    text = baseline_label or _REF_DEFAULT[type]
    w = text_w(t, text, label_fs, bold=True)
    lh = line_h(t, label_fs)
    if type == "parity":  # 對角線從左下爬到右上：標籤放在左上角的空白處
        lx, ly, align = plot.x + 0.08, plot.y + 0.06, PP_ALIGN.LEFT
    else:  # 零線的右端上方
        lx, ly, align = plot.right - w - 0.06, p1[1] - lh - 0.02, PP_ALIGN.RIGHT
    text_box(
        t, slide, max(lx, plot.x), max(ly, plot.y), w, lh, text,
        size=label_fs, color=t.ink, bold=True, align=align, anchor=MSO_ANCHOR.BOTTOM,
    )  # fmt: skip
    put_side(t, slide, y, box_h, area_w, side_w, side)
    return box_h


def _outline(kw: Mapping[str, Any]) -> str:
    x_name, y_name, points = kw["x_axis"]["title"], kw["y_axis"]["title"], kw["points"]
    return md_parts(
        f"{_NAMES[kw['type']]}：{len(points)} 個點；橫軸 {x_name}，縱軸 {y_name}",
        md_table([[x_name, y_name], *([f"{p[0]:g}", f"{p[1]:g}"] for p in points[:10])]),
        f"（其餘 {len(points) - 10} 點略）" if len(points) > 10 else "",
        side=kw.get("side"),
    )


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    return floor_of(t, kw, ctx, t.plot.title_h + ticks_h(t) + _plot_min(t, kw))


BLOCK = chart_block(
    name="diagnostic_plot",
    fields={
        "req": ("type", "x_axis", "y_axis", "points"),
        "opt": ("fmt", "kind", "baseline_label", "side"),
        "lists": {"side": TXT},
        "enums": {"type": ("parity", "residual"), "kind": ("gray", *SEMANTIC)},
    },
    types={
        "x_axis": AXIS,
        "y_axis": AXIS,
        "points": {
            "type": "array",
            "items": {"type": "array", "minItems": 2, "maxItems": 3, "items": {"type": ["number", "string"]}},
            "minItems": 1,
        },
        "baseline_label": STR,
    },
    draw=draw,
    outline=_outline,
    check=_check,
    floor=_floor,
)
