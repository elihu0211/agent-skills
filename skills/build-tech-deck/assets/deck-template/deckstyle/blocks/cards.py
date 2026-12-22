"""`cards`：並列的論證註記；每則是語義色的上緣細線、標題與說明，不畫外框，高度依字最多的那則，最高到 `limits.card-max-h`。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..draw import note, note_height, split
from ..outline import md_titled
from ..schema import BOOL
from ..theme import Theme
from ._base import TXT, Block, Context

_GAP = 0.32  # 並列註記之間（英吋）：沒有外框，靠留白分開


def _cards_fonts(t: Theme, n: int, small: bool) -> tuple[float, float]:
    """標題與內文字級：3 欄以內用第一階、4 欄以上第二階；`small` 是高度不夠時的小一號。"""
    tier, prefix = (0 if n <= 3 else 1), ("small_" if small else "")
    return t.size("cards", f"{prefix}title", tier), t.size("cards", f"{prefix}body", tier)


def cards_box_h(t: Theme, items: Sequence[dict[str, Any]], bullet: bool = True, small: bool = False) -> float:
    """`cards` 的高度：字最多的那則註記，最高到 `card-max-h`；`small` 用第二階字級（配到的高度不夠時的最矮高度）。"""
    n = len(items)
    tfs, bfs = _cards_fonts(t, n, small=small)
    cw = split(t.layout.left, t.layout.width, n, _GAP)[0][1]
    return min(t.limits.card_max_h, max(note_height(t, cw, it, tfs, bfs, bullet=bullet) for it in items))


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
    tfs, bfs = _cards_fonts(t, n, small=height < need - 1e-6)
    cols = split(t.layout.left, t.layout.width, n, _GAP)
    used = [
        note(t, slide, x, y, w, it, tfs=tfs, bfs=bfs, bullet=bullet) for (x, w), it in zip(cols, items, strict=True)
    ]
    return min(height, max(used))


def _height(t: Theme, kw: Mapping[str, Any], share: float) -> float:
    return min(share, cards_box_h(t, kw["items"], kw.get("bullet", True)))


BLOCK = Block(
    name="cards",
    fields={"req": ("items",), "opt": ("bullet",), "lists": {"items": TXT}},
    types={"bullet": BOOL},
    draw=draw,
    outline=lambda kw: md_titled(kw["items"]),
    height=_height,
    floor=lambda t, kw, ctx: cards_box_h(t, kw["items"], kw.get("bullet", True), small=True),
)
