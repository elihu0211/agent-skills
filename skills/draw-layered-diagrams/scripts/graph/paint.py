"""節點圖的 SVG 畫法：連線（圓角、跳線弧、箭頭）、標籤、各種節點、群組、側欄與層內標題版型的層框。"""

from __future__ import annotations

from xml.sax.saxutils import escape

from base import Canvas, width
from design import DESIGN

from .geometry import (
    Box,
    direction,
    header_lines,
    horizontal,
    line_ys,
    node_height,
    seg_len,
    segments,
    weight_of,
)

G, BOX, FRAME = DESIGN.graph, DESIGN.box, DESIGN.frame

# ---------- 繪圖 ----------



def path_data(points, hops) -> str:
    """圓角折線；橫段上的 hops 畫成向上拱的半圓。"""
    hop = G.edge.hop
    d = [f"M{points[0][0]:.1f},{points[0][1]:.1f}"]
    for k, (p, q) in enumerate(segments(points)):
        ux, uy = direction(p, q)
        if horizontal(p, q):
            for x, y in sorted((h for h in hops if abs(h[1] - p[1]) < 0.5), reverse=ux < 0):
                if min(p[0], q[0]) < x < max(p[0], q[0]):
                    sweep = 1 if ux > 0 else 0
                    d.append(f"L{x - ux * hop:.1f},{y:.1f} A{hop},{hop} 0 0 {sweep} {x + ux * hop:.1f},{y:.1f}")
        if k + 2 < len(points):
            after = points[k + 2]
            radius = min(G.edge.corner, seg_len(p, q) / 2, seg_len(q, after) / 2)
            vx, vy = direction(q, after)
            d.append(f"L{q[0] - ux * radius:.1f},{q[1] - uy * radius:.1f}")
            d.append(f"Q{q[0]:.1f},{q[1]:.1f} {q[0] + vx * radius:.1f},{q[1] + vy * radius:.1f}")
        else:
            d.append(f"L{q[0]:.1f},{q[1]:.1f}")
    return " ".join(d)


def _arrow_head(c: Canvas, tail, tip, color: str, size: float, half: float) -> None:
    ux, uy = direction(tail, tip)
    bx, by = tip[0] - ux * size, tip[1] - uy * size
    c.parts.append(
        f'<path d="M{bx - uy * half:.1f},{by + ux * half:.1f} L{tip[0]:.1f},{tip[1]:.1f} '
        f'L{bx + uy * half:.1f},{by - ux * half:.1f} Z" fill="{color}"/>'
    )


def draw_edge(c: Canvas, edge: dict, points, hops) -> None:
    color = c.theme.tone(edge["color"]).text if edge["color"] else c.theme.edge
    stroke, size, half = weight_of(edge)
    cut = size - G.edge.tuck
    shaft = list(points)
    # 線身縮到箭頭底部，粗線的方頭才不會從箭尖冒出來
    heads = []
    if edge["arrow"] != "none":
        heads.append((points[-2], points[-1]))
        ux, uy = direction(points[-2], points[-1])
        shaft[-1] = (points[-1][0] - ux * cut, points[-1][1] - uy * cut)
    if edge["arrow"] == "both":
        heads.append((points[1], points[0]))
        ux, uy = direction(points[1], points[0])
        shaft[0] = (points[0][0] - ux * cut, points[0][1] - uy * cut)
    dash = ""
    if edge["dashed"]:
        dash = f' stroke-dasharray="{G.edge.dash}"'
        # 虛線從終點起算，匯流到同一點的線在共用段上節奏才會對齊，不會疊成一條實線
        shaft.reverse()
    c.parts.append(
        f'<path d="{path_data(shaft, hops)}" fill="none" stroke="{color}" stroke-width="{stroke}"{dash}/>'
    )
    for tail, tip in heads:
        _arrow_head(c, tail, tip, color, size, half)


def draw_pill(c: Canvas, edge: dict, box: Box) -> None:
    t, style, family = c.theme, G.pill, edge["label_color"]
    # 沒指定色族的標籤：字同連線的深灰，框用 gray 色族的框線
    ink = t.tone(family).text if family else t.edge
    line = t.tone(family or "gray").border
    c.rect(box.x, box.y, box.w, box.h, min(style.radius, box.h / 2), t.white, line, style.stroke)
    for k, s in enumerate(edge["label"]):
        c.text(box.cx, box.y + style.baseline + k * style.line_h, s, style.size, ink, style.weight)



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
    panel, pill = G.bullets, G.bullets.pill
    c.rect(box.x, box.y, box.w, box.h, panel.radius, t.white, soft, panel.stroke)
    right = node["align"] == "right"
    edge = box.x + box.w - panel.inset if right else box.x + panel.inset
    title, name = node["text"][0], node["id"]
    pill_room = box.w - 2 * pill.inset
    pill_w = min(pill_room, width(title, pill.size, True) + pill.pad)
    c.check(name, title, pill.size, True, pill_room - pill.text_inset)
    px = box.x + box.w - pill.inset - pill_w if right else box.x + pill.inset
    c.rect(px, box.y + pill.inset, pill_w, pill.height, pill.radius, label_fill, ink, pill.stroke)
    c.text(px + pill_w / 2, box.y + pill.baseline, title, pill.size, ink, pill.weight)
    pitch = min(panel.item_max, (box.h - panel.head_h - panel.tail) / len(node["bullets"]))
    anchor, room = "end" if right else "start", box.w - 2 * panel.inset
    head_style, style = panel.head, panel.detail
    for k, (head, detail, tone) in enumerate(node["bullets"]):
        top = box.y + panel.head_h + k * pitch
        _text_at(c, edge, top + head_style.baseline, f"● {head}", head_style.size, head_style.weight, t.ink, name, room,
                 anchor)
        if detail:
            color, weight = (t.tone(tone).text, style.toned_weight) if tone else (t.mute, style.weight)
            _text_at(c, edge, top + style.baseline, detail, style.size, weight, color, name, room, anchor)


def draw_block(c: Canvas, node: dict, box: Box) -> None:
    """大型方向箭頭：表達一整段資料流的方向。"""
    tone = c.theme.tone(node["color"])
    label_fill, ink = tone.panel, tone.text
    cx, top, bottom = box.cx, box.y, box.y + box.h
    s, h, d = G.block.shaft / 2, G.block.head_w / 2, G.block.head_h
    if node["block"] == "down":
        points = [(cx - s, top), (cx + s, top), (cx + s, bottom - d), (cx + h, bottom - d), (cx, bottom),
                  (cx - h, bottom - d), (cx - s, bottom - d)]
    else:
        points = [(cx, top), (cx + h, top + d), (cx + s, top + d), (cx + s, bottom), (cx - s, bottom),
                  (cx - s, top + d), (cx - h, top + d)]
    path = " L".join(f"{x:.1f},{y:.1f}" for x, y in points)
    c.parts.append(f'<path d="M{path} Z" fill="{label_fill}" stroke="{ink}" stroke-width="{G.block.stroke}" '
                   'stroke-linejoin="round"/>')


def draw_rail(c: Canvas, rail: dict, box: Box) -> None:
    """跨多層的側欄：淡色直欄，中央一張白卡寫它是誰。"""
    t, card = c.theme, G.rail.card
    fill, _, soft, _, line = t.tone(rail["color"])
    c.rect(box.x, box.y, box.w, box.h, FRAME.radius, fill, line, G.rail.stroke)
    titles = rail["title_lines"]
    styles = [(G.node.title, card.title_line_h, t.ink) if k < titles else (G.node.detail, card.detail_line_h, t.mute)
              for k in range(len(rail["text"]))]
    card_h = sum(step for _, step, _ in styles) + 2 * card.pad
    cx, cy, cw = box.x + card.inset, box.cy - card_h / 2, box.w - 2 * card.inset
    c.rect(cx, cy, cw, card_h, card.radius, t.white, soft, card.stroke)
    y = cy + card.pad
    for k, (s, (style, step, color)) in enumerate(zip(rail["text"], styles, strict=True)):
        if k == titles:
            y += card.after_title
        c.text(box.cx, y + step * DESIGN.text.baseline, s, style.size, color, style.weight, rail["id"], cw - card.text_inset)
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
    dash = BOX.dash if node["dashed"] else None
    background = fill if node["fill"] == "tint" else t.white
    if node["callout"]:
        c.rect(box.x, box.y, box.w, box.h, G.callout.radius, background, soft, G.callout.stroke, dash)
    else:
        stroke, thick = (ink, G.node.strong_stroke) if node["strong"] else (line, BOX.stroke)
        c.rect(box.x, box.y, box.w, box.h, BOX.radius, background, stroke, thick, dash)
    offset = box.y + (box.h - node_height(node)) / 2
    ys = line_ys(node)
    if node["divider"]:
        # 分隔線置中於上下兩行之間
        rule = G.node.divider
        gap_y = offset + (ys[node["divider"] - 1] + ys[node["divider"]]) / 2 - rule.lift
        c.parts.append(
            f'<line x1="{box.x + rule.inset:.1f}" y1="{gap_y:.1f}" x2="{box.x + box.w - rule.inset:.1f}" y2="{gap_y:.1f}" '
            f'stroke="{soft}" stroke-width="{rule.stroke}"/>'
        )
    left = node["align"] == "left"
    for k, (s, ly) in enumerate(zip(node["text"], ys, strict=True)):
        accented = k + 1 in node["accent"]
        if node["callout"]:
            (size, weight), color = (G.node.detail.size, G.callout.weight), strong_ink if accented else t.ink
        elif k < node["title_lines"]:
            (size, weight), color = G.node.title, strong_ink if accented else t.ink
        elif accented:
            (size, weight), color = G.node.accent, strong_ink
        else:
            (size, weight), color = G.node.detail, t.mute
        if left:
            c.check(node["id"], s, size, True, box.w - G.node.left_inset - G.node.left_tail)
            c.parts.append(
                f'<text x="{box.x + G.node.left_inset:.1f}" y="{offset + ly:.1f}" font-size="{size}" '
                f'font-weight="{weight}" fill="{color}">{escape(s)}</text>'
            )
        else:
            c.text(box.cx, offset + ly, s, size, color, weight, node["id"], box.w - BOX.inset)



def draw_group(c: Canvas, group: dict, box: Box) -> None:
    t, title = c.theme, G.group.title
    c.rect(box.x, box.y, box.w, box.h, G.group.radius, t.white, t.tone(group["color"]).line, G.group.stroke,
           BOX.dash if group["dashed"] else None)
    c.text(box.cx, box.y + title.baseline, group["title"], title.size, t.ink, title.weight, group["id"], box.w - BOX.inset)


def draw_open_band(c: Canvas, band: dict, x0: float, x1: float, y: float, height: float) -> None:
    """層內標題版型的層框：沒有左側面板，有層名的層用較深的框線。"""
    fill, _, soft, ink, line = c.theme.tone(band["color"])
    border, stroke = (line, G.header.named_stroke) if band["name"] else (soft, G.header.stroke)
    c.rect(x0, y, x1 - x0, height, FRAME.radius, fill, border, stroke, FRAME.dash if band["dashed"] else None)
    center = band["title_align"] == "center"
    x = (x0 + x1) / 2 if center else x0 + G.header.inset + G.header.text_indent
    for s, size, weight, ly in header_lines(band):
        _text_at(c, x, y + ly, s, size, weight, ink, "header", x1 - x0 - 2 * G.header.inset, "middle" if center else "start")

