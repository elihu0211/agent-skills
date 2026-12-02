"""`banner`：全寬一行主張，可帶內文；高度依內容（一行主張固定高，帶內文就加高）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR

from ..draw import card, card_text_height
from ..schema import NUM
from ..spec import as_lines
from ..theme import Theme
from ._base import Block, Context

_BANNER_H = 0.68  # 只有一行主張的橫幅高度


def _fonts(t: Theme, tfs: float | None, bfs: float | None) -> tuple[float, float]:
    """規格沒覆寫的字級取 `design.yml` 的 `blocks.banner`。"""
    return (t.size("banner", "title") if tfs is None else tfs, t.size("banner", "body") if bfs is None else bfs)


def banner_box_h(
    t: Theme, title: str, body: str | Sequence[str] | None, tfs: float | None = None, bfs: float | None = None
) -> float:
    """橫幅依內容取高度：一行主張是 `_BANNER_H`，有內文就加上內文多出的高度。"""
    tfs, bfs = _fonts(t, tfs, bfs)
    if not body:
        return _BANNER_H
    w = t.layout.width
    return _BANNER_H + card_text_height(t, w, title, body, tfs, bfs) - card_text_height(t, w, title, None, tfs, bfs)


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    kind: str,
    title: str,
    body: str | Sequence[str] | None = None,
    tfs: float | None = None,
    bfs: float | None = None,
) -> float:
    tfs, bfs = _fonts(t, tfs, bfs)
    box_h = min(banner_box_h(t, title, body, tfs, bfs), height)
    card(
        t, slide, t.layout.left, y, t.layout.width, box_h, kind, title, body, tfs=tfs, bfs=bfs, valign=MSO_ANCHOR.MIDDLE
    )
    return box_h


def _height(t: Theme, kw: Mapping[str, Any], share: float) -> float:
    return banner_box_h(t, kw["title"], kw.get("body"), kw.get("tfs"), kw.get("bfs"))


def _outline(kw: Mapping[str, Any]) -> str:
    body = "；".join(as_lines(kw.get("body")))
    return f"> **{kw['title']}**" + (f"：{body}" if body else "")


BLOCK = Block(
    name="banner",
    fields={"req": ("kind", "title"), "opt": ("body", "tfs", "bfs"), "kinds": ("kind",)},
    types={"tfs": NUM, "bfs": NUM},
    draw=draw,
    outline=_outline,
    height=_height,
    placement="fixed",
)
