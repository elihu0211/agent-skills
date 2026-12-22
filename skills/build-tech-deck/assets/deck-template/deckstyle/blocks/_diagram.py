"""節點加連線的圖解共用的畫法：折線與箭頭、連線標籤、序號圓點與膠囊徽章。

`arch-graph` 與 `flowchart` 各自算佈局與路線，畫出來的線、標籤與徽章都經過這裡；`flow`、`swimlane` 的序號圓點也是。
同一種東西在每張圖因此長得一樣，改一處四種圖一起變。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from itertools import pairwise
from typing import Any

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Pt

from ..draw import badge, badge_fill, edge_label_color, edge_style, pill, pill_kind, seg, text_box
from ..measure import text_width_in
from ..ortho import EPS, Point, Rect, longest_middle, overlaps
from ..theme import Theme
from ._base import DOT_D, EDGE_INSET

#: 圓點最多放的字數：圓徑只容得下一、兩個字；三字以上畫成膠囊
DOT_CHARS = 2


# ---- 連線 ----


def draw_route(
    t: Theme, slide: Any, points: Sequence[Point], kind: str | None, arrow: str = "forward", mark: Point | None = None
) -> None:
    """一條折線：每段一條直線，終點箭頭只在最後一段、雙向（`both`）時起點箭頭只在第一段，`none` 不畫箭頭。
    阻斷的邊在 `mark` 疊一個「✕」，沒給就放在最長一段的中點。"""
    color, dash = edge_style(t, kind)
    segments = list(pairwise(points))
    for i, (a, b) in enumerate(segments):
        head, tail = arrow != "none" and i == len(segments) - 1, arrow == "both" and i == 0
        seg(t, slide, *a, *b, color=color, dash=dash, arrow=head, start_arrow=tail)
    if kind == "blocked":
        at = mark or longest_middle(segments)
        badge(t, slide, *at, "✕", fill=t.tones["red"].line, d=t.diagram.blocked_mark_d, fs=t.type.label)


def draw_label(
    t: Theme,
    slide: Any,
    box: Rect,
    text: str,
    kind: str | None,
    align: PP_ALIGN = PP_ALIGN.LEFT,
    anchor: MSO_ANCHOR = MSO_ANCHOR.TOP,
) -> None:
    """連線標籤：字色跟著線的 kind，字級是全簡報的標籤字級。"""
    text_box(
        t, slide, *box, text, size=t.type.label, color=edge_label_color(t, kind), bold=True, align=align, anchor=anchor
    )


# ---- 徽章 ----


def draw_dot(t: Theme, slide: Any, cx: float, cy: float, text: str, kind: str | None, *, ring: bool = False) -> None:
    """序號圓點，圓心在 (cx, cy)：語義卡片用該色的深色底白字，實心墨底的卡片反白加墨框。
    `ring` 加白色外圈：同色的圓點壓在同色卡片上、或好幾個排在一起時，仍看得出圓形。"""
    dark = kind == "solid_dark"
    fill = badge_fill(t, kind)
    dot = badge(
        t, slide, cx, cy, text, d=DOT_D, fs=t.type.label, fill=fill,
        ink=t.ink if dark else t.white, line_color=t.ink if dark else fill,
    )  # fmt: skip
    if ring:
        dot.line.color.rgb = t.white
        dot.line.width = Pt(t.line_strong)


def badge_text(node: Mapping[str, Any]) -> str:
    """節點的單一徽章文字；沒有就是空字串。"""
    return str(node["badge"]) if node.get("badge") else ""


def has_pill(node: Mapping[str, Any]) -> bool:
    """徽章畫成膠囊：三字以上，或方框上緣就是名稱列（`fields`）、圓點會蓋到名稱。"""
    return len(badge_text(node)) > (0 if node.get("fields") else DOT_CHARS)


def pill_box(t: Theme, node: Mapping[str, Any], x: float, y: float, room: float) -> Rect | None:
    """膠囊徽章騎在節點上緣：左緣在 x、中線在 y，寬依字、最寬到 `room`；畫圓點或沒有徽章的回 None。"""
    if not has_pill(node):
        return None
    d = t.diagram
    need = text_width_in(badge_text(node), t.type.label * (1 + t.lint.bold_extra)) + d.pill_pad
    return x, y - d.pill_h / 2, min(room, need), d.pill_h


def draw_pill(t: Theme, slide: Any, box: Rect, node: Mapping[str, Any]) -> None:
    kind = pill_kind(node.get("kind", "dark"))
    pill(t, slide, *box, badge_text(node), kind=kind, fs=t.type.label)


def stop_at_pill(points: Sequence[Point], start: Rect | None, end: Rect | None) -> list[Point]:
    """直向的線從上緣進出帶膠囊的節點時，端點退到膠囊上方：箭頭不刺進徽章，線也不壓在字上。
    `start`、`end` 是起點與終點那個節點的膠囊。"""
    out = list(points)
    for i, inner, box in ((0, 1, start), (-1, -2, end)):
        (x, y), (nx, ny) = out[i], out[inner]
        near = (x - EDGE_INSET, y - EDGE_INSET, 2 * EDGE_INSET, 2 * EDGE_INSET)  # 線旁也要留白，擦邊也算碰到
        if box is not None and abs(x - nx) < EPS and ny < box[1] and overlaps(near, box):
            out[i] = (x, box[1] - EDGE_INSET)
    return out
