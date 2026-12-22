"""`arch-graph` 的連線：先算好每條邊的路線與標籤位置（`wires`），再一次畫出（`draw_wire`）。

- 預設路線是水平、垂直或 L 型；會穿過節點、和別條線重疊，或指定了 `from-side`／`to-side` 時，改走欄距與列距的中線繞過去
  （正交繞線，同 draw.io 的 orthogonal edge 與 ELK 的 ORTHOGONAL），取長度加轉角最少的一條。
- 兩條不相干的線不共用一段路：共用了，看的人分不出哪一端接到哪一端。繞線因此可以改從方框邊上的四分之一處進出（`_PORTS`），
  和已經占住中點的線分開。只有分層圖裡收進或發自同一節點的邊刻意併成一軌。
- 標籤壓到節點、連線穿過節點、標籤被別條線劃過，都停在建置時並點名是哪條邊。
- 穿過處理層（`gates`）的直線斷成兩段：上緣收箭頭、下緣同一個 x 再出發（`through`）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from ..measure import one_line_w, text_line_h
from ..ortho import (
    EPS,
    TOL,
    Point,
    Rect,
    Segment,
    crosses,
    length,
    longest_middle,
    overlaps,
    segment_rect,
    simplify,
    strikes,
)
from ..ortho import shares as on_one_line
from ..spec import SpecError
from ..theme import Theme
from ._arch_layout import horizontal_zone_pads, plumb
from ._diagram import draw_label, draw_route

Edge = Mapping[str, Any]

#: 邊從節點哪一邊出、從哪一邊進（Graphviz 連接埠 n、e、s、w）
SIDES = ("top", "right", "bottom", "left")
_DIRECTION = {"top": (0.0, -1.0), "right": (1.0, 0.0), "bottom": (0.0, 1.0), "left": (-1.0, 0.0)}
#: 每一邊可以進出的位置（占邊長的比例），中點優先；上緣左側留給徽章
_PORTS = {"left": (0.5, 0.25, 0.75), "right": (0.5, 0.25, 0.75), "top": (0.5, 0.75), "bottom": (0.5, 0.25, 0.75)}
_PORT_MIN = 0.4  # 邊長短於此值（英吋）只用中點：再分就貼到角落

_BEND_COST = 0.6  # 每個轉角折算的長度（英吋）：路線長度相近時選轉角少的
_CROSS_COST = 2.0  # 與已畫好的連線交叉一次折算的長度（英吋）：寧可繞遠一點，也少一個交叉（同 Graphviz 的取捨）
_SHARE_COST = 4.0  # 與別條線重疊一段折算的長度（英吋）：比交叉更難讀
_PORT_COST = 0.2  # 不從中點進出折算的長度（英吋），另加偏離中點的距離：偏一點省下的路不算好處，有衝突才讓
_LABEL_COST = 4.0  # 自己的標籤會壓到東西折算的長度（英吋）
_NEAR = 0.05  # 兩條平行線近到這個距離以內就當作重疊（英吋）

_ROUTE_LABEL_H = 0.22  # 連線標籤的字框高（英吋）


def _port(t: Theme, box: Rect, side: str, at: float = 0.5) -> Point:
    """節點某一邊上的進出點，往外推 `diagram.edge-inset`：`at` 是由上而下、由左而右占邊長的比例；菱形的中點正好是頂點。"""
    x, y, w, h = box
    dx, dy = _DIRECTION[side]
    gap = t.diagram.edge_inset
    px = x + w * at if dy else x + w / 2 + dx * w / 2
    py = y + h * at if dx else y + h / 2 + dy * h / 2
    return px + dx * gap, py + dy * gap


# ---- 繞線 ----


@dataclass(frozen=True)
class _Taken:
    """圖上已經有的東西：繞線不能碰節點與別人的標籤，也盡量不和已畫好的線交叉或重疊。"""

    boxes: Sequence[Rect]
    labels: Sequence[Rect]
    lines: Sequence[Segment]  # 已定的連線：交叉要折算長度
    private: Sequence[Segment]  # 其中不能共用一段路的（分層圖裡同一端點的邊可以併成一軌，不在內）


def _route(
    t: Theme,
    ed: Edge,
    a: Rect,
    b: Rect,
    taken: _Taken,
    channels: tuple[Sequence[float], Sequence[float]],
    bounds: Rect,
    fixed: tuple[bool, bool],
) -> list[Point] | None:
    """正交繞線：從 a 的出口到 b 的入口，只走水平與垂直線，不碰任何節點（含兩端自己）與別人的標籤。

    候選路線是出口與入口各直走 `diagram.stub` 後，以一個轉角（先橫後直、先直後橫）或兩個轉角接上；兩個轉角的中段
    走欄距或列距的中線（`channels`）。取長度、轉角、交叉與重疊加總成本最小的一條；全部被擋回傳 None。
    `fixed` 是起點、終點是不是菱形這類只能從中點進出的形狀。
    """
    blocked = [*taken.boxes, a, b]
    left, top, width, height = bounds

    def inside(point: Point) -> bool:  # 繞線不出圖面：不跑到欄標題、頁面標題或右側論證欄
        x, y = point
        return left - TOL <= x <= left + width + TOL and top - TOL <= y <= top + height

    def edge_len(box: Rect, side: str) -> float:
        return box[3] if side in ("left", "right") else box[2]

    def ports(box: Rect, side: str, only_mid: bool) -> Sequence[float]:
        return (0.5,) if only_mid or edge_len(box, side) < _PORT_MIN else _PORTS[side]

    def shift(box: Rect, side: str, at: float) -> float:
        return 0.0 if at == 0.5 else _PORT_COST + abs(at - 0.5) * edge_len(box, side)

    def cost(points: Sequence[Point], shifted: float) -> float | None:
        segments = list(pairwise(points))
        if any(strikes(segments, box) for box in (*blocked, *taken.labels)):
            return None
        total = sum(map(length, segments)) + _BEND_COST * (len(segments) - 1) + shifted
        total += _CROSS_COST * sum(crosses(s, other) for s in segments for other in taken.lines)
        total += _SHARE_COST * sum(on_one_line(s, other, _NEAR) for s in segments for other in taken.private)
        if ed.get("label"):
            own = _route_label_rect(t, ed["label"], segments[0])
            if strikes(taken.lines, own) or any(overlaps(own, box) for box in (*blocked, *taken.labels)):
                total += _LABEL_COST
        return total

    best: tuple[float, list[Point]] | None = None
    for side_a in [ed["from_side"]] if ed.get("from_side") else SIDES:
        for side_b in [ed["to_side"]] if ed.get("to_side") else SIDES:
            (pdx, pdy), (qdx, qdy) = _DIRECTION[side_a], _DIRECTION[side_b]
            for at_a in ports(a, side_a, fixed[0]):
                for at_b in ports(b, side_b, fixed[1]):
                    p, q = _port(t, a, side_a, at_a), _port(t, b, side_b, at_b)
                    p1 = (p[0] + pdx * t.diagram.stub, p[1] + pdy * t.diagram.stub)
                    q1 = (q[0] + qdx * t.diagram.stub, q[1] + qdy * t.diagram.stub)
                    middles: list[list[Point]] = [[(q1[0], p1[1])], [(p1[0], q1[1])]]
                    middles += [[(x, p1[1]), (x, q1[1])] for x in channels[0]]
                    middles += [[(p1[0], y), (q1[0], y)] for y in channels[1]]
                    for middle in middles:
                        points = simplify([p, p1, *middle, q1, q])
                        if not all(inside(pt) for pt in points):
                            continue
                        total = cost(points, shift(a, side_a, at_a) + shift(b, side_b, at_b))
                        if total is not None and (best is None or total < best[0] - 1e-9):
                            best = (total, points)
    return None if best is None else best[1]


# ---- 一條邊 ----


@dataclass(frozen=True)
class Wire:
    """排好位置的一條邊：路線的轉折點、標籤的文字框與字框、阻斷「✕」的位置。"""

    edge: Edge
    points: Sequence[Point]
    mark: Point
    box: Rect | None = None  # 標籤的文字框：可以比字寬
    ink: Rect | None = None  # 標籤的字實際占的範圍：重不重疊看它
    align: PP_ALIGN = PP_ALIGN.LEFT
    anchor: MSO_ANCHOR = MSO_ANCHOR.TOP

    @property
    def segments(self) -> list[Segment]:
        return list(pairwise(self.points))


def _ink(t: Theme, label: str, box: Rect, *, centered: bool, middle: bool) -> Rect:
    """邊標籤實際佔的字框：標籤框比字寬、可以伸到節點上方，重不重疊要看字。"""
    width = one_line_w(t, label, t.type.label, True) * t.lint.safety  # 字本身的寬，不含安全係數多留的空白
    height = text_line_h(t, t.type.label)
    x, y, w, h = box
    return (x + (w - width) / 2 if centered else x, y + (h - height) / 2 if middle else y, width, height)


def _span_level(a: Mapping[str, Any], a_box: Rect, b: Mapping[str, Any], b_box: Rect) -> float | None:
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


def _direct(
    t: Theme,
    ed: Edge,
    nodes: Mapping[str, Mapping[str, Any]],
    boxes: Mapping[str, Rect],
    zones: Sequence[Mapping[str, Any]],
) -> Wire:
    """不指定出入邊時的預設路線：水平、垂直，或 L 型（由起點左右側水平連至終點中線，再垂直進入終點）。"""
    a, b = boxes[ed["from"]], boxes[ed["to"]]
    (ax, ay, aw, ah), (bx, by, bw, bh) = a, b
    blocked, label = ed.get("kind") == "blocked", ed.get("label")
    level = _span_level(nodes[ed["from"]], a, nodes[ed["to"]], b)
    if level is not None or abs((ay + ah / 2) - (by + bh / 2)) < 0.25:  # 水平連線
        y = (ay + ah / 2 + by + bh / 2) / 2 if level is None else level
        lp, rp = horizontal_zone_pads(t, nodes[ed["from"]], nodes[ed["to"]], zones)
        x1, x2 = (
            (ax + aw + t.diagram.edge_inset, bx - t.diagram.edge_inset)
            if bx > ax
            else (ax - t.diagram.edge_inset, bx + bw + t.diagram.edge_inset)
        )
        gap_left, gap_right = (ax + aw if bx > ax else bx + bw) + lp, max(ax, bx) - rp
        box = (gap_left - 0.22, y - (0.34 if blocked else 0.28), (gap_right - gap_left) + 0.44, 0.22)
        wire = Wire(ed, [(x1, y), (x2, y)], ((gap_left + gap_right) / 2, y), box, align=PP_ALIGN.CENTER)
    elif (x := plumb(a, b)) is not None:  # 垂直連線
        y1, y2 = (
            (ay + ah + t.diagram.edge_inset, by - t.diagram.edge_inset)
            if by > ay
            else (ay - t.diagram.edge_inset, by + bh + t.diagram.edge_inset)
        )
        box = (x + (0.16 if blocked else 0.08), min(y1, y2), 1.80, abs(y2 - y1))
        wire = Wire(ed, [(x, y1), (x, y2)], (x, (y1 + y2) / 2), box, anchor=MSO_ANCHOR.MIDDLE)
    else:
        y, mid = ay + ah / 2, bx + bw / 2
        x1 = (ax + aw + 0.02) if mid > ax + aw / 2 else (ax - 0.02)
        y2 = (by - t.diagram.edge_inset) if by > ay else (by + bh + t.diagram.edge_inset)
        box = (min(x1, mid), y - 0.25, abs(mid - x1), 0.22)
        wire = Wire(ed, [(x1, y), (mid, y), (mid, y2)], (mid, (y + y2) / 2), box, align=PP_ALIGN.CENTER)
    if not label:
        return Wire(ed, wire.points, wire.mark)
    ink = _ink(t, label, box, centered=wire.align == PP_ALIGN.CENTER, middle=wire.anchor == MSO_ANCHOR.MIDDLE)
    return Wire(ed, wire.points, wire.mark, box, ink, wire.align, wire.anchor)


def _route_label_rect(t: Theme, label: str, first: Segment) -> Rect:
    """繞線的標籤放在出口第一段旁：橫段寫在線上方、直段寫在線右側，從出口算起。寬度照 lint 估寬留足。"""
    w = one_line_w(t, label, t.type.label, True) + 0.02
    (x1, y1), (x2, y2) = first
    if abs(y1 - y2) < EPS:
        x = x1 + t.diagram.route_label_gap if x2 > x1 else x1 - t.diagram.route_label_gap - w
        return x, y1 - _ROUTE_LABEL_H - 0.03, w, _ROUTE_LABEL_H
    y = y1 + t.diagram.route_label_gap if y2 > y1 else y1 - t.diagram.route_label_gap - _ROUTE_LABEL_H
    return x1 + t.diagram.route_label_gap, y, w, _ROUTE_LABEL_H


def _routed(t: Theme, ed: Edge, points: Sequence[Point]) -> Wire:
    """繞線：標籤在出口第一段旁，阻斷「✕」在最長一段的中點。"""
    segments = list(pairwise(points))
    mark = longest_middle(segments)
    if not (label := ed.get("label")):
        return Wire(ed, points, mark)
    box = _route_label_rect(t, label, segments[0])
    leftward = segments[0][1][0] < segments[0][0][0] - EPS
    return Wire(ed, points, mark, box, box, PP_ALIGN.RIGHT if leftward else PP_ALIGN.LEFT)


# ---- 檢查 ----


def _through_other_node(wire: Wire, boxes: Mapping[str, Rect]) -> str | None:
    """連線穿過的第一個節點（兩端以外）；沒有就回 None。"""
    ends = (wire.edge["from"], wire.edge["to"])
    for node_id, box in boxes.items():
        if node_id not in ends and strikes(wire.segments, box):
            return node_id
    return None


def _check_clear(wire: Wire, boxes: Mapping[str, Rect], titles: Mapping[str, str], zones: Sequence[Rect]) -> None:
    """字不能被擋住：邊的標籤不能壓到任何節點或區域邊框，連線不能穿過兩端以外的節點。"""
    ed, label = wire.edge, wire.ink
    name = f"邊 {ed['from']}→{ed['to']}"
    if label is not None:
        for node_id, node in boxes.items():
            if overlaps(label, node):
                raise SpecError(
                    f"{name} 的標籤「{ed['label']}」會壓到節點「{titles[node_id]}」：縮短標籤或調整節點位置"
                )
    if hit := _through_other_node(wire, boxes):
        raise SpecError(f"{name} 的連線穿過節點「{titles[hit]}」：調整節點位置")
    if label is None:
        return
    lx, ly, lw, lh = label
    for zx, zy, zw, zh in zones:
        if ly >= zy + zh - TOL or zy >= ly + lh - TOL:
            continue
        for border in (zx, zx + zw):
            if lx < border + TOL and lx + lw > border - TOL:
                raise SpecError(f"{name} 的標籤「{ed['label']}」會壓到區域邊框：縮短標籤或調整區域位置")


def _check_labels_unstruck(wires: Sequence[Wire]) -> None:
    """邊的標籤不能被任何一條連線劃過（含併成一軌的其他邊）：字上面壓著線就讀不到。"""
    for wire in wires:
        for other in wires:
            if wire.ink is not None and strikes(other.segments, wire.ink):
                ed, by = wire.edge, other.edge
                raise SpecError(
                    f"邊 {ed['from']}→{ed['to']} 的標籤「{ed['label']}」被邊 {by['from']}→{by['to']} 的連線劃過："
                    "拿掉標籤、把字寫進節點副標，或調整節點位置"
                )


# ---- 整張圖的邊 ----


def _layer_ports(ed: Edge, boxes: Mapping[str, Rect]) -> Edge:
    """分層圖裡跨層的邊一律上下進出：規格沒寫出入邊、又拉不成垂直線時補上，線才走在層與層之間、不從側邊切過整層。"""
    a, b = boxes[ed["from"]], boxes[ed["to"]]
    if ed.get("from_side") or ed.get("to_side") or plumb(a, b) is not None:
        return ed
    if a[1] + a[3] <= b[1] + TOL:
        return {**ed, "from_side": "bottom", "to_side": "top"}
    if b[1] + b[3] <= a[1] + TOL:
        return {**ed, "from_side": "top", "to_side": "bottom"}
    return ed


def _joins(a: Edge, b: Edge) -> bool:
    """兩條邊發自或收進同一個節點。"""
    return a["from"] == b["from"] or a["to"] == b["to"]


def wires(
    t: Theme,
    edges: Sequence[Edge],
    nodes: Mapping[str, Mapping[str, Any]],
    boxes: Mapping[str, Rect],
    *,
    zones: Sequence[Mapping[str, Any]],
    zone_boxes: Sequence[Rect],
    channels: tuple[Sequence[float], Sequence[float]],
    bounds: Rect,
    layered: bool,
) -> list[Wire]:
    """每條邊的路線與標籤，依規格的順序。直線先占位，L 型次之，其餘照已占的線與標籤繞過去。

    `layered` 是分層圖：跨層的邊上下進出，收進或發自同一節點的邊在層間併成一軌。
    """
    for ed in edges:
        for end in ("from", "to"):
            if ed[end] not in boxes:
                raise SpecError(
                    f"邊 {ed['from']}→{ed['to']} 的 {end} 不是節點 id：{ed[end]}（節點：{', '.join(boxes)}）"
                )
    if layered:
        edges = [_layer_ports(ed, boxes) for ed in edges]
    done: dict[int, Wire] = {}

    def private(i: int) -> list[Segment]:
        """第 i 條邊不能共用路段的連線；不同 kind（如阻斷紅虛線與正常實線）不共軌，避免顏色互疊。"""
        kind_i = edges[i].get("kind")
        return [
            s
            for w in done.values()
            if not (layered and _joins(edges[i], w.edge) and w.edge.get("kind") == kind_i)
            for s in w.segments
        ]

    free = [i for i, ed in enumerate(edges) if not (ed.get("from_side") or ed.get("to_side"))]
    plain = {i: _direct(t, edges[i], nodes, boxes, zones) for i in free}
    for i in sorted(free, key=lambda i: len(plain[i].points)):  # 直線在前、L 型在後，同類照規格的順序
        bent = len(plain[i].points) > 2
        if _through_other_node(plain[i], boxes) is None and not (
            bent and any(on_one_line(s, other, _NEAR) for s in plain[i].segments for other in private(i))
        ):
            done[i] = plain[i]
    for i, ed in enumerate(edges):
        if i not in done:
            done[i] = _detour(t, ed, nodes, boxes, plain.get(i), done.values(), private(i), channels, bounds)
    out = [done[i] for i in range(len(edges))]
    titles = {node_id: str(nd["title"]) for node_id, nd in nodes.items()}
    for wire in out:
        _check_clear(wire, boxes, titles, zone_boxes)
    _check_labels_unstruck(out)
    return out


def _detour(
    t: Theme,
    ed: Edge,
    nodes: Mapping[str, Mapping[str, Any]],
    boxes: Mapping[str, Rect],
    plain: Wire | None,
    done: Any,
    private: Sequence[Segment],
    channels: tuple[Sequence[float], Sequence[float]],
    bounds: Rect,
) -> Wire:
    """繞過節點與已占的線；避開標籤就沒有路時，先不管標籤（由 `_check_labels_unstruck` 點名是哪兩條邊）。"""
    others = [box for node_id, box in boxes.items() if node_id not in (ed["from"], ed["to"])]
    lines = [s for w in done for s in w.segments]
    inks = [w.ink for w in done if w.ink is not None]
    shaped = (nodes[ed["from"]].get("shape", "box") != "box", nodes[ed["to"]].get("shape", "box") != "box")
    for labels in (inks, []):
        taken = _Taken(others, labels, lines, private)
        points = _route(t, ed, boxes[ed["from"]], boxes[ed["to"]], taken, channels, bounds, shaped)
        if points is not None:
            return _routed(t, ed, points)
    if plain is not None:  # 沒有繞道：照預設路線畫，由 _check_clear 指出穿過哪個節點
        return plain
    raise SpecError(
        f"邊 {ed['from']}→{ed['to']} 從 {ed.get('from_side') or '任一邊'} 出、從 {ed.get('to_side') or '任一邊'} 進，"
        "找不到不穿過節點的路線：調整節點位置或改指定出入的邊"
    )


def through(wires: Sequence[Wire], gates: Sequence[Rect], boxes: Mapping[str, Rect]) -> list[Wire]:
    """連線穿過處理層時斷成兩段：進去收一個箭頭，出來再畫一段。

    通往同一個節點的幾條邊，出來後併成對準該節點中心的一支箭頭：幾筆進、一個結果出；來源靠上下對齊辨認。
    只能直著穿過；在處理層裡轉彎或停下，或帶標籤、雙向、阻斷「✕」的邊停在建置。
    """
    out: list[Wire] = []
    exits: dict[tuple[str, str | None], list[Wire]] = {}
    for wire in wires:
        name = f"邊 {wire.edge['from']}→{wire.edge['to']}"
        parts = [[wire.points[0]]]
        for p, q in wire.segments:
            down = q[1] >= p[1]
            for box in sorted(gates, key=lambda g: g[1], reverse=not down):
                if not overlaps(segment_rect((p, q)), box):
                    continue
                top, bottom = box[1], box[1] + box[3]
                if abs(p[0] - q[0]) > TOL or min(p[1], q[1]) >= top or max(p[1], q[1]) <= bottom:
                    raise SpecError(f"{name} 只能直著穿過處理層：讓起點和終點落在它的上下兩側、同一欄")
                enter, leave = (top, bottom) if down else (bottom, top)  # 貼著框線進出，整段都看得到
                parts[-1].append((p[0], enter))
                parts.append([(p[0], leave)])
            parts[-1].append(q)
        if len(parts) == 1:
            out.append(wire)
            continue
        if wire.edge.get("label") or wire.edge.get("kind") == "blocked" or wire.edge.get("arrow") == "both":
            raise SpecError(f"{name} 穿過處理層，不寫標籤、不用雙向與 blocked：改寫進節點副標")
        *inner, tail = [Wire(wire.edge, points, wire.mark) for points in parts]
        out.extend(inner)
        exits.setdefault((wire.edge["to"], wire.edge.get("kind")), []).append(tail)
    for (target, _), tails in exits.items():
        x, _, w, _ = boxes[target]
        trunk = ((x + w / 2, tails[0].points[0][1]), (x + w / 2, tails[0].points[-1][1]))
        others = [box for node_id, box in boxes.items() if node_id != target]
        if len(tails) > 1 and not any(strikes([trunk], box) for box in others):
            tails = [Wire(tails[0].edge, trunk, tails[0].mark)]
        out.extend(tails)
    return out


def draw_wire(t: Theme, slide: Any, wire: Wire) -> None:
    """畫一條邊與它的標籤。"""
    kind = wire.edge.get("kind")
    draw_route(t, slide, wire.points, kind, wire.edge.get("arrow", "forward"), wire.mark)
    if wire.box is not None:
        draw_label(t, slide, wire.box, wire.edge["label"], kind, wire.align, wire.anchor)
