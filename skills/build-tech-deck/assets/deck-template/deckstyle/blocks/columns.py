"""`columns`：頂線標題加短條列的多欄對比；高度到 `limits.columns-max-h`。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..draw import kind_line, line, split, text_box
from ..schema import STRS
from ..spec import as_lines
from ..theme import Theme
from ._base import Block, Context, lists_h

_BODY_TOP = 0.72  # 上緣線與欄標題占的高度（英吋）：條列從這裡起


def _space(n: int) -> float:
    """條列的段距（pt）：三欄以上每欄較窄、字較小，段距跟著收。"""
    return 8 if n >= 3 else 12


def _need(t: Theme, kw: Mapping[str, Any]) -> float:
    """條列放得下不截字所需的高度：標題區加上最多行那一欄的文字高（折行與段距照 `draw` 的排法估）。"""
    cols = kw["cols"]
    n = len(cols)
    size = t.size("columns", "body", n >= 3)
    width = (t.layout.width - t.gaps.columns * (n - 1)) / n
    return _BODY_TOP + lists_h(t, [c.get("items") for c in cols], size, width, _space(n), "・")


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    cols: Sequence[dict[str, Any]],
) -> float:
    """多欄對比框：頂部細線、大號綠/黑標題、短條列。"""
    n = len(cols)
    h = min(height, t.limits.columns_max_h)
    for (x, cw), col in zip(split(t.layout.left, t.layout.width, n, t.gaps.columns), cols, strict=True):
        line(t, slide, x, y, cw, color=kind_line(t, col.get("kind")), weight=t.design.geometry.accent_pt)
        text_box(
            t,
            slide,
            x,
            y + 0.16,
            cw,
            0.46,
            col["title"],
            size=t.size("columns", "title", n >= 3),
            color=t.ink,
            bold=True,
        )
        text_box(
            t,
            slide,
            x,
            y + _BODY_TOP,
            cw,
            h - _BODY_TOP,
            as_lines(col.get("items")),
            size=t.size("columns", "body", n >= 3),
            color=t.ink,
            bullet=True,
            space=_space(n),
        )
    return h


def _outline(kw: Mapping[str, Any]) -> str:
    return "\n\n".join(
        f"**{c['title']}**\n" + "\n".join(f"- {t}" for t in as_lines(c.get("items"))) for c in kw["cols"]
    )


BLOCK = Block(
    name="columns",
    fields={"req": ("cols",), "lists": {"cols": {"req": ("title",), "opt": ("kind", "items"), "kinds": ("kind",)}}},
    types={"items": STRS},  # 欄裡的 items 是條列
    draw=draw,
    outline=_outline,
    height=lambda t, kw, share: min(share, t.limits.columns_max_h),
    floor=lambda t, kw, ctx: min(_need(t, kw), t.limits.columns_max_h),
)
