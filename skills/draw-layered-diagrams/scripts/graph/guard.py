"""版面守門：任何一條不過就不出圖。門檻與判斷式只寫在這裡；layout 找位置時呼叫同一組判斷式（標籤另加 slack
多留的空氣），守門與自動版面才不會各說各話。數字改了，../../references/spec.md〈版面守門〉要一起改。"""

from __future__ import annotations

from base import Issue

from .geometry import (
    Box,
    arrow_tips,
    head_box,
    overlap_length,
    same_port,
    seg_len,
    segments,
)
from .style import WEIGHTS

NODE_GAP = 8         # 節點之間至少隔這麼遠
END_INSET = 2        # 線接到自己兩端的節點：進到框內超過這麼多才算穿過
NODE_CLEAR = 5       # 線經過別的節點：離框線不到這麼遠就算貼到
PANEL_AIR = 4        # 連線與標籤離左側層名面板至少這麼遠
ARROW_RUN = 5        # 箭頭後面至少露出這麼長的線身
OVERLAP_MAX = 6      # 兩條線共線重疊超過這個長度就算疊在一起
FRAME_GAP = 4        # 標籤和層框邊線至少隔這麼遠：壓在邊線上就分不出屬於哪一層
LABEL_NODE_GAP = 3   # 標籤離節點
LABEL_LABEL_GAP = 4  # 標籤離別的標籤
LABEL_HEAD_GAP = 2   # 標籤離箭頭
LABEL_LINE_GAP = 2   # 標籤離不相干的線

# 引擎已沿線試過每個位置、也加大過留白與間距，標籤仍放不下就只剩改結構
LABEL_FIX = "引擎找不到乾淨的位置：拉開兩端節點（at）、換接點（@），或把標籤拆成多行、縮短"


def edge_hits_box(p, q, box: Box, own_end: bool) -> bool:
    """這一段線穿過或貼到方框；own_end 是線自己接的節點，只看有沒有真的穿進去。"""
    return box.crossed_by(p, q, -END_INSET if own_end else NODE_CLEAR)


def in_panel(p, q, panel_right: float) -> bool:
    return min(p[0], q[0]) < panel_right + PANEL_AIR


def arrow_too_short(edge: dict, points) -> bool:
    _, head, _ = WEIGHTS[edge["weight"]]
    return any(seg_len(p, q) < head + ARROW_RUN for p, q in arrow_tips(edge, points))


def stacked(p, q, r, s) -> bool:
    """兩段線疊在一起。"""
    return overlap_length(p, q, r, s) > OVERLAP_MAX


def inside(pill: Box, panel_right: float, area: Box, slack: float = 0) -> bool:
    """標籤整個在層帶區域內、離層名面板夠遠。"""
    return (
        pill.x >= panel_right + slack + PANEL_AIR and pill.x + pill.w <= area.w and pill.y >= area.y
        and pill.y + pill.h <= area.y + area.h
    )


def clear_of_frame(pill: Box, frame: Box, slack: float = 0) -> bool:
    """整個在層框內或整個在層框外，兩者都離邊線至少 FRAME_GAP。"""
    gap = FRAME_GAP + slack
    within = (
        pill.x >= frame.x + gap
        and pill.x + pill.w <= frame.x + frame.w - gap
        and pill.y >= frame.y + gap
        and pill.y + pill.h <= frame.y + frame.h - gap
    )
    return within or not pill.hits(frame, gap)


def pill_hits_node(pill: Box, box: Box, slack: float = 0) -> bool:
    return pill.hits(box, LABEL_NODE_GAP + slack)


def pill_hits_pill(pill: Box, other: Box, slack: float = 0) -> bool:
    return pill.hits(other, LABEL_LABEL_GAP + slack)


def pill_hits_head(pill: Box, head: Box, slack: float = 0) -> bool:
    return pill.hits(head, LABEL_HEAD_GAP + slack)


def pill_on_line(pill: Box, p, q, slack: float = 0) -> bool:
    return pill.crossed_by(p, q, LABEL_LINE_GAP + slack)


def lint(m: dict, lay, paths: list, pills: list) -> list[Issue]:
    """lay 是排好的版面：boxes 是要避開的方框，members 是「群組 id → 成員 id」（群組和自己的成員不算重疊），
    area 是層帶區域（連線與標籤不能跑出去），band_frames 是由上而下的層框。"""
    boxes, members, panel_right, area = lay.boxes, lay.members, lay.panel_right, lay.area
    issues: list[Issue] = []
    names = list(boxes)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            if b not in members.get(a, ()) and a not in members.get(b, ()) and boxes[a].hits(boxes[b], NODE_GAP):
                issues.append(Issue("layout", a, f"節點和 {b} 重疊或間距不到 {NODE_GAP}px：調整 at"))
    for edge, points in zip(m["edges"], paths, strict=True):
        where, ends = edge["where"], (edge["from"][0], edge["to"][0])
        for p, q in segments(points):
            for name, box in boxes.items():
                # 連到群組成員的線本來就要穿過群組外框
                if name not in ends and set(ends) & set(members.get(name, ())):
                    continue
                if edge_hits_box(p, q, box, name in ends):
                    issues.append(Issue("layout", where, f"連線穿過或貼到節點 {name}：改接別邊、調 @，或移動節點"))
            if in_panel(p, q, panel_right):
                issues.append(Issue("layout", where, "連線進到左側層名面板"))
            if min(p[1], q[1]) < area.y or max(p[1], q[1]) > area.y + area.h:
                issues.append(Issue("layout", where, "連線跑出層帶區域（會壓到標題或結論）：移動節點或換接點"))
        if arrow_too_short(edge, points):
            issues.append(Issue("layout", where, "箭頭前的線段太短：拉開兩端節點（at）"))
    for i, (ea, pa) in enumerate(zip(m["edges"], paths, strict=True)):
        for eb, pb in list(zip(m["edges"], paths, strict=True))[i + 1 :]:
            twins = {(round(p[0]), round(p[1])) for p in (pa[0], pa[-1])} == {(round(p[0]), round(p[1])) for p in (pb[0], pb[-1])}
            if twins and any(stacked(p, q, r, s) for p, q in segments(pa) for r, s in segments(pb)):
                issues.append(Issue("layout", eb["where"], f"和 {ea['where']} 兩端接在同一點、整條疊成一條線：改用 arrow: both，或用 @ 錯開接點"))
                continue
            if same_port(ea, pa, eb, pb):
                continue
            if any(stacked(p, q, r, s) for p, q in segments(pa) for r, s in segments(pb)):
                issues.append(Issue("layout", eb["where"], f"和 {ea['where']} 有一段疊在一起：錯開 @，或移動節點"))
    labelled = [(i, pill) for i, pill in enumerate(pills) if pill]
    for n, (i, pill) in enumerate(labelled):
        edge = m["edges"][i]
        where, text = edge["where"], "／".join(edge["label"])
        for name, box in boxes.items():
            if pill_hits_node(pill, box):
                issues.append(Issue("layout", where, f"標籤「{text}」壓到節點 {name}：{LABEL_FIX}"))
        if not inside(pill, panel_right, area):
            issues.append(Issue("layout", where, f"標籤「{text}」超出可用範圍"))
        for j, other in labelled[n + 1 :]:
            if pill_hits_pill(pill, other):
                issues.append(Issue("layout", where, f"標籤「{text}」和 {m['edges'][j]['where']} 的標籤重疊"))
        for n_frame, frame in enumerate(lay.band_frames, 1):
            if not clear_of_frame(pill, frame):
                issues.append(Issue("layout", where, f"標籤「{text}」壓到第 {n_frame} 層的層框邊線：{LABEL_FIX}"))
                break
        for j, points in enumerate(paths):
            other = m["edges"][j]
            if any(pill_hits_head(pill, head_box(other, tail, tip)) for tail, tip in arrow_tips(other, points)):
                whose = "自己" if j == i else f" {other['where']} "
                issues.append(Issue("layout", where, f"標籤「{text}」蓋住{whose}的箭頭：{LABEL_FIX}"))
                continue
            if j == i or same_port(m["edges"][i], paths[i], other, points):
                continue
            if any(pill_on_line(pill, p, q) for p, q in segments(points)):
                issues.append(Issue("layout", where, f"標籤「{text}」壓到 {other['where']} 的線"))
    return issues
