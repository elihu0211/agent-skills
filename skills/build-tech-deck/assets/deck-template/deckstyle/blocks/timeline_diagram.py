"""`timeline-diagram`：多軌時間軸；每軌一列階段卡片，上方是時序膠囊，階段之間以箭頭推進。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR

from ..draw import card, pill, pill_kind, rect, seg, split, text_box
from ..outline import md_table
from ..schema import STR
from ..spec import as_lines
from ..theme import Theme
from ._base import ALIGN, NODE_ALIGNS, Block, Context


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
    for ti, ((ty, th), tr) in enumerate(zip(split(y, height, len(tracks), 0.26), tracks, strict=True)):
        # 軌道背景框與標題
        rect(
            t,
            slide,
            t.layout.left,
            ty,
            t.layout.width,
            th,
            fill=t.row_alt if ti % 2 == 0 else t.white,
            line_color=t.rule,
        )
        text_box(
            t,
            slide,
            t.layout.left + 0.16,
            ty + 0.08,
            t.layout.width - 0.32,
            0.28,
            tr["title"],
            size=t.size("timeline-diagram", "track"),
            color=t.ink,
            bold=True,
        )

        phases = tr["phases"]
        py = ty + 0.42
        ph = th - 0.54
        p_gap = 0.34
        for pi, ((px, pw), ph_info) in enumerate(
            zip(split(t.layout.left + 0.18, t.layout.width - 0.36, len(phases), p_gap), phases, strict=True)
        ):
            # 頂部時序／波次膠囊標籤
            tag_h = 0.28
            pill(
                t,
                slide,
                px,
                py,
                pw,
                tag_h,
                ph_info["time"],
                kind=pill_kind(ph_info.get("kind")),
                fs=t.size("timeline-diagram", "time"),
            )

            # 下方階段卡片
            card_y = py + tag_h + 0.06
            card_h = ph - tag_h - 0.06
            card(
                t,
                slide,
                px,
                card_y,
                pw,
                card_h,
                ph_info.get("kind", "white" if ti % 2 == 0 else "gray"),
                ph_info["title"],
                ph_info.get("body"),
                tfs=t.size("timeline-diagram", "title"),
                bfs=t.size("timeline-diagram", "body"),
                valign=MSO_ANCHOR.MIDDLE,
                pad_x=0.10,
                pad_y=0.04,
                align=ALIGN[align],
            )

            # 階段間推進箭頭
            if pi < len(phases) - 1:
                ay = card_y + card_h / 2
                seg(t, slide, px + pw + 0.03, ay, px + pw + p_gap - 0.03, ay)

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
