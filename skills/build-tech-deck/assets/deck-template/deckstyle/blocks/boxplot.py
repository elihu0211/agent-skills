"""`boxplot`：箱形圖；比較幾組數值的分布（中位數、四分位距、鬚與離群值），可畫水平參考線。

每組的資料有兩種寫法：給原始數值 `values`（引擎算四分位數，鬚伸到 1.5 倍四分位距內最遠的資料點，之外是離群值），
或給算好的 `q1`、`median`、`q3`、`low`、`high`（`outliers` 選填）。箱、鬚與離群點的位置都由數值換算。
"""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from functools import partial
from typing import Any

from pptx.enum.text import PP_ALIGN

from ..draw import badge, rect, seg, text_box
from ..outline import md_parts, md_refs, md_table
from ..schema import NUM, NUMS
from ..spec import SpecError
from ..theme import Theme
from ._base import TXT, Context, check_unique
from ._plot import (
    REFS,
    Plot,
    axis_title,
    box_of,
    chart_block,
    check_axis_args,
    check_numbers,
    check_refs,
    color_of,
    draw_refs,
    floor_of,
    frame,
    line_h,
    need_height,
    put_side,
    refs_reserve,
    resolve_axis,
    row_text,
    text_w,
    tick_label_w,
    tint_of,
    value_text,
    y_axis,
)

_STATS = ("low", "q1", "median", "q3", "high")
_MIN_VALUES = 5


def five_number(values: Sequence[float]) -> dict[str, Any]:
    """原始數值 → 箱形圖的五個位置加離群值（四分位數用含端點法，鬚伸到 1.5 倍四分位距內最遠的資料點）。"""
    xs = sorted(float(v) for v in values)
    q1, med, q3 = statistics.quantiles(xs, n=4, method="inclusive")
    iqr = q3 - q1
    inside = [v for v in xs if q1 - 1.5 * iqr <= v <= q3 + 1.5 * iqr]
    return {
        "low": min(inside),
        "q1": q1,
        "median": med,
        "q3": q3,
        "high": max(inside),
        "outliers": [v for v in xs if v not in inside],
    }


def _stats(g: Mapping[str, Any]) -> dict[str, Any]:
    if g.get("values") is not None:
        return five_number(g["values"])
    return {**{k: float(g[k]) for k in _STATS}, "outliers": [float(v) for v in g.get("outliers") or ()]}


def _check(where: str, kw: Mapping[str, Any]) -> None:
    groups = kw["groups"]
    check_unique(f"{where}：組的名稱", [g["label"] for g in groups])
    for g in groups:
        name = f"{where} 的「{g['label']}」"
        given = [k for k in _STATS if g.get(k) is not None]
        if g.get("values") is not None:
            if given:
                raise SpecError(f"{name}：values 與 {'、'.join(given)} 二選一")
            if len(g["values"]) < _MIN_VALUES:
                raise SpecError(f"{name}：values 至少 {_MIN_VALUES} 筆才算得出四分位數（{len(g['values'])} 筆）")
            check_numbers(name, "values", g["values"])
        else:
            if len(given) != len(_STATS):
                raise SpecError(
                    f"{name}：寫 values，或把 {'、'.join(_STATS)} 五項都寫齊（缺 {'、'.join(sorted(set(_STATS) - set(given)))}）"
                )
            check_numbers(name, "low、q1、median、q3、high", [g[k] for k in _STATS])
            check_numbers(name, "outliers", g.get("outliers") or ())
            vals = [g[k] for k in _STATS]
            if vals != sorted(vals):
                raise SpecError(f"{name}：須滿足 low ≤ q1 ≤ median ≤ q3 ≤ high（{vals}）")
    check_axis_args(where, kw)
    lo, hi, _ = _range(kw)
    check_refs(where, kw.get("refs"), lo, hi)


def _range(kw: Mapping[str, Any]) -> tuple[float, float, float]:
    values: list[float] = []
    for g in kw["groups"]:
        s = _stats(g)
        values += [s["low"], s["high"], *s["outliers"]]
    values += [float(r["at"]) for r in kw.get("refs") or ()]
    return resolve_axis(values, kw.get("vmin"), kw.get("vmax"))


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    groups: Sequence[dict[str, Any]],
    y_title: str | None = None,
    fmt: str = "General",
    vmin: float | None = None,
    vmax: float | None = None,
    refs: Sequence[dict[str, Any]] | None = None,
    side: Sequence[dict[str, Any]] | None = None,
) -> float:
    """箱形圖：每組一個箱（四分位距）、一條中位數線、上下兩根鬚與離群點，中位數的數值印在箱右側。"""
    kw = {"groups": groups, "vmin": vmin, "vmax": vmax, "refs": refs}
    lo, hi, step = _range(kw)
    box_h, area_w, side_w = box_of(t, height, ctx, side)
    label_fs, value_fs = t.size("stat", "label"), t.size("stat", "value")
    stats = [_stats(g) for g in groups]
    ylab_w = tick_label_w(t, [lo, hi], fmt)
    top = y + (t.plot.title_h if y_title else 0.0) + (0.1 if refs else 0.0)
    cat_h = line_h(t, label_fs) + 0.06
    plot = Plot(
        t.layout.left + ylab_w + t.plot.pad,
        top,
        area_w - ylab_w - t.plot.pad - refs_reserve(t, refs),
        box_h - (top - y) - cat_h,
    )
    need_height("箱形圖", plot.h, t.limits.chart_min_plot_h)
    if y_title:
        axis_title(t, slide, t.layout.left, y, area_w, y_title)
    frame(
        t,
        slide,
        plot,
        "箱形圖："
        + "；".join(
            f"{g['label']} 中位數 {value_text(s['median'], fmt)}，四分位距 {value_text(s['q1'], fmt)}–{value_text(s['q3'], fmt)}，"
            f"範圍 {value_text(s['low'], fmt)}–{value_text(s['high'], fmt)}，離群 {len(s['outliers'])} 筆"
            for g, s in zip(groups, stats, strict=True)
        ),
    )
    y_axis(t, slide, plot, lo, hi, step, fmt, ylab_w)
    slot = plot.w / len(groups)
    bw = min(t.plot.box_max_w, slot * t.plot.box_frac)
    for k, (g, s) in enumerate(zip(groups, stats, strict=True)):
        kind = g.get("kind") or "blue"
        col, cx = color_of(t, kind), plot.x + (k + 0.5) * slot
        low, q1, median, q3, high = (plot.py(s[key], lo, hi) for key in _STATS)
        whisker = partial(seg, t, slide, color=col, weight=t.line_strong, arrow=False)
        whisker(cx, high, cx, q3)
        whisker(cx, q1, cx, low)
        for edge in (low, high):
            whisker(cx - bw / 4, edge, cx + bw / 4, edge)
        iqr = max(0.02, q1 - q3)
        rect(t, slide, cx - bw / 2, q3, bw, iqr, fill=tint_of(t, kind), line_color=col, weight=t.line_strong)
        whisker(cx - bw / 2, median, cx + bw / 2, median, color=t.ink, weight=t.line_strong * 2)
        for v in s["outliers"]:
            badge(t, slide, cx, plot.py(v, lo, hi), "", d=t.plot.outlier_d, fs=label_fs, fill=col, line_color=t.white)
        text = value_text(s["median"], fmt)
        w = text_w(t, text, value_fs, bold=True)
        if w + 0.1 <= slot * 0.54:  # 組距太窄放不下中位數的數字就不印，數字仍在替代文字裡
            row_text(t, slide, cx + bw / 2 + 0.06, median, w, text, value_fs, t.ink)
        name, name_y = str(g["label"]), plot.bottom + 0.04
        w = max(text_w(t, name, label_fs, bold=True), 0.2)
        text_box(
            t, slide, cx - w / 2, name_y, w, line_h(t, label_fs), name,
            size=label_fs, color=t.ink, bold=True, align=PP_ALIGN.CENTER,
        )  # fmt: skip
    draw_refs(t, slide, plot, refs, lo, hi)
    put_side(t, slide, y, box_h, area_w, side_w, side)
    return box_h


def _outline(kw: Mapping[str, Any]) -> str:
    rows = [["組", "下鬚", "Q1", "中位數", "Q3", "上鬚", "離群"]]
    for g in kw["groups"]:
        s = _stats(g)
        rows.append([g["label"], *(f"{s[k]:g}" for k in _STATS), str(len(s["outliers"]))])
    return md_parts(md_table(rows), md_refs(kw.get("refs")), side=kw.get("side"))


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    top = (t.plot.title_h if kw.get("y_title") else 0.0) + (0.1 if kw.get("refs") else 0.0)
    return floor_of(t, kw, ctx, top + line_h(t, t.size("stat", "label")) + 0.06 + t.limits.chart_min_plot_h)


BLOCK = chart_block(
    name="boxplot",
    fields={
        "req": ("groups",),
        "opt": ("y_title", "fmt", "vmin", "vmax", "refs", "side"),
        "lists": {
            "groups": {"req": ("label",), "opt": ("values", *_STATS, "outliers", "kind"), "kinds": ("kind",)},
            "refs": REFS,
            "side": TXT,
        },
    },
    types={
        "values": NUMS,
        "outliers": NUMS,
        **dict.fromkeys(_STATS, NUM),
    },
    draw=draw,
    outline=_outline,
    check=_check,
    floor=_floor,
)
