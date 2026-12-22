"""`steps`：大號序號的步驟或摘要數字；頂部主色細線，高度到 `limits.steps-max-h`。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..draw import line, split, text_box
from ..schema import SCALAR
from ..spec import as_lines
from ..theme import Theme
from ._base import Block, Context, lists_h

_BODY_TOP = 1.50  # 序號與標題占的高度（英吋）：說明從這裡起
_SPACE = 8  # 說明的段距（pt）


def _need(t: Theme, kw: Mapping[str, Any]) -> float:
    """說明放得下不截字所需的高度：序號與標題區加上最多行那一格的說明高（折行與段距照 `draw` 的排法估）。"""
    items = kw["items"]
    size = t.size("steps", "body")
    width = (t.layout.width - t.gaps.steps * (len(items) - 1)) / len(items)
    return _BODY_TOP + lists_h(t, [it.get("body") for it in items], size, width, _SPACE)


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    items: Sequence[dict[str, Any]],
) -> float:
    """序號步驟列：頂部細線、大號序號綠字、下方說明。"""
    h = min(height, t.limits.steps_max_h)
    for i, ((x, cw), it) in enumerate(
        zip(split(t.layout.left, t.layout.width, len(items), t.gaps.steps), items, strict=True)
    ):
        line(t, slide, x, y, cw, color=t.accent, weight=t.line_strong)
        text_box(
            t,
            slide,
            x,
            y + 0.15,
            cw,
            0.70,
            str(it.get("num", i + 1)),
            size=t.size("steps", "num"),
            color=t.accent_text,
            bold=True,
        )
        text_box(t, slide, x, y + 0.92, cw, 0.45, it["title"], size=t.size("steps", "title"), color=t.ink, bold=True)
        if body := as_lines(it.get("body")):
            text_box(
                t,
                slide,
                x,
                y + _BODY_TOP,
                cw,
                h - _BODY_TOP,
                body,
                size=t.size("steps", "body"),
                color=t.gray,
                space=_SPACE,
            )
    return h


def _outline(kw: Mapping[str, Any]) -> str:
    return "\n".join(
        f"{i}. **{it['title']}**" + (f"：{'；'.join(as_lines(it.get('body')))}" if it.get("body") else "")
        for i, it in enumerate(kw["items"], 1)
    )


BLOCK = Block(
    name="steps",
    fields={"req": ("items",), "lists": {"items": {"req": ("title",), "opt": ("num", "body")}}},
    types={"num": SCALAR},
    draw=draw,
    outline=_outline,
    height=lambda t, kw, share: min(share, t.limits.steps_max_h),
    floor=lambda t, kw, ctx: min(_need(t, kw), t.limits.steps_max_h),
)
