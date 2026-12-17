"""`flow`：水平流程與管線；步驟方框、箭頭、邊標籤與序號，方框依內容取高度，最高到 `limits.flow-max-h`。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from ..draw import badge, card, seg, split, text_box
from ..outline import md_titled
from ..schema import BOOL, STR, STRS
from ..theme import Theme
from ._base import (
    ALIGN,
    BADGE_GAP,
    BOX_AIR,
    BOX_AIR_MIN,
    DOT_D,
    NODE_ALIGNS,
    Block,
    Context,
    content_box_h,
    pad_top_below_badge,
)


def _flow_layout(t: Theme, n: int, edge_labels: Sequence[str] | None) -> tuple[float, float, float]:
    """flow 的方框間距與標題、內文字級：間距依步驟數與有無邊標籤，字級 4 步以內第一階、5 步第二階、6 步以上第三階。"""
    gap = (0.68 if n <= 4 else 0.42) if edge_labels else 0.28
    tier = 0 if n <= 4 else (1 if n == 5 else 2)
    return gap, t.size("flow", "title", tier), t.size("flow", "body", tier)


_BADGE_DROP = 0.04 + DOT_D / 2  # 序號徽章伸進方框的深度
_BADGE_PAD_Y = 0.08  # 文字離方框下緣至少留的空白（有徽章時）


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    """方框最矮：字高加上下最小留白；有序號徽章時，上緣另要讓出徽章（`pad_top_below_badge` 放得下的最矮高度）。"""
    items, labels = kw["items"], kw.get("edge_labels")
    text = flow_box_h(t, items, labels, air=0.0)
    box = text + 2 * BOX_AIR_MIN
    if kw.get("numbered"):
        box = max(box, text + _BADGE_DROP + BADGE_GAP + _BADGE_PAD_Y)
    return box + (t.limits.caption_h if kw.get("caption") else 0.0)


def flow_box_h(
    t: Theme, items: Sequence[dict[str, Any]], edge_labels: Sequence[str] | None = None, air: float = BOX_AIR
) -> float:
    """`flow` 方框的高度：依內容，最高到 `flow-max-h`；`air` 是文字上下各留的空白，擠的時候用 `BOX_AIR_MIN`。"""
    n = len(items)
    gap, tfs, bfs = _flow_layout(t, n, edge_labels)
    cw = split(t.layout.left, t.layout.width, n, gap)[0][1]
    return min(t.limits.flow_max_h, content_box_h(t, items, cw, tfs, bfs, air=air, pad_x=0.10))


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    items: Sequence[dict[str, Any]],
    caption: str = "",
    edge_labels: Sequence[str] | None = None,
    numbered: bool = False,
    align: str = "left",
) -> float:
    """水平流程與架構管線圖：支援步驟節點、有向箭頭、邊標籤與編號徽章。"""
    cap_h = t.limits.caption_h if caption else 0.0
    if caption:
        text_box(
            t,
            slide,
            t.layout.left,
            y,
            t.layout.width,
            0.26,
            caption,
            size=t.size("flow", "caption"),
            color=t.gray,
            bold=True,
        )
    n = len(items)
    gap, tfs, bfs = _flow_layout(t, n, edge_labels)
    box_h = min(height - cap_h, flow_box_h(t, items, edge_labels))
    by = y + cap_h
    for i, ((x, cw), it) in enumerate(zip(split(t.layout.left, t.layout.width, n, gap), items, strict=True)):
        pad_top = None
        if numbered:  # 序號圓點壓在方塊左上角，往下伸進方塊
            pad_top = pad_top_below_badge(
                t,
                f"步驟「{it['title']}」",
                cw,
                box_h,
                _BADGE_DROP,
                0.10,
                _BADGE_PAD_Y,
                title=it["title"],
                body=it.get("body"),
                tfs=tfs,
                bfs=bfs,
            )
        card(
            t,
            slide,
            x,
            by,
            cw,
            box_h,
            it.get("kind", "gray"),
            it["title"],
            it.get("body"),
            tfs=tfs,
            bfs=bfs,
            bullet=False,
            valign=MSO_ANCHOR.MIDDLE,
            pad_x=0.10,
            pad_top=pad_top,
            align=ALIGN[align],
        )
        if numbered:
            is_dark = it.get("kind") == "solid_dark"
            badge(
                t,
                slide,
                x + 0.04,
                by + 0.04,
                str(i + 1),
                fill=t.white if is_dark else t.ink,
                ink=t.ink if is_dark else t.white,
                line_color=t.ink,
                d=DOT_D,
                fs=t.type.label,
            )
        if i < n - 1:
            ay = by + box_h / 2
            seg(t, slide, x + cw + 0.04, ay, x + cw + gap - 0.04, ay)
            if edge_labels and i < len(edge_labels) and edge_labels[i]:
                text_box(
                    t,
                    slide,
                    x + cw + 0.02,
                    ay - 0.28,
                    gap - 0.04,
                    0.22,
                    edge_labels[i],
                    size=t.type.label,
                    color=t.accent_text,
                    bold=True,
                    align=PP_ALIGN.CENTER,
                )
    return cap_h + box_h


def _height(t: Theme, kw: Mapping[str, Any], share: float) -> float:
    cap = t.limits.caption_h if kw.get("caption") else 0.0
    return min(share, flow_box_h(t, kw["items"], kw.get("edge_labels")) + cap)


def _outline(kw: Mapping[str, Any]) -> str:
    head = f"**{kw['caption']}**\n\n" if kw.get("caption") else ""
    return head + md_titled(kw["items"])


BLOCK = Block(
    name="flow",
    fields={
        "req": ("items",),
        "opt": ("caption", "edge_labels", "numbered", "align"),
        "enums": {"align": NODE_ALIGNS},
        "lists": {"items": {"req": ("title",), "opt": ("kind", "body"), "kinds": ("kind",)}},
    },
    types={"caption": STR, "edge_labels": STRS, "numbered": BOOL},
    draw=draw,
    outline=_outline,
    height=_height,
    floor=_floor,
    exhibit=True,
    links=True,
)
