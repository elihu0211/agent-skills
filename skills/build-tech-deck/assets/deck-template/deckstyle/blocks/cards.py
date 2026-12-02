"""`cards`：並列的語義卡片；方框依字最多的那格取高度，最高到 `limits.card-max-h`。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR

from ..draw import card, split
from ..outline import md_titled
from ..schema import BOOL
from ..theme import Theme
from ._base import TXT, Block, Context, content_box_h


def _cards_fonts(t: Theme, n: int, small: bool) -> tuple[float, float]:
    """標題與內文字級：3 欄以內用第一階、4 欄以上第二階；`small` 是高度不夠時的小一號。"""
    tier, prefix = (0 if n <= 3 else 1), ("small_" if small else "")
    return t.size("cards", f"{prefix}title", tier), t.size("cards", f"{prefix}body", tier)


def cards_box_h(t: Theme, items: Sequence[dict[str, Any]], bullet: bool = True) -> float:
    """`cards` 方框的高度：依內容，最高到 `card-max-h`。"""
    n = len(items)
    tfs, bfs = _cards_fonts(t, n, small=False)
    cw = split(t.layout.left, t.layout.width, n, 0.24)[0][1]
    return min(t.limits.card_max_h, content_box_h(t, items, cw, tfs, bfs, bullet=bullet))


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    items: Sequence[dict[str, Any]],
    bullet: bool = True,
) -> float:
    n = len(items)
    need = cards_box_h(t, items, bullet)  # 依內容取高度；配到的高度比內容需要的還矮才改小字
    box_h = min(height, need)
    small = box_h < need - 1e-6 and box_h < 2.2
    tfs, bfs = _cards_fonts(t, n, small)
    for (x, cw), it in zip(split(t.layout.left, t.layout.width, n, 0.24), items, strict=True):
        card(
            t,
            slide,
            x,
            y,
            cw,
            box_h,
            it.get("kind", "gray"),
            it["title"],
            it.get("body"),
            tfs=tfs,
            bfs=bfs,
            bullet=bullet,
            valign=MSO_ANCHOR.MIDDLE,
        )
    return box_h


def _height(t: Theme, kw: Mapping[str, Any], share: float) -> float:
    return min(share, cards_box_h(t, kw["items"], kw.get("bullet", True)))


BLOCK = Block(
    name="cards",
    fields={"req": ("items",), "opt": ("bullet",), "lists": {"items": TXT}},
    types={"bullet": BOOL},
    draw=draw,
    outline=lambda kw: md_titled(kw["items"]),
    height=_height,
)
