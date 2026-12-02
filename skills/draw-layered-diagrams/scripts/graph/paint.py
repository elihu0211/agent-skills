"""節點圖的 SVG 畫法：連線（圓角、跳線弧、箭頭）、標籤、各種節點、群組、側欄與層內標題版型的層框。"""

from __future__ import annotations

from xml.sax.saxutils import escape

from base import BAND_DASH, BOX_DASH, EDGE_DASH, Canvas, width

from .geometry import (
    Box,
    direction,
    header_lines,
    horizontal,
    line_ys,
    node_height,
    seg_len,
    segments,
)
from .style import (
    ACCENT_STYLE,
    BLOCK_HEAD_H,
    BLOCK_HEAD_W,
    BLOCK_SHAFT,
    CORNER,
    DETAIL_STYLE,
    GROUP_TITLE_SIZE,
    HOP,
    OPEN_INSET,
    PANEL_DETAIL_SIZE,
    PANEL_HEAD_H,
    PANEL_HEAD_SIZE,
    PANEL_ITEM_MAX,
    PANEL_PILL_SIZE,
    PANEL_TAIL,
    PILL_LINE_H,
    PILL_SIZE,
    TEXT_INSET,
    TITLE_STYLE,
    WEIGHTS,
)

# ---------- 繪圖 ----------



def path_data(points, hops) -> str:
    """圓角折線；橫段上的 hops 畫成向上拱的半圓。"""
    d = [f"M{points[0][0]:.1f},{points[0][1]:.1f}"]
    for k, (p, q) in enumerate(segments(points)):
        ux, uy = direction(p, q)
        if horizontal(p, q):
            for x, y in sorted((h for h in hops if abs(h[1] - p[1]) < 0.5), reverse=ux < 0):
                if min(p[0], q[0]) < x < max(p[0], q[0]):
                    sweep = 1 if ux > 0 else 0
                    d.append(f"L{x - ux * HOP:.1f},{y:.1f} A{HOP},{HOP} 0 0 {sweep} {x + ux * HOP:.1f},{y:.1f}")
        if k + 2 < len(points):
            after = points[k + 2]
            radius = min(CORNER, seg_len(p, q) / 2, seg_len(q, after) / 2)
            vx, vy = direction(q, after)
            d.append(f"L{q[0] - ux * radius:.1f},{q[1] - uy * radius:.1f}")
            d.append(f"Q{q[0]:.1f},{q[1]:.1f} {q[0] + vx * radius:.1f},{q[1] + vy * radius:.1f}")
        else:
            d.append(f"L{q[0]:.1f},{q[1]:.1f}")
    return " ".join(d)


def _arrow_head(c: Canvas, tail, tip, color: str, weight: str) -> None:
    _, size, half = WEIGHTS[weight]
    ux, uy = direction(tail, tip)
    bx, by = tip[0] - ux * size, tip[1] - uy * size
    c.parts.append(
        f'<path d="M{bx - uy * half:.1f},{by + ux * half:.1f} L{tip[0]:.1f},{tip[1]:.1f} '
        f'L{bx + uy * half:.1f},{by - ux * half:.1f} Z" fill="{color}"/>'
    )


def draw_edge(c: Canvas, edge: dict, points, hops) -> None:
    color = c.theme.tone(edge["color"]).text if edge["color"] else c.theme.edge
    stroke, size, _ = WEIGHTS[edge["weight"]]
    shaft = list(points)
    # 線身縮到箭頭底部，粗線的方頭才不會從箭尖冒出來
    heads = []
    if edge["arrow"] != "none":
        heads.append((points[-2], points[-1]))
        ux, uy = direction(points[-2], points[-1])
        shaft[-1] = (points[-1][0] - ux * (size - 2), points[-1][1] - uy * (size - 2))
    if edge["arrow"] == "both":
        heads.append((points[1], points[0]))
        ux, uy = direction(points[1], points[0])
        shaft[0] = (points[0][0] - ux * (size - 2), points[0][1] - uy * (size - 2))
    dash = ""
    if edge["dashed"]:
        dash = f' stroke-dasharray="{EDGE_DASH}"'
        # 虛線從終點起算，匯流到同一點的線在共用段上節奏才會對齊，不會疊成一條實線
        shaft.reverse()
    c.parts.append(
        f'<path d="{path_data(shaft, hops)}" fill="none" stroke="{color}" stroke-width="{stroke}"{dash}/>'
    )
    for tail, tip in heads:
        _arrow_head(c, tail, tip, color, edge["weight"])


def draw_pill(c: Canvas, edge: dict, box: Box) -> None:
    t, family = c.theme, edge["label_color"]
    # 沒指定色族的標籤：字同連線的深灰，框用 gray 色族的框線
    ink = t.tone(family).text if family else t.edge
    line = t.tone(family or "gray").border
    c.rect(box.x, box.y, box.w, box.h, min(17, box.h / 2), t.white, line)
    for k, s in enumerate(edge["label"]):
        c.text(box.cx, box.y + 23 + k * PILL_LINE_H, s, PILL_SIZE, ink, 700)



def _text_at(c: Canvas, x: float, y: float, s: str, size: int, weight: int, color: str, where: str, room: float,
             anchor: str) -> None:
    """靠左或靠右對齊的一行字。"""
    c.check(where, s, size, weight >= 600, room)
    c.parts.append(
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" fill="{color}" '
        f'text-anchor="{anchor}">{escape(s)}</text>'
    )


def draw_panel(c: Canvas, node: dict, box: Box) -> None:
    """條列面板：膠囊標題加數個「● 重點／說明」條目，整體靠左或靠右。"""
    t = c.theme
    _, label_fill, soft, ink, _ = t.tone(node["color"])
    c.rect(box.x, box.y, box.w, box.h, 18, t.white, soft, 3)
    right = node["align"] == "right"
    edge = box.x + box.w - 22 if right else box.x + 22
    title, name = node["text"][0], node["id"]
    pill_w = min(box.w - 36, width(title, PANEL_PILL_SIZE, True) + 52)
    c.check(name, title, PANEL_PILL_SIZE, True, box.w - 36 - 30)
    px = box.x + box.w - 18 - pill_w if right else box.x + 18
    c.rect(px, box.y + 18, pill_w, 44, 22, label_fill, ink, 2)
    c.text(px + pill_w / 2, box.y + 47, title, PANEL_PILL_SIZE, ink, 800)
    pitch = min(PANEL_ITEM_MAX, (box.h - PANEL_HEAD_H - PANEL_TAIL) / len(node["bullets"]))
    anchor, room = "end" if right else "start", box.w - 44
    for k, (head, detail, tone) in enumerate(node["bullets"]):
        top = box.y + PANEL_HEAD_H + k * pitch
        _text_at(c, edge, top + 28, f"● {head}", PANEL_HEAD_SIZE, 800, t.ink, name, room, anchor)
        if detail:
            color = t.tone(tone).text if tone else t.mute
            _text_at(c, edge, top + 57, detail, PANEL_DETAIL_SIZE, 700 if tone else 600, color, name, room, anchor)


def draw_block(c: Canvas, node: dict, box: Box) -> None:
    """大型方向箭頭：表達一整段資料流的方向。"""
    tone = c.theme.tone(node["color"])
    label_fill, ink = tone.panel, tone.text
    cx, top, bottom = box.cx, box.y, box.y + box.h
    s, h, d = BLOCK_SHAFT / 2, BLOCK_HEAD_W / 2, BLOCK_HEAD_H
    if node["block"] == "down":
        points = [(cx - s, top), (cx + s, top), (cx + s, bottom - d), (cx + h, bottom - d), (cx, bottom),
                  (cx - h, bottom - d), (cx - s, bottom - d)]
    else:
        points = [(cx, top), (cx + h, top + d), (cx + s, top + d), (cx + s, bottom), (cx - s, bottom),
                  (cx - s, top + d), (cx - h, top + d)]
    path = " L".join(f"{x:.1f},{y:.1f}" for x, y in points)
    c.parts.append(f'<path d="M{path} Z" fill="{label_fill}" stroke="{ink}" stroke-width="3" stroke-linejoin="round"/>')


def draw_rail(c: Canvas, rail: dict, box: Box) -> None:
    """跨多層的側欄：淡色直欄，中央一張白卡寫它是誰。"""
    t = c.theme
    fill, _, soft, _, line = t.tone(rail["color"])
    c.rect(box.x, box.y, box.w, box.h, 18, fill, line, 2.5)
    sizes = [(TITLE_STYLE, 36) if k < rail["title_lines"] else (DETAIL_STYLE, 30) for k in range(len(rail["text"]))]
    card_h = sum(step for _, step in sizes) + 44
    cx, cy, cw = box.x + 20, box.cy - card_h / 2, box.w - 40
    c.rect(cx, cy, cw, card_h, 14, t.white, soft, 2)
    y = cy + 22
    for k, (s, ((size, weight), step)) in enumerate(zip(rail["text"], sizes, strict=True)):
        if k == rail["title_lines"]:
            y += 6
        c.text(box.cx, y + step * 0.72, s, size, t.ink if k < rail["title_lines"] else t.mute, weight, rail["id"], cw - 14)
        y += step


def draw_node(c: Canvas, node: dict, box: Box) -> None:
    if node["block"]:
        draw_block(c, node, box)
        return
    if node["bullets"]:
        draw_panel(c, node, box)
        return
    t = c.theme
    fill, _, soft, ink, line = t.tone(node["color"])
    strong_ink = t.tone(node["accent_color"]).text
    dash = BOX_DASH if node["dashed"] else None
    background = fill if node["fill"] == "tint" else t.white
    if node["callout"]:
        c.rect(box.x, box.y, box.w, box.h, 14, background, soft, 2, dash)
    else:
        stroke = ink if node["strong"] else line
        c.rect(box.x, box.y, box.w, box.h, 12, background, stroke, 3.2 if node["strong"] else 2.5, dash)
    offset = box.y + (box.h - node_height(node)) / 2
    ys = line_ys(node)
    if node["divider"]:
        # 分隔線置中於上下兩行之間
        gap_y = offset + (ys[node["divider"] - 1] + ys[node["divider"]]) / 2 - 5
        c.parts.append(
            f'<line x1="{box.x + 36:.1f}" y1="{gap_y:.1f}" x2="{box.x + box.w - 36:.1f}" y2="{gap_y:.1f}" '
            f'stroke="{soft}" stroke-width="1.5"/>'
        )
    left = node["align"] == "left"
    for k, (s, ly) in enumerate(zip(node["text"], ys, strict=True)):
        accented = k + 1 in node["accent"]
        if node["callout"]:
            (size, weight), color = (DETAIL_STYLE[0], 700), strong_ink if accented else t.ink
        elif k < node["title_lines"]:
            (size, weight), color = TITLE_STYLE, strong_ink if accented else t.ink
        elif accented:
            (size, weight), color = ACCENT_STYLE, strong_ink
        else:
            (size, weight), color = DETAIL_STYLE, t.mute
        if left:
            c.check(node["id"], s, size, True, box.w - TEXT_INSET - 14)
            c.parts.append(
                f'<text x="{box.x + TEXT_INSET:.1f}" y="{offset + ly:.1f}" font-size="{size}" '
                f'font-weight="{weight}" fill="{color}">{escape(s)}</text>'
            )
        else:
            c.text(box.cx, offset + ly, s, size, color, weight, node["id"], box.w - 20)



def draw_group(c: Canvas, group: dict, box: Box) -> None:
    t = c.theme
    c.rect(box.x, box.y, box.w, box.h, 14, t.white, t.tone(group["color"]).line, 3, BOX_DASH if group["dashed"] else None)
    c.text(box.cx, box.y + 31, group["title"], GROUP_TITLE_SIZE, t.ink, 800, group["id"], box.w - 20)



def draw_open_band(c: Canvas, band: dict, x0: float, x1: float, y: float, height: float) -> None:
    """層內標題版型的層框：沒有左側面板，有層名的層用較深的框線。"""
    fill, _, soft, ink, line = c.theme.tone(band["color"])
    c.rect(x0, y, x1 - x0, height, 18, fill, line if band["name"] else soft, 2.5 if band["name"] else 2,
           BAND_DASH if band["dashed"] else None)
    center = band["title_align"] == "center"
    x = (x0 + x1) / 2 if center else x0 + OPEN_INSET + 4
    for s, size, weight, ly in header_lines(band):
        _text_at(c, x, y + ly, s, size, weight, ink, "header", x1 - x0 - 2 * OPEN_INSET, "middle" if center else "start")

