"""`arch-graph`：系統拓撲與狀態圖；網格節點、區域容器、有向與阻斷邊、邊標籤、徽章與右側論證欄。

欄距與列距由要放的東西決定（邊標籤、直向阻斷邊的「✕」），節點列高不超過字最多的節點所需；邊的標籤壓到節點、
連線穿過節點都在建置時停下。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Pt

from ..draw import (
    badge,
    badge_fill,
    card,
    card_stack,
    card_text_height,
    edge_style,
    pill,
    pill_kind,
    seg,
    text_box,
)
from ..measure import line_height, text_em
from ..outline import md_table, md_titled
from ..schema import BOOL, INT, NUM, SCALAR, STR, STRS
from ..spec import KINDS, SpecError, as_lines
from ..theme import Theme
from ._base import (
    ALIGN,
    BOX_AIR,
    DOT_D,
    EDGE_INSET,
    NODE_ALIGNS,
    TXT,
    Block,
    Context,
    pad_top_below_badge,
    side_width,
)

_PILL_H = 0.22  # 跨在卡片上緣的膠囊徽章高，一半壓進卡片
_BADGE_ROW_GAP = 0.04  # 同一張卡片上並排的圓形徽章之間的間距

_SAME_COLUMN = 0.35  # 兩節點中心的水平差小於此值時，連線走直向

_ARROW_ROOM = 0.1  # 「✕」徽章兩側各留給連線與箭頭的長度

_LABEL_MARGIN = 0.05  # 橫向邊標籤兩側與節點邊框的留白

_MIN_COL_GAP = 0.50  # 回收鬆散欄距時的最小保留寬度（英吋）

_ZONE_PAD = 0.10  # 區域容器外擴邊距（英吋）

_BLOCK_MARK_D = 0.22  # 阻斷邊「✕」徽章直徑（英吋）


def _edge_overlay(
    t: Theme,
    slide: Any,
    blocked: bool,
    color: RGBColor,
    mark: tuple[float, float],
    label: str | None,
    box: tuple[float, float, float, float],
    **text_kw: Any,
) -> None:
    """連線上的附加物：阻斷邊中點的「✕」徽章，與邊標籤（box 是標籤的 x, y, w, h）。"""
    if blocked:
        fs = t.size("arch-graph", "blocked_mark")
        badge(t, slide, *mark, "✕", fill=t.tones["red"].line, ink=t.white, d=_BLOCK_MARK_D, fs=fs)
    if label:
        text_box(t, slide, *box, label, size=t.type.label, color=color, bold=True, **text_kw)


#: 直向阻斷邊需要的列距：標準大小的「✕」放在連線中點，箭頭仍完整露出
_BLOCKED_ROW_GAP = _BLOCK_MARK_D + 2 * (_ARROW_ROOM + EDGE_INSET)

_OVERLAP_TOL = 0.01  # 邊界相貼不算重疊（英吋）

Rect = tuple[float, float, float, float]  # x, y, 寬, 高


def _intersects(a: Rect, b: Rect) -> bool:
    return (
        a[0] < b[0] + b[2] - _OVERLAP_TOL
        and b[0] < a[0] + a[2] - _OVERLAP_TOL
        and a[1] < b[1] + b[3] - _OVERLAP_TOL
        and b[1] < a[1] + a[3] - _OVERLAP_TOL
    )


def _label_rect(t: Theme, label: str, box: Rect, *, centered: bool, middle: bool) -> Rect:
    """邊標籤實際佔的字框：標籤框比字寬、可以伸到節點上方，重不重疊要看字。"""
    width = text_em(label) * t.type.label * (1 + t.lint.bold_extra) / 72
    height = line_height(t.type.label, t.type.line_em, 1.15)
    x, y, w, h = box
    return (x + (w - width) / 2 if centered else x, y + (h - height) / 2 if middle else y, width, height)


def _span_level(
    a: dict[str, Any],
    a_box: tuple[float, float, float, float],
    b: dict[str, Any],
    b_box: tuple[float, float, float, float],
) -> float | None:
    """跨列節點與左右鄰居的水平連線高度：取列數少的那一端的中心；不適用時回 `None`。

    跨列節點的中心落在列與列之間，照中心高度判斷會把左右鄰居畫成折線、穿過其他節點。
    """
    a_rows, b_rows = a.get("row_span", 1), b.get("row_span", 1)
    if a_rows == b_rows:
        return None
    ax, _, aw, _ = a_box
    bx, _, bw, _ = b_box
    if not (bx >= ax + aw or ax >= bx + bw):  # 欄位重疊的不是左右鄰居
        return None
    short, tall = (a_box, b_box) if a_rows < b_rows else (b_box, a_box)
    level = short[1] + short[3] / 2
    return level if tall[1] <= level <= tall[1] + tall[3] else None


def _is_adjacent_horizontal(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """兩節點是否為相鄰欄且以水平線相連（含跨列節點）。"""
    r_lo = max(a["row"], b["row"])
    r_hi = min(a["row"] + a.get("row_span", 1), b["row"] + b.get("row_span", 1))
    if r_lo >= r_hi:
        return False
    left_nd, right_nd = (a, b) if a["col"] < b["col"] else (b, a)
    if right_nd["col"] != left_nd["col"] + left_nd.get("col_span", 1):
        return False
    return a["row"] == b["row"] or a.get("row_span", 1) != b.get("row_span", 1)


def _horizontal_zone_pads(
    a: dict[str, Any],
    b: dict[str, Any],
    zones: Sequence[dict[str, Any]] | None,
) -> tuple[float, float]:
    """水平跨欄邊兩側是否緊鄰區域容器（zone）的外擴邊框：回傳 `(左擴, 右擴)`（英吋）。"""
    r_lo = max(a["row"], b["row"])
    r_hi = min(a["row"] + a.get("row_span", 1), b["row"] + b.get("row_span", 1))
    if r_lo >= r_hi:
        return 0.0, 0.0
    left_nd, right_nd = (a, b) if a["col"] < b["col"] else (b, a)
    left_edge = left_nd["col"] + left_nd.get("col_span", 1) - 1
    right_edge = right_nd["col"]
    if left_edge >= right_edge:
        return 0.0, 0.0
    left_pad = right_pad = 0.0
    for z in zones or []:
        z_r0, z_r1 = z["row"], z["row"] + z.get("row_span", 1)
        if max(z_r0, r_lo) >= min(z_r1, r_hi):
            continue
        z_c0 = z["col"]
        z_c1 = z_c0 + z.get("col_span", 1) - 1
        if z_c1 == left_edge:
            left_pad = _ZONE_PAD
        if z_c0 == right_edge:
            right_pad = _ZONE_PAD
    return left_pad, right_pad


def _check_edge_clear(
    ed: Mapping[str, Any],
    nodes: Mapping[str, Rect],
    titles: Mapping[str, str],
    segments: Sequence[tuple[tuple[float, float], tuple[float, float]]],
    label: Rect | None,
    zones: Sequence[Rect] = (),
) -> None:
    """字不能被擋住：邊的標籤不能壓到任何節點或區域邊框，連線不能穿過兩端以外的節點。"""
    name = f"邊 {ed['from']}→{ed['to']}"
    for node_id, node in nodes.items():
        if label is not None and _intersects(label, node):
            raise SpecError(f"{name} 的標籤「{ed['label']}」會壓到節點「{titles[node_id]}」：縮短標籤或調整節點位置")
        if node_id in (ed["from"], ed["to"]):
            continue
        for (x1, y1), (x2, y2) in segments:
            line = (min(x1, x2), min(y1, y2), max(abs(x2 - x1), 2 * _OVERLAP_TOL), max(abs(y2 - y1), 2 * _OVERLAP_TOL))
            if _intersects(line, node):
                raise SpecError(f"{name} 的連線穿過節點「{titles[node_id]}」：調整節點位置")
    if label is not None:
        lx, ly, lw, lh = label
        for zx, zy, zw, zh in zones:
            if ly >= zy + zh - _OVERLAP_TOL or zy >= ly + lh - _OVERLAP_TOL:
                continue
            for border in (zx, zx + zw):
                if lx < border + _OVERLAP_TOL and lx + lw > border - _OVERLAP_TOL:
                    raise SpecError(f"{name} 的標籤「{ed['label']}」會壓到區域邊框：縮短標籤或調整區域位置")


def _node_row_h(t: Theme, nodes: Sequence[dict[str, Any]], cw: float, has_side: bool) -> float:
    """架構圖一列該有的高度：字最多的單列節點的文字高加上下留白（跨列節點不算，它本來就有多列的高度）。"""
    need = 0.0
    for nd in nodes:
        if nd.get("row_span", 1) > 1:
            continue
        need = max(
            need,
            card_text_height(
                t,
                cw * nd.get("col_span", 1),
                title=nd["title"],
                body=nd.get("sub"),
                tfs=nd.get("tfs", t.size("arch-graph", "title", has_side)),
                bfs=nd.get("bfs", t.size("arch-graph", "body", has_side)),
                pad_x=0.10,
                en=nd.get("en"),
            ),
        )
    return need + 2 * BOX_AIR


def _column_gaps(
    t: Theme,
    placed: Mapping[str, dict[str, Any]],
    edges: Sequence[dict[str, Any]],
    zones: Sequence[dict[str, Any]] | None,
    cols: int,
    has_side: bool,
) -> list[float]:
    """各欄間隙：依實際經過該間隙的邊標籤與區域邊框決定，再從較鬆的間隙回收餘裕，免得單一長標籤擠窄全圖的卡片。"""
    ends = [(ed, placed.get(ed["from"]), placed.get(ed["to"])) for ed in edges]
    base_gap = 0.78 if (not has_side and cols == 3) else 0.68
    need = [0.0] * max(cols - 1, 0)
    for ed, a, b in ends:
        if ed.get("label") and a is not None and b is not None and _is_adjacent_horizontal(a, b):
            left_nd = a if a["col"] < b["col"] else b
            gap_idx = left_nd["col"] + left_nd.get("col_span", 1) - 1
            lp, rp = _horizontal_zone_pads(a, b, zones)
            w_em = text_em(str(ed["label"])) * t.type.label * (1 + t.lint.bold_extra) / 72
            need[gap_idx] = max(need[gap_idx], w_em + 2 * _LABEL_MARGIN + lp + rp)
    c_gaps = [max(base_gap, n) for n in need]
    excess = sum(c_gaps) - base_gap * len(c_gaps)
    if excess > 0:
        for i in range(len(c_gaps)):
            slack = c_gaps[i] - max(_MIN_COL_GAP, need[i])
            if slack > 0:
                take = min(slack, excess)
                c_gaps[i] -= take
                excess -= take
                if excess <= 0:
                    break
    return c_gaps


def _draw_node(t: Theme, slide: Any, nd: Mapping[str, Any], box: Rect, has_side: bool, align: str) -> None:
    """一個節點：卡片、圓形徽章列（`badges`）或單一徽章（`badge`：兩字以內圓形、三字以上膠囊）。"""
    nx, ny, nw, nh = box
    b_str = str(nd["badge"]) if nd.get("badge") else ""
    b_kind = nd.get("kind", "dark")
    dots = badge_items(nd)
    text = {
        "title": nd["title"],
        "body": nd.get("sub"),
        "tfs": nd.get("tfs", t.size("arch-graph", "title", has_side)),
        "bfs": nd.get("bfs", t.size("arch-graph", "body", has_side)),
        "en": nd.get("en"),
    }
    pad_top = None
    if dots:
        pad_top = pad_top_below_badge(t, f"節點「{nd['title']}」", nw, nh, 0.02 + DOT_D / 2, 0.10, 0.06, **text)
    elif b_str:
        drop = (0.02 + DOT_D / 2) if len(b_str) <= 2 else _PILL_H / 2
        pad_top = pad_top_below_badge(t, f"節點「{nd['title']}」", nw, nh, drop, 0.10, 0.06, **text)
    card(
        t,
        slide,
        nx,
        ny,
        nw,
        nh,
        nd.get("kind", "gray"),
        valign=MSO_ANCHOR.MIDDLE,
        pad_x=0.10,
        pad_y=0.06,
        pad_top=pad_top,
        align=ALIGN[align],
        **text,
    )
    # 多個徽章由左往右排在卡片左上角，各自取 kind 的線色；沒寫 kind 的沿用節點顏色
    for i, (text_i, kind_i) in enumerate(dots):
        k = kind_i or b_kind
        dot = badge(
            t,
            slide,
            nx + 0.02 + i * (DOT_D + _BADGE_ROW_GAP),
            ny + 0.02,
            text_i,
            fill=badge_fill(t, k),
            ink=t.ink if k == "solid_dark" else t.white,
            d=DOT_D,
            fs=t.type.label,
        )
        # 白色外圈把徽章和卡片隔開：同色的徽章壓在同色卡片或框線上也看得出圓形
        dot.line.color.rgb = t.white
        dot.line.width = Pt(t.line_strong)
    if b_str:
        if len(b_str) <= 2:
            badge(
                t,
                slide,
                nx + 0.02,
                ny + 0.02,
                b_str,
                fill=badge_fill(t, b_kind),
                ink=t.ink if b_kind == "solid_dark" else t.white,
                d=DOT_D,
                fs=t.type.label,
            )
        else:
            pw = max(0.62, min(nw - 0.16, 0.16 + 0.11 * sum(1.35 if ord(c) > 127 else 0.72 for c in b_str)))
            pill(
                t,
                slide,
                nx + 0.06,
                ny - _PILL_H / 2,
                pw,
                _PILL_H,
                b_str,
                kind=pill_kind(b_kind),
                fs=t.size("arch-graph", "pill"),
            )


def _draw_edge(
    t: Theme,
    slide: Any,
    ed: Mapping[str, Any],
    placed: Mapping[str, dict[str, Any]],
    node_boxes: Mapping[str, Rect],
    titles: Mapping[str, str],
    zones: Sequence[dict[str, Any]] | None,
    zone_boxes: Sequence[Rect],
) -> None:
    """一條邊：水平、垂直或 L 型直角連線，加阻斷的「✕」與邊標籤；字被擋住就停在建置時（`_check_edge_clear`）。"""
    ax, ay, aw, ah = node_boxes[ed["from"]]
    bx, by, bw, bh = node_boxes[ed["to"]]
    blocked = ed.get("kind") == "blocked"
    ecolor, edash = edge_style(t, ed.get("kind"))
    label = ed.get("label")
    both = ed.get("arrow") == "both"  # 來回兩個方向畫成一條雙向箭頭

    level_y = _span_level(placed[ed["from"]], node_boxes[ed["from"]], placed[ed["to"]], node_boxes[ed["to"]])
    if level_y is not None or abs((ay + ah / 2) - (by + bh / 2)) < 0.25:  # 水平連線
        my = (ay + ah / 2 + by + bh / 2) / 2 if level_y is None else level_y
        lp, rp = _horizontal_zone_pads(placed[ed["from"]], placed[ed["to"]], zones)
        x1, x2 = (ax + aw + EDGE_INSET, bx - EDGE_INSET) if bx > ax else (ax - EDGE_INSET, bx + bw + EDGE_INSET)
        gap_left = (ax + aw if bx > ax else bx + bw) + lp
        gap_right = max(ax, bx) - rp
        seg(t, slide, x1, my, x2, my, color=ecolor, dash=edash, start_arrow=both)
        text_at = (gap_left - 0.22, my - (0.34 if blocked else 0.28), (gap_right - gap_left) + 0.44, 0.22)
        _edge_overlay(
            t,
            slide,
            blocked,
            ecolor,
            ((gap_left + gap_right) / 2, my),
            label,
            text_at,
            align=PP_ALIGN.CENTER,
        )
        segments = [((x1, my), (x2, my))]
        text_rect = _label_rect(t, label, text_at, centered=True, middle=False) if label else None
    elif abs((ax + aw / 2) - (bx + bw / 2)) < _SAME_COLUMN:  # 垂直連線
        mx = (ax + aw / 2 + bx + bw / 2) / 2
        y1, y2 = (ay + ah + EDGE_INSET, by - EDGE_INSET) if by > ay else (ay - EDGE_INSET, by + bh + EDGE_INSET)
        seg(t, slide, mx, y1, mx, y2, color=ecolor, dash=edash, start_arrow=both)
        text_at = (mx + (0.16 if blocked else 0.08), min(y1, y2), 1.80, abs(y2 - y1))
        _edge_overlay(
            t,
            slide,
            blocked,
            ecolor,
            (mx, (y1 + y2) / 2),
            label,
            text_at,
            anchor=MSO_ANCHOR.MIDDLE,
        )
        segments = [((mx, y1), (mx, y2))]
        text_rect = _label_rect(t, label, text_at, centered=False, middle=True) if label else None
    else:  # L 型正交連線：由起點右側／左側水平連至終點中線，再垂直進入終點
        ay_m = ay + ah / 2
        bx_m = bx + bw / 2
        x_start = (ax + aw + 0.02) if bx_m > ax + aw / 2 else (ax - 0.02)
        y_end = (by - EDGE_INSET) if by > ay else (by + bh + EDGE_INSET)
        seg(t, slide, x_start, ay_m, bx_m, ay_m, color=ecolor, dash=edash, arrow=False, start_arrow=both)
        seg(t, slide, bx_m, ay_m, bx_m, y_end, color=ecolor, dash=edash)
        text_at = (min(x_start, bx_m), ay_m - 0.25, abs(bx_m - x_start), 0.22)
        _edge_overlay(
            t,
            slide,
            blocked,
            ecolor,
            (bx_m, (ay_m + y_end) / 2),
            label,
            text_at,
            align=PP_ALIGN.CENTER,
        )
        segments = [((x_start, ay_m), (bx_m, ay_m)), ((bx_m, ay_m), (bx_m, y_end))]
        text_rect = _label_rect(t, label, text_at, centered=True, middle=False) if label else None
    _check_edge_clear(ed, node_boxes, titles, segments, text_rect, zone_boxes)


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    nodes: Sequence[dict[str, Any]],
    edges: Sequence[dict[str, Any]] | None = None,
    zones: Sequence[dict[str, Any]] | None = None,
    col_headers: Sequence[str] | None = None,
    side_thesis: Sequence[dict[str, Any]] | None = None,
    cols: int = 3,
    rows: int = 3,
    align: str = "left",
) -> float:
    """分區容器與有向系統拓撲圖：支援背景區域容器、網格節點、有向／阻斷邊標籤與右側結構化論證面板。"""
    has_side = bool(side_thesis)
    side_w = max(t.layout.side_w, side_width(t, side_thesis or (), bullet=True)) if has_side else 0.0  # 文字需要時加寬
    side_gap = t.layout.side_gap if has_side else 0.0
    graph_w = t.layout.width - side_w - side_gap

    hdr_h = 0.42 if col_headers else 0.0
    placed = {nd["id"]: nd for nd in nodes}
    c_gaps = _column_gaps(t, placed, edges or (), zones, cols, has_side)
    cw = (graph_w - sum(c_gaps)) / cols
    col_x = [t.layout.left + c * cw + sum(c_gaps[:c]) for c in range(cols)]
    for c_idx, h_text in enumerate(col_headers or []):
        text_box(
            t, slide, col_x[c_idx], y, cw, 0.28, h_text, size=t.size("arch-graph", "header"), color=t.muted, bold=True
        )

    gy = y + hdr_h
    gh = height - hdr_h

    def col_span_w(c: int, cs: int) -> float:
        return cs * cw + sum(c_gaps[c : c + cs - 1])

    def center_x(nd: dict[str, Any]) -> float:
        c = nd["col"]
        return col_x[c] + col_span_w(c, nd.get("col_span", 1)) / 2

    def crosses_rows_blocked(ed: dict[str, Any]) -> bool:
        a, b = placed.get(ed["from"]), placed.get(ed["to"])
        if ed.get("kind") != "blocked" or a is None or b is None:
            return False
        return a["row"] != b["row"] and abs(center_x(a) - center_x(b)) < _SAME_COLUMN

    # 列距由版面上要放的東西決定：直向阻斷邊的列間要放得下「✕」與箭頭
    r_gap = 0.34 if rows >= 3 else 0.42
    if any(crosses_rows_blocked(ed) for ed in edges or []):
        r_gap = max(r_gap, _BLOCKED_ROW_GAP)
    rh = (gh - r_gap * (rows - 1)) / rows
    # 節點依字最多的那格取高度（加上下留白與徽章），字少的圖不把節點撐成大方塊；省下的高度交給頁面置中
    rh = min(rh, _node_row_h(t, nodes, cw, has_side))
    used = hdr_h + rows * rh + r_gap * (rows - 1)

    def cell_rect(c: int, r: int, cs: int = 1, rs: int = 1) -> tuple[float, float, float, float]:
        rx = col_x[c]
        ry = gy + r * (rh + r_gap)
        rw = col_span_w(c, cs)
        r_h = rs * rh + (rs - 1) * r_gap
        return rx, ry, rw, r_h

    # 1. 繪製背景區域容器（zones）
    zone_boxes: list[Rect] = []
    for z in zones or []:
        zx, zy, zw, zh = cell_rect(z["col"], z["row"], z.get("col_span", 1), z.get("row_span", 1))
        zx, zy, zw, zh = zx - _ZONE_PAD, zy - _ZONE_PAD, zw + 2 * _ZONE_PAD, zh + 2 * _ZONE_PAD
        zone_boxes.append((zx, zy, zw, zh))
        card(
            t,
            slide,
            zx,
            zy,
            zw,
            zh,
            z.get("kind", "gray"),
            z.get("title", ""),
            z.get("sub"),
            tfs=t.size("arch-graph", "zone_title"),
            bfs=t.size("arch-graph", "zone_body"),
            valign=MSO_ANCHOR.TOP,
            pad_x=0.12,
            pad_y=0.08,
            dash=z.get("dash", False),
            line_color=t.muted if z.get("dash") else None,
        )

    # 2. 紀錄所有節點座標並繪製節點
    node_boxes: dict[str, tuple[float, float, float, float]] = {}
    for nd in nodes:
        nx, ny, nw, nh = cell_rect(nd["col"], nd["row"], nd.get("col_span", 1), nd.get("row_span", 1))
        node_boxes[nd["id"]] = (nx, ny, nw, nh)
        _draw_node(t, slide, nd, node_boxes[nd["id"]], has_side, align)

    # 3. 繪製有向邊與邊標籤
    titles = {nd["id"]: str(nd["title"]) for nd in nodes}
    for ed in edges or []:
        for end in ("from", "to"):
            if ed[end] not in node_boxes:
                raise SpecError(
                    f"邊 {ed['from']}→{ed['to']} 的 {end} 不是節點 id：{ed[end]}（節點：{', '.join(node_boxes)}）"
                )
        _draw_edge(t, slide, ed, placed, node_boxes, titles, zones, zone_boxes)

    # 4. 右側結構化論證面板（side_thesis）
    if side_thesis:
        card_stack(t, slide, t.layout.left + graph_w + side_gap, y, side_w, used, side_thesis, bullet=True)

    return used


#: `badges` 每個圓形徽章最多放的字數：圓徑只容得下一、兩個字
BADGE_DOT_CHARS = 2


def badge_items(node: Mapping[str, Any]) -> list[tuple[str, str | None]]:
    """節點 `badges` 的每個徽章 →（文字, kind）；只寫文字的 kind 為 None，沿用節點的顏色。"""
    return [(str(b[0]), b[1]) if isinstance(b, list) else (str(b), None) for b in node.get("badges") or ()]


def _check(where: str, kw: Mapping[str, Any]) -> None:
    """`badge` 與 `badges` 擇一；`badges` 每項是一兩個字的文字或 [文字, kind]。"""
    for i, nd in enumerate(kw["nodes"]):
        if "badges" not in nd:
            continue
        at = f"{where}的 nodes[{i + 1}]"
        seq = nd["badges"]
        if "badge" in nd:
            raise SpecError(f"{at}：badge 與 badges 擇一，一個徽章寫 badge、多個寫 badges")
        if not isinstance(seq, list) or not seq:
            raise SpecError(f"{at}：badges 須為非空清單，每項是文字或 [文字, kind]：{seq!r}")
        for j, b in enumerate(seq):
            if isinstance(b, list) and (len(b) != 2 or b[1] not in KINDS):
                raise SpecError(
                    f"{at}：badges 第 {j + 1} 項的 [文字, kind] 不合法：{b!r}（kind 可用：{', '.join(KINDS)}）"
                )
            text = b[0] if isinstance(b, list) else b
            if not isinstance(text, (str, int)) or isinstance(text, bool) or not str(text):
                raise SpecError(f"{at}：badges 第 {j + 1} 項須為文字或 [文字, kind]：{b!r}")
            if len(str(text)) > BADGE_DOT_CHARS:
                raise SpecError(
                    f"{at}：badges 第 {j + 1} 項「{text}」超過 {BADGE_DOT_CHARS} 個字，圓形徽章放不下；"
                    "改用一兩個字的代號，在圖例或備註說明"
                )


def _outline(kw: Mapping[str, Any]) -> str:
    names = {n["id"]: n["title"] for n in kw["nodes"]}
    out = [md_table([["節點", "說明"], *([n["title"], "；".join(as_lines(n.get("sub")))] for n in kw["nodes"])])]
    if kw.get("edges"):
        out.append(
            "\n".join(
                f"- {names.get(e['from'], e['from'])} → {names.get(e['to'], e['to'])}"
                + (f"（{e['label']}）" if e.get("label") else "")
                for e in kw["edges"]
            )
        )
    if kw.get("side_thesis"):
        out.append(md_titled(kw["side_thesis"]))
    return "\n\n".join(out)


#: 邊的種類：一般、確定、候選、攔截（帶 ✕）
EDGE_KINDS = ("forward", "green", "dashed", "blocked")
#: 連線的箭頭：只在終點（預設）或兩端
EDGE_ARROWS = ("forward", "both")

_BADGE = {"type": "array", "prefixItems": [{"oneOf": [STR, INT]}, {"enum": list(KINDS)}], "items": False, "minItems": 2}

BLOCK = Block(
    name="arch_graph",
    fields={
        "req": ("nodes",),
        "opt": ("edges", "zones", "col_headers", "side_thesis", "cols", "rows", "align"),
        "enums": {"align": NODE_ALIGNS},
        "lists": {
            "nodes": {
                "req": ("id", "col", "row", "title"),
                "opt": ("kind", "sub", "en", "col_span", "row_span", "badge", "badges", "tfs", "bfs"),
                "kinds": ("kind",),
            },
            "edges": {
                "req": ("from", "to"),
                "opt": ("kind", "label", "arrow"),
                "enums": {"kind": EDGE_KINDS, "arrow": EDGE_ARROWS},
            },
            "zones": {
                "req": ("col", "row"),
                "opt": ("col_span", "row_span", "kind", "title", "sub", "dash"),
                "kinds": ("kind",),
            },
            "side_thesis": TXT,
        },
    },
    types={
        **dict.fromkeys(("cols", "rows", "col", "row", "col_span", "row_span"), INT),
        **dict.fromkeys(("id", "en", "from", "to", "label"), STR),
        **dict.fromkeys(("tfs", "bfs"), NUM),
        "dash": BOOL,
        "col_headers": STRS,
        "badge": SCALAR,
        "badges": {"type": "array", "minItems": 1, "items": {"oneOf": [STR, INT, _BADGE]}},
    },
    draw=draw,
    outline=_outline,
    check=_check,
    exhibit=True,
)
