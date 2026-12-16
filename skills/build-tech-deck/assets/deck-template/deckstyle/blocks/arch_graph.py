"""`arch-graph`：系統拓撲、狀態圖與流程圖；網格節點、區域容器、有向與阻斷邊、邊標籤、徽章與右側論證欄。

欄距與列距由要放的東西決定（邊標籤、直向阻斷邊的「✕」），節點列高不超過字最多的節點所需；邊的標籤壓到節點、
連線穿過節點都在建置時停下。

流程圖比照 Mermaid flowchart 與 Graphviz：節點寫 `shape: decision` 畫成判斷菱形（Mermaid 的 `{ }`），邊寫
`from-side`／`to-side` 指定從哪一邊出、從哪一邊進（Graphviz 的連接埠 `:n :e :s :w`）。直線或 L 型會穿過其他節點
時，改走欄距與列距的通道繞過去（正交繞線，同 draw.io 的 orthogonal edge 與 ELK 的 ORTHOGONAL），取長度加轉角
最少的一條；都走不通才停在建置時。

圖的語意本來就是形狀時，用外形與寬度說：`shape: arrow-down`／`arrow-up` 是貫穿多列的方向箭頭（IT 向下、OT 向上），
`shape: roof` 是屋頂（TPS 之屋的目標），`pyramid` 列出由上而下的節點，疊成上窄下寬的金字塔。幾個節點寫同一格就左右
並排平分。規格不寫寬度：佈局、外形與線條的數值都在 `design.yml` 的 `diagram` 與 `edges`。

分層架構圖寫 `bands`：一層一條淡底層帶，層名在左欄、節點在右邊的網格。跨層的邊一律上下進出，同一個節點收好幾條邊時
在層與層之間併成一軌；一寬一窄的上下兩個節點（跨欄的中介層接各套系統）各拉一條垂直線，落在窄的那一端的中心。

資料表的 ER 圖與本體、程式的類別圖，節點寫 `fields`：一列一個欄位，引擎畫成「名稱列＋對齊的欄位清單」（`_fields`）。"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Pt

from ..design import EDGE_KINDS
from ..draw import (
    badge,
    badge_fill,
    card,
    card_stack,
    card_text_height,
    edge_label_color,
    edge_style,
    outline,
    pill,
    pill_kind,
    rect,
    seg,
    split,
    stack_need,
    text_box,
)
from ..measure import line_height, text_em
from ..outline import md_table, md_titled
from ..schema import BOOL, INT, NUM, SCALAR, STR, STRS
from ..spec import KINDS, SEMANTIC, SpecError, as_lines
from ..theme import Theme
from . import _fields
from ._base import (
    ALIGN,
    BADGE_GAP,
    BOX_AIR,
    BOX_AIR_MIN,
    DOT_D,
    EDGE_INSET,
    NODE_ALIGNS,
    TXT,
    Block,
    Context,
    pad_top_below_badge,
    side_col,
    side_floor,
)

_PAD_X = 0.10  # 方框文字的左右內距（英吋）
_BADGE_ROW_GAP = 0.04  # 同一張卡片上並排的圓形徽章之間的間距

_SAME_COLUMN = 0.35  # 兩節點中心的水平差小於此值時，連線走直向

_ARROW_ROOM = 0.1  # 「✕」徽章兩側各留給連線與箭頭的長度

_EDGE_MARGIN = 0.1  # 垂直線落在寬節點的邊上時，離左右角至少這麼遠（英吋）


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
        badge(t, slide, *mark, "✕", fill=t.tones["red"].line, ink=t.white, d=t.diagram.blocked_mark_d, fs=fs)
    if label:
        text_box(t, slide, *box, label, size=t.type.label, color=color, bold=True, **text_kw)


def _zone_line(t: Theme, zone: Mapping[str, Any]) -> RGBColor | None:
    """分組框的框線色：虛線框用看得清楚的輔助灰；灰底分組不畫框，框線留給裡面的節點，免得框中有框。"""
    if zone.get("dash"):
        return t.muted
    return t.gray_fill if zone.get("kind", "gray") == "gray" else None


def _row_gap(t: Theme, rows: int, blocked: bool, banded: bool = False) -> float:
    """列距；分層圖多留層帶的上下外擴，有直向阻斷邊時加大到標準大小的「✕」放在連線中點、箭頭仍完整露出。"""
    gap = t.diagram.band_gap if banded else (t.diagram.row_gap if rows >= 3 else t.diagram.row_gap_2)
    return max(gap, t.diagram.blocked_mark_d + 2 * (_ARROW_ROOM + EDGE_INSET)) if blocked else gap


_OVERLAP_TOL = 0.01  # 邊界相貼不算重疊（英吋）

Rect = tuple[float, float, float, float]  # x, y, 寬, 高
Point = tuple[float, float]
Segment = tuple[Point, Point]

#: 節點形狀：方框（預設）、流程圖的判斷菱形、方向箭頭與屋頂
SHAPES = ("box", "decision", "arrow-down", "arrow-up", "roof")
#: 剪影形狀（外形另畫、文字疊在內框）：箭頭只有桿身放字，屋頂兩側斜邊讓出的寬度不放字
SILHOUETTES = ("arrow-down", "arrow-up", "roof")
#: 邊從節點哪一邊出、從哪一邊進（Graphviz 連接埠 n、e、s、w）
SIDES = ("top", "right", "bottom", "left")
_DIRECTION = {"top": (0.0, -1.0), "right": (1.0, 0.0), "bottom": (0.0, 1.0), "left": (-1.0, 0.0)}

#: 菱形裡文字可用的寬占菱形寬的比例；內接矩形的寬高比例相加為 1，文字高因此只能用到菱形高的 1 − 此值
_DIAMOND_TEXT_W = 0.6

_STUB = 0.14  # 繞線離開與進入節點前直走的長度（英吋）：轉角不貼著方框，箭頭看得出方向
_BEND_COST = 0.6  # 每個轉角折算的長度（英吋）：路線長度相近時選轉角少的
_CROSS_COST = 2.0  # 與已畫好的連線交叉一次折算的長度（英吋）：寧可繞遠一點，也少一個交叉（同 Graphviz 的取捨）
_ROUTE_LABEL_GAP = 0.06  # 繞線標籤與出口的距離（英吋）
_ROUTE_LABEL_H = 0.22


def _intersects(a: Rect, b: Rect) -> bool:
    return (
        a[0] < b[0] + b[2] - _OVERLAP_TOL
        and b[0] < a[0] + a[2] - _OVERLAP_TOL
        and a[1] < b[1] + b[3] - _OVERLAP_TOL
        and b[1] < a[1] + a[3] - _OVERLAP_TOL
    )


def _segment_rect(segment: Segment) -> Rect:
    """線段當成細長方形：水平或垂直線至少有 2 倍容差的厚度，才量得出它和方框是否相交。"""
    (x1, y1), (x2, y2) = segment
    return (min(x1, x2), min(y1, y2), max(abs(x2 - x1), 2 * _OVERLAP_TOL), max(abs(y2 - y1), 2 * _OVERLAP_TOL))


def _port(box: Rect, side: str) -> Point:
    """節點某一邊的中點往外推 `EDGE_INSET`：方框是邊的中點，菱形正好是頂點。"""
    x, y, w, h = box
    dx, dy = _DIRECTION[side]
    cx, cy = x + w / 2 + dx * w / 2, y + h / 2 + dy * h / 2
    return cx + dx * EDGE_INSET, cy + dy * EDGE_INSET


def _simplify(points: Sequence[Point]) -> list[Point]:
    """去掉重複點與同一直線上的中間點（含折返：折返後再檢查相交，會被擋下）。"""
    out: list[Point] = []
    for p in points:
        if out and abs(out[-1][0] - p[0]) < 1e-6 and abs(out[-1][1] - p[1]) < 1e-6:
            continue
        if len(out) >= 2:
            (ax, ay), (bx, by) = out[-2], out[-1]
            if (abs(ax - bx) < 1e-6 and abs(bx - p[0]) < 1e-6) or (abs(ay - by) < 1e-6 and abs(by - p[1]) < 1e-6):
                out[-1] = p
                continue
        out.append(p)
    return out


def _crosses(s: Segment, other: Segment) -> bool:
    """一橫一直的兩段在彼此內部相交（十字交叉）；端點相接、平行重疊不算。"""
    (sx1, sy1), (sx2, sy2) = s
    (ox1, oy1), (ox2, oy2) = other
    tol = 2 * _OVERLAP_TOL
    s_flat, o_flat = abs(sy1 - sy2) < 1e-6, abs(oy1 - oy2) < 1e-6
    if s_flat == o_flat:
        return False
    (hx1, hx2, hy), (vy1, vy2, vx) = (
        ((sx1, sx2, sy1), (oy1, oy2, ox1)) if s_flat else ((ox1, ox2, oy1), (sy1, sy2, sx1))
    )
    return min(hx1, hx2) + tol < vx < max(hx1, hx2) - tol and min(vy1, vy2) + tol < hy < max(vy1, vy2) - tol


def _route(
    a: Rect,
    b: Rect,
    from_sides: Sequence[str],
    to_sides: Sequence[str],
    obstacles: Sequence[Rect],
    channels_x: Sequence[float],
    channels_y: Sequence[float],
    bounds: Rect,
    avoid: Sequence[Segment] = (),
) -> list[Point] | None:
    """正交繞線：從 a 的出口到 b 的入口，只走水平與垂直線，不碰任何節點（含兩端自己）。

    候選路線是出口與入口各直走 `_STUB` 後，以一個轉角（先橫後直、先直後橫）或兩個轉角接上；兩個轉角的中段
    走欄距（`channels_x`）或列距（`channels_y`）的中線。取長度、轉角與穿過 `avoid`（已畫好的連線）次數加總成本
    最小的一條；全部被擋回傳 None。
    """
    blocked = [*obstacles, a, b]
    left, top, width, height = bounds

    def inside(point: Point) -> bool:  # 繞線不出圖面：不跑到欄標題、頁面標題或右側論證欄
        x, y = point
        return left - _OVERLAP_TOL <= x <= left + width + _OVERLAP_TOL and top - _OVERLAP_TOL <= y <= top + height

    best: tuple[float, list[Point]] | None = None
    for side_a in from_sides:
        for side_b in to_sides:
            p, q = _port(a, side_a), _port(b, side_b)
            (pdx, pdy), (qdx, qdy) = _DIRECTION[side_a], _DIRECTION[side_b]
            p1 = (p[0] + pdx * _STUB, p[1] + pdy * _STUB)
            q1 = (q[0] + qdx * _STUB, q[1] + qdy * _STUB)
            middles: list[list[Point]] = [[(q1[0], p1[1])], [(p1[0], q1[1])]]
            middles += [[(x, p1[1]), (x, q1[1])] for x in channels_x]
            middles += [[(p1[0], y), (q1[0], y)] for y in channels_y]
            for middle in middles:
                points = _simplify([p, p1, *middle, q1, q])
                if not all(inside(pt) for pt in points):
                    continue
                segments = list(pairwise(points))
                if any(_intersects(_segment_rect(s), box) for s in segments for box in blocked):
                    continue
                cost = sum(abs(x2 - x1) + abs(y2 - y1) for (x1, y1), (x2, y2) in segments)
                cost += _BEND_COST * (len(segments) - 1)
                cost += _CROSS_COST * sum(_crosses(s, other) for s in segments for other in avoid)
                if best is None or cost < best[0] - 1e-9:
                    best = (cost, points)
    return None if best is None else best[1]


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


def _plumb(a: Rect, b: Rect) -> float | None:
    """上下兩個節點直接拉垂直線時的 x；拉不成直線回 `None`。

    中心對齊就走中間；一寬一窄（跨欄節點接單欄節點）時走窄的那一端的中心，落在寬的那一端的邊上。
    照中心判斷會從寬節點的側邊折回自己底下，線就穿過節點。
    """
    (ax, ay, aw, ah), (bx, by, bw, bh) = a, b
    if ay + ah > by + _OVERLAP_TOL and by + bh > ay + _OVERLAP_TOL:  # 高度重疊的不是上下鄰居
        return None
    a_mid, b_mid = ax + aw / 2, bx + bw / 2
    if abs(a_mid - b_mid) < _SAME_COLUMN:
        return (a_mid + b_mid) / 2
    (wide_x, wide_w), mid = ((ax, aw), b_mid) if aw > bw else ((bx, bw), a_mid)
    return mid if wide_x + _EDGE_MARGIN <= mid <= wide_x + wide_w - _EDGE_MARGIN else None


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
    t: Theme,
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
            left_pad = t.diagram.zone_pad
        if z_c0 == right_edge:
            right_pad = t.diagram.zone_pad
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


def _check_labels_unstruck(drawn: Sequence[tuple[Mapping[str, Any], Sequence[Segment], Rect | None]]) -> None:
    """邊的標籤不能被任何一條連線劃過（含併成一軌的其他邊）：字上面壓著線就讀不到。"""
    for ed, _, label in drawn:
        for other, segments, _ in drawn:
            if label is not None and any(_intersects(label, _segment_rect(s)) for s in segments):
                raise SpecError(
                    f"邊 {ed['from']}→{ed['to']} 的標籤「{ed['label']}」被邊 {other['from']}→{other['to']} 的連線劃過："
                    "拿掉標籤、把字寫進節點副標，或調整節點位置"
                )


def _node_text(t: Theme, nd: Mapping[str, Any], has_side: bool) -> dict[str, Any]:
    """節點的文字參數（`card` 與 `card_text_height` 共用）。"""
    return {
        "title": nd["title"],
        "body": nd.get("sub"),
        "tfs": nd.get("tfs", t.size("arch-graph", "title", has_side)),
        "bfs": nd.get("bfs", t.size("arch-graph", "body", has_side)),
        "en": nd.get("en"),
    }


def _diamond_pad_x(w: float) -> float:
    return w * (1 - _DIAMOND_TEXT_W) / 2


def _node_need_h(t: Theme, nd: Mapping[str, Any], w: float, has_side: bool) -> float:
    """節點放得下文字的最小高度：方框是文字高加上下留白；菱形的文字只能用到高的 1 − `_DIAMOND_TEXT_W`。"""
    if nd.get("fields"):
        return _fields.need_h(t, nd)
    text = _node_text(t, nd, has_side)
    if nd.get("shape") == "decision":
        need = card_text_height(t, w, pad_x=_diamond_pad_x(w), **text)
        return need / (1 - _DIAMOND_TEXT_W) + 2 * t.diagram.diamond_air
    if nd.get("shape") in SILHOUETTES:
        # 屋頂兩側斜邊的內縮隨高度變、高度又隨字折行變：從方框高度起算，逼近三次就穩定
        h = card_text_height(t, w, pad_x=t.diagram.shape_pad, **text) + 2 * BOX_AIR
        for _ in range(3):
            text_w, _, head = _silhouette_frame(t, nd, w, h)
            h = card_text_height(t, text_w, pad_x=t.diagram.shape_pad, **text) + head + 2 * BOX_AIR
        return h
    return card_text_height(t, w, pad_x=_PAD_X, **text) + 2 * BOX_AIR


def _node_row_h(t: Theme, nodes: Sequence[dict[str, Any]], cw: float, has_side: bool, slots: Slots) -> float:
    """架構圖一列該有的高度：字最多的單列節點所需的高度（跨列節點不算，它本來就有多列的高度）。"""
    return max(
        (
            _node_need_h(t, nd, cw * nd.get("col_span", 1) * slots[nd["id"]][1], has_side)
            for nd in nodes
            if nd.get("row_span", 1) == 1
        ),
        default=2 * BOX_AIR,
    )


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
    base_gap = t.diagram.col_gap_3 if (not has_side and cols == 3) else t.diagram.col_gap
    if any(nd.get("shape") == "decision" for nd in placed.values()):
        base_gap = t.diagram.col_gap_flow
    need = [0.0] * max(cols - 1, 0)
    for ed, a, b in ends:
        if ed.get("label") and a is not None and b is not None and _is_adjacent_horizontal(a, b):
            left_nd = a if a["col"] < b["col"] else b
            gap_idx = left_nd["col"] + left_nd.get("col_span", 1) - 1
            lp, rp = _horizontal_zone_pads(t, a, b, zones)
            w_em = text_em(str(ed["label"])) * t.type.label * (1 + t.lint.bold_extra) / 72
            need[gap_idx] = max(need[gap_idx], w_em + 2 * t.diagram.label_margin + lp + rp)
    c_gaps = [max(base_gap, n) for n in need]
    excess = sum(c_gaps) - base_gap * len(c_gaps)
    if excess > 0:
        for i in range(len(c_gaps)):
            slack = c_gaps[i] - max(t.diagram.col_gap_min, need[i])
            if slack > 0:
                take = min(slack, excess)
                c_gaps[i] -= take
                excess -= take
                if excess <= 0:
                    break
    return c_gaps


#: 層帶的底色：中性灰或語義色的淡底
BAND_KINDS = ("gray", *SEMANTIC)
_BAND_PAD_X = 0.12  # 層帶左右緣到層名、到最右一欄節點的距離（英吋）
_BAND_LABEL_GAP = 0.16  # 層名欄與第一欄節點之間（英吋）


@dataclass(frozen=True)
class _Grid:
    """節點網格的橫向佈局：第一欄左緣、欄寬與各欄間隙。`draw` 排版與 `_floor` 估高用同一份。"""

    left: float
    cw: float
    gaps: Sequence[float]

    def x(self, col: int) -> float:
        return self.left + col * self.cw + sum(self.gaps[:col])

    def span(self, col: int, n: int) -> float:
        return n * self.cw + sum(self.gaps[col : col + n - 1])

    def node_w(self, nd: Mapping[str, Any]) -> float:
        return self.span(nd["col"], nd.get("col_span", 1))

    def node_x(self, nd: Mapping[str, Any], slots: Slots) -> tuple[float, float]:
        """節點的（左緣, 寬）：金字塔與同格並排的節點只占自己那一格的一段。"""
        left, frac = slots[nd["id"]]
        w = self.node_w(nd)
        return self.x(nd["col"]) + w * left, w * frac


def _band_label_w(t: Theme, bands: Sequence[Mapping[str, Any]]) -> float:
    """層名欄的寬：最長的層名與副標一行放得下，最寬到泳道的角色欄；再長就由零折行檢查擋下。"""
    tfs, bfs = t.size("arch-graph", "zone_title"), t.size("arch-graph", "zone_body")
    widths = [0.0]
    for band in bands:
        widths += [text_em(ln) * tfs * (1 + t.lint.bold_extra) for ln in str(band["title"]).split("\n")]
        widths += [text_em(ln) * bfs for ln in as_lines(band.get("sub"))]
    return min(max(widths) / 72 / t.lint.safety + 0.02, t.diagram.lane_label_w)


def _grid(
    t: Theme,
    placed: Mapping[str, dict[str, Any]],
    edges: Sequence[dict[str, Any]],
    zones: Sequence[dict[str, Any]] | None,
    bands: Sequence[Mapping[str, Any]],
    cols: int,
    has_side: bool,
    graph_w: float,
) -> _Grid:
    gaps = _column_gaps(t, placed, edges, zones, cols, has_side)
    inset = _BAND_PAD_X + _band_label_w(t, bands) + _BAND_LABEL_GAP if bands else 0.0
    room = graph_w - inset - (_BAND_PAD_X if bands else 0.0)
    return _Grid(t.layout.left + inset, (room - sum(gaps)) / cols, gaps)


def _blocked_between_rows(
    placed: Mapping[str, dict[str, Any]], edges: Sequence[Mapping[str, Any]], grid: _Grid, slots: Slots
) -> bool:
    """有沒有直向的阻斷邊：列間要放得下「✕」與箭頭。"""

    def cell(nd: Mapping[str, Any]) -> Rect:  # 高度以列為單位，只用來判斷誰在上、誰在下
        x, w = grid.node_x(nd, slots)
        return x, nd["row"], w, nd.get("row_span", 1)

    return any(
        ed.get("kind") == "blocked"
        and ed["from"] in placed
        and ed["to"] in placed
        and _plumb(cell(placed[ed["from"]]), cell(placed[ed["to"]])) is not None
        for ed in edges
    )


def _draw_band(t: Theme, slide: Any, band: Mapping[str, Any], x: float, y: float, w: float, h: float) -> None:
    """一層的底帶與層名：底帶只有淡色、不畫框，框線留給裡面的節點；層名在左欄垂直置中。"""
    kind = band.get("kind", "gray")
    rect(t, slide, x, y, w, h, fill=t.tones[kind].tint if kind in t.tones else t.gray_fill)
    card(
        t,
        slide,
        x + _BAND_PAD_X,
        y,
        _band_label_w(t, [band]),
        h,
        "gray",
        band["title"],
        band.get("sub"),
        tfs=t.size("arch-graph", "zone_title"),
        bfs=t.size("arch-graph", "zone_body"),
        valign=MSO_ANCHOR.MIDDLE,
        pad_x=0.0,
        pad_y=0.0,
        bare=True,
    )


def _layer_ports(ed: dict[str, Any], boxes: Mapping[str, Rect]) -> dict[str, Any]:
    """分層圖裡跨層的邊一律上下進出：規格沒寫出入邊、又拉不成垂直線時補上，線才走在層與層之間、不從側邊切過整層。"""
    a, b = boxes[ed["from"]], boxes[ed["to"]]
    if ed.get("from_side") or ed.get("to_side") or _plumb(a, b) is not None:
        return ed
    if a[1] + a[3] <= b[1] + _OVERLAP_TOL:
        return {**ed, "from_side": "bottom", "to_side": "top"}
    if b[1] + b[3] <= a[1] + _OVERLAP_TOL:
        return {**ed, "from_side": "top", "to_side": "bottom"}
    return ed


def _draw_node(t: Theme, slide: Any, nd: Mapping[str, Any], box: Rect, has_side: bool, align: str) -> None:
    """一個節點：卡片、圓形徽章列（`badges`）或單一徽章（`badge`：兩字以內圓形、三字以上膠囊）。"""
    nx, ny, nw, nh = box
    b_str = str(nd["badge"]) if nd.get("badge") else ""
    b_kind = nd.get("kind", "dark")
    dots = badge_items(nd)
    text = _node_text(t, nd, has_side)
    if nd.get("shape") == "decision":
        _draw_decision(t, slide, nd, box, text, b_str, b_kind, dots)
        return
    if nd.get("shape") in SILHOUETTES:
        _draw_silhouette(t, slide, nd, box, text)
        return
    if nd.get("fields"):
        _fields.draw(t, slide, nd, box, _PAD_X)
        if b_str:
            _draw_pill(t, slide, nx, ny, nw, b_str, b_kind)
        return
    pad_top = None
    if dots:
        pad_top = pad_top_below_badge(t, f"節點「{nd['title']}」", nw, nh, 0.02 + DOT_D / 2, 0.10, 0.06, **text)
    elif b_str:
        drop = (0.02 + DOT_D / 2) if len(b_str) <= 2 else t.diagram.pill_h / 2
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
        pad_x=_PAD_X,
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
            _draw_pill(t, slide, nx, ny, nw, b_str, b_kind)


def _draw_pill(t: Theme, slide: Any, nx: float, ny: float, nw: float, text: str, kind: str) -> None:
    """三字以上的徽章：膠囊壓在方框上緣的左側。"""
    pw = max(0.62, min(nw - 0.16, 0.16 + 0.11 * sum(1.35 if ord(c) > 127 else 0.72 for c in text)))
    top, h = ny - t.diagram.pill_h / 2, t.diagram.pill_h
    pill(t, slide, nx + 0.06, top, pw, h, text, kind=pill_kind(kind), fs=t.size("arch-graph", "pill"))


Slots = Mapping[str, tuple[float, float]]  # 節點 id → 在自己那一格裡的（左緣, 寬），都是格寬的比例


def _cell(nd: Mapping[str, Any]) -> tuple[int, int, int, int]:
    return nd["col"], nd["row"], nd.get("col_span", 1), nd.get("row_span", 1)


def _line_w(t: Theme, nd: Mapping[str, Any], has_side: bool) -> float:
    """方框節點每一行都不折行所需的寬（與零折行檢查同一套估寬）。"""
    text = _node_text(t, nd, has_side)
    widths = [text_em(line) * text["tfs"] * (1 + t.lint.bold_extra) for line in str(text["title"]).split("\n")]
    widths += [text_em(line) * text["bfs"] for line in as_lines(text["body"])]
    widths.append(text_em(text["en"] or "") * t.type.label)
    return max(widths) / 72 / t.lint.safety + 2 * _PAD_X + 0.02


def _slots(
    t: Theme,
    nodes: Sequence[dict[str, Any]],
    pyramid: Sequence[str] | None,
    has_side: bool,
    cell_w: Callable[[Mapping[str, Any]], float],
) -> Slots:
    """每個節點占自己那一格的哪一段：一般占滿；同一格的幾個左右平分；金字塔由上而下等差加寬、置中。

    金字塔最上層是 `design.yml` 的 `pyramid-top`，任何一層的字放不下時整座加寬，層與層的差仍相等。
    """
    out = {nd["id"]: (0.0, 1.0) for nd in nodes}
    cells: dict[tuple[int, int, int, int], list[dict[str, Any]]] = {}
    for nd in nodes:
        cells.setdefault(_cell(nd), []).append(nd)
    for group in cells.values():
        if len(group) > 1:
            w = cell_w(group[0])
            for nd, (x, part) in zip(group, split(0.0, w, len(group), t.diagram.cell_gap), strict=True):
                out[nd["id"]] = (x / w, part / w)
    by_id = {nd["id"]: nd for nd in nodes}
    tiers = [by_id[i] for i in pyramid or ()]
    steps = [i / (len(tiers) - 1) for i in range(len(tiers))]
    top = t.diagram.pyramid_top
    for nd, step in list(zip(tiers, steps, strict=True))[:-1]:
        top = max(top, (_line_w(t, nd, has_side) / cell_w(nd) - step) / (1 - step))
    top = min(top, 1.0)
    for nd, step in zip(tiers, steps, strict=True):
        frac = top + (1 - top) * step
        out[nd["id"]] = ((1 - frac) / 2, frac)
    return out


def _silhouette_frame(t: Theme, nd: Mapping[str, Any], w: float, h: float) -> tuple[float, float, float]:
    """剪影裡放字的內框：（文字可用寬, 左緣內縮, 箭頭頭部或屋頂以外要讓出的高度）。

    箭頭只有桿身放字（寬 = 箭頭寬 × `arrow-shaft`，頭部那一段不放字）；屋頂放字的寬是兩側斜邊內縮後的寬。
    """
    if nd.get("shape") == "roof":
        inset = h * t.diagram.roof_slope
        return w - 2 * inset, inset, 0.0
    shaft = t.diagram.arrow_shaft
    return w * shaft, w * (1 - shaft) / 2, min(t.diagram.arrow_head_h, t.diagram.arrow_head_frac * h)


def _draw_silhouette(t: Theme, slide: Any, nd: Mapping[str, Any], box: Rect, text: Mapping[str, Any]) -> None:
    """方向箭頭與屋頂：外形用 `outline` 畫，文字放在疊上去的透明方框（零折行檢查量到的是這個框的寬）。"""
    nx, ny, nw, nh = box
    kind = nd.get("kind", "gray")
    shape = nd["shape"]
    text_w, left, head = _silhouette_frame(t, nd, nw, nh)
    if shape == "roof":
        sh = outline(t, slide, MSO_SHAPE.TRAPEZOID, nx, ny, nw, nh, kind)
        sh.adjustments[0] = left / min(nw, nh)  # 梯形的斜邊內縮 = 調整值 × 短邊
        ty, th = ny, nh
    else:
        down = shape == "arrow-down"
        sh = outline(t, slide, MSO_SHAPE.DOWN_ARROW if down else MSO_SHAPE.UP_ARROW, nx, ny, nw, nh, kind)
        sh.adjustments[0] = t.diagram.arrow_shaft
        sh.adjustments[1] = head / min(nw, nh)  # 頭部長度 = 調整值 × 短邊
        ty, th = (ny, nh - head) if down else (ny + head, nh - head)
    need = card_text_height(t, text_w, pad_x=t.diagram.shape_pad, **text)
    if need > th + _OVERLAP_TOL:
        raise SpecError(
            f"節點「{nd['title']}」放不下文字：約 {need:.2f} 吋，{shape} 的內框只有 {th:.2f} 吋。"
            "縮短文字、加大跨列數，或改成方框"
        )
    card(
        t,
        slide,
        nx + left,
        ty,
        text_w,
        th,
        kind,
        valign=MSO_ANCHOR.MIDDLE,
        pad_x=t.diagram.shape_pad,
        pad_y=0.04,
        align=PP_ALIGN.CENTER,
        bare=True,
        **text,
    )


def _draw_decision(
    t: Theme,
    slide: Any,
    nd: Mapping[str, Any],
    box: Rect,
    text: Mapping[str, Any],
    b_str: str,
    b_kind: str,
    dots: Sequence[tuple[str, str | None]],
) -> None:
    """判斷菱形：文字置中在內接矩形裡；徽章放在外框左上角的空白處，不擋上方頂點進出的連線與標籤。"""
    nx, ny, nw, nh = box
    pad_x = _diamond_pad_x(nw)
    need = card_text_height(t, nw, pad_x=pad_x, **text)
    room = nh * (1 - _DIAMOND_TEXT_W)
    if need > room + _OVERLAP_TOL:
        raise SpecError(
            f"判斷節點「{nd['title']}」放不下文字：約 {need:.2f} 吋，菱形只容得下 {room:.2f} 吋。縮短文字或減少列數"
        )
    card(
        t,
        slide,
        nx,
        ny,
        nw,
        nh,
        nd.get("kind", "gray"),
        valign=MSO_ANCHOR.MIDDLE,
        pad_x=pad_x,
        pad_y=0.0,
        align=PP_ALIGN.CENTER,
        diamond=True,
        **text,
    )
    if dots:
        for i, (text_i, kind_i) in enumerate(dots):
            k = kind_i or b_kind
            cx = nx + DOT_D / 2 + i * (DOT_D + _BADGE_ROW_GAP)
            dot = badge(t, slide, cx, ny, text_i, fill=badge_fill(t, k), ink=t.white, d=DOT_D, fs=t.type.label)
            dot.line.color.rgb = t.white
            dot.line.width = Pt(t.line_strong)
    elif len(b_str) <= 2 and b_str:
        badge(t, slide, nx + DOT_D / 2, ny, b_str, fill=badge_fill(t, b_kind), ink=t.white, d=DOT_D, fs=t.type.label)
    elif b_str:
        pw = max(0.62, min(nw / 2 - 0.08, 0.16 + 0.11 * sum(1.35 if ord(c) > 127 else 0.72 for c in b_str)))
        pill(
            t,
            slide,
            nx,
            ny - t.diagram.pill_h / 2,
            pw,
            t.diagram.pill_h,
            b_str,
            kind=pill_kind(b_kind),
            fs=t.size("arch-graph", "pill"),
        )


def _legacy_segments(
    ed: Mapping[str, Any], placed: Mapping[str, dict[str, Any]], node_boxes: Mapping[str, Rect]
) -> list[Segment]:
    """不指定出入邊時的預設路線（水平、垂直或 L 型），與 `_draw_edge` 的畫法一致，用來先判斷會不會穿過節點。"""
    ax, ay, aw, ah = node_boxes[ed["from"]]
    bx, by, bw, bh = node_boxes[ed["to"]]
    level_y = _span_level(placed[ed["from"]], node_boxes[ed["from"]], placed[ed["to"]], node_boxes[ed["to"]])
    if level_y is not None or abs((ay + ah / 2) - (by + bh / 2)) < 0.25:
        my = (ay + ah / 2 + by + bh / 2) / 2 if level_y is None else level_y
        x1, x2 = (ax + aw + EDGE_INSET, bx - EDGE_INSET) if bx > ax else (ax - EDGE_INSET, bx + bw + EDGE_INSET)
        return [((x1, my), (x2, my))]
    mx = _plumb(node_boxes[ed["from"]], node_boxes[ed["to"]])
    if mx is not None:
        y1, y2 = (ay + ah + EDGE_INSET, by - EDGE_INSET) if by > ay else (ay - EDGE_INSET, by + bh + EDGE_INSET)
        return [((mx, y1), (mx, y2))]
    ay_m, bx_m = ay + ah / 2, bx + bw / 2
    x_start = (ax + aw + 0.02) if bx_m > ax + aw / 2 else (ax - 0.02)
    y_end = (by - EDGE_INSET) if by > ay else (by + bh + EDGE_INSET)
    return [((x_start, ay_m), (bx_m, ay_m)), ((bx_m, ay_m), (bx_m, y_end))]


def _through_other_node(ed: Mapping[str, Any], node_boxes: Mapping[str, Rect], segments: Sequence[Segment]) -> bool:
    return any(
        _intersects(_segment_rect(s), box)
        for node_id, box in node_boxes.items()
        if node_id not in (ed["from"], ed["to"])
        for s in segments
    )


def _route_label_rect(t: Theme, label: str, first: Segment) -> Rect:
    """繞線的標籤放在出口第一段旁：橫段寫在線上方、直段寫在線右側，從出口算起。寬度照 lint 估寬留足。"""
    w = text_em(label) * t.type.label * (1 + t.lint.bold_extra) / 72 / t.lint.safety + 0.02
    (x1, y1), (x2, y2) = first
    if abs(y1 - y2) < 1e-6:
        x = x1 + _ROUTE_LABEL_GAP if x2 > x1 else x1 - _ROUTE_LABEL_GAP - w
        return x, y1 - _ROUTE_LABEL_H - 0.03, w, _ROUTE_LABEL_H
    y = y1 + _ROUTE_LABEL_GAP if y2 > y1 else y1 - _ROUTE_LABEL_GAP - _ROUTE_LABEL_H
    return x1 + _ROUTE_LABEL_GAP, y, w, _ROUTE_LABEL_H


def _draw_routed(
    t: Theme,
    slide: Any,
    ed: Mapping[str, Any],
    points: Sequence[Point],
    node_boxes: Mapping[str, Rect],
    titles: Mapping[str, str],
    zone_boxes: Sequence[Rect],
) -> Rect | None:
    """畫繞線，回傳標籤的框：每段一條直線，終點箭頭只在最後一段、雙向時起點箭頭只在第一段；阻斷「✕」在最長一段的中點。"""
    segments = list(pairwise(points))
    color, dash = edge_style(t, ed.get("kind"))
    for i, ((x1, y1), (x2, y2)) in enumerate(segments):
        seg(
            t,
            slide,
            x1,
            y1,
            x2,
            y2,
            color=color,
            dash=dash,
            arrow=i == len(segments) - 1,
            start_arrow=ed.get("arrow") == "both" and i == 0,
        )
    label = ed.get("label")
    box = _route_label_rect(t, label, segments[0]) if label else None
    (mx1, my1), (mx2, my2) = max(segments, key=lambda s: abs(s[1][0] - s[0][0]) + abs(s[1][1] - s[0][1]))
    leftward = box is not None and segments[0][1][0] < segments[0][0][0] - 1e-6
    _edge_overlay(
        t,
        slide,
        ed.get("kind") == "blocked",
        edge_label_color(t, ed.get("kind")),
        ((mx1 + mx2) / 2, (my1 + my2) / 2),
        label,
        box or (0.0, 0.0, 0.0, 0.0),
        align=PP_ALIGN.RIGHT if leftward else PP_ALIGN.LEFT,
    )
    _check_edge_clear(ed, node_boxes, titles, segments, box, zone_boxes)
    return box


def _draw_edge(
    t: Theme,
    slide: Any,
    ed: Mapping[str, Any],
    placed: Mapping[str, dict[str, Any]],
    node_boxes: Mapping[str, Rect],
    titles: Mapping[str, str],
    zones: Sequence[dict[str, Any]] | None,
    zone_boxes: Sequence[Rect],
    channels: tuple[Sequence[float], Sequence[float]] = ((), ()),
    bounds: Rect = (0.0, 0.0, 0.0, 0.0),
    avoid: Sequence[Segment] = (),
) -> tuple[list[Segment], Rect | None]:
    """一條邊：水平、垂直或 L 型直角連線，加阻斷的「✕」與邊標籤；字被擋住就停在建置時（`_check_edge_clear`）。
    回傳畫出的線段與標籤的字框。

    指定了 `from_side`／`to_side`，或預設路線會穿過其他節點時，改走正交繞線（`_route`）。"""
    from_side, to_side = ed.get("from_side"), ed.get("to_side")
    if from_side or to_side or _through_other_node(ed, node_boxes, _legacy_segments(ed, placed, node_boxes)):
        others = [box for node_id, box in node_boxes.items() if node_id not in (ed["from"], ed["to"])]
        points = _route(
            node_boxes[ed["from"]],
            node_boxes[ed["to"]],
            [from_side] if from_side else SIDES,
            [to_side] if to_side else SIDES,
            others,
            *channels,
            bounds,
            avoid,
        )
        if points is not None:
            box = _draw_routed(t, slide, ed, points, node_boxes, titles, zone_boxes)
            return list(pairwise(points)), box
        if from_side or to_side:
            raise SpecError(
                f"邊 {ed['from']}→{ed['to']} 從 {from_side or '任一邊'} 出、從 {to_side or '任一邊'} 進，"
                "找不到不穿過節點的路線：調整節點位置或改指定出入的邊"
            )
        # 沒有繞道：照預設路線畫，由 _check_edge_clear 指出穿過哪個節點
    ax, ay, aw, ah = node_boxes[ed["from"]]
    bx, by, bw, bh = node_boxes[ed["to"]]
    blocked = ed.get("kind") == "blocked"
    ecolor, edash = edge_style(t, ed.get("kind"))
    label = ed.get("label")
    both = ed.get("arrow") == "both"  # 來回兩個方向畫成一條雙向箭頭

    level_y = _span_level(placed[ed["from"]], node_boxes[ed["from"]], placed[ed["to"]], node_boxes[ed["to"]])
    if level_y is not None or abs((ay + ah / 2) - (by + bh / 2)) < 0.25:  # 水平連線
        my = (ay + ah / 2 + by + bh / 2) / 2 if level_y is None else level_y
        lp, rp = _horizontal_zone_pads(t, placed[ed["from"]], placed[ed["to"]], zones)
        x1, x2 = (ax + aw + EDGE_INSET, bx - EDGE_INSET) if bx > ax else (ax - EDGE_INSET, bx + bw + EDGE_INSET)
        gap_left = (ax + aw if bx > ax else bx + bw) + lp
        gap_right = max(ax, bx) - rp
        seg(t, slide, x1, my, x2, my, color=ecolor, dash=edash, start_arrow=both)
        text_at = (gap_left - 0.22, my - (0.34 if blocked else 0.28), (gap_right - gap_left) + 0.44, 0.22)
        _edge_overlay(
            t,
            slide,
            blocked,
            edge_label_color(t, ed.get("kind")),
            ((gap_left + gap_right) / 2, my),
            label,
            text_at,
            align=PP_ALIGN.CENTER,
        )
        segments = [((x1, my), (x2, my))]
        text_rect = _label_rect(t, label, text_at, centered=True, middle=False) if label else None
    elif (mx := _plumb(node_boxes[ed["from"]], node_boxes[ed["to"]])) is not None:  # 垂直連線
        y1, y2 = (ay + ah + EDGE_INSET, by - EDGE_INSET) if by > ay else (ay - EDGE_INSET, by + bh + EDGE_INSET)
        seg(t, slide, mx, y1, mx, y2, color=ecolor, dash=edash, start_arrow=both)
        text_at = (mx + (0.16 if blocked else 0.08), min(y1, y2), 1.80, abs(y2 - y1))
        _edge_overlay(
            t,
            slide,
            blocked,
            edge_label_color(t, ed.get("kind")),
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
            edge_label_color(t, ed.get("kind")),
            (bx_m, (ay_m + y_end) / 2),
            label,
            text_at,
            align=PP_ALIGN.CENTER,
        )
        segments = [((x_start, ay_m), (bx_m, ay_m)), ((bx_m, ay_m), (bx_m, y_end))]
        text_rect = _label_rect(t, label, text_at, centered=True, middle=False) if label else None
    _check_edge_clear(ed, node_boxes, titles, segments, text_rect, zone_boxes)
    return segments, text_rect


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
    bands: Sequence[dict[str, Any]] | None = None,
    col_headers: Sequence[str] | None = None,
    side_thesis: Sequence[dict[str, Any]] | None = None,
    cols: int = 3,
    rows: int = 3,
    align: str = "left",
    pyramid: Sequence[str] | None = None,
) -> float:
    """分區容器與有向系統拓撲圖：支援分層底帶、背景區域容器、網格節點、有向／阻斷邊標籤與右側結構化論證面板。"""
    has_side = bool(side_thesis)
    side_w = side_col(t, side_thesis, bullet=True, min_w=t.layout.side_w)  # 預設欄寬，文字需要時加寬
    side_gap = t.layout.side_gap if has_side else 0.0
    graph_w = t.layout.width - side_w - side_gap

    hdr_h = t.diagram.header_h if col_headers else 0.0
    placed = {nd["id"]: nd for nd in nodes}
    grid = _grid(t, placed, edges or (), zones, bands or (), cols, has_side, graph_w)
    cw, c_gaps = grid.cw, grid.gaps
    for c_idx, h_text in enumerate(col_headers or []):
        text_box(
            t,
            slide,
            grid.x(c_idx),
            y,
            cw,
            0.28,
            h_text,
            size=t.size("arch-graph", "header"),
            color=t.muted,
            bold=True,
        )

    pad = t.diagram.zone_pad if bands else 0.0  # 第一層與最後一層的底帶外擴，留在區塊配到的高度裡
    gy = y + hdr_h + pad
    gh = height - hdr_h - 2 * pad
    slots = _slots(t, nodes, pyramid, has_side, grid.node_w)

    # 列距由版面上要放的東西決定：直向阻斷邊的列間要放得下「✕」與箭頭
    r_gap = _row_gap(t, rows, _blocked_between_rows(placed, edges or (), grid, slots), bool(bands))
    rh = (gh - r_gap * (rows - 1)) / rows
    # 節點依字最多的那格取高度（加上下留白與徽章），字少的圖不把節點撐成大方塊；省下的高度交給頁面置中
    rh = min(rh, _node_row_h(t, nodes, cw, has_side, slots))
    used = hdr_h + rows * rh + r_gap * (rows - 1) + 2 * pad

    def cell_rect(c: int, r: int, cs: int = 1, rs: int = 1) -> tuple[float, float, float, float]:
        rx = grid.x(c)
        ry = gy + r * (rh + r_gap)
        rw = grid.span(c, cs)
        r_h = rs * rh + (rs - 1) * r_gap
        return rx, ry, rw, r_h

    # 1. 繪製分層底帶（bands）與背景區域容器（zones）
    for band in bands or []:
        _, by, _, bh = cell_rect(0, band["row"], cols, band.get("row_span", 1))
        _draw_band(t, slide, band, t.layout.left, by - pad, graph_w, bh + 2 * pad)
    zone_boxes: list[Rect] = []
    for z in zones or []:
        zx, zy, zw, zh = cell_rect(z["col"], z["row"], z.get("col_span", 1), z.get("row_span", 1))
        zx, zy, zw, zh = (
            zx - t.diagram.zone_pad,
            zy - t.diagram.zone_pad,
            zw + 2 * t.diagram.zone_pad,
            zh + 2 * t.diagram.zone_pad,
        )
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
            line_color=_zone_line(t, z),
        )

    # 2. 紀錄所有節點座標並繪製節點
    node_boxes: dict[str, tuple[float, float, float, float]] = {}
    for nd in nodes:
        _, ny, _, nh = cell_rect(nd["col"], nd["row"], nd.get("col_span", 1), nd.get("row_span", 1))
        nx, nw = grid.node_x(nd, slots)
        node_boxes[nd["id"]] = (nx, ny, nw, nh)
        _draw_node(t, slide, nd, node_boxes[nd["id"]], has_side, align)

    # 3. 繪製有向邊與邊標籤；繞線走欄距與列距的中線
    titles = {nd["id"]: str(nd["title"]) for nd in nodes}
    channels = (
        [grid.x(c) + cw + c_gaps[c] / 2 for c in range(cols - 1)],
        [gy + r * (rh + r_gap) + rh + r_gap / 2 for r in range(rows - 1)],
    )
    bounds = (grid.x(0), gy, grid.span(0, cols), rows * rh + r_gap * (rows - 1))
    for ed in edges or []:
        for end in ("from", "to"):
            if ed[end] not in node_boxes:
                raise SpecError(
                    f"邊 {ed['from']}→{ed['to']} 的 {end} 不是節點 id：{ed[end]}（節點：{', '.join(node_boxes)}）"
                )
    if bands:
        edges = [_layer_ports(ed, node_boxes) for ed in edges or ()]
    # 先收走預設路線的邊（直線、L 型），繞線據以少交叉；繞好的邊也加進來，後面的繞線一併避開
    lines: list[Segment] = []
    preset: set[int] = set()
    for i, ed in enumerate(edges or []):
        if not (ed.get("from_side") or ed.get("to_side")):
            legacy = _legacy_segments(ed, placed, node_boxes)
            if not _through_other_node(ed, node_boxes, legacy):
                lines += legacy
                preset.add(i)
    drawn: list[tuple[Mapping[str, Any], Sequence[Segment], Rect | None]] = []
    for i, ed in enumerate(edges or []):
        segments, label = _draw_edge(
            t, slide, ed, placed, node_boxes, titles, zones, zone_boxes, channels, bounds, lines
        )
        lines += [] if i in preset else segments
        drawn.append((ed, segments, label))
    _check_labels_unstruck(drawn)

    # 4. 右側結構化論證面板（side_thesis）
    if side_thesis:
        used = max(used, stack_need(t, side_w, side_thesis, True))  # 圖比卡片矮時，區塊畫到卡片疊完
        card_stack(t, slide, t.layout.left + graph_w + side_gap, y, side_w, used, side_thesis, bullet=True)

    return used


#: `badges` 每個圓形徽章最多放的字數：圓徑只容得下一、兩個字
BADGE_DOT_CHARS = 2


def badge_items(node: Mapping[str, Any]) -> list[tuple[str, str | None]]:
    """節點 `badges` 的每個徽章 →（文字, kind）；只寫文字的 kind 為 None，沿用節點的顏色。"""
    return [(str(b[0]), b[1]) if isinstance(b, list) else (str(b), None) for b in node.get("badges") or ()]


def _check_shapes(where: str, kw: Mapping[str, Any]) -> None:
    """金字塔的層要在同一欄由上而下；方向箭頭與同格並排的節點不能拉連線。"""
    by_id = {nd["id"]: nd for nd in kw["nodes"]}
    cells = [_cell(nd) for nd in kw["nodes"]]
    if tiers := kw.get("pyramid"):
        if unknown := [i for i in tiers if i not in by_id]:
            raise SpecError(f"{where}的 pyramid：不是節點 id：{'、'.join(unknown)}")
        nds = [by_id[i] for i in tiers]
        rows = [nd["row"] for nd in nds]
        if len(nds) < 2 or rows != sorted(set(rows)) or len({(nd["col"], nd.get("col_span", 1)) for nd in nds}) > 1:
            raise SpecError(f"{where}的 pyramid：由上而下列出同一欄、同樣 col-span 的兩個以上節點")
        for nd in nds:
            if nd.get("shape", "box") != "box" or cells.count(_cell(nd)) > 1:
                raise SpecError(f"{where}的 pyramid：「{nd['title']}」須為方框，且自己占一格")
    for ed in kw.get("edges") or ():
        a, b = by_id.get(ed["from"]), by_id.get(ed["to"])
        for nd in (a, b):
            if nd and str(nd.get("shape", "")).startswith("arrow-"):
                raise SpecError(f"{where}：方向箭頭「{nd['title']}」本身就表示流向，不接連線")
        if a and b and a is not b and _cell(a) == _cell(b):
            raise SpecError(f"{where}：「{a['title']}」與「{b['title']}」並排在同一格，中間沒有連線的位置；分到兩欄")


def _check_bands(where: str, kw: Mapping[str, Any]) -> None:
    """一列最多屬於一層，層帶不超出網格。"""
    rows, seen = kw.get("rows", 3), set[int]()
    for i, band in enumerate(kw.get("bands") or ()):
        at = f"{where}的 bands[{i + 1}]「{band['title']}」"
        covered = set(range(band["row"], band["row"] + band.get("row_span", 1)))
        if not covered or min(covered) < 0 or max(covered) >= rows:
            raise SpecError(f"{at}：第 {band['row']} 列起的層帶超出網格，這張圖的列是 0 到 {rows - 1}（rows: {rows}）")
        if covered & seen:
            raise SpecError(f"{at}：第 {min(covered & seen)} 列已經屬於另一層；一列只寫一層")
        seen |= covered


def _check(where: str, kw: Mapping[str, Any]) -> None:
    """`badge` 與 `badges` 擇一；`badges` 每項是一兩個字的文字或 [文字, kind]；判斷菱形不跨列。"""
    _check_shapes(where, kw)
    _check_bands(where, kw)
    for i, nd in enumerate(kw["nodes"]):
        at = f"{where}的 nodes[{i + 1}]"
        if nd.get("shape") == "decision" and nd.get("row_span", 1) > 1:
            raise SpecError(f"{at}：判斷節點不跨列，連線才會接在菱形的頂點上；改成一列、用 col-span 加寬")
        if nd.get("shape") in SILHOUETTES and (nd.get("badge") or nd.get("badges")):
            raise SpecError(f"{at}：{nd['shape']} 的外形不是方框，徽章沒有地方貼；改寫在標題或副標")
        if nd.get("fields") and (clash := [k for k in ("sub", "shape", "badges") if nd.get(k)]):
            raise SpecError(f"{at}：寫了 fields 就是帶欄位清單的方框，不能再寫 {'、'.join(clash)}")
        if "badges" not in nd:
            continue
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
    layer = {r: b["title"] for b in kw.get("bands") or () for r in range(b["row"], b["row"] + b.get("row_span", 1))}
    head = ["層", "節點", "說明"] if layer else ["節點", "說明"]
    rows = [
        [
            *([layer.get(n["row"], "")] if layer else []),
            n["title"],
            "；".join(
                as_lines(n.get("sub"))
                or [" ".join(str(f[c]) for c in _fields.COLUMNS if f.get(c)) for f in n.get("fields") or ()]
            ),
        ]
        for n in kw["nodes"]
    ]
    out = [md_table([head, *rows])]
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


#: 連線的箭頭：只在終點（預設）或兩端
EDGE_ARROWS = ("forward", "both")

_BADGE = {"type": "array", "prefixItems": [{"oneOf": [STR, INT]}, {"enum": list(KINDS)}], "items": False, "minItems": 2}


def _node_min_h(t: Theme, nd: Mapping[str, Any], w: float, has_side: bool) -> float:
    """節點壓到最矮的高度：方框用最小留白；有徽章時上緣另讓出徽章，與 `pad_top_below_badge` 的放得下條件一致。"""
    if nd.get("shape") == "decision" or nd.get("shape") in SILHOUETTES or nd.get("fields"):
        return _node_need_h(t, nd, w, has_side)
    need = card_text_height(t, w, pad_x=_PAD_X, **_node_text(t, nd, has_side))
    h = need + 2 * BOX_AIR_MIN
    b_str = str(nd["badge"]) if nd.get("badge") else ""
    if badge_items(nd) or b_str:
        drop = t.diagram.pill_h / 2 if len(b_str) > 2 else 0.02 + DOT_D / 2
        h = max(h, need + drop + BADGE_GAP + 0.06)
    return h


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    """有論證欄時的最矮高度：卡片欄疊起來的高度與圖自己的最矮高度（各列節點壓到最矮加列距）取大者。
    沒有論證欄就沒有內容下限（撐滿配額的圖縮太矮時，由繪製停在建置並說出改法）。"""
    side = kw.get("side_thesis")
    floor = side_floor(t, side, side_col(t, side, bullet=True, min_w=t.layout.side_w), bullet=True, avail=ctx.avail)
    if not side:
        return floor
    nodes, edges, cols, rows = kw["nodes"], kw.get("edges") or (), kw.get("cols", 3), kw.get("rows", 3)
    placed = {nd["id"]: nd for nd in nodes}
    side_w = side_col(t, side, bullet=True, min_w=t.layout.side_w)
    graph_w = t.layout.width - side_w - t.layout.side_gap
    bands = kw.get("bands") or ()
    grid = _grid(t, placed, edges, kw.get("zones"), bands, cols, True, graph_w)
    slots = _slots(t, nodes, kw.get("pyramid"), True, grid.node_w)
    row_min = max(
        (
            _node_min_h(t, nd, grid.cw * nd.get("col_span", 1) * slots[nd["id"]][1], True)
            for nd in nodes
            if nd.get("row_span", 1) == 1
        ),
        default=2 * BOX_AIR_MIN,
    )
    r_gap = _row_gap(t, rows, _blocked_between_rows(placed, edges, grid, slots), bool(bands))
    own = (t.diagram.header_h if kw.get("col_headers") else 0.0) + rows * row_min + r_gap * (rows - 1)
    own += 2 * t.diagram.zone_pad if bands else 0.0
    return max(floor, own)


BLOCK = Block(
    name="arch_graph",
    fields={
        "req": ("nodes",),
        "opt": ("edges", "zones", "bands", "col_headers", "side_thesis", "cols", "rows", "align", "pyramid"),
        "enums": {"align": NODE_ALIGNS},
        "lists": {
            "nodes": {
                "req": ("id", "col", "row", "title"),
                "opt": (
                    "kind",
                    "sub",
                    "en",
                    "col_span",
                    "row_span",
                    "badge",
                    "badges",
                    "tfs",
                    "bfs",
                    "shape",
                    "fields",
                ),
                "kinds": ("kind",),
                "enums": {"shape": SHAPES},
                "lists": {"fields": {"req": ("name",), "opt": ("key", "type", "note")}},
            },
            "edges": {
                "req": ("from", "to"),
                "opt": ("kind", "label", "arrow", "from_side", "to_side"),
                "enums": {"kind": EDGE_KINDS, "arrow": EDGE_ARROWS, "from_side": SIDES, "to_side": SIDES},
            },
            "zones": {
                "req": ("col", "row"),
                "opt": ("col_span", "row_span", "kind", "title", "sub", "dash"),
                "kinds": ("kind",),
            },
            "bands": {
                "req": ("row", "title"),
                "opt": ("row_span", "sub", "kind"),
                "enums": {"kind": BAND_KINDS},
            },
            "side_thesis": TXT,
        },
    },
    types={
        **dict.fromkeys(("cols", "rows", "col", "row", "col_span", "row_span"), INT),
        **dict.fromkeys(("id", "en", "from", "to", "label"), STR),
        **dict.fromkeys(("key", "name", "type", "note"), STR),
        **dict.fromkeys(("tfs", "bfs"), NUM),
        "dash": BOOL,
        "col_headers": STRS,
        "pyramid": STRS,
        "badge": SCALAR,
        "badges": {"type": "array", "minItems": 1, "items": {"oneOf": [STR, INT, _BADGE]}},
    },
    draw=draw,
    outline=_outline,
    check=_check,
    floor=_floor,
    exhibit=True,
)
