"""`histogram`：直方圖；看一組數值的分布形狀，可在分布上標平均、中位數或門檻。

資料是分組好的 `edges`（組界，比組數多一個）與 `counts`（各組筆數）；組界與高度都由數值換算，標線的位置照 `at`
的數值落在橫軸上。手上是原始數值時，用 `bins_of` 分組（`facts` 函式裡呼叫，規格只放分好的結果）。
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from ..draw import rect, seg, text_box
from ..outline import md_parts, md_refs, md_table
from ..schema import NUM
from ..spec import SpecError
from ..theme import Theme
from ._base import TXT, Context
from ._plot import (
    REFS,
    Plot,
    axis_title,
    box_of,
    chart_block,
    check_numbers,
    color_of,
    floor_of,
    frame,
    head_of,
    line_h,
    need_height,
    nice_range,
    nice_step,
    plot_min_h,
    put_side,
    text_w,
    tick_label_w,
    ticks_h,
    x_axis,
    x_axis_title,
    x_ticks,
    y_axis,
)


def bins_of(values: Sequence[float], bins: int | None) -> tuple[list[float], list[int]]:
    """原始數值 → `(組界, 各組筆數)`：組距取好讀的 1、2、5 乘 10 的次方，組界對齊組距的整數倍。"""
    lo, hi = min(values), max(values)
    n = bins or max(5, min(20, math.ceil(math.log2(len(values)) + 1)))  # Sturges 公式，限制在 5–20 組
    step = nice_step((hi - lo) / n) if hi > lo else 1.0
    first = math.floor(lo / step + 1e-9)
    last = max(math.floor(hi / step + 1e-9) + 1, first + 1)
    edges = [round(k * step, 10) for k in range(first, last + 1)]
    counts = [0] * (len(edges) - 1)
    for v in values:
        k = min(int((v - edges[0]) / step + 1e-9), len(counts) - 1)
        counts[k] += 1
    return edges, counts


def _check(where: str, kw: Mapping[str, Any]) -> None:
    edges, counts = kw["edges"], kw["counts"]
    if len(edges) != len(counts) + 1:
        raise SpecError(f"{where}：edges（組界）要比 counts（各組筆數）多一個：{len(edges)} 與 {len(counts)}")
    check_numbers(where, "edges", edges)
    check_numbers(where, "counts", counts)
    if any(b <= a for a, b in itertools.pairwise(edges)) or any(c < 0 for c in counts):
        raise SpecError(f"{where}：edges 須嚴格遞增、counts 不可為負")
    if max(counts) <= 0:
        raise SpecError(f"{where}：counts 全是 0，沒有分布可畫")
    for m in kw.get("marks") or ():
        if not edges[0] <= float(m["at"]) <= edges[-1]:
            raise SpecError(f"{where}：標線「{m['label']}」的 at {m['at']} 不在橫軸範圍 {edges[0]:g}–{edges[-1]:g} 內")


def _mark_rows(
    t: Theme,
    marks: Sequence[dict[str, Any]] | None,
    plot_x: float,
    plot_w: float,
    x0: float,
    x1: float,
    label_fs: float,
) -> tuple[list[tuple[dict[str, Any], float, float, float, int]], int]:
    """標線標籤排列：寬度重疊的往下一列放。回傳（各標線的位置與列號, 用了幾列）；下限與繪製共用這一份。"""
    placed: list[tuple[float, float, int]] = []
    spans = []
    rows_used = 0
    for m in marks or ():
        w = text_w(t, m["label"], label_fs, bold=True)
        cx = plot_x + plot_w * (float(m["at"]) - x0) / (x1 - x0)
        left = min(max(cx - w / 2, plot_x), plot_x + plot_w - w)
        row = 0
        while any(r == row and not (left + w + 0.05 <= a or left >= b + 0.05) for a, b, r in placed):
            row += 1
        placed.append((left, left + w, row))
        spans.append((m, cx, left, w, row))
        rows_used = max(rows_used, row + 1)
    return spans, rows_used


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    edges: Sequence[float],
    counts: Sequence[float],
    x_title: str | None = None,
    y_title: str = "筆數",
    fmt: str = "General",
    kind: str = "blue",
    marks: Sequence[dict[str, Any]] | None = None,
    side: Sequence[dict[str, Any]] | None = None,
) -> float:
    """直方圖：長條緊鄰、高度換算筆數，`marks` 畫貫穿全圖的垂直虛線，標籤排在圖上緣、互相重疊時錯開一列。"""
    edges_, counts_ = [float(e) for e in edges], [float(c) for c in counts]
    box_h, area_w, side_w = box_of(t, height, ctx, side)
    label_fs = t.size("stat", "label")
    lh = line_h(t, label_fs)
    ylo, yhi, ystep = nice_range(0.0, max(counts_) * 1.08)
    ylab_w = tick_label_w(t, [ylo, yhi], "#,##0")
    plot_x = t.layout.left + ylab_w + t.plot.pad
    plot_w = area_w - ylab_w - t.plot.pad
    x0, x1 = edges_[0], edges_[-1]
    spans, rows_used = _mark_rows(t, marks, plot_x, plot_w, x0, x1, label_fs)
    top = y + t.plot.title_h + rows_used * lh
    plot = Plot(plot_x, top, plot_w, box_h - (top - y) - ticks_h(t, x_title))
    need_height("直方圖", plot.h, plot_min_h(t, ylo, yhi, ystep))
    axis_title(t, slide, t.layout.left, y, area_w, y_title)
    frame(
        t,
        slide,
        plot,
        f"直方圖（{x0:g}–{x1:g}，{len(counts_)} 組）："
        + "；".join(f"{a:g}–{b:g}：{c}" for a, b, c in zip(edges_, edges_[1:], counts_, strict=False)),
    )
    y_axis(t, slide, plot, ylo, yhi, ystep, "#,##0", ylab_w)
    col = color_of(t, kind)
    for a, b, c in zip(edges_, edges_[1:], counts_, strict=False):
        if c <= 0:
            continue
        bx0, bx1 = plot.px(a, x0, x1) + t.plot.bar_gap / 2, plot.px(b, x0, x1) - t.plot.bar_gap / 2
        by = plot.py(c, ylo, yhi)
        rect(t, slide, bx0, by, bx1 - bx0, plot.bottom - by, fill=col)
    for m, cx, left, w, row in spans:
        mk, line_top = m.get("kind") or "red", y + t.plot.title_h + (row + 1) * lh - 0.02
        seg(
            t, slide, cx, line_top, cx, plot.bottom, color=color_of(t, mk), weight=t.plot.ref_pt, dash=True, arrow=False
        )
        text_box(
            t, slide, left, y + t.plot.title_h + row * lh, w, lh, m["label"],
            size=label_fs, color=head_of(t, mk), bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.BOTTOM,
        )  # fmt: skip
    if len(edges_) <= 8:
        x_ticks(t, slide, plot, edges_, x0, x1, fmt)
    else:  # 組界太多時隔幾個印一個
        x_axis(t, slide, plot, x0, x1, max(nice_step((x1 - x0) / 6), nice_step(edges_[1] - edges_[0])), fmt)
    x_axis_title(t, slide, plot, x_title, area_w)
    put_side(t, slide, y, box_h, area_w, side_w, side)
    return box_h


def _outline(kw: Mapping[str, Any]) -> str:
    edges, counts = kw["edges"], kw["counts"]
    rows = [["組", "筆數"]] + [[f"{a:g}–{b:g}", str(c)] for a, b, c in zip(edges, edges[1:], counts, strict=False)]
    return md_parts(md_table(rows), md_refs(kw.get("marks"), "標線"), side=kw.get("side"))


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    label_fs = t.size("stat", "label")
    _, area_w, _ = box_of(t, 0.0, ctx, kw.get("side"))
    edges = [float(e) for e in kw["edges"]]
    ylo, yhi, ystep = nice_range(0.0, max(float(c) for c in kw["counts"]) * 1.08)
    plot_x = t.layout.left + tick_label_w(t, [ylo, yhi], "#,##0") + t.plot.pad
    plot_w = area_w - (plot_x - t.layout.left)
    _, rows = _mark_rows(t, kw.get("marks"), plot_x, plot_w, edges[0], edges[-1], label_fs)
    top = t.plot.title_h + rows * line_h(t, label_fs)
    return floor_of(t, kw, ctx, top + plot_min_h(t, ylo, yhi, ystep) + ticks_h(t, kw.get("x_title")))


BLOCK = chart_block(
    name="histogram",
    fields={
        "req": ("edges", "counts"),
        "opt": ("x_title", "y_title", "fmt", "kind", "marks", "side"),
        "lists": {"marks": REFS, "side": TXT},
        "kinds": ("kind",),
    },
    types={
        "edges": {"type": "array", "items": NUM, "minItems": 2},
        "counts": {"type": "array", "items": NUM, "minItems": 1},
    },
    draw=draw,
    outline=_outline,
    check=_check,
    floor=_floor,
)
