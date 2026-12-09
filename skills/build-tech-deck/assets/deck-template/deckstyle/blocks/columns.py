"""`columns`：頂線標題加短條列的多欄對比；高度到 `limits.columns-max-h`。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..draw import kind_head, kind_line, line, split, text_box
from ..measure import line_height, wrap_count
from ..schema import STRS
from ..spec import as_lines
from ..theme import Theme
from ._base import Block, Context

_BODY_TOP = 0.72  # 欄標題占的高度：條列從這裡起
_GAP = 0.35  # 欄與欄的距離


def _need(t: Theme, kw: Mapping[str, Any]) -> float:
    """條列放得下不截字所需的高度：標題區加上最多行那一欄的文字高（折行與段距照 `draw` 的排法估）。"""
    cols = kw["cols"]
    n = len(cols)
    size = t.size("columns", "body", n >= 3)
    space = (8 if n >= 3 else 12) / 72.0
    width = (t.layout.width - _GAP * (n - 1)) / n
    lh = line_height(size, t.type.line_em, 1.15)
    text = max(
        (
            sum(wrap_count("・" + it, size, width) for it in as_lines(c.get("items"))) * lh
            + max(0, len(as_lines(c.get("items"))) - 1) * space
            for c in cols
        ),
        default=0.0,
    )
    return _BODY_TOP + text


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
    for (x, cw), col in zip(split(t.layout.left, t.layout.width, n, _GAP), cols, strict=True):
        line(t, slide, x, y, cw, color=kind_line(t, col.get("kind")), weight=2.0)
        text_box(
            t,
            slide,
            x,
            y + 0.16,
            cw,
            0.46,
            col["title"],
            size=t.size("columns", "title", n >= 3),
            color=kind_head(t, col.get("kind")),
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
            space=8 if n >= 3 else 12,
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
