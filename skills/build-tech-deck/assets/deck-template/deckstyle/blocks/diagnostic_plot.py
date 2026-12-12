"""`diagnostic_plot`：模型診斷散佈圖；`parity` 是預測對實際加 y = x 對角線，`residual` 是殘差對預測加零線。

一個看「準不準」，一個看「錯得有沒有規律」：點貼著對角線、殘差隨機散在零線兩側才是好模型；點成一條斜線或喇叭形，
就是系統性偏差或誤差隨量級放大。每個點的位置由 `[x, y]` 換算；點數上限 600，更多請先抽樣。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from ..draw import badge, seg, text_box
from ..outline import md_table, md_titled
from ..schema import NUM, STR
from ..spec import SEMANTIC, SpecError
from ..theme import Theme
from ._base import TXT, Block, Context, side_width
from ._plot import (
    PAD,
    TITLE_H,
    Plot,
    axis_title,
    box_of,
    check_numbers,
    color_of,
    floor_of,
    frame,
    height_of,
    line_h,
    need_height,
    nice_range,
    put_side,
    resolve_axis,
    text_w,
    tick_label_w,
    ticks_of,
    x_axis_title,
)
from ._plot import x_axis as draw_x_axis
from ._plot import y_axis as draw_y_axis

_DOT = 0.10
_MAX_POINTS = 600
_MIN_POINTS = 3
_REF_PT = 2.0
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
    """繪圖區的最矮高度：縱軸每個刻度要有一行字的位置，刻度多時不能壓到 0.6 吋，否則相鄰刻度字互壓。"""
    _, (y0, y1, ystep) = _axes(kw)
    gaps = len(ticks_of(y0, y1, ystep)) - 1
    return max(0.6, gaps * line_h(t, t.size("stat", "tick")))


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
        axis = kw[key]
        if not isinstance(axis, Mapping) or not isinstance(axis.get("title"), str) or set(axis) - {"title", "range"}:
            raise SpecError(
                f"{where}：{key.replace('_', '-')} 須寫成 {{title: 軸名（含單位）, range: [下限, 上限]（選填）}}"
            )
        if "range" in axis and not (len(axis["range"]) == 2 and axis["range"][0] < axis["range"][1]):
            raise SpecError(
                f"{where}：{key.replace('_', '-')}.range 須為 [下限, 上限] 且下限小於上限：{axis['range']!r}"
            )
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
    top = y + TITLE_H
    x_h = 0.04 + line_h(t, t.size("stat", "tick")) + TITLE_H
    plot = Plot(t.layout.left + ylab_w + PAD, top, area_w - ylab_w - PAD, box_h - TITLE_H - x_h)
    need_height("診斷散佈圖", plot.h, _plot_min(t, kw))
    name = "預測對實際" if type == "parity" else "殘差對預測"
    frame(
        t,
        slide,
        plot,
        f"{name}散佈圖：橫軸 {x_axis['title']}（{x0:g}–{x1:g}），縱軸 {y_axis['title']}（{y0:g}–{y1:g}），{len(points)} 個點",
    )
    axis_title(t, slide, t.layout.left, y, area_w, y_axis["title"])
    draw_y_axis(t, slide, plot, y0, y1, ystep, fmt, ylab_w)
    tick_bottom = draw_x_axis(t, slide, plot, x0, x1, xstep, fmt)
    x_axis_title(t, slide, plot, tick_bottom, x_axis["title"], t.layout.left, t.layout.left + area_w)
    # 基準線：parity 取兩軸範圍的交集畫對角線，residual 畫 y = 0
    if type == "parity":
        a, b = max(x0, y0), min(x1, y1)
        p0, p1 = (plot.px(a, x0, x1), plot.py(a, y0, y1)), (plot.px(b, x0, x1), plot.py(b, y0, y1))
    else:
        p0, p1 = (plot.x, plot.py(0.0, y0, y1)), (plot.right, plot.py(0.0, y0, y1))
    seg(t, slide, *p0, *p1, color=t.ink, weight=_REF_PT, dash=True, arrow=False)
    for p in points:
        k = p[2] if len(p) == 3 else kind
        badge(
            t,
            slide,
            plot.px(float(p[0]), x0, x1),
            plot.py(float(p[1]), y0, y1),
            "",
            d=_DOT,
            fs=label_fs,
            fill=color_of(t, k),
            line_color=t.white,
        )
    text = baseline_label or _REF_DEFAULT[type]
    w = text_w(t, text, label_fs, bold=True)
    lh = line_h(t, label_fs)
    if type == "parity":  # 對角線從左下爬到右上：標籤放在左上角的空白處
        lx, ly, align = plot.x + 0.08, plot.y + 0.06, PP_ALIGN.LEFT
    else:  # 零線的右端上方
        lx, ly, align = plot.right - w - 0.06, p1[1] - lh - 0.02, PP_ALIGN.RIGHT
    text_box(
        t,
        slide,
        max(lx, plot.x),
        max(ly, plot.y),
        w,
        lh,
        text,
        size=label_fs,
        color=t.ink,
        bold=True,
        align=align,
        anchor=MSO_ANCHOR.BOTTOM,
    )
    put_side(t, slide, y, box_h, area_w, side_w, side)
    return box_h


def _outline(kw: Mapping[str, Any]) -> str:
    name = "預測對實際" if kw["type"] == "parity" else "殘差對預測"
    out = [f"{name}：{len(kw['points'])} 個點；橫軸 {kw['x_axis']['title']}，縱軸 {kw['y_axis']['title']}"]
    out.append(
        md_table(
            [[kw["x_axis"]["title"], kw["y_axis"]["title"]], *([f"{p[0]:g}", f"{p[1]:g}"] for p in kw["points"][:10])]
        )
    )
    if len(kw["points"]) > 10:
        out.append(f"（其餘 {len(kw['points']) - 10} 點略）")
    if kw.get("side"):
        out.append(md_titled(kw["side"]))
    return "\n\n".join(out)


_AXIS = {
    "type": "object",
    "properties": {"title": STR, "range": {"type": "array", "items": NUM, "minItems": 2, "maxItems": 2}},
    "required": ["title"],
    "additionalProperties": False,
}


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    return floor_of(t, kw, ctx, TITLE_H + 0.04 + line_h(t, t.size("stat", "tick")) + TITLE_H + _plot_min(t, kw))


BLOCK = Block(
    name="diagnostic_plot",
    fields={
        "req": ("type", "x_axis", "y_axis", "points"),
        "opt": ("fmt", "kind", "baseline_label", "side"),
        "lists": {"side": TXT},
        "enums": {"type": ("parity", "residual"), "kind": ("gray", *SEMANTIC)},
    },
    types={
        "x_axis": _AXIS,
        "y_axis": _AXIS,
        "points": {
            "type": "array",
            "items": {"type": "array", "minItems": 2, "maxItems": 3, "items": {"type": ["number", "string"]}},
            "minItems": 1,
        },
        "fmt": STR,
        "baseline_label": STR,
    },
    draw=draw,
    outline=_outline,
    check=_check,
    height=height_of,
    side=lambda t, kw: side_width(t, kw["side"]) if kw.get("side") else 0.0,
    floor=_floor,
    data=True,
    exhibit=True,
)
