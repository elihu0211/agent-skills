"""圖表區塊：每個區塊把規格裡的一段資料畫成一組形狀，回傳實際佔用的高度（英吋）。

區塊的簽章是 `(slide, y, **規格欄位, height=可用高度)`；`BLOCKS` 把規格的區塊名稱對到函式，
`planned_height` 回答「在可用高度下這個區塊實際會畫多高」（Deck 用它配置固定與彈性區塊、單一區塊置中）。
新增一種區塊要同時改這裡（函式、`BLOCKS`、必要時 `planned_height`）、`spec.BLOCK_SCHEMA` 與匯出器 `outline.py`，
並在範本（`template/deck.yml`）加一頁示範；測試會檢查這幾處一致。
區塊內的局部尺寸（卡片內距、圖內間距）留在各函式，跨區塊共用的版面、字級與高度上限在設計參數（`design.yml`）。
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pptx.enum.chart import (
    XL_CHART_TYPE,
    XL_LABEL_POSITION,
    XL_LEGEND_POSITION,
    XL_MARKER_STYLE,
    XL_TICK_LABEL_POSITION,
)
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from .chartdata import StableChartData, stable
from .draw import (
    BLOCK_MARK_D,
    alt_text,
    badge,
    badge_fill,
    card,
    card_stack,
    card_text_height,
    cell_border,
    edge_overlay,
    kind_head,
    kind_line,
    line,
    pill,
    pill_kind,
    rect,
    runs,
    seg,
    split,
    text_box,
)
from .measure import REFLOW, line_height, text_em, wrap_count
from .spec import SpecError, as_lines, badge_items, check_table
from .theme import Theme

_ALIGN = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}

_BADGE_GAP = 0.02  # 徽章與卡片文字之間至少留的空白（英吋）
_PILL_H = 0.22  # 跨在卡片上緣的膠囊徽章高，一半壓進卡片
_DOT_D = 0.25  # 圓形序號徽章直徑
_BOX_AIR = 0.36  # 英吋：流程與卡片方框裡文字上下各留的空白；方框依字數取高度，字少不撐到上限
_BADGE_ROW_GAP = 0.04  # 同一張卡片上並排的圓形徽章之間的間距
_SAME_COLUMN = 0.35  # 兩節點中心的水平差小於此值時，連線走直向
_EDGE_INSET = 0.03  # 直向連線兩端離節點邊緣的距離
_ARROW_ROOM = 0.1  # 「✕」徽章兩側各留給連線與箭頭的長度
_LABEL_MARGIN = 0.05  # 橫向邊標籤兩側與節點邊框的留白
_MIN_COL_GAP = 0.50  # 回收鬆散欄距時的最小保留寬度（英吋）
_ZONE_PAD = 0.10  # 區域容器外擴邊距（英吋）
#: 直向阻斷邊需要的列距：標準大小的「✕」放在連線中點，箭頭仍完整露出
_BLOCKED_ROW_GAP = BLOCK_MARK_D + 2 * (_ARROW_ROOM + _EDGE_INSET)


def _pad_top_below_badge(
    t: Theme, what: str, w: float, h: float, drop: float, pad_x: float, pad_y: float, **text: Any
) -> float | None:
    """卡片上緣疊著徽章、徽章伸進卡片 `drop` 英吋時，文字框該用的上邊界（英吋）；不必調整回傳 None。

    垂直置中的文字離上緣原本是（卡高 − 文字高）／2：夠遠就維持原樣；不夠就把整塊文字推到剛好離開徽章。
    推了仍放不下就停在建置時，讓作者少放一行或加高，不把標題交給徽章蓋住。`text` 是 `card_text_height` 的文字參數。
    """
    need = card_text_height(t, w, pad_x=pad_x, **text)
    clear = drop + _BADGE_GAP
    if need + clear + pad_y > h:
        raise SpecError(
            f"{what}放不下徽章：文字約 {need:.2f} 吋，徽章占掉卡片上緣 {clear:.2f} 吋，只剩 {h - clear - pad_y:.2f} 吋。"
            "少放一行（如拿掉英文名稱 en）或縮短說明。"
        )
    gap = (h - need) / 2
    return None if gap >= clear else pad_y + 2 * (clear - gap)


_BANNER_H = 0.68  # 只有一行主張的橫幅高度
_BANNER_FONTS = (16.5, 13.5)


def banner_box_h(
    t: Theme, title: str, body: str | Sequence[str] | None, tfs: float = _BANNER_FONTS[0], bfs: float = _BANNER_FONTS[1]
) -> float:
    """橫幅依內容取高度：一行主張是 `_BANNER_H`，有內文就加上內文多出的高度。"""
    if not body:
        return _BANNER_H
    w = t.layout.width
    return _BANNER_H + card_text_height(t, w, title, body, tfs, bfs) - card_text_height(t, w, title, None, tfs, bfs)


def banner(
    t: Theme,
    slide: Any,
    y: float,
    kind: str,
    title: str,
    body: str | Sequence[str] | None = None,
    height: float = _BANNER_H,
    tfs: float = _BANNER_FONTS[0],
    bfs: float = _BANNER_FONTS[1],
    valign: MSO_ANCHOR = MSO_ANCHOR.MIDDLE,
) -> float:
    box_h = min(banner_box_h(t, title, body, tfs, bfs), height) if height else banner_box_h(t, title, body, tfs, bfs)
    card(t, slide, t.layout.left, y, t.layout.width, box_h, kind, title, body, tfs=tfs, bfs=bfs, valign=valign)
    return box_h


def _content_box_h(t: Theme, items: Sequence[dict[str, Any]], w: float, tfs: float, bfs: float, **text: Any) -> float:
    """一排等寬方框依字最多的那格取高度：文字高加上下留白。`text` 是 `card_text_height` 的其餘參數。"""
    bullet = text.pop("bullet", False)
    need = max(
        card_text_height(
            t, w, title=it["title"], body=it.get("body"), tfs=tfs, bfs=bfs, bullet=it.get("bullet", bullet), **text
        )
        for it in items
    )
    return need + 2 * _BOX_AIR


def _cards_fonts(n: int, small: bool) -> tuple[float, float]:
    if small:
        return (15.5, 12.5) if n <= 3 else (14.0, 11.5)
    return (18.5, 14.5) if n <= 3 else (15.5, 12.5)


def cards_box_h(t: Theme, items: Sequence[dict[str, Any]], bullet: bool = True) -> float:
    """`cards` 方框的高度：依內容，最高到 `card-max-h`。"""
    n = len(items)
    tfs, bfs = _cards_fonts(n, small=False)
    cw = split(t.layout.left, t.layout.width, n, 0.24)[0][1]
    return min(t.limits.card_max_h, _content_box_h(t, items, cw, tfs, bfs, bullet=bullet))


def _flow_layout(n: int, edge_labels: Sequence[str] | None) -> tuple[float, float, float]:
    """flow 的方框間距與標題、內文字級：依步驟數與有無邊標籤。"""
    gap = (0.68 if n <= 4 else 0.42) if edge_labels else 0.28
    tfs = 16.0 if n <= 4 else (14.5 if n == 5 else 13.5)
    bfs = 12.5 if n <= 4 else (11.5 if n == 5 else 11.0)
    return gap, tfs, bfs


def flow_box_h(t: Theme, items: Sequence[dict[str, Any]], edge_labels: Sequence[str] | None = None) -> float:
    """`flow` 方框的高度：依內容，最高到 `flow-max-h`。"""
    n = len(items)
    gap, tfs, bfs = _flow_layout(n, edge_labels)
    cw = split(t.layout.left, t.layout.width, n, gap)[0][1]
    return min(t.limits.flow_max_h, _content_box_h(t, items, cw, tfs, bfs, pad_x=0.10))


def cards(
    t: Theme,
    slide: Any,
    y: float,
    items: Sequence[dict[str, Any]],
    height: float = 3.80,
    bullet: bool = True,
) -> float:
    n = len(items)
    need = cards_box_h(t, items, bullet)  # 依內容取高度；配到的高度比內容需要的還矮才改小字
    box_h = min(height, need)
    small = box_h < need - 1e-6 and box_h < 2.2
    tfs, bfs = _cards_fonts(n, small)
    for (x, cw), it in zip(split(t.layout.left, t.layout.width, n, 0.24), items, strict=True):
        card(
            t,
            slide,
            x,
            y,
            cw,
            box_h,
            it.get("kind", "gray"),
            it["title"],
            it.get("body"),
            tfs=tfs,
            bfs=bfs,
            bullet=it.get("bullet", bullet),
            valign=MSO_ANCHOR.MIDDLE,
        )
    return box_h


def flow(
    t: Theme,
    slide: Any,
    y: float,
    items: Sequence[dict[str, Any]],
    height: float = 1.80,
    caption: str = "",
    edge_labels: Sequence[str] | None = None,
    numbered: bool = False,
    align: str = "left",
) -> float:
    """水平流程與架構管線圖：支援步驟節點、有向箭頭、邊標籤與編號徽章。"""
    cap_h = t.limits.caption_h if caption else 0.0
    if caption:
        text_box(t, slide, t.layout.left, y, t.layout.width, 0.26, caption, size=13, color=t.gray, bold=True)
    n = len(items)
    gap, tfs, bfs = _flow_layout(n, edge_labels)
    box_h = min(height - cap_h, flow_box_h(t, items, edge_labels))
    by = y + cap_h
    for i, ((x, cw), it) in enumerate(zip(split(t.layout.left, t.layout.width, n, gap), items, strict=True)):
        pad_top = None
        if numbered:  # 序號圓點壓在方塊左上角，往下伸進方塊
            pad_top = _pad_top_below_badge(
                t,
                f"步驟「{it['title']}」",
                cw,
                box_h,
                0.04 + _DOT_D / 2,
                0.10,
                0.08,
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
            align=_ALIGN[align],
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
                d=_DOT_D,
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


def swimlane(
    t: Theme,
    slide: Any,
    y: float,
    lanes: Sequence[dict[str, str]],
    steps: Sequence[dict[str, Any]],
    thesis: Sequence[dict[str, Any]] | None = None,
    height: float = 4.35,
) -> float:
    """跨泳道時序與控制流架構圖：奇偶交錯泳道 + 跨泳道折線箭頭 + 圓形序號徽章 + 下方論證卡片。"""
    nl = len(lanes)
    for k, st in enumerate(steps):
        if not 0 <= st["lane"] < nl:
            raise SpecError(
                f"步驟 {k + 1}「{st['title']}」的 lane={st['lane']} 超出泳道範圍 0–{nl - 1}（共 {nl} 條泳道）"
            )
    thesis_h = 1.12 if thesis else 0.0
    thesis_gap = 0.16 if thesis else 0.0
    lane_area_h = height - thesis_h - thesis_gap
    lh = lane_area_h / nl
    lab_w = 1.75

    # 1. 繪製泳道背景列與左側角色標題
    for i, ln_info in enumerate(lanes):
        ly = y + i * lh
        rect(
            t,
            slide,
            t.layout.left,
            ly,
            t.layout.width,
            lh,
            fill=t.row_alt if i % 2 == 0 else t.white,
            line_color=t.rule,
            weight=t.line_hair,
        )
        line(t, slide, t.layout.left + lab_w, ly, 0, color=t.rule, vertical=True, h=lh)  # 左側分隔線

        name = ln_info["name"]
        sub = ln_info.get("sub", "")
        text_box(
            t,
            slide,
            t.layout.left + 0.12,
            ly + 0.06,
            lab_w - 0.20,
            lh - 0.12,
            [f"**{name}**", sub] if sub else [f"**{name}**"],
            size=13.0,
            color=t.gray,
            anchor=MSO_ANCHOR.MIDDLE,
            space=2,
        )

    # 2. 計算每個步驟方塊的幾何座標
    ns = len(steps)
    gx = t.layout.left + lab_w + 0.12
    gw = t.layout.width - lab_w - 0.20
    pitch = gw / ns
    bw = min(1.72, pitch - 0.16)
    bh = min(0.78, lh - 0.14)

    coords = []
    for k, st in enumerate(steps):
        lane_idx = st["lane"]
        sx = gx + k * pitch + (pitch - bw) / 2
        sy = y + lane_idx * lh + (lh - bh) / 2
        coords.append((sx, sy, lane_idx))

    # 3. 先畫跨泳道折線（水平段無箭頭、垂直段帶箭頭），再畫方塊蓋住端點
    for k in range(ns - 1):
        ax, ay, alane = coords[k]
        bx, by, blane = coords[k + 1]
        ay_mid = ay + bh / 2
        bx_mid = bx + bw / 2
        is_blocked = steps[k + 1].get("edge") == "blocked"
        edge_color = t.alert if is_blocked else (t.green if steps[k + 1].get("edge") == "green" else t.ink)
        is_dash = bool(steps[k + 1].get("dash", False) or is_blocked)
        if alane == blane:
            seg(t, slide, ax + bw + 0.02, ay_mid, bx - 0.03, ay_mid, color=edge_color, dash=is_dash)
        else:
            seg(t, slide, ax + bw, ay_mid, bx_mid, ay_mid, color=edge_color, dash=is_dash, arrow=False)
            y_end = by - 0.03 if blane > alane else by + bh + 0.03
            seg(t, slide, bx_mid, ay_mid, bx_mid, y_end, color=edge_color, dash=is_dash)

    # 4. 繪製步驟方塊與圓形序號徽章
    for k, st in enumerate(steps):
        sx, sy, _ = coords[k]
        kind = st.get("kind", "dark")
        pad_top = _pad_top_below_badge(  # 序號圓點的圓心在方塊左上角，一半伸進方塊
            t,
            f"步驟「{st['title']}」",
            bw,
            bh,
            _DOT_D / 2,
            0.08,
            0.04,
            title=st["title"],
            body=st.get("sub"),
            tfs=13.5,
            bfs=11.0,
        )
        card(
            t,
            slide,
            sx,
            sy,
            bw,
            bh,
            kind,
            st["title"],
            st.get("sub"),
            tfs=13.5,
            bfs=11.0,
            bullet=False,
            valign=MSO_ANCHOR.MIDDLE,
            pad_x=0.08,
            pad_y=0.04,
            pad_top=pad_top,
        )
        is_solid = kind == "solid_dark"
        fill = badge_fill(t, kind)
        badge(
            t,
            slide,
            sx,
            sy,
            str(k + 1),
            fill=fill,
            ink=t.ink if is_solid else t.white,
            line_color=t.ink if is_solid else fill,
            d=_DOT_D,
            fs=t.type.label,
        )

    # 5. 下方論證卡片列
    if thesis:
        ty = y + lane_area_h + thesis_gap
        for (tx, tcw), tc in zip(split(t.layout.left, t.layout.width, len(thesis), 0.20), thesis, strict=True):
            card(
                t,
                slide,
                tx,
                ty,
                tcw,
                thesis_h,
                tc.get("kind", "gray"),
                tc["title"],
                tc.get("body"),
                tfs=13.5,
                bfs=11.5,
                bullet=tc.get("bullet", False),
                valign=MSO_ANCHOR.MIDDLE,
                pad_x=0.10,
                pad_y=0.06,
            )

    return height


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
    ed: dict[str, Any],
    nodes: dict[str, Rect],
    titles: dict[str, str],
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
                cw * nd.get("col_span", 1) - (0.16 if nd.get("inset") else 0.0),
                title=nd["title"],
                body=nd.get("sub"),
                tfs=nd.get("tfs", 14.5 if not has_side else 13.5),
                bfs=nd.get("bfs", 11.8 if not has_side else 11.2),
                bullet=nd.get("bullet", False),
                pad_x=0.10,
                en=nd.get("en"),
            ),
        )
    return need + 2 * _BOX_AIR


def arch_graph(
    t: Theme,
    slide: Any,
    y: float,
    nodes: Sequence[dict[str, Any]],
    edges: Sequence[dict[str, Any]] | None = None,
    zones: Sequence[dict[str, Any]] | None = None,
    col_headers: Sequence[str] | None = None,
    side_thesis: Sequence[dict[str, Any]] | None = None,
    cols: int = 3,
    rows: int = 3,
    height: float = 4.35,
    align: str = "left",
) -> float:
    """分區容器與有向系統拓撲圖：支援背景區域容器、網格節點、有向／阻斷邊標籤與右側結構化論證面板。"""
    has_side = bool(side_thesis)
    side_w = max(t.layout.side_w, _side_need(t, side_thesis or (), bullet=True)) if has_side else 0.0  # 文字需要時加寬
    side_gap = t.layout.side_gap if has_side else 0.0
    graph_w = t.layout.width - side_w - side_gap

    hdr_h = 0.42 if col_headers else 0.0
    placed = {nd["id"]: nd for nd in nodes}
    ends = [(ed, placed.get(ed["from"]), placed.get(ed["to"])) for ed in edges or []]
    # 各欄間隙依實際經過該間隙的標籤與區域邊框決定，再從較鬆間隙回收餘裕，避免單一長標籤擠窄全圖卡片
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
    cw = (graph_w - sum(c_gaps)) / cols
    col_x = [t.layout.left + c * cw + sum(c_gaps[:c]) for c in range(cols)]
    for c_idx, h_text in enumerate(col_headers or []):
        text_box(t, slide, col_x[c_idx], y, cw, 0.28, h_text, size=12.5, color=t.muted, bold=True)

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
            tfs=14.0,
            bfs=11.5,
            valign=MSO_ANCHOR.TOP,
            pad_x=0.12,
            pad_y=0.08,
        )

    # 2. 紀錄所有節點座標並繪製節點
    node_boxes: dict[str, tuple[float, float, float, float]] = {}
    for nd in nodes:
        nx, ny, nw, nh = cell_rect(nd["col"], nd["row"], nd.get("col_span", 1), nd.get("row_span", 1))
        if nd.get("inset"):
            nx += 0.08
            nw -= 0.16
            ny += 0.06
            nh -= 0.12
        node_boxes[nd["id"]] = (nx, ny, nw, nh)
        b_str = str(nd["badge"]) if nd.get("badge") else ""
        b_kind = nd.get("kind", "dark")
        dots = badge_items(nd)
        text = {
            "title": nd["title"],
            "body": nd.get("sub"),
            "tfs": nd.get("tfs", 14.5 if not has_side else 13.5),
            "bfs": nd.get("bfs", 11.8 if not has_side else 11.2),
            "bullet": nd.get("bullet", False),
            "en": nd.get("en"),
        }
        pad_top = None
        if dots:
            pad_top = _pad_top_below_badge(t, f"節點「{nd['title']}」", nw, nh, 0.02 + _DOT_D / 2, 0.10, 0.06, **text)
        elif b_str:
            drop = (0.02 + _DOT_D / 2) if len(b_str) <= 2 else _PILL_H / 2
            pad_top = _pad_top_below_badge(t, f"節點「{nd['title']}」", nw, nh, drop, 0.10, 0.06, **text)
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
            align=_ALIGN[align],
            **text,
        )
        # 多個徽章由左往右排在卡片左上角，各自取 kind 的線色；沒寫 kind 的沿用節點顏色
        for i, (text_i, kind_i) in enumerate(dots):
            k = kind_i or b_kind
            dot = badge(
                t,
                slide,
                nx + 0.02 + i * (_DOT_D + _BADGE_ROW_GAP),
                ny + 0.02,
                text_i,
                fill=badge_fill(t, k),
                ink=t.ink if k == "solid_dark" else t.white,
                d=_DOT_D,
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
                    d=_DOT_D,
                    fs=t.type.label,
                )
            else:
                pw = max(0.62, min(nw - 0.16, 0.16 + 0.11 * sum(1.35 if ord(c) > 127 else 0.72 for c in b_str)))
                pill(t, slide, nx + 0.06, ny - _PILL_H / 2, pw, _PILL_H, b_str, kind=pill_kind(b_kind), fs=9.0)

    # 3. 繪製有向邊與邊標籤
    placed = {nd["id"]: nd for nd in nodes}
    titles = {nd["id"]: str(nd["title"]) for nd in nodes}
    for ed in edges or []:
        for end in ("from", "to"):
            if ed[end] not in node_boxes:
                raise SpecError(
                    f"邊 {ed['from']}→{ed['to']} 的 {end} 不是節點 id：{ed[end]}（節點：{', '.join(node_boxes)}）"
                )
        ax, ay, aw, ah = node_boxes[ed["from"]]
        bx, by, bw, bh = node_boxes[ed["to"]]
        ekind = ed.get("kind", "solid")
        blocked = ekind == "blocked"
        ecolor = t.alert if blocked else (t.green if ekind == "green" else (t.muted if ekind == "dashed" else t.ink))
        edash = ekind in ("dashed", "blocked")
        label = ed.get("label")
        both = ed.get("arrow") == "both"  # 來回兩個方向畫成一條雙向箭頭

        level_y = _span_level(placed[ed["from"]], node_boxes[ed["from"]], placed[ed["to"]], node_boxes[ed["to"]])
        if level_y is not None or abs((ay + ah / 2) - (by + bh / 2)) < 0.25:  # 水平連線
            my = (ay + ah / 2 + by + bh / 2) / 2 if level_y is None else level_y
            lp, rp = _horizontal_zone_pads(placed[ed["from"]], placed[ed["to"]], zones)
            x1, x2 = (ax + aw + 0.03, bx - 0.03) if bx > ax else (ax - 0.03, bx + bw + 0.03)
            gap_left = (ax + aw if bx > ax else bx + bw) + lp
            gap_right = max(ax, bx) - rp
            seg(t, slide, x1, my, x2, my, color=ecolor, dash=edash, start_arrow=both)
            text_at = (gap_left - 0.22, my - (0.34 if blocked else 0.28), (gap_right - gap_left) + 0.44, 0.22)
            edge_overlay(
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
            y1, y2 = (ay + ah + _EDGE_INSET, by - _EDGE_INSET) if by > ay else (ay - _EDGE_INSET, by + bh + _EDGE_INSET)
            seg(t, slide, mx, y1, mx, y2, color=ecolor, dash=edash, start_arrow=both)
            text_at = (mx + (0.16 if blocked else 0.08), min(y1, y2), 1.80, abs(y2 - y1))
            edge_overlay(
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
            y_end = (by - 0.03) if by > ay else (by + bh + 0.03)
            seg(t, slide, x_start, ay_m, bx_m, ay_m, color=ecolor, dash=edash, arrow=False, start_arrow=both)
            seg(t, slide, bx_m, ay_m, bx_m, y_end, color=ecolor, dash=edash)
            text_at = (min(x_start, bx_m), ay_m - 0.25, abs(bx_m - x_start), 0.22)
            edge_overlay(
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

    # 4. 右側結構化論證面板（side_thesis）
    if side_thesis:
        card_stack(t, slide, t.layout.left + graph_w + side_gap, y, side_w, used, side_thesis, bullet=True)

    return used


def _bar_color(t: Theme, kind: str) -> Any:
    """長條色：語義 kind 取線色，dark 用墨色，其餘（含 gray）用次要灰。"""
    if kind in t.tones:
        return t.tones[kind].line
    return t.ink if kind == "dark" else t.muted


def bench_chart(
    t: Theme,
    slide: Any,
    y: float,
    groups: Sequence[dict[str, Any]],
    thesis: Sequence[dict[str, Any]],
    height: float = 4.35,
) -> float:
    """量化實測橫向長條圖（左）＋ 結構化論證面板（右）。"""
    left_w = 6.65
    gap = 0.30
    right_w = t.layout.width - left_w - gap
    rx = t.layout.left + left_w + gap

    for (gy, gh), grp in zip(split(y, height, len(groups), 0.18), groups, strict=True):
        # 繪製圖表外框容器
        rect(t, slide, t.layout.left, gy, left_w, gh, fill=t.white, line_color=t.rule)

        # 標題與出處副標
        text_box(
            t,
            slide,
            t.layout.left + 0.14,
            gy + 0.08,
            left_w - 0.28,
            0.28,
            grp["title"],
            size=13.5,
            color=t.ink,
            bold=True,
        )
        bars = grp["bars"]
        nb = len(bars)
        avail_h = gh - 0.42
        bh = min(0.30, (avail_h - 0.08 * (nb - 1)) / nb)
        bar_gap = (avail_h - bh * nb) / max(1, nb)

        lab_w = 1.50
        track_w = 2.25
        val_w = left_w - 0.28 - lab_w - track_w - 0.12

        for bi, b in enumerate(bars):
            by = gy + 0.38 + bi * (bh + bar_gap)
            # 左側項目名
            text_box(
                t,
                slide,
                t.layout.left + 0.14,
                by,
                lab_w,
                bh,
                b["label"],
                size=11.5,
                color=t.gray,
                bold=True,
                anchor=MSO_ANCHOR.MIDDLE,
            )
            # 軌道底條與比例實心長條
            tx = t.layout.left + 0.14 + lab_w
            rect(t, slide, tx, by + 0.02, track_w, bh - 0.04, fill=t.gray_fill)
            ratio = max(0.05, min(1.0, float(b["ratio"])))
            b_kind = b.get("kind", "gray")
            rect(t, slide, tx, by + 0.02, track_w * ratio, bh - 0.04, fill=_bar_color(t, b_kind))

            # 右側數值與改善幅度標籤
            text_box(
                t,
                slide,
                tx + track_w + 0.12,
                by,
                val_w,
                bh,
                b["value"],
                size=11.5,
                color=kind_head(t, b_kind),
                bold=True,
                anchor=MSO_ANCHOR.MIDDLE,
            )

    # 右側結構化論證面板
    card_stack(t, slide, rx, y, right_w, height, thesis, bullet=True)

    return height


def timeline_diagram(
    t: Theme,
    slide: Any,
    y: float,
    tracks: Sequence[dict[str, Any]],
    height: float = 4.35,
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
            size=14.5,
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
            pill(t, slide, px, py, pw, tag_h, ph_info["time"], kind=pill_kind(ph_info.get("kind")), fs=11.0)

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
                tfs=13.5,
                bfs=11.5,
                bullet=ph_info.get("bullet", False),
                valign=MSO_ANCHOR.MIDDLE,
                pad_x=0.10,
                pad_y=0.04,
                align=_ALIGN[align],
            )

            # 階段間推進箭頭
            if pi < len(phases) - 1:
                ay = card_y + card_h / 2
                seg(t, slide, px + pw + 0.03, ay, px + pw + p_gap - 0.03, ay)

    return height


def note(t: Theme, slide: Any, y: float, lines: Sequence[str], size: float | None = None, bold: bool = False) -> float:
    """頁底的重點總結列：輔助灰一行，和上方內容只靠留白分開。"""
    size = t.type.note if size is None else size
    tb = slide.shapes.add_textbox(
        Inches(t.layout.left), Inches(y + 0.08), Inches(t.layout.width), Inches(t.layout.note_h - 0.08)
    )
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.line_spacing = 1.15
    runs(t, p, lines[0], size, t.ink if bold else t.gray, bold=bold)  # 驗證保證只有一行
    return t.layout.note_h


def _cell_text(cell: Any) -> str:
    return cell[0] if isinstance(cell, list) else str(cell)


_CELL_PAD_X, _CELL_PAD_Y = 0.10, 0.04  # 儲存格左右、上下內距（英吋）
_CELL_SPACING = 1.15  # 儲存格段落的行距倍數
_HEAD_SIZE = 13.0  # 首列字級
_BIG_ROW = 0.56  # 基準列高達此值用 13.5 pt，否則 12.5 pt
_HEAD_EXTRA = 0.10  # 首列在字高之外多留的上下空白（英吋）：表頭緊湊，高度留給內容列


def _row_need(t: Theme, row: Sequence[Any], widths: Sequence[float], size: float, bold: bool) -> float:
    """一列放得下它最多行的儲存格所需的高度（英吋）：明確換行與（lint 會擋的）自動折行都算進去。"""
    lines = max(
        wrap_count(_cell_text(c), size * (1 + t.lint.bold_extra if bold or isinstance(c, list) else 1.0), w)
        for c, w in zip(row, widths, strict=True)
    )
    return lines * line_height(size, t.type.line_em, _CELL_SPACING) + 2 * _CELL_PAD_Y


def table_rows(
    t: Theme,
    rows: Sequence[Sequence[Any]],
    col_w: Sequence[float],
    height: float,
    highlight: set[int] | None = None,
) -> tuple[float, list[float]]:
    """回傳（內文字級, 每列高度）。

    首列（欄名）緊湊：只留字高加 `_HEAD_EXTRA` 的上下空白，不跟內容列一起被拉高。內容列的基準列高照列數均分
    剩下的高度（至多 t.limits.row_max_h）；放不下內容的列（儲存格有兩三行）撐高到剛好放得下。撐高後總高超過
    `height` 時壓低基準列高，讓整張表仍在 `height` 內；基準列高低於 0.56 吋時內文改用 12.5 pt 重算。
    連每列都只留內容所需還放不下，就照所需高度回傳，由頁面的溢出檢查回報。
    """
    scale = t.layout.width / sum(col_w)
    widths = [w * scale - 2 * _CELL_PAD_X for w in col_w]
    head = _row_need(t, rows[0], widths, _HEAD_SIZE, True) + _HEAD_EXTRA
    body = rows[1:]
    if not body:
        return 13.5, [head]
    avail = height - head
    start = max(0.0, min(t.limits.row_max_h, avail / len(body)))
    for size in (13.5, 12.5):
        need = [_row_need(t, r, widths, size, bool(highlight and i in highlight)) for i, r in enumerate(body, 1)]
        lo, hi = 0.0, start  # 基準列高 b 越小總高越小：二分找放得進剩餘高度的最大 b
        if sum(max(hi, n) for n in need) > avail:
            for _ in range(40):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if sum(max(mid, n) for n in need) <= avail else (lo, mid)
            base = lo
        else:
            base = hi
        if base >= _BIG_ROW or size == 12.5:
            return size, [head, *(max(base, n) for n in need)]
    raise AssertionError("unreachable")


def table(
    t: Theme,
    slide: Any,
    y: float,
    rows: list[list[str]],
    col_w: list[float],
    height: float = 4.20,
    highlight: set[int] | None = None,
    aligns: Sequence[str] | None = None,
) -> float:
    """現代專業細線表格：首列墨底白字，奇偶行白／淺灰交錯，細框線。

    儲存格可寫字串，或 `(字串, kind)` 做語義高亮（kind：green、red、blue、amber，字色隨語義、粗體）。
    `aligns` 每欄一個 left／center／right；高度上限是頁面配給它的高度。列高見 `table_rows`：
    首列緊湊；內容列單行的等高，有兩三行的撐高到放得下，總高照實際列高加總，所以置中與結論列的位置都算得準。
    每列只留一行字的高度還放不進配到的高度時照所需高度畫，頁面放不下才由溢出檢查報錯。
    """
    check_table(rows, col_w)
    nr, nc = len(rows), len(rows[0])
    size, heights = table_rows(t, rows, col_w, height, highlight)
    scale = t.layout.width / sum(col_w)
    h = sum(heights)
    gs = slide.shapes.add_table(nr, nc, Inches(t.layout.left), Inches(y), Inches(t.layout.width), Inches(h))
    alt_text(gs, "表格：" + "、".join(_cell_text(c) for c in rows[0]))
    tbl = gs.table
    tbl_pr = gs._element.graphic.graphicData.tbl.tblPr
    tbl_pr.set("bandRow", "0")
    tbl_pr.set("firstRow", "0")
    for j, w in enumerate(col_w):
        tbl.columns[j].width = Inches(w * scale)
    for i in range(nr):
        tbl.rows[i].height = Inches(heights[i])
        for j in range(nc):
            c = tbl.cell(i, j)
            c.margin_left = c.margin_right = Inches(_CELL_PAD_X)
            c.margin_top = c.margin_bottom = Inches(_CELL_PAD_Y)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf = c.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.alignment = _ALIGN[aligns[j]] if aligns else PP_ALIGN.LEFT
            p.line_spacing = _CELL_SPACING
            head = i == 0
            hl = bool(highlight and i in highlight)
            text, tone = rows[i][j] if isinstance(rows[i][j], list) else (rows[i][j], None)
            text_color = t.white if head else kind_head(t, tone)
            runs(
                t,
                p,
                text,
                _HEAD_SIZE if head else size,
                text_color,
                bold=head or hl or tone is not None,
                keep=tone is not None,
            )
            c.fill.solid()
            if head:
                c.fill.fore_color.rgb = t.ink
            elif hl:
                c.fill.fore_color.rgb = t.gray_fill
            elif i % 2 == 1:
                c.fill.fore_color.rgb = t.row_alt
            else:
                c.fill.fore_color.rgb = t.white
            cell_border(t, c, color=t.ink if head else t.rule)
    return h


def steps(t: Theme, slide: Any, y: float, items: Sequence[dict[str, Any]], height: float = 3.40) -> float:
    """序號步驟列：頂部細線、大號序號綠字、下方說明。"""
    h = min(height, t.limits.steps_max_h)
    for i, ((x, cw), it) in enumerate(zip(split(t.layout.left, t.layout.width, len(items), 0.25), items, strict=True)):
        line(t, slide, x, y, cw, color=t.accent, weight=t.line_strong)
        text_box(t, slide, x, y + 0.15, cw, 0.70, str(it.get("num", i + 1)), size=38, color=t.accent_text, bold=True)
        text_box(t, slide, x, y + 0.92, cw, 0.45, it["title"], size=18.5, color=t.ink, bold=True)
        if body := as_lines(it.get("body")):
            text_box(t, slide, x, y + 1.50, cw, h - 1.50, body, size=14.0, color=t.gray, space=8)
    return h


def columns(t: Theme, slide: Any, y: float, cols: Sequence[dict[str, Any]], height: float = 3.60) -> float:
    """多欄對比框：頂部細線、大號綠/黑標題、短條列。"""
    n = len(cols)
    h = min(height, t.limits.columns_max_h)
    for (x, cw), col in zip(split(t.layout.left, t.layout.width, n, 0.35), cols, strict=True):
        line(t, slide, x, y, cw, color=kind_line(t, col.get("kind")), weight=2.0)
        text_box(
            t,
            slide,
            x,
            y + 0.16,
            cw,
            0.46,
            col["title"],
            size=18.5 if n >= 3 else 20.0,
            color=kind_head(t, col.get("kind")),
            bold=True,
        )
        text_box(
            t,
            slide,
            x,
            y + 0.72,
            cw,
            h - 0.72,
            as_lines(col.get("items")),
            size=13.8 if n >= 3 else 14.5,
            color=t.ink,
            bullet=True,
            space=8 if n >= 3 else 12,
        )
    return h


def _image_aspect(path: Path) -> float:
    """高／寬。圖片只收路徑，不內嵌進引擎；缺檔就在建置時停下，不留空框。"""
    from PIL import Image

    with Image.open(path) as im:
        w, h = im.size
    return h / w


def _asset(assets: Path, rel: str) -> Path:
    p = (assets / rel).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"簡報圖片不存在：{rel}（相對於 {assets}）")
    return p


_SHOT_CAP = 12.0  # 圖說字級（pt）
_SIDE_PAD = 0.12  # 卡片欄左右內距（英吋），與 card_stack 相同
_SIDE_MIN = 2.0  # 卡片欄最窄（英吋）：字很少時也留得出卡片的樣子


def _side_need(
    t: Theme, side: Sequence[dict[str, Any]], it: dict[str, Any] | None = None, bullet: bool = False
) -> float:
    """卡片欄放得下每一行（卡片標題、說明與大圖圖說）不折行的最小寬度（英吋），照 lint 的估寬與安全係數算。"""
    bold = 1 + t.lint.bold_extra
    widths = []
    for item in side:
        mark = "・" if item.get("bullet", bullet) else ""
        widths.append(text_em(str(item.get("title", ""))) * t.type.panel_title * bold / 72 + 2 * _SIDE_PAD)
        widths += [
            text_em(mark + line.replace("**", ""))
            * t.type.panel_body
            * ((1 + t.lint.bold_extra) if "**" in line else 1)
            / 72
            + 2 * _SIDE_PAD
            for line in as_lines(item.get("body"))
        ]
    if it is not None:
        widths.append(text_em(str(it.get("title", ""))) * _SHOT_CAP * bold / 72)
        widths += [text_em(line) * _SHOT_CAP / 72 for line in as_lines(it.get("body"))]
    return max(_SIDE_MIN, max(widths, default=0.0) / t.lint.safety + 0.05)


def _shot_label(it: dict[str, Any]) -> str:
    return f"**{it['title']}**　{it['body']}" if it.get("body") else f"**{it['title']}**"


def _shot_trim(it: dict[str, Any]) -> tuple[float, float]:
    """`trim: [上, 下]`：依原圖高度的比例裁掉上、下緣（如圖檔自帶的標題與頁尾），只影響投影片、不改圖檔。"""
    trim = it.get("trim")
    if trim is None:
        return 0.0, 0.0
    if len(trim) != 2 or any(not 0 <= float(v) < 1 for v in trim) or float(trim[0]) + float(trim[1]) >= 1:
        raise SpecError(f"shots 的 trim 要寫成 [上, 下] 兩個 0 到 1 之間的比例、相加小於 1，這裡是 {trim}")
    return float(trim[0]), float(trim[1])


def _shot_aspect(path: Path, it: dict[str, Any]) -> tuple[float, float]:
    """（原圖高／寬, 畫出的高／寬）；先依 `trim` 裁上下緣，`crop` 再只取剩下畫面的上緣、使高／寬等於該值。"""
    full = _image_aspect(path)
    top, bottom = _shot_trim(it)
    visible = full * (1.0 - top - bottom)
    return full, (min(visible, float(it["crop"])) if it.get("crop") else visible)


def _shot_picture(
    t: Theme,
    slide: Any,
    path: Path,
    it: dict[str, Any],
    box: tuple[float, float, float, float],
    aspect: float,
    full: float,
) -> None:
    """放一張圖（外加一圈細框）並寫替代文字；依 `trim` 裁上緣，畫出的高／寬小於剩下的畫面時再裁下緣。"""
    x, y, w, h = box
    pic = slide.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(w), Inches(h))
    alt_text(pic, it.get("alt") or "：".join(v for v in (it["title"], it.get("body")) if v))
    top, _ = _shot_trim(it)
    if top or aspect < full:
        pic.crop_top = top
        pic.crop_bottom = 1.0 - top - aspect / full
        pic.height = Inches(h)
    rect(t, slide, x, y, w, h, line_color=t.rule, weight=t.line_hair)


def shots(
    t: Theme,
    slide: Any,
    y: float,
    items: Sequence[dict[str, Any]],
    side: Sequence[dict[str, Any]] | None = None,
    cap_h: float | None = None,
    figure: bool = False,
    height: float = 4.35,
    *,
    assets: Path,
    side_min: float = 0.0,
) -> float:
    """實際畫面截圖列：每張圖外加一圈細框，圖下一行「**標題**　說明」；可在右側放語義卡片。

    items：`{"image": 相對簡報目錄的路徑, "title": 標題, "body": 說明, "crop": 高／寬（選填）, "trim": [上, 下]（選填）}`；
    多張圖等寬並排，依各自長寬比縮放；`crop` 只取畫面上緣、使高／寬等於該值（扁長版面用，不另存裁好的圖）；
    `trim` 依原圖高度比例裁掉上下緣（圖檔自帶的標題、頁尾與投影片標題重複時用），裁掉後圖照樣撐滿可用空間。
    side：右側卡片（`kind`、`title`、`body`），與 arch_graph 的 side_thesis 同形。
    figure：單張大圖撐滿整個區塊高度，見 `_figure`。
    `assets` 是簡報目錄，圖片路徑相對於它（Deck 帶入，規格不寫）。
    `side_min` 是同頁其他區塊的卡片欄寬（Deck 帶入，規格不寫）：疊放的區塊共用最寬的一欄，卡片左緣對齊。
    """
    if figure:
        if len(items) != 1:
            raise SpecError(f"shots 的 figure 只放一張圖，這裡有 {len(items)} 張；多張圖並排拿掉 figure")
        return _figure(t, slide, y, items[0], side, cap_h, height, assets)
    has_side = bool(side)
    side_w = max(_side_need(t, side), side_min) if has_side else 0.0  # 卡片欄取文字所需與同頁最寬者，截圖拿走其餘
    gap_side = t.layout.side_gap if has_side else 0.0
    area_w = t.layout.width - (side_w + gap_side if has_side else 0.0)
    cap = cap_h if cap_h is not None else (0.78 if len(items) >= 3 else 0.56)
    used = 0.0
    for (ix, cw), it in zip(split(t.layout.left, area_w, len(items), 0.24), items, strict=True):
        path = _asset(assets, it["image"])
        full, aspect = _shot_aspect(path, it)
        iw = cw
        ih = iw * aspect
        if ih + cap > height:
            ih = height - cap
            iw = ih / aspect
        _shot_picture(t, slide, path, it, (ix, y, iw, ih), aspect, full)
        text_box(t, slide, ix, y + ih + 0.08, iw, cap - 0.08, _shot_label(it), size=_SHOT_CAP, color=t.gray)
        used = max(used, ih + cap)
    if has_side:
        card_stack(t, slide, t.layout.left + area_w + gap_side, y, side_w, used, side, bullet=False)
    return used


def _figure(
    t: Theme,
    slide: Any,
    y: float,
    it: dict[str, Any],
    side: Sequence[dict[str, Any]] | None,
    cap_h: float | None,
    height: float,
    assets: Path,
) -> float:
    """單張大圖（密集的架構圖、流程圖）：圖撐滿區塊高度，不讓圖下的說明列吃掉高度。

    有 side 時圖靠左，卡片欄接在圖的右緣、吃掉剩下的寬度，圖說（標題一行、說明一行）放在卡片欄底部、與圖底對齊；
    卡片欄寬由卡片與圖說最長一行算出（`_side_need`），大圖拿走其餘。
    沒有 side 時圖水平置中，圖說照常在圖下（`cap_h` 預設 0.56）。
    """
    lay = t.layout
    path = _asset(assets, it["image"])
    full, aspect = _shot_aspect(path, it)
    if side:
        # 卡片欄依字數取最小寬度，大圖拿走其餘；寬圖因此能放大
        need = _side_need(t, side, it)
        iw = min(height / aspect, lay.width - lay.side_gap - need)
        ih = iw * aspect
        _shot_picture(t, slide, path, it, (lay.left, y, iw, ih), aspect, full)
        sx = lay.left + iw + lay.side_gap
        sw = lay.right - sx
        lines = [f"**{it['title']}**", *([it["body"]] if it.get("body") else [])]
        space = 4.0  # 段距（pt），與 text_box 預設相同
        cap = (
            cap_h
            if cap_h is not None
            else (len(lines) * line_height(_SHOT_CAP, t.type.line_em, 1.15) + (len(lines) - 1) * space / 72.0)
        )
        text_box(t, slide, sx, y + ih - cap, sw, cap, lines, size=_SHOT_CAP, color=t.gray, anchor=MSO_ANCHOR.BOTTOM)
        card_stack(t, slide, sx, y, sw, ih - cap - lay.stack_gap, side, bullet=False)
        return ih
    cap = 0.56 if cap_h is None else cap_h
    iw = min((height - cap) / aspect, lay.width)
    ih = iw * aspect
    ix = lay.left + (lay.width - iw) / 2
    _shot_picture(t, slide, path, it, (ix, y, iw, ih), aspect, full)
    text_box(
        t,
        slide,
        ix,
        y + ih + 0.08,
        iw,
        cap - 0.08,
        _shot_label(it),
        size=_SHOT_CAP,
        color=t.gray,
        align=PP_ALIGN.CENTER,
    )
    return ih + cap


def layers(
    t: Theme,
    slide: Any,
    y: float,
    tiers: Sequence[dict[str, Any]],
    left_w: float = 4.6,
    height: float = 4.35,
) -> float:
    """分層金字塔：左側由窄到寬疊放的層（名稱與副名），右側各層的對應說明，以細虛線相連。"""
    n = len(tiers)
    gap = 0.10
    th = min(1.30, (height - gap * (n - 1)) / n)
    rx = t.layout.left + left_w + 0.55
    rw = t.layout.right - rx
    for i, tier in enumerate(tiers):
        ty = y + i * (th + gap)
        frac = 0.50 + 0.50 * (i / max(1, n - 1))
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
            tfs=20.0,
            bfs=12.5,
            valign=MSO_ANCHOR.MIDDLE,
            pad_x=0.12,
            pad_y=0.04,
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
        card(
            t,
            slide,
            rx,
            ty,
            rw,
            th,
            tier.get("detail_kind", "white"),
            tier["title"],
            tier.get("body"),
            tfs=16.0,
            bfs=12.5,
            bullet=tier.get("bullet", False),
            valign=MSO_ANCHOR.MIDDLE,
            pad_x=0.14,
            pad_y=0.06,
        )
    return n * th + (n - 1) * gap


_KPI_TOP = 0.14  # 語義色粗線到大數字
_KPI_LABEL = 0.40  # 標題一行（含與副說明的間距）
_KPI_SUB, _KPI_SUB_GAP = 12.5, 4.0  # 副說明字級與段距（pt）


def _kpi_value_size(t: Theme, n: int) -> float:
    return t.type.kpi_value * (1.0 if n <= 3 else 0.85 if n == 4 else 0.70)


def kpi_box_h(t: Theme, items: Sequence[dict[str, Any]]) -> float:
    """大數字列依內容取高度：粗線、大數字、標題，加上最多行的副說明；文字畫多高就配多高，不設上限截斷。"""
    head = _KPI_TOP + _kpi_value_size(t, len(items)) / 72 * 1.3 + 0.10 + _KPI_LABEL
    subs = max((len(as_lines(it.get("sub"))) for it in items), default=0)
    sub_h = subs * line_height(_KPI_SUB, t.type.line_em, 1.15) + max(0, subs - 1) * _KPI_SUB_GAP / 72
    return head + sub_h + (_BOX_AIR / 2 if subs else 0.0)


def kpi(
    t: Theme,
    slide: Any,
    y: float,
    items: Sequence[dict[str, Any]],
    height: float = 2.0,
) -> float:
    """大數字列：每項頂端一條語義色粗線，下面是大數字、白話標題與一行副說明。

    items：`{"value": 大數字, "label": 標題, "sub": 副說明（選填）, "kind": 語義色（選填，預設墨色）}`。
    項數越多數字越小（4 項縮到 85%、5 項以上縮到 70%），讓一列放得下。
    """
    n = len(items)
    box_h = min(height, kpi_box_h(t, items))
    vsize = _kpi_value_size(t, n)
    for (x, cw), it in zip(split(t.layout.left, t.layout.width, n, 0.30), items, strict=True):
        kind = it.get("kind")
        line(t, slide, x, y, cw, color=kind_line(t, kind), weight=2.0)
        text_box(
            t,
            slide,
            x,
            y + 0.14,
            cw,
            vsize / 72 * 1.3,
            it["value"],
            size=vsize,
            color=kind_head(t, kind),
            bold=True,
            line_spacing=1.0,
        )
        ty = y + 0.14 + vsize / 72 * 1.3 + 0.10
        text_box(t, slide, x, ty, cw, 0.36, it["label"], size=16.0, color=t.ink, bold=True)
        if it.get("sub"):
            text_box(
                t,
                slide,
                x,
                ty + _KPI_LABEL,
                cw,
                max(0.3, box_h - (ty - y) - _KPI_LABEL),
                as_lines(it["sub"]),
                size=_KPI_SUB,
                color=t.gray,
                space=_KPI_SUB_GAP,
            )
    return box_h


_CHART_TYPES = {
    "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "bar": XL_CHART_TYPE.BAR_CLUSTERED,
    "line": XL_CHART_TYPE.LINE_MARKERS,
    "pie": XL_CHART_TYPE.PIE,
}


_CHART_NAMES = {"column": "直條圖", "bar": "橫條圖", "line": "折線圖", "pie": "圓餅圖"}


def _series_color(t: Theme, it: dict[str, Any], k: int) -> Any:
    """系列色：指定語義 kind 取該色，否則依 SERIES_CYCLE 輪替。"""
    return kind_line(t, it["kind"]) if it.get("kind") else t.series_cycle[k % len(t.series_cycle)]


def chart(
    t: Theme,
    slide: Any,
    y: float,
    categories: Sequence[str],
    series: Sequence[dict[str, Any]],
    type: str = "column",
    title: str = "",
    fmt: str = "General",
    legend: bool | None = None,
    labels: bool = True,
    vmin: float | None = None,
    vmax: float | None = None,
    side: Sequence[dict[str, Any]] | None = None,
    height: float = 4.35,
    *,
    side_min: float = 0.0,
    label_min: float = 0.0,
) -> float:
    """原生圖表（可在 PowerPoint 裡編輯資料）：直條（column）、橫條（bar）、折線（line）、圓餅（pie）。

    series：`{"name": 系列名, "values": [數字…], "kind": 語義色（選填，省略則依色票輪替）}`，值的個數須等於類別數；
    圓餅只收一個系列，每個類別依色票輪替上色。`fmt` 是資料標籤與數值軸的數字格式（如 `0.0%`、`#,##0`）；
    `legend` 省略時，多系列或圓餅才顯示。`side` 與 arch_graph 的 side_thesis 同形，放在右側。
    橫條圖的繪圖區位置由引擎算定：左側留類別標籤欄、右側留資料標籤，不交給 PowerPoint 自動排，
    同頁疊放的橫條圖因此長條起點對齊。`side_min`、`label_min` 是同頁其他區塊的卡片欄寬與類別標籤欄寬
    （Deck 帶入，規格不寫），疊放的區塊共用最寬者。
    """
    if type not in _CHART_TYPES:
        raise SpecError(f"chart 的 type 須為 {', '.join(_CHART_TYPES)}：{type!r}")
    for it in series:
        if len(it["values"]) != len(categories):
            raise SpecError(f"系列「{it['name']}」有 {len(it['values'])} 個值，但有 {len(categories)} 個類別")
    if type == "pie" and len(series) != 1:
        raise SpecError(f"圓餅圖只收一個系列，拿到 {len(series)} 個")
    if vmin is not None and vmax is not None and vmin >= vmax:
        raise SpecError(f"vmin（{vmin}）須小於 vmax（{vmax}）")
    box_h = min(height, t.limits.chart_max_h)
    side_w = max(_side_need(t, side), side_min) if side else 0.0  # 卡片欄取文字所需與同頁最寬者，圖表拿走其餘
    area_w = t.layout.width - ((side_w + t.layout.side_gap) if side else 0.0)
    top = y
    if title:
        text_box(t, slide, t.layout.left, y, area_w, 0.28, title, size=13.5, color=t.ink, bold=True)
        top += 0.34
    data = StableChartData()
    data.categories = list(categories)
    for it in series:
        data.add_series(it["name"], [stable(float(v)) for v in it["values"]])
    gf = slide.shapes.add_chart(
        _CHART_TYPES[type], Inches(t.layout.left), Inches(top), Inches(area_w), Inches(box_h - (top - y)), data
    )
    alt_text(
        gf,
        f"{title or '圖表'}（{_CHART_NAMES[type]}）：類別 {'、'.join(categories)}；系列 {'、'.join(i['name'] for i in series)}",
    )
    ch = gf.chart
    ch.font.size = Pt(12)  # 字型繼承主題
    ch.font.color.rgb = t.gray
    ch.has_title = False
    ch.has_legend = (len(series) > 1 or type == "pie") if legend is None else legend
    if ch.has_legend:
        ch.legend.position = XL_LEGEND_POSITION.BOTTOM
        ch.legend.include_in_layout = False
        ch.legend.font.size = Pt(12)
    plot = ch.plots[0]
    if type != "pie":
        va, ca = ch.value_axis, ch.category_axis
        va.has_major_gridlines = True
        va.major_gridlines.format.line.color.rgb = t.rule
        va.major_gridlines.format.line.width = Pt(t.line_hair)
        va.format.line.fill.background()
        va.tick_labels.font.size = Pt(11)
        va.tick_labels.number_format, va.tick_labels.number_format_is_linked = fmt, False
        if vmin is not None:
            va.minimum_scale = vmin
        if vmax is not None:
            va.maximum_scale = vmax
        ca.format.line.color.rgb = t.rule
        ca.tick_labels.font.size = Pt(12)
        ca.has_major_gridlines = False
        ca.tick_label_position = XL_TICK_LABEL_POSITION.LOW
        if type == "bar":
            ca.reverse_order = True
    if type in ("column", "bar"):
        plot.gap_width = 60
        if len(series) > 1:
            plot.overlap = -5
    for k, (it, s) in enumerate(zip(series, plot.series, strict=True)):
        color = _series_color(t, it, k)
        if type == "line":
            s.format.line.color.rgb = color
            s.format.line.width = Pt(2.25)
            s.smooth = False
            s.marker.style = XL_MARKER_STYLE.CIRCLE
            s.marker.size = 7
            s.marker.format.fill.solid()
            s.marker.format.fill.fore_color.rgb = color
            s.marker.format.line.color.rgb = color
        elif type == "pie":
            for i in range(len(categories)):
                pt = s.points[i]
                pt.format.fill.solid()
                pt.format.fill.fore_color.rgb = t.series_cycle[i % len(t.series_cycle)]
                pt.format.line.color.rgb = t.white
        else:
            s.format.fill.solid()
            s.format.fill.fore_color.rgb = color
        if labels:
            dl = s.data_labels
            dl.show_value = True
            dl.number_format, dl.number_format_is_linked = fmt, False
            dl.font.size = Pt(11)
            dl.font.color.rgb = t.ink
            dl.position = {
                "line": XL_LABEL_POSITION.ABOVE,
                "pie": XL_LABEL_POSITION.OUTSIDE_END,
            }.get(type, XL_LABEL_POSITION.OUTSIDE_END)
    if type == "bar":
        label_w = max(bar_label_need(categories), label_min)
        value_w = max((text_em(_value_text(float(v), fmt)) for it in series for v in it["values"]), default=0.0)
        value_w = value_w * _CHART_VALUE_PT / 72 + _CHART_PAD if labels else _CHART_PAD
        frame_h = box_h - (top - y)
        bottom = _CHART_LEGEND_H if ch.has_legend else _CHART_PAD
        _plot_layout(gf, area_w, frame_h, label_w, _CHART_AXIS_H, value_w, bottom)
    if side:
        card_stack(t, slide, t.layout.left + area_w + t.layout.side_gap, y, side_w, box_h, side, bullet=False)
    return box_h


_CHART_LABEL_PT = 12  # 類別標籤字級（pt），與 chart() 設的一致
_CHART_VALUE_PT = 11  # 資料標籤與數值軸字級（pt）
_CHART_PAD = 0.12  # 標籤與繪圖區之間、繪圖區與圖框邊緣的留白（英吋）
_CHART_AXIS_H = 0.3  # 橫條圖上緣的數值軸標籤列高（英吋）
_CHART_LEGEND_H = 0.4  # 圖例列高（英吋）


def bar_label_need(categories: Sequence[str]) -> float:
    """橫條圖左側類別標籤欄的寬度（英吋）：最長一個標籤不折行，照 lint 的估寬（略寬於實際字形）。"""
    return max((text_em(str(c)) for c in categories), default=0.0) * _CHART_LABEL_PT / 72 + _CHART_PAD


def _value_text(v: float, fmt: str) -> str:
    """資料標籤大約會印成的字（估寬用）：看數字格式的小數位、百分比與千分位。"""
    pct = "%" in fmt
    head = fmt.split(";")[0]
    decimals = len(head.split(".")[1].rstrip("%").replace("#", "0")) if "." in head else 0
    value = v * 100 if pct else v
    text = f"{value:,.{decimals}f}" if "," in head else f"{value:.{decimals}f}"
    if fmt == "General":
        text = f"{v:g}"
    return text + ("%" if pct else "")


def _plot_layout(gf: Any, frame_w: float, frame_h: float, left: float, top: float, right: float, bottom: float) -> None:
    """把繪圖區（座標軸標籤之內）釘在圖框裡的固定位置；四邊留白以英吋給，換成圖框的比例寫進 manualLayout。"""
    area = gf.chart._chartSpace.chart.plotArea
    layout = area.find(qn("c:layout"))
    if layout is None:
        layout = OxmlElement("c:layout")
        area.insert(0, layout)
    for child in list(layout):
        layout.remove(child)
    manual = OxmlElement("c:manualLayout")
    layout.append(manual)
    w = max(0.05, 1 - (left + right) / frame_w)
    h = max(0.05, 1 - (top + bottom) / frame_h)
    for tag, val in (
        ("c:layoutTarget", "inner"),
        ("c:xMode", "edge"),
        ("c:yMode", "edge"),
        ("c:x", f"{left / frame_w:.4f}"),
        ("c:y", f"{top / frame_h:.4f}"),
        ("c:w", f"{w:.4f}"),
        ("c:h", f"{h:.4f}"),
    ):
        el = OxmlElement(tag)
        el.set("val", val)
        manual.append(el)


def side_need(t: Theme, kind: str, kw: dict[str, Any]) -> float:
    """區塊自己的右側卡片欄需要多寬（英吋）；沒有卡片欄、或卡片欄另有算法（大圖、架構圖）的區塊回 0。"""
    if kind == "chart" and kw.get("side"):
        return _side_need(t, kw["side"])
    if kind == "shots" and kw.get("side") and not kw.get("figure"):
        return _side_need(t, kw["side"])
    return 0.0


_REF_SIZE = 14.0  # 參考文獻的預設字級（pt）
_REF_HANG = 0.40  # 懸掛縮排（英吋）：續行比首行內縮這麼多
_REF_SPACING = 1.15
_REF_GAP = 7.0  # 書目之間的段距（pt）
_REF_TITLE_GAP = 8.0  # 標題列之後的段距（pt）


def _references_height(t: Theme, items: Sequence[str], title: str | None, size: float) -> float:
    """參考文獻區塊的估算高度：每筆依懸掛縮排折行後的行數加總，加上段距與標題列。"""
    w = t.layout.width
    lh = line_height(size, t.type.line_em, _REF_SPACING)
    lines = sum(wrap_count(it, size, w - _REF_HANG, first_in=w) for it in items)
    h = lines * lh + _REF_GAP / 72.0 * max(0, len(items) - 1)
    if title:
        h += line_height(size, t.type.line_em, _REF_SPACING) + _REF_TITLE_GAP / 72.0
    return h


def references(
    t: Theme,
    slide: Any,
    y: float,
    items: Sequence[str],
    title: str | None = None,
    size: float | None = None,
    height: float = 4.20,
) -> float:
    """參考文獻：每筆書目一段、自動折行、懸掛縮排（首行齊左、續行內縮，APA 第 7 版的格式）。

    書目照原文寫成一整行，不手動斷行：折在哪裡由 PowerPoint 依字寬決定，所以不會留下只有一兩個詞的殘行。
    高度依折行估算（`measure.wrap_count`）；文字框命名為 `measure.REFLOW`，零折行檢查不把它的折行當違規。
    `title` 是一行灰色小標（如「APA 第 7 版，依第一作者字母排序」）；`size` 預設 14 pt。
    """
    size = _REF_SIZE if size is None else size
    entries = as_lines(items)
    if not entries:
        raise SpecError("references 沒有書目")
    est = _references_height(t, entries, title, size)
    tb = slide.shapes.add_textbox(Inches(t.layout.left), Inches(y), Inches(t.layout.width), Inches(max(est, 0.3)))
    tb.name = REFLOW
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    first = True
    if title:
        p = tf.paragraphs[0]
        p.space_after = Pt(_REF_TITLE_GAP)
        p.line_spacing = _REF_SPACING
        runs(t, p, title, size, t.muted, bold=True)
        first = False
    for i, text in enumerate(entries):
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.alignment = PP_ALIGN.LEFT
        p.line_spacing = _REF_SPACING
        p.space_after = Pt(_REF_GAP if i < len(entries) - 1 else 0)
        ppr = p._p.get_or_add_pPr()
        ppr.set("marL", str(Inches(_REF_HANG)))
        ppr.set("indent", str(-Inches(_REF_HANG)))
        runs(t, p, text, size, t.ink)
    return est


BLOCKS = {
    "banner": banner,
    "cards": cards,
    "flow": flow,
    "swimlane": swimlane,
    "arch_graph": arch_graph,
    "bench_chart": bench_chart,
    "timeline_diagram": timeline_diagram,
    "table": table,
    "steps": steps,
    "columns": columns,
    "shots": shots,
    "layers": layers,
    "kpi": kpi,
    "chart": chart,
    "references": references,
    "note": note,
}


def planned_height(t: Theme, kind: str, kw: dict[str, Any], share: float) -> float:
    """區塊在可用高度 share 下實際會畫多高（置中用）。"""
    if kind == "table":  # 列高依內容估算，配到的高度是上限
        if not kw.get("rows") or not kw.get("col_w"):
            return share  # 空表格由 table() 回報
        return sum(table_rows(t, kw["rows"], kw["col_w"], share, set(kw.get("highlight") or ()))[1])
    if kind == "banner":
        return banner_box_h(
            t, kw["title"], kw.get("body"), kw.get("tfs", _BANNER_FONTS[0]), kw.get("bfs", _BANNER_FONTS[1])
        )
    if kind == "flow":
        cap = t.limits.caption_h if kw.get("caption") else 0.0
        return min(share, flow_box_h(t, kw["items"], kw.get("edge_labels")) + cap)
    if kind == "cards":
        return min(share, cards_box_h(t, kw["items"], kw.get("bullet", True)))
    if kind == "steps":
        return min(share, t.limits.steps_max_h)
    if kind == "columns":
        return min(share, t.limits.columns_max_h)
    if kind == "kpi":
        return min(share, kpi_box_h(t, kw["items"]))
    if kind == "chart":
        return min(share, t.limits.chart_max_h)
    if kind == "references":
        return _references_height(t, as_lines(kw["items"]), kw.get("title"), kw.get("size") or _REF_SIZE)
    return share
