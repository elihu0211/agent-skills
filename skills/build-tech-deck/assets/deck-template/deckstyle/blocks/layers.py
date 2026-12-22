"""`layers`：分層金字塔；左側由窄到寬疊放的層，右側是各層的對應說明（不加框），以細虛線相連。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR

from ..draw import card, note, note_height, seg
from ..outline import md_table
from ..schema import NUM, STR
from ..spec import as_lines
from ..theme import Theme
from ._base import Block, Context


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    tiers: Sequence[dict[str, Any]],
    left_w: float = 4.6,
) -> float:
    """分層金字塔：左側由窄到寬疊放的層（名稱與副名），右側各層的對應說明，以細虛線相連。"""
    n = len(tiers)
    gap = t.diagram.tier_gap
    th = min(t.diagram.tier_max_h, (height - gap * (n - 1)) / n)
    rx = t.layout.left + left_w + t.gaps.layers
    rw = t.layout.right - rx
    for i, tier in enumerate(tiers):
        ty = y + i * (th + gap)
        frac = t.diagram.pyramid_top + (1 - t.diagram.pyramid_top) * (i / max(1, n - 1))
        pw = left_w * frac
        px = t.layout.left + (left_w - pw) / 2
        card(
            t,
            slide,
            px,
            ty,
            pw,
            th,
            tier.get("kind", "gray"),
            tier["name"],
            tier.get("sub"),
            tfs=t.size("layers", "name"),
            bfs=t.size("layers", "sub"),
            valign=MSO_ANCHOR.MIDDLE,
            pad_x=t.diagram.frame_pad_x,
            pad_y=t.box.node_pad_y,
        )
        seg(
            t,
            slide,
            px + pw + 0.04,
            ty + th / 2,
            rx - 0.06,
            ty + th / 2,
            color=t.muted,
            weight=t.line_hair,
            dash=True,
            arrow=False,
        )
        tfs, bfs = t.size("layers", "title"), t.size("layers", "body")
        text_h = note_height(t, rw, tier["title"], tier.get("body"), tfs, bfs, rule=False)
        note(
            t,
            slide,
            rx,
            ty + max(0.0, (th - text_h) / 2),
            rw,
            None,
            tier["title"],
            tier.get("body"),
            tfs=tfs,
            bfs=bfs,
            rule=False,
        )
    return n * th + (n - 1) * gap


def _outline(kw: Mapping[str, Any]) -> str:
    rows = [
        ["層", "名稱", "對應"],
        *(
            [
                tier["name"] + (f"（{tier['sub']}）" if tier.get("sub") else ""),
                tier["title"],
                "；".join(as_lines(tier.get("body"))),
            ]
            for tier in kw["tiers"]
        ),
    ]
    return md_table(rows)


BLOCK = Block(
    name="layers",
    fields={
        "req": ("tiers",),
        "opt": ("left_w",),
        "lists": {"tiers": {"req": ("name", "title"), "opt": ("sub", "kind", "body"), "kinds": ("kind",)}},
    },
    types={"name": STR, "left_w": NUM},
    draw=draw,
    outline=_outline,
    exhibit=True,
)
