"""`interval_chart`：區間圖（森林圖）；每列一個估計值加信賴區間，可畫一條參考線（常是 0）。

回答「差異是不是隨機的」：區間跨過參考線，就看不出和 0 有差。位置全由 `est`、`lo`、`hi` 換算，
區間與點估計的數字同時印在右側，不靠讀者從刻度猜。
"""

from __future__ import annotations

import itertools
from collections.abc import Mapping, Sequence
from functools import partial
from typing import Any

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from ..draw import badge, line, rect, seg, text_box
from ..outline import md_parts, md_table
from ..schema import BOOL, NUM, STR
from ..spec import SpecError
from ..theme import Theme
from ._base import TXT, Context, check_unique
from ._plot import (
    GAP_X,
    Plot,
    box_of,
    chart_block,
    check_axis_args,
    check_numbers,
    color_of,
    floor_of,
    frame,
    head_of,
    line_h,
    need_height,
    put_side,
    resolve_axis,
    row_text,
    text_w,
    ticks_h,
    tint_of,
    value_text,
    x_axis,
    x_axis_title,
)

_DOT = 0.20
_DOT_HI = 0.22
_DOT_LO = 0.16
_CAP = 0.12
_WHISKER_PT = 2.5
_WHISKER_HI = 2.8
_WHISKER_LO = 2.0
_MIN_ROW_H = 0.40
_MAX_ROW_H = 0.78


def _check(where: str, kw: Mapping[str, Any]) -> None:
    items = kw["items"]
    check_unique(f"{where}：列的名稱", [it["label"] for it in items])
    for it in items:
        check_numbers(f"{where} 的「{it['label']}」", "est、lo、hi", [it["est"], it["lo"], it["hi"]])
        if not it["lo"] <= it["est"] <= it["hi"]:
            raise SpecError(f"{where}：「{it['label']}」須滿足 lo ≤ est ≤ hi（{it['lo']}、{it['est']}、{it['hi']}）")
    check_axis_args(where, kw)
    if kw.get("baseline_label") and kw.get("baseline") is None:
        raise SpecError(f"{where}：寫了 baseline-label 就要寫 baseline（參考線的位置）")
    if (kw.get("dir_left") or kw.get("dir_right")) and kw.get("baseline") is None:
        raise SpecError(f"{where}：寫了 dir-left 或 dir-right 就要寫 baseline（參考線的位置）")


def _metrics(t: Theme, kw: Mapping[str, Any]) -> tuple[float, float, float, float, float, int]:
    """回傳 `(bl_h, dir_h, bottom_h, min_row_h, sec_h, n_sec)`；`draw` 與 `_floor` 共用同一份高度估算。"""
    items = kw["items"]
    label_fs, tick_fs = t.size("stat", "label"), t.size("stat", "tick")
    bl_h = line_h(t, label_fs) + 0.06 if kw.get("baseline_label") else 0.0
    dir_h = line_h(t, tick_fs) + 0.04 if (kw.get("dir_left") or kw.get("dir_right")) else 0.0
    bottom_h = ticks_h(t, kw.get("x_title"))
    has_sub = any(it.get("sub") for it in items)
    min_row_h = max(_MIN_ROW_H, line_h(t, label_fs) + line_h(t, tick_fs) + 0.06) if has_sub else _MIN_ROW_H
    sec_h = line_h(t, tick_fs) + 0.08
    n_sec = sum(1 for it in items if it.get("section"))
    return bl_h, dir_h, bottom_h, min_row_h, sec_h, n_sec


def _range(kw: Mapping[str, Any]) -> tuple[float, float, float]:
    items = kw["items"]
    values = [float(v) for it in items for v in (it["lo"], it["hi"])]
    if kw.get("baseline") is not None:
        values.append(float(kw["baseline"]))
    return resolve_axis(values, kw.get("vmin"), kw.get("vmax"))


def _text(it: Mapping[str, Any], fmt: str) -> str:
    return f"{value_text(it['est'], fmt)}（{value_text(it['lo'], fmt)} ～ {value_text(it['hi'], fmt)}）"


def _draw_dirs(
    t: Theme, slide: Any, plot: Plot, dir_y: float, tick_fs: float, dir_left: str | None, dir_right: str | None
) -> None:
    wl = text_w(t, dir_left, tick_fs) if dir_left else 0.0
    wr = text_w(t, dir_right, tick_fs) if dir_right else 0.0
    if dir_left and dir_right and wl + wr + 0.08 > plot.w:
        raise SpecError(
            f"區間圖：方向提示（dir-left 與 dir-right）合起來寬 {wl + wr:.2f} 吋，超過繪圖區 {plot.w:.2f} 吋；縮短文字"
        )
    if (dir_left and wl > plot.w) or (dir_right and wr > plot.w):
        raise SpecError(f"區間圖：方向提示超過繪圖區寬 {plot.w:.2f} 吋；縮短 dir-left／dir-right")
    th = line_h(t, tick_fs)
    if dir_left:
        text_box(t, slide, plot.x, dir_y, wl, th, dir_left, size=tick_fs, color=t.gray, align=PP_ALIGN.LEFT)
    if dir_right:
        text_box(t, slide, plot.right - wr, dir_y, wr, th, dir_right, size=tick_fs, color=t.gray, align=PP_ALIGN.RIGHT)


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
    dir_left: str | None = None,
    dir_right: str | None = None,
    side: Sequence[dict[str, Any]] | None = None,
) -> float:
    """區間圖：左欄列名（可帶副標與分區標題）、中間繪圖區（區間線加點估計，可高亮主列）、右欄「估計（下 ～ 上）」。"""
    kw = {
        "items": items,
        "vmin": vmin,
        "vmax": vmax,
        "baseline": baseline,
        "baseline_label": baseline_label,
        "dir_left": dir_left,
        "dir_right": dir_right,
        "x_title": x_title,
    }
    lo, hi, step = _range(kw)
    box_h, area_w, side_w = box_of(t, height, ctx, side)
    label_fs, tick_fs, value_fs = t.size("stat", "label"), t.size("stat", "tick"), t.size("stat", "value")
    has_hi = any(it.get("highlight") for it in items)

    def is_bold(it: Mapping[str, Any]) -> bool:
        return bool(it.get("highlight")) if has_hi else True

    def item_name_w(it: Mapping[str, Any]) -> float:
        w = text_w(t, str(it["label"]), label_fs, bold=is_bold(it))
        if it.get("sub"):
            w = max(w, text_w(t, str(it["sub"]), tick_fs))
        return w

    name_w = max(item_name_w(it) for it in items)
    num_w = max(text_w(t, _text(it, fmt), value_fs, bold=is_bold(it)) for it in items)
    bl_h, dir_h, bottom_h, min_row_h, sec_h, n_sec = _metrics(t, kw)
    top_h = bl_h + dir_h
    plot_avail_h = box_h - top_h - bottom_h
    need_height("區間圖", plot_avail_h, min_row_h * len(items) + sec_h * n_sec)
    row_h = min((plot_avail_h - sec_h * n_sec) / len(items), _MAX_ROW_H)
    plot = Plot(
        t.layout.left + name_w + GAP_X,
        y + top_h,
        area_w - name_w - num_w - 2 * GAP_X,
        row_h * len(items) + sec_h * n_sec,
    )
    if dir_left or dir_right:
        _draw_dirs(t, slide, plot, y + bl_h, tick_fs, dir_left, dir_right)
    desc = "；".join(f"{it['label']} {_text(it, fmt)}" for it in items)
    frame(
        t, slide, plot, f"區間圖（{lo:g}–{hi:g}）：{desc}" + (f"；參考線 {baseline:g}" if baseline is not None else "")
    )
    row_ys: list[float] = []
    sec_ys: list[tuple[float, str, bool]] = []
    cur_y = plot.y
    for k, it in enumerate(items):
        if it.get("section"):
            sec_ys.append((cur_y, str(it["section"]), k > 0))
            cur_y += sec_h
        row_ys.append(cur_y)
        cur_y += row_h
    for k, it in enumerate(items):
        if has_hi and it.get("highlight"):
            ry = row_ys[k]
            kind = it.get("kind") or "blue"
            rect(t, slide, t.layout.left, ry, area_w, row_h, fill=tint_of(t, kind), line_color=None)
            for edge in (plot.x, plot.right):
                line(t, slide, edge, ry, 0, vertical=True, h=row_h)
    for k in range(1, len(items)):
        if not items[k].get("section"):
            line(t, slide, t.layout.left, row_ys[k], area_w)
    for sy, title, draw_top in sec_ys:
        if draw_top:
            line(t, slide, t.layout.left, sy, area_w)
        text_box(
            t, slide, t.layout.left, sy, area_w, sec_h, title,
            size=tick_fs, color=t.gray, bold=True, anchor=MSO_ANCHOR.MIDDLE,
        )  # fmt: skip
        line(t, slide, t.layout.left, sy + sec_h, area_w)
    if baseline is not None:
        rx = plot.px(float(baseline), lo, hi)
        spans = [(plot.y, plot.bottom)]
        if sec_ys:  # 有分區標題列時依連續資料列分段畫，不切過標題
            starts = [0, *(k for k in range(1, len(items)) if items[k].get("section")), len(items)]
            spans = [(row_ys[a], row_ys[b - 1] + row_h) for a, b in itertools.pairwise(starts)]
        for top, bottom in spans:
            seg(t, slide, rx, top, rx, bottom, color=t.ink, weight=t.line_normal, dash=True, arrow=False)
        if baseline_label:
            w = text_w(t, baseline_label, label_fs, bold=True)
            text_box(
                t, slide, min(max(rx - w / 2, plot.x), plot.right - w), y, w, line_h(t, label_fs), baseline_label,
                size=label_fs, color=t.ink, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.BOTTOM,
            )  # fmt: skip
    for k, it in enumerate(items):
        cy = row_ys[k] + row_h / 2
        kind = it.get("kind") or "blue"
        col = color_of(t, kind)
        hi_row = bool(it.get("highlight"))
        bold = is_bold(it)
        dot_d = (_DOT_HI if hi_row else _DOT_LO) if has_hi else _DOT
        whisker_pt = (_WHISKER_HI if hi_row else _WHISKER_LO) if has_hi else _WHISKER_PT
        x0, x1, xe = (plot.px(float(it[key]), lo, hi) for key in ("lo", "hi", "est"))
        whisker = partial(seg, t, slide, color=col, weight=whisker_pt, arrow=False)
        whisker(x0, cy, x1, cy)
        for xc in (x0, x1):
            whisker(xc, cy - _CAP / 2, xc, cy + _CAP / 2)
        badge(t, slide, xe, cy, "", d=dot_d, fs=label_fs, fill=col, line_color=t.white)
        # 名稱與副標兩行合起來垂直置中
        lh, sh = line_h(t, label_fs), line_h(t, tick_fs) if it.get("sub") else 0.0
        name_y = cy - (lh + sh) / 2
        for text, top, h, size, color, strong in (
            (it["label"], name_y, lh, label_fs, t.ink, bold),
            (it.get("sub"), name_y + lh, sh, tick_fs, t.gray, False),
        ):
            if text:
                text_box(
                    t,
                    slide,
                    t.layout.left,
                    top,
                    name_w,
                    h,
                    str(text),
                    size=size,
                    color=color,
                    bold=strong,
                    anchor=MSO_ANCHOR.MIDDLE,
                )
        row_text(t, slide, plot.right + GAP_X, cy, num_w, _text(it, fmt), value_fs, head_of(t, kind), bold=bold)
    x_axis(t, slide, plot, lo, hi, step, fmt)
    x_axis_title(t, slide, plot, x_title, area_w)
    put_side(t, slide, y, box_h, area_w, side_w, side)
    return box_h


def _outline(kw: Mapping[str, Any]) -> str:
    def _name(it: Mapping[str, Any]) -> str:
        return f"{it['label']}（{it['sub']}）" if it.get("sub") else str(it["label"])

    rows = [["項目", "估計", "下限", "上限"]] + [
        [_name(it), str(it["est"]), str(it["lo"]), str(it["hi"])] for it in kw["items"]
    ]
    line_name = f"（{kw['baseline_label']}）" if kw.get("baseline_label") else ""
    baseline = f"參考線：{kw['baseline']}{line_name}" if kw.get("baseline") is not None else ""
    return md_parts(md_table(rows), baseline, side=kw.get("side"))


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    bl_h, dir_h, bottom_h, min_row_h, sec_h, n_sec = _metrics(t, kw)
    own = bl_h + dir_h + min_row_h * len(kw["items"]) + sec_h * n_sec + bottom_h
    return floor_of(t, kw, ctx, own)


BLOCK = chart_block(
    name="interval_chart",
    fields={
        "req": ("items",),
        "opt": ("x_title", "fmt", "vmin", "vmax", "baseline", "baseline_label", "dir_left", "dir_right", "side"),
        "lists": {
            "items": {
                "req": ("label", "est", "lo", "hi"),
                "opt": ("sub", "kind", "highlight", "section"),
                "kinds": ("kind",),
            },
            "side": TXT,
        },
    },
    types={
        "baseline": NUM,
        "baseline_label": STR,
        "dir_left": STR,
        "dir_right": STR,
        "est": NUM,
        "lo": NUM,
        "hi": NUM,
        "sub": STR,
        "highlight": BOOL,
        "section": STR,
    },
    draw=draw,
    outline=_outline,
    check=_check,
    floor=_floor,
)
