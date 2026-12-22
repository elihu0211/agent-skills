"""`columns`：頂線標題加短條列的多欄對比；高度到 `limits.columns-max-h`。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..draw import kind_line, line, split, text_box
from ..schema import STRS
from ..spec import as_lines
from ..theme import Theme
from ._base import Block, Context, text_need

_BODY_TOP = 0.72  # 欄標題占的高度：條列從這裡起


def _need(t: Theme, kw: Mapping[str, Any]) -> float:
    """條列放得下不截字所需的高度：標題區加上最多行那一欄的文字高。"""
    n = len(kw["cols"])
    width = (t.layout.width - t.gaps.columns * (n - 1)) / n
    lines = [["・" + it for it in as_lines(c.get("items"))] for c in kw["cols"]]
    return _BODY_TOP + text_need(t, lines, t.size("columns", "body", n >= 3), width, _space(n))


def _space(n: int) -> int:
    """條列的段距（pt）：三欄以上收緊。"""
    return 8 if n >= 3 else 12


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
        size = t.size("columns", "title", n >= 3)
        text_box(t, slide, x, y + 0.16, cw, 0.46, col["title"], size=size, color=t.ink, bold=True)
        items, size = as_lines(col.get("items")), t.size("columns", "body", n >= 3)
        text_box(t, slide, x, y + _BODY_TOP, cw, h - _BODY_TOP, items, size=size, bullet=True, space=_space(n))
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
