"""`heatmap`：熱圖；列乘欄的格子，格色深淺對應數值，格內印數字。

用在相關矩陣（`scale: diverging`，以 0 為中心，正負兩色）與混淆矩陣、星期乘時段的量（`scale: sequential`，
由淺到深一色）。色階由數值換算，格內字色依底色深淺自動選墨色或白色，維持可讀的對比；右側色階條標出兩端的數值。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from .._brand_common import contrast_ratio
from ..draw import rect, runs, text_box
from ..outline import md_table, md_titled
from ..schema import NUM, STR
from ..spec import SEMANTIC, SpecError
from ..theme import Theme
from ._base import TXT, Block, Context, side_width
from ._plot import (
    GAP_X,
    TITLE_H,
    Plot,
    alt_summary,
    box_of,
    check_numbers,
    floor_of,
    frame,
    height_of,
    line_h,
    mix,
    need_height,
    put_side,
    text_w,
)
from .chart import _value_text

_MAX_CELL_H = 0.72
_LEGEND_W = 0.22
_LEGEND_STEPS = 9
_CELL_GAP = 0.03
_MAX_LEGEND_H = 2.4


def _span(kw: Mapping[str, Any]) -> tuple[float, float]:
    flat = [float(v) for row in kw["cells"] for v in row if v is not None]
    lo, hi = min(flat), max(flat)
    if kw.get("scale", "sequential") == "diverging":
        edge = max(abs(lo), abs(hi))
        lo, hi = (-edge, edge) if kw.get("vmin") is None and kw.get("vmax") is None else (lo, hi)
    if kw.get("vmin") is not None:
        lo = float(kw["vmin"])
    if kw.get("vmax") is not None:
        hi = float(kw["vmax"])
    return (lo, hi) if hi > lo else (lo, lo + 1.0)


def _check(where: str, kw: Mapping[str, Any]) -> None:
    rows, cols, cells = kw["rows"], kw["cols"], kw["cells"]
    if len(cells) != len(rows) or any(len(r) != len(cols) for r in cells):
        raise SpecError(f"{where}：cells 要是 {len(rows)} 列 × {len(cols)} 欄（rows、cols 的個數），每列都要一樣長")
    for r in cells:
        check_numbers(where, "cells", r, allow_none=True)
    if all(v is None for r in cells for v in r):
        raise SpecError(f"{where}：cells 全是 null，沒有數值可畫")
    for key in ("kind", "neg_kind"):
        if kw.get(key) is not None and kw[key] not in SEMANTIC:
            raise SpecError(f"{where}：{key.replace('_', '-')} 須是語義色（{'、'.join(SEMANTIC)}）：{kw[key]!r}")
    lo, hi = _span(kw)
    if kw.get("vmin") is not None and kw.get("vmax") is not None and not float(kw["vmin"]) < float(kw["vmax"]):
        raise SpecError(f"{where}：vmin 須小於 vmax")
    if kw.get("scale") == "diverging" and not lo < 0 < hi:
        raise SpecError(f"{where}：diverging 以 0 為中心，數值範圍 {lo:g}–{hi:g} 要跨過 0；全是同號的資料用 sequential")


def _fill(t: Theme, v: float, lo: float, hi: float, kw: Mapping[str, Any]) -> Any:
    pos = t.tones[kw.get("kind") or "blue"].line
    if kw.get("scale", "sequential") == "diverging":
        neg = t.tones[kw.get("neg_kind") or "red"].line
        edge = max(abs(lo), abs(hi))
        return mix(t.white, pos if v >= 0 else neg, min(1.0, abs(v) / edge) * 0.85)
    return mix(t.white, pos, (v - lo) / (hi - lo) * 0.85)


def _hex(color: Any) -> str:
    """RGBColor 的字串是不帶 # 的六位十六進位；對比檢查要 `#RRGGBB`。"""
    return f"#{color}"


def _ink_on(t: Theme, fill: Any) -> Any:
    """格內字色：墨色與白色中，對底色對比較高的那個。"""
    return t.ink if contrast_ratio(_hex(fill), _hex(t.ink)) >= contrast_ratio(_hex(fill), _hex(t.white)) else t.white


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    rows: Sequence[str],
    cols: Sequence[str],
    cells: Sequence[Sequence[float | None]],
    row_title: str | None = None,
    col_title: str | None = None,
    fmt: str = "General",
    scale: str = "sequential",
    kind: str | None = None,
    neg_kind: str | None = None,
    vmin: float | None = None,
    vmax: float | None = None,
    side: Sequence[dict[str, Any]] | None = None,
) -> float:
    """熱圖：欄名在上、列名在左，格色由數值換算；右側色階條標兩端數值。"""
    kw = {"cells": cells, "scale": scale, "kind": kind, "neg_kind": neg_kind, "vmin": vmin, "vmax": vmax}
    lo, hi = _span(kw)
    box_h, area_w, side_w = box_of(t, height, ctx, side)
    label_fs, value_fs, axis_fs = t.size("stat", "label"), t.size("stat", "value"), t.size("stat", "axis")
    lh = line_h(t, label_fs)
    row_w = max(text_w(t, str(r), label_fs, bold=True) for r in [*rows, row_title or ""])
    leg_labels = [_value_text(lo, fmt), _value_text(hi, fmt)]
    leg_w = _LEGEND_W + 0.08 + max(text_w(t, s, t.size("stat", "tick")) for s in leg_labels)
    head_h = TITLE_H if col_title else 0.0
    x0 = t.layout.left + row_w + GAP_X
    cell_w = (area_w - row_w - 2 * GAP_X - leg_w) / len(cols)
    top = y + head_h + lh + 0.06
    cell_h = min((box_h - head_h - lh - 0.06) / len(rows), _MAX_CELL_H)
    need_height("熱圖", cell_h * len(rows), 0.28 * len(rows))
    texts = [[("" if v is None else _value_text(float(v), fmt)) for v in r] for r in cells]
    widest = max(text_w(t, s, value_fs, bold=True) for r in texts for s in r)
    if widest + 0.04 > cell_w - _CELL_GAP:
        raise SpecError(
            f"熱圖：格寬 {cell_w:.2f} 吋放不下最長的數字（需 {widest + 0.04:.2f} 吋）；減少欄數、縮短 fmt 的小數位或拆頁"
        )
    if col_title:
        text_box(
            t,
            slide,
            x0,
            y,
            cell_w * len(cols),
            TITLE_H - 0.04,
            col_title,
            size=axis_fs,
            color=t.ink,
            bold=True,
            align=PP_ALIGN.CENTER,
        )
    if row_title:
        text_box(
            t,
            slide,
            t.layout.left,
            top - lh - 0.04,
            row_w,
            lh,
            row_title,
            size=axis_fs,
            color=t.ink,
            bold=True,
            anchor=MSO_ANCHOR.BOTTOM,
        )
    for j, c in enumerate(cols):
        text_box(
            t,
            slide,
            x0 + j * cell_w,
            top - lh - 0.04,
            cell_w,
            lh,
            str(c),
            size=label_fs,
            color=t.ink,
            bold=True,
            align=PP_ALIGN.CENTER,
            anchor=MSO_ANCHOR.BOTTOM,
        )
    summary = [
        f"{r}×{cols[j]} {texts[i][j]}" for i, r in enumerate(rows) for j in range(len(cols)) if cells[i][j] is not None
    ]
    grid = Plot(x0, top, cell_w * len(cols), cell_h * len(rows))
    frame(t, slide, grid, f"熱圖（{len(rows)} 列 × {len(cols)} 欄，{lo:g}–{hi:g}）：{alt_summary(summary, 20)}")
    for i, r in enumerate(rows):
        text_box(
            t,
            slide,
            t.layout.left,
            top + i * cell_h,
            row_w,
            cell_h,
            str(r),
            size=label_fs,
            color=t.ink,
            bold=True,
            anchor=MSO_ANCHOR.MIDDLE,
        )
        for j in range(len(cols)):
            v = cells[i][j]
            cx, cy = x0 + j * cell_w + _CELL_GAP / 2, top + i * cell_h + _CELL_GAP / 2
            if v is None:
                rect(t, slide, cx, cy, cell_w - _CELL_GAP, cell_h - _CELL_GAP, fill=t.gray_fill)
                continue
            fill = _fill(t, float(v), lo, hi, kw)
            shape = rect(t, slide, cx, cy, cell_w - _CELL_GAP, cell_h - _CELL_GAP, fill=fill)
            tf = shape.text_frame
            tf.word_wrap = False
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER
            runs(t, p, texts[i][j], value_fs, _ink_on(t, fill), bold=True)
    # 色階條：上端是最大值，下端是最小值
    lx = x0 + cell_w * len(cols) + GAP_X
    leg_h = min(cell_h * len(rows), _MAX_LEGEND_H)
    step_h = leg_h / _LEGEND_STEPS
    for k in range(_LEGEND_STEPS):
        v = hi - (hi - lo) * k / (_LEGEND_STEPS - 1)
        rect(t, slide, lx, top + k * step_h, _LEGEND_W, step_h, fill=_fill(t, v, lo, hi, kw))
    tick = t.size("stat", "tick")
    for s, ty in ((leg_labels[1], top), (leg_labels[0], top + leg_h - line_h(t, tick))):
        text_box(t, slide, lx + _LEGEND_W + 0.08, ty, text_w(t, s, tick), line_h(t, tick), s, size=tick, color=t.gray)
    put_side(t, slide, y, box_h, area_w, side_w, side)
    return box_h


def _outline(kw: Mapping[str, Any]) -> str:
    rows = [["", *map(str, kw["cols"])]] + [
        [str(r), *("" if v is None else f"{v:g}" for v in cells)]
        for r, cells in zip(kw["rows"], kw["cells"], strict=True)
    ]
    out = [md_table(rows)]
    if kw.get("side"):
        out.append(md_titled(kw["side"]))
    return "\n\n".join(out)


_LABELS = {"type": "array", "items": {"type": ["string", "number"]}, "minItems": 1}


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    head = (TITLE_H if kw.get("col_title") else 0.0) + line_h(t, t.size("stat", "label")) + 0.06
    return floor_of(t, kw, ctx, head + 0.28 * len(kw["rows"]))


BLOCK = Block(
    name="heatmap",
    fields={
        "req": ("rows", "cols", "cells"),
        "opt": ("row_title", "col_title", "fmt", "scale", "kind", "neg_kind", "vmin", "vmax", "side"),
        "lists": {"side": TXT},
        "enums": {"scale": ("sequential", "diverging"), "kind": SEMANTIC, "neg_kind": SEMANTIC},
    },
    types={
        "rows": _LABELS,
        "cols": _LABELS,
        "cells": {"type": "array", "items": {"type": "array", "items": {"type": ["number", "null"]}}, "minItems": 1},
        "row_title": STR,
        "col_title": STR,
        "fmt": STR,
        "vmin": NUM,
        "vmax": NUM,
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
