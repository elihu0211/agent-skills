"""`interval_chart`：區間圖（森林圖）；每列一個估計值加信賴區間，可畫一條參考線（常是 0）。

回答「差異是不是隨機的」：區間跨過參考線，就看不出和 0 有差。位置全由 `est`、`lo`、`hi` 換算，
區間與點估計的數字同時印在右側，不靠讀者從刻度猜。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from ..draw import badge, line, seg, text_box
from ..outline import md_table, md_titled
from ..schema import NUM, STR
from ..spec import SpecError
from ..theme import Theme
from ._base import TXT, Block, Context, side_width
from ._plot import (
    GAP_X,
    TITLE_H,
    Plot,
    axis_title,
    box_of,
    check_axis_args,
    check_numbers,
    color_of,
    floor_of,
    frame,
    head_of,
    height_of,
    line_h,
    need_height,
    put_side,
    resolve_axis,
    text_w,
    x_axis,
)
from .chart import _value_text

_DOT = 0.20
_CAP = 0.12
_WHISKER_PT = 2.5
_MAX_ROW_H = 0.78


def _check(where: str, kw: Mapping[str, Any]) -> None:
    items = kw["items"]
    labels = [str(it["label"]) for it in items]
    if dup := sorted({x for x in labels if labels.count(x) > 1}):
        raise SpecError(f"{where}：列的名稱重複：{'、'.join(dup)}")
    for it in items:
        check_numbers(f"{where} 的「{it['label']}」", "est、lo、hi", [it["est"], it["lo"], it["hi"]])
        if not it["lo"] <= it["est"] <= it["hi"]:
            raise SpecError(f"{where}：「{it['label']}」須滿足 lo ≤ est ≤ hi（{it['lo']}、{it['est']}、{it['hi']}）")
    check_axis_args(where, kw)
    if kw.get("baseline_label") and kw.get("baseline") is None:
        raise SpecError(f"{where}：寫了 baseline-label 就要寫 baseline（參考線的位置）")


def _range(kw: Mapping[str, Any]) -> tuple[float, float, float]:
    items = kw["items"]
    values = [float(v) for it in items for v in (it["lo"], it["hi"])]
    if kw.get("baseline") is not None:
        values.append(float(kw["baseline"]))
    return resolve_axis(values, kw.get("vmin"), kw.get("vmax"))


def _text(it: Mapping[str, Any], fmt: str) -> str:
    return f"{_value_text(it['est'], fmt)}（{_value_text(it['lo'], fmt)} ～ {_value_text(it['hi'], fmt)}）"


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    items: Sequence[dict[str, Any]],
    x_title: str | None = None,
    fmt: str = "General",
    vmin: float | None = None,
    vmax: float | None = None,
    baseline: float | None = None,
    baseline_label: str | None = None,
    side: Sequence[dict[str, Any]] | None = None,
) -> float:
    """區間圖：左欄列名、中間繪圖區（區間線加點估計）、右欄「估計（下 ～ 上）」，`baseline` 畫貫穿全圖的虛線。"""
    kw = {"items": items, "vmin": vmin, "vmax": vmax, "baseline": baseline}
    lo, hi, step = _range(kw)
    box_h, area_w, side_w = box_of(t, height, ctx, side)
    label_fs, value_fs = t.size("stat", "label"), t.size("stat", "value")
    name_w = max(text_w(t, str(it["label"]), label_fs, bold=True) for it in items)
    num_w = max(text_w(t, _text(it, fmt), value_fs, bold=True) for it in items)
    top = y + (line_h(t, label_fs) + 0.06 if baseline_label else 0.0)
    bottom_h = 0.04 + line_h(t, t.size("stat", "tick")) + (TITLE_H if x_title else 0.0)
    plot = Plot(
        t.layout.left + name_w + GAP_X,
        top,
        area_w - name_w - num_w - 2 * GAP_X,
        box_h - (top - y) - bottom_h,
    )
    need_height("區間圖", plot.h, 0.4 * len(items))
    row_h = min(plot.h / len(items), _MAX_ROW_H)
    plot = Plot(plot.x, plot.y, plot.w, row_h * len(items))  # 列太少時不拉伸，圖貼齊列
    desc = alt_summary_items(items, fmt)
    frame(
        t, slide, plot, f"區間圖（{lo:g}–{hi:g}）：{desc}" + (f"；參考線 {baseline:g}" if baseline is not None else "")
    )
    for k in range(1, len(items)):
        line(t, slide, t.layout.left, plot.y + k * row_h, area_w)
    if baseline is not None:
        rx = plot.px(float(baseline), lo, hi)
        seg(t, slide, rx, plot.y, rx, plot.bottom, color=t.ink, weight=t.line_normal, dash=True, arrow=False)
        if baseline_label:
            w = text_w(t, baseline_label, label_fs, bold=True)
            text_box(
                t,
                slide,
                min(max(rx - w / 2, plot.x), plot.right - w),
                y,
                w,
                line_h(t, label_fs),
                baseline_label,
                size=label_fs,
                color=t.ink,
                bold=True,
                align=PP_ALIGN.CENTER,
                anchor=MSO_ANCHOR.BOTTOM,
            )
    for k, it in enumerate(items):
        cy = plot.y + (k + 0.5) * row_h
        kind = it.get("kind") or "blue"
        col = color_of(t, kind)
        x0, x1, xe = (plot.px(float(it[key]), lo, hi) for key in ("lo", "hi", "est"))
        seg(t, slide, x0, cy, x1, cy, color=col, weight=_WHISKER_PT, arrow=False)
        for xc in (x0, x1):
            seg(t, slide, xc, cy - _CAP / 2, xc, cy + _CAP / 2, color=col, weight=_WHISKER_PT, arrow=False)
        badge(t, slide, xe, cy, "", d=_DOT, fs=label_fs, fill=col, line_color=t.white)
        text_box(
            t,
            slide,
            t.layout.left,
            cy - line_h(t, label_fs) / 2,
            name_w,
            line_h(t, label_fs),
            str(it["label"]),
            size=label_fs,
            color=t.ink,
            bold=True,
            anchor=MSO_ANCHOR.MIDDLE,
        )
        text_box(
            t,
            slide,
            plot.right + GAP_X,
            cy - line_h(t, value_fs) / 2,
            num_w,
            line_h(t, value_fs),
            _text(it, fmt),
            size=value_fs,
            color=head_of(t, kind),
            bold=True,
            anchor=MSO_ANCHOR.MIDDLE,
        )
    tick_bottom = x_axis(t, slide, plot, lo, hi, step, fmt)
    if x_title:
        axis_title(t, slide, plot.x, tick_bottom, plot.w, x_title, PP_ALIGN.CENTER)
    put_side(t, slide, y, box_h, area_w, side_w, side)
    return box_h


def alt_summary_items(items: Sequence[Mapping[str, Any]], fmt: str) -> str:
    return "；".join(f"{it['label']} {_text(it, fmt)}" for it in items)


def _outline(kw: Mapping[str, Any]) -> str:
    rows = [["項目", "估計", "下限", "上限"]] + [
        [it["label"], str(it["est"]), str(it["lo"]), str(it["hi"])] for it in kw["items"]
    ]
    out = [md_table(rows)]
    if kw.get("baseline") is not None:
        out.append(f"參考線：{kw['baseline']}" + (f"（{kw['baseline_label']}）" if kw.get("baseline_label") else ""))
    if kw.get("side"):
        out.append(md_titled(kw["side"]))
    return "\n\n".join(out)


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    top = line_h(t, t.size("stat", "label")) + 0.06 if kw.get("baseline_label") else 0.0
    bottom = 0.04 + line_h(t, t.size("stat", "tick")) + (TITLE_H if kw.get("x_title") else 0.0)
    return floor_of(t, kw, ctx, top + 0.4 * len(kw["items"]) + bottom)


BLOCK = Block(
    name="interval_chart",
    fields={
        "req": ("items",),
        "opt": ("x_title", "fmt", "vmin", "vmax", "baseline", "baseline_label", "side"),
        "lists": {"items": {"req": ("label", "est", "lo", "hi"), "opt": ("kind",), "kinds": ("kind",)}, "side": TXT},
    },
    types={
        "x_title": STR,
        "fmt": STR,
        "vmin": NUM,
        "vmax": NUM,
        "baseline": NUM,
        "baseline_label": STR,
        "est": NUM,
        "lo": NUM,
        "hi": NUM,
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
