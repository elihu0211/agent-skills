"""`timeline-diagram`：多軌時間軸；每軌一列階段方框，上方是時序標籤，階段之間以箭頭推進。

軌道不加底色與外框，只在上緣畫一條細線分開；時序是語義色的粗體小字，不做墨底膠囊。墨底方框留給規格指定的終點
（`kind: solid_dark`），其餘階段都是白底細框，一頁的重點才不會被一排墨塊稀釋。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR

from ..draw import card, line, seg, split, text_box
from ..outline import md_table
from ..schema import STR
from ..spec import as_lines
from ..theme import Theme
from ._base import ALIGN, NODE_ALIGNS, Block, Context

_TRACK_HEAD = 0.42  # 軌道的上緣線與標題占的高度（英吋）
_TRACK_PAD = 0.12  # 階段方框與下一軌之間，軌距之外再留的空白
_TAG_H, _TAG_GAP = 0.28, 0.06  # 階段的時間標籤列，與它下面的方框


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    tracks: Sequence[dict[str, Any]],
    align: str = "left",
) -> float:
    """雙軌時序軸與狀態推進閘門圖：視覺化展示同步波次推進、兩步探針切換或優雅關閉時間窗。"""
    for (ty, th), tr in zip(split(y, height, len(tracks), t.gaps.tracks), tracks, strict=True):
        # 軌道：上緣細線與標題，不加底色與外框
        line(t, slide, t.layout.left, ty, t.layout.width, color=t.rule, weight=t.line_hair)
        text_box(
            t,
            slide,
            t.layout.left,
            ty + 0.08,
            t.layout.width,
            0.28,
            tr["title"],
            size=t.size("timeline-diagram", "track"),
            color=t.ink,
            bold=True,
        )

        phases = tr["phases"]
        py = ty + _TRACK_HEAD
        ph = th - _TRACK_HEAD - _TRACK_PAD
        p_gap = t.gaps.phases
        for pi, ((px, pw), ph_info) in enumerate(
            zip(split(t.layout.left, t.layout.width, len(phases), p_gap), phases, strict=True)
        ):
            # 時序標籤：語義色的粗體小字（中性的用輔助灰），對齊方框
            tag_h = _TAG_H
            base = (ph_info.get("kind") or "").removesuffix("_fill")
            text_box(
                t,
                slide,
                px,
                py,
                pw,
                tag_h,
                ph_info["time"],
                size=t.size("timeline-diagram", "time"),
                color=t.tones[base].text if base in t.tones else t.gray,
                bold=True,
                align=ALIGN[align],
                anchor=MSO_ANCHOR.BOTTOM,
            )

            # 下方階段卡片
            card_y = py + tag_h + _TAG_GAP
            card_h = ph - tag_h - _TAG_GAP
            card(
                t,
                slide,
                px,
                card_y,
                pw,
                card_h,
                ph_info.get("kind", "white"),
                ph_info["title"],
                ph_info.get("body"),
                tfs=t.size("timeline-diagram", "title"),
                bfs=t.size("timeline-diagram", "body"),
                valign=MSO_ANCHOR.MIDDLE,
                pad_x=t.box.node_pad_x,
                pad_y=t.box.node_pad_y,
                align=ALIGN[align],
            )

            # 階段間推進箭頭
            if pi < len(phases) - 1:
                ay = card_y + card_h / 2
                seg(t, slide, px + pw + t.diagram.edge_inset, ay, px + pw + p_gap - t.diagram.edge_inset, ay)

    return height


def _outline(kw: Mapping[str, Any]) -> str:
    out = []
    for track in kw["tracks"]:
        rows = [
            ["時序", "階段", "內容"],
            *([p["time"], p["title"], "；".join(as_lines(p.get("body")))] for p in track["phases"]),
        ]
        out.append(f"**{track['title']}**\n\n" + md_table(rows))
    return "\n\n".join(out)


BLOCK = Block(
    name="timeline_diagram",
    fields={
        "req": ("tracks",),
        "opt": ("align",),
        "enums": {"align": NODE_ALIGNS},
        "lists": {
            "tracks": {
                "req": ("title", "phases"),
                "lists": {"phases": {"req": ("time", "title"), "opt": ("kind", "body"), "kinds": ("kind",)}},
            },
        },
    },
    types={"time": STR},
    draw=draw,
    outline=_outline,
    exhibit=True,
)
