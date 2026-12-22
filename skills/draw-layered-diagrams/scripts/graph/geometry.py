"""節點圖的幾何：方框、連線走法（一段、轉角、三段、ㄩ字回路）、箭頭與標籤的外框，以及節點、群組與層名的尺寸。"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise

from base import width
from design import DESIGN

G = DESIGN.graph
# 群組框內距由最長的箭頭推得：從外面接到成員的箭頭要整支落在框線內，和框線之間還看得到一小段線身
GROUP_PAD = max(weight.head for weight in G.edge.weight) + G.group.run


def weight_of(edge: dict):
    """連線的線寬、箭頭長與箭頭半寬。"""
    return getattr(G.edge.weight, edge["weight"])


# ---------- 幾何 ----------


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    def hits(self, other: Box, gap: float = 0.0) -> bool:
        return (
            self.x < other.x + other.w + gap
            and other.x < self.x + self.w + gap
            and self.y < other.y + other.h + gap
            and other.y < self.y + self.h + gap
        )

    def crossed_by(self, p, q, gap: float) -> bool:
        """水平或垂直線段是否進到「外擴 gap」的方框內部（gap 為負代表內縮）。"""
        left, right = self.x - gap, self.x + self.w + gap
        top, bottom = self.y - gap, self.y + self.h + gap
        (ax, ay), (bx, by) = p, q
        return min(ax, bx) < right and max(ax, bx) > left and min(ay, by) < bottom and max(ay, by) > top

    def port(self, side: str, t: float) -> tuple[float, float]:
        if side in ("top", "bottom"):
            return self.x + self.w * t, self.y if side == "top" else self.y + self.h
        return self.x if side == "left" else self.x + self.w, self.y + self.h * t


def auto_sides(a: Box, b: Box) -> tuple[str, str]:
    # 上下有重疊、左右分開就是左右相接；群組外框因為有標題，中心不會和同列節點同高
    level = min(a.y + a.h, b.y + b.h) - max(a.y, b.y) > min(a.h, b.h) / 2
    if level and (a.x + a.w < b.x or b.x + b.w < a.x):
        return ("right", "left") if a.cx < b.cx else ("left", "right")
    return ("bottom", "top") if a.cy < b.cy else ("top", "bottom")


def plan(edge: dict, boxes: dict[str, Box]) -> tuple[str, tuple, tuple, object]:
    """解析兩端接在哪一點，回傳走法：straight（一段）、corner（轉一次彎）、z（三段，中段位置待定）、
    loop（ㄩ字回路，深度待定），以及待定那一段的方向資訊。"""
    (a_id, a_side, a_t), (b_id, b_side, b_t) = edge["from"], edge["to"]
    a, b = boxes[a_id], boxes[b_id]
    auto_a, auto_b = auto_sides(a, b)
    a_side, b_side = a_side or auto_a, b_side or auto_b
    vertical_a, vertical_b = a_side in ("top", "bottom"), b_side in ("top", "bottom")
    start = a.port(a_side, 0.5 if a_t is None else a_t)
    end = b.port(b_side, 0.5 if b_t is None else b_t)

    if vertical_a == vertical_b and a_side != b_side:
        # 能拉直就拉直：沒指定位置的那一端移到另一端正對面
        axis = 0 if vertical_a else 1
        lo_a, len_a = (a.x, a.w) if vertical_a else (a.y, a.h)
        lo_b, len_b = (b.x, b.w) if vertical_a else (b.y, b.h)
        inset = G.edge.port_inset
        target = None
        if a_t is None and b_t is None:
            low, high = max(lo_a, lo_b) + inset, min(lo_a + len_a, lo_b + len_b) - inset
            if low <= high:
                target = (max(lo_a, lo_b) + min(lo_a + len_a, lo_b + len_b)) / 2
        elif a_t is None and lo_a + inset <= end[axis] <= lo_a + len_a - inset:
            target = end[axis]
        elif b_t is None and lo_b + inset <= start[axis] <= lo_b + len_b - inset:
            target = start[axis]
        if target is not None:
            start = (target, start[1]) if vertical_a else (start[0], target)
            end = (target, end[1]) if vertical_a else (end[0], target)
        if abs(start[axis] - end[axis]) < 0.5:
            return "straight", start, end, None
        return "z", start, end, vertical_a

    if a_side == b_side:
        sign = 1 if a_side in ("bottom", "right") else -1
        return "loop", start, end, (sign, vertical_a)
    return "corner", start, end, vertical_a


def shape(kind: str, start, end, info, value: float | None) -> list[tuple[float, float]]:
    """依走法畫出折線頂點；z 的 value 是中段的絕對座標，loop 的 value 是往外凸出的深度。"""
    if kind == "straight":
        return [start, end]
    if kind == "corner":
        return [start, (start[0], end[1]) if info else (end[0], start[1]), end]
    if kind == "z":
        if info:
            return [start, (start[0], value), (end[0], value), end]
        return [start, (value, start[1]), (value, end[1]), end]
    sign, vertical = info
    axis = 1 if vertical else 0
    far = (max if sign == 1 else min)(start[axis], end[axis]) + sign * value
    if vertical:
        return [start, (start[0], far), (end[0], far), end]
    return [start, (far, start[1]), (far, end[1]), end]


def route(edge: dict, boxes: dict[str, Box]) -> list[tuple[float, float]]:
    """引擎找走法的起點：相對的兩邊走一或三段（中段在兩端正中），相鄰的兩邊轉一次彎，同一邊繞成ㄩ字形。"""
    kind, start, end, info = plan(edge, boxes)
    value = None
    if kind == "z":
        axis = 1 if info else 0
        value = (start[axis] + end[axis]) / 2
    elif kind == "loop":
        value = G.edge.loop_depth
    return shape(kind, start, end, info, value)


def segments(points):
    return list(pairwise(points))


def seg_len(p, q) -> float:
    return abs(p[0] - q[0]) + abs(p[1] - q[1])


def horizontal(p, q) -> bool:
    return abs(p[1] - q[1]) < 0.5


def pill_size(edge: dict) -> tuple[float, float]:
    style, lines = G.pill, edge["label"]
    return max(width(s, style.size, True) for s in lines) + style.pad, len(lines) * style.line_h + style.pad_v


def at_length(points, along: float) -> tuple[float, float]:
    """沿折線走 along 像素後的位置。"""
    for p, q in segments(points):
        size = seg_len(p, q)
        if along <= size:
            f = along / size if size else 0
            return p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f
        along -= size
    return points[-1]


def default_spot(points) -> float:
    """標籤的起點偏好：最長那一段的中點（以沿線距離表示）。"""
    best, offset, spot = -1.0, 0.0, 0.0
    for p, q in segments(points):
        size = seg_len(p, q)
        if size > best:
            best, spot = size, offset + size / 2
        offset += size
    return spot


def pill_box(edge: dict, points) -> Box:
    """標籤放在最長那一段的中點：找不到乾淨位置時用它，讓守門照實回報壓到什麼。"""
    x, y = at_length(points, default_spot(points))
    w, h = pill_size(edge)
    return Box(x - w / 2, y - h / 2, w, h)


def same_port(a: dict, pa, b: dict, pb) -> bool:
    """兩條線從同一點出發或進到同一點：分岔與匯流，允許共用線段。"""
    ends_a, ends_b = (pa[0], pa[-1]), (pb[0], pb[-1])
    return any(seg_len(p, q) < 1 for p in ends_a for q in ends_b)


def overlap_length(p, q, r, s) -> float:
    """兩條平行線段幾乎重疊時的重疊長度。"""
    for axis, other in ((0, 1), (1, 0)):
        if abs(p[other] - q[other]) < 0.5 and abs(r[other] - s[other]) < 0.5 and abs(p[other] - r[other]) < G.guard.overlap_near:
            return min(max(p[axis], q[axis]), max(r[axis], s[axis])) - max(min(p[axis], q[axis]), min(r[axis], s[axis]))
    return 0.0


def arrow_tips(edge: dict, points) -> list:
    """每個箭頭給「進到箭尖的那一段」：(起點, 箭尖)。"""
    ends = [points[-2:]] if edge["arrow"] != "none" else []
    return ends + ([points[1::-1]] if edge["arrow"] == "both" else [])


def head_box(edge: dict, tail, tip) -> Box:
    """箭頭三角形的外框。"""
    _, size, half = weight_of(edge)
    ux, uy = direction(tail, tip)
    bx, by = tip[0] - ux * size, tip[1] - uy * size
    xs, ys = (tip[0], bx - uy * half, bx + uy * half), (tip[1], by + ux * half, by - ux * half)
    return Box(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def crossings(edges: list, paths: list) -> list[list[tuple[float, float]]]:
    """每條線的橫段上，要畫跳線弧的點。"""
    hops: list[list[tuple[float, float]]] = [[] for _ in paths]
    room = G.edge.hop + G.edge.hop_air
    for i, pa in enumerate(paths):
        for p, q in segments(pa):
            if not horizontal(p, q):
                continue
            for j, pb in enumerate(paths):
                if i == j or same_port(edges[i], pa, edges[j], pb):
                    continue
                for r, s in segments(pb):
                    if horizontal(r, s):
                        continue
                    x, y = r[0], p[1]
                    if min(p[0], q[0]) + room < x < max(p[0], q[0]) - room and min(r[1], s[1]) < y < max(r[1], s[1]):
                        hops[i].append((x, y))
    return hops


def direction(p, q) -> tuple[float, float]:
    size = seg_len(p, q) or 1
    return (q[0] - p[0]) / size, (q[1] - p[1]) / size


def node_height(node: dict) -> int:
    if node["block"]:
        return 0  # 箭頭跟著同列其他節點的高度
    if node["bullets"]:
        return G.bullets.head_h + G.bullets.item_h * len(node["bullets"]) + G.bullets.tail
    count = len(node["text"])
    extra = G.node.divider.room if node["divider"] else 0
    if node["callout"]:
        return count * G.callout.line_h + G.callout.pad + extra
    known = max(G.node.height)
    return G.node.height[min(count, known)] + max(0, count - known) * G.node.line_h + extra


def line_ys(node: dict) -> list[float]:
    """各行相對於內容頂端的基線；分隔線以下的行往下讓出分隔線的空間。"""
    count = len(node["text"])
    if node["callout"]:
        ys = [G.callout.pad / 2 + k * G.callout.line_h + G.callout.baseline for k in range(count)]
    else:
        known = max(G.node.baseline)
        base = G.node.baseline[min(count, known)]
        ys = [*base, *(base[-1] + G.node.line_h * n for n in range(1, count - known + 1))]
    return [y + G.node.divider.room if node["divider"] and k >= node["divider"] else y for k, y in enumerate(ys)]


def group_box(group: dict, boxes: dict[str, Box]) -> Box:
    inner = [boxes[name] for name in group["wraps"]]
    left, right = min(b.x for b in inner), max(b.x + b.w for b in inner)
    top, bottom = min(b.y for b in inner), max(b.y + b.h for b in inner)
    title_h = G.group.title_h
    return Box(left - GROUP_PAD, top - title_h, right - left + 2 * GROUP_PAD, bottom - top + title_h + GROUP_PAD)


def label_lines(band: dict) -> list[tuple[str, int, bool, int, int]]:
    """層名面板的各行：文字、字級、是否用層色（否則是說明灰）、字重、行高。只看結構、不看品牌，排版也用它算高度。"""
    name, en, note = G.label.name, G.label.en, G.label.note
    lines = [(s, name.size, True, name.weight, name.line_h) for s in band["name"]]
    for k, s in enumerate(band["en"], 1):
        lines.append((s, en.size, True, en.weight, en.last_line_h if k == len(band["en"]) else en.line_h))
    if band["note"]:
        lines.append((band["note"], note.size, False, note.weight, note.line_h))
    return lines


def header_lines(band: dict) -> list[tuple[str, int, int, float]]:
    """層內標題版型的各行：文字、字級、字重、相對層頂的基線。"""
    name, en = G.header.name, G.header.en
    lines = [(s, name.size, name.weight, name.baseline + name.line_h * k) for k, s in enumerate(band["name"])]
    start = name.baseline + name.line_h * len(lines) + en.before
    return lines + [(s, en.size, en.weight, start + en.line_h * k) for k, s in enumerate(band["en"])]


def header_box(band: dict, x0: float, x1: float, y: float) -> Box:
    lines = header_lines(band)
    w = max(width(s, size, True) for s, size, _, _ in lines)
    left = (x0 + x1 - w) / 2 if band["title_align"] == "center" else x0 + G.header.inset + G.header.text_indent
    return Box(left, y + G.header.box_top, w, lines[-1][3] - G.header.box_cut)

