"""自動版面：作者只決定節點在哪一層、哪一列、哪幾欄（at）與誰連到誰、接哪一邊；其餘由這裡算。

畫布寬（放得下所有文字的最小寬，pipeline 決定）、長標題斷行、三段折線的中段、ㄩ字回路的深度、L 形線的接點、
側欄對齊同高的層或節點、標籤沿線的位置，以及層內上下留白、列距與層間距。
找位置用的是 guard 的同一組判斷式，守門仍是最後一道關。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from base import HEAD_Y, LABEL_GAP, LABEL_W, MARGIN, width

from .geometry import (
    Box,
    arrow_tips,
    auto_sides,
    default_spot,
    direction,
    group_box,
    head_box,
    header_box,
    header_lines,
    horizontal,
    label_lines,
    node_height,
    pill_box,
    pill_size,
    plan,
    route,
    same_port,
    seg_len,
    segments,
    shape,
)
from .guard import (
    ARROW_RUN,
    FRAME_GAP,
    LABEL_LINE_GAP,
    LABEL_NODE_GAP,
    PANEL_AIR,
    arrow_too_short,
    clear_of_frame,
    edge_hits_box,
    in_panel,
    inside,
    pill_hits_head,
    pill_hits_node,
    pill_hits_pill,
    pill_on_line,
    stacked,
)
from .style import (
    BAND_GAP,
    BAND_MIN_H,
    BAND_PAD,
    DEPTH,
    GROUP_PAD,
    GROUP_TITLE_H,
    OPEN_INSET,
    RAIL_GAP,
    RAIL_W,
    ROW_GAP,
    TEXT_INSET,
    TITLE_STYLE,
    WEIGHTS,
)

# 平行的線至少相隔、走線離層框邊線至少、每個交叉的代價、走線貼著節點的代價
LANE, FRAME_AIR, CROSS_COST, HUG_COST = 28, 20, 40, 10
# L 形線的接點：離別條線的端點至少這麼遠；每像素線長的代價；接點從邊的正中移到盡頭的代價。
# 偏離正中按邊長折算：長邊上轉角靠近目標、線短一大截，值得移；短邊省不了幾像素，就從正中接。
# 橫段短於 STUB_RUN 時，落在節點列的代價按長度折算：只是進框前的一小截，不會夾在節點之間
PORT_AIR, LENGTH_COST, CENTER_COST, STUB_RUN = 60, 0.04, 8, 200
# ㄩ字回路外側到層框、層內標題到下方節點、群組外框到層框或鄰列的空氣
LOOP_AIR, HEADER_AIR, GROUP_AIR = 20, 28, 16
# 沒有連線經過的層間距；放不下時每次至少加大多少；最多重排幾輪
EMPTY_GAP, GROW_MIN, PASSES = 24, 12, 16
# 沒有箭頭的那一端，轉折至少離它這麼遠
BARE_END = 14
# 找標籤位置的步距；中段與回路深度先粗找、再在最佳值附近細找
LABEL_STEP, COARSE, LOOP_MAX = 4, 6, 200
# 自動放標籤時比守門多留的空氣；標籤離自己這條線的轉角至少多遠
COMFORT, CORNER_AIR = 6, 6
# 標籤偏好：兩側各留多少就算寬裕；離預設位置每像素扣多少
ROOM_CAP, DRIFT = 30, 0.02
# 斷行：不放在行首的標點、不放在行尾的標點
NO_START = set("）」』、，。：；／・)]},.:;!?")
NO_END = set("（「『([{")
JOINERS = set("與和及或的")


def wrap_title(s: str, size: int, room: float) -> list[str]:
    """標題一行放不下時斷成兩行。斷點分三級：空白與標點、「與和及或的」之後、任兩個中文字之間；
    取放得下的最高一級，同級裡挑兩行較寬那行最窄的。兩行還是放不下就維持一行，交給溢字守門。"""
    if width(s, size, True) <= room:
        return [s]
    best = None
    for i in range(1, len(s)):
        prev, nxt = s[i - 1], s[i]
        if nxt in NO_START or prev in NO_END:
            continue
        if " " in (prev, nxt) or prev in NO_START or nxt in NO_END:
            tier = 0
        elif prev in JOINERS:
            tier = 1
        elif ord(prev) >= 0x2E80 or ord(nxt) >= 0x2E80:
            tier = 2
        else:
            continue  # 英數字中間不斷
        a, b = s[:i].rstrip(), s[i:].lstrip()
        wa, wb = width(a, size, True), width(b, size, True)
        if not a or not b or max(wa, wb) > room:
            continue
        # 同樣寬時讓上行長一點
        cost = (tier, max(wa, wb), wa < wb)
        if best is None or cost < best[0]:
            best = (cost, [a, b])
    return best[1] if best else [s]


def columns(m: dict, w: int) -> tuple[float, float, float, float]:
    """層框左右緣、內容區起點與每欄寬。"""
    sides = {rail["side"] for rail in m["rails"]}
    x0 = MARGIN + (RAIL_W + RAIL_GAP if "left" in sides else 0)
    x1 = w - MARGIN - (RAIL_W + RAIL_GAP if "right" in sides else 0)
    open_style = m["labels"] == "top"
    cx0 = x0 + (OPEN_INSET if open_style else LABEL_W + LABEL_GAP)
    unit = (x1 - (OPEN_INSET if open_style else LABEL_GAP) - cx0) / m["grid"]
    return x0, x1, cx0, unit


def _wrapped(node: dict, room: float) -> dict:
    """標題放不下就斷成兩行，accent 與 divider 的行號跟著往後移；旁註各行同字級、條列面板與大型箭頭沒有標題行，不斷。"""
    if node["block"] or node["bullets"] or node["callout"]:
        return {**node, "title_lines": 1}
    lines = wrap_title(node["text"][0], TITLE_STYLE[0], room)
    if len(lines) == 1:
        return {**node, "title_lines": 1}
    accent = ([1, 2] if 1 in node["accent"] else []) + [k + 1 for k in node["accent"] if k > 1]
    divider = node["divider"] + 1 if node["divider"] else None
    return {**node, "text": lines + node["text"][1:], "title_lines": 2, "accent": accent, "divider": divider}


def prepare(m: dict, w: int) -> dict:
    """依畫布寬斷好長標題，回傳繪圖用的模型副本。"""
    _, _, _, unit = columns(m, w)
    bands = []
    for band in m["bands"]:
        rows = []
        for row in band["rows"]:
            out = []
            for node in row:
                inset = TEXT_INSET + 14 if node.get("align") == "left" else 20
                out.append(_wrapped(node, node["at"][1] * unit - inset))
            rows.append(out)
        bands.append({**band, "rows": rows})
    rails = []
    for rail in m["rails"]:
        if rail["title_lines"] is None:
            lines = wrap_title(rail["text"][0], TITLE_STYLE[0], RAIL_W - 54)
            rail = {**rail, "text": lines + rail["text"][1:], "title_lines": len(lines)}
        rails.append(rail)
    return {**m, "width": w, "bands": bands, "rails": rails}


@dataclass
class Layout:
    w: int
    x0: float
    x1: float
    open_style: bool
    boxes: dict  # 節點、群組、側欄與層內標題：連線與標籤都要避開
    ports: dict  # 層框：只當連線的接點，不擋線
    nodes: dict
    members: dict  # 群組 id → 成員 id
    groups: list
    frames: list  # (頂, 高, 層, 層號)
    regions: list  # (空間鍵, 上緣, 下緣)：層內留白、列距與層間距；節點列的鍵是 None
    bottom: float

    @property
    def area(self) -> Box:
        return Box(0, HEAD_Y, self.w, self.bottom + 14 - HEAD_Y)

    @property
    def band_frames(self) -> list[Box]:
        return [Box(self.x0, top, self.x1 - self.x0, height) for top, height, _, _ in self.frames]

    @property
    def panel_right(self) -> float:
        return -1e9 if self.open_style else self.x0 + LABEL_W

    def region(self, y: float):
        return next((r for r in self.regions if r[1] <= y <= r[2]), None)


def _owners(m: dict) -> dict[str, int]:
    """節點、群組與層 id 各在第幾層（從 0 起）；側欄跨多層，不列。"""
    owner = {}
    for i, band in enumerate(m["bands"]):
        if band["id"]:
            owner[band["id"]] = i
        for row in band["rows"]:
            for node in row:
                owner[node["id"]] = i
        for group in band["groups"]:
            owner[group["id"]] = i
    return owner


def _above(i: int, r: int) -> tuple:
    return ("pad", i, 0) if r == 0 else ("row", i, r - 1)


def _below(i: int, r: int, rows: int) -> tuple:
    return ("pad", i, 1) if r == rows - 1 else ("row", i, r)


def _slot(slots: list[dict], key: tuple) -> float:
    kind, i, *rest = key
    return slots[i]["gap"] if kind == "gap" else slots[i][kind][rest[0]]


def _grow(slots: list[dict], key: tuple, value: float) -> bool:
    """把空間加大到 value；不縮小，上限 400。"""
    kind, i, *rest = key
    value = min(400, math.ceil(value))
    if value <= _slot(slots, key) + 0.5:
        return False
    if kind == "gap":
        slots[i]["gap"] = value
    else:
        slots[i][kind][rest[0]] = value
    return True


def initial_slots(m: dict) -> list[dict]:
    """各層可調的空間從預設起；群組外框的標題列與內距先讓出來，其他放不下的再逐輪加大。"""
    owner = _owners(m)
    spans = [
        (min(owner[e["from"][0]], owner[e["to"][0]]), max(owner[e["from"][0]], owner[e["to"][0]]))
        for e in m["edges"] if e["from"][0] in owner and e["to"][0] in owner
    ]
    slots = []
    for i, band in enumerate(m["bands"]):
        crossed = any(lo <= i < hi for lo, hi in spans)
        slots.append({
            "pad": [BAND_PAD, BAND_PAD],
            "row": [ROW_GAP] * max(0, len(band["rows"]) - 1),
            "gap": BAND_GAP if crossed else EMPTY_GAP,
        })
    for i, band in enumerate(m["bands"]):
        row_of = {node["id"]: r for r, row in enumerate(band["rows"]) for node in row}
        for group in band["groups"]:
            rows = sorted(row_of[n] for n in group["wraps"])
            _grow(slots, _above(i, rows[0]), GROUP_TITLE_H + GROUP_AIR)
            _grow(slots, _below(i, rows[-1], len(band["rows"])), GROUP_PAD + GROUP_AIR)
    return slots


def arrange(m: dict, slots: list[dict]) -> Layout:
    """照各層的空間由上而下擺節點、群組、側欄與層內標題。"""
    w = m["width"]
    x0, x1, cx0, unit = columns(m, w)
    open_style = m["labels"] == "top"
    boxes: dict[str, Box] = {}
    nodes: dict[str, dict] = {}
    members: dict[str, tuple] = {}
    groups, frames, regions = [], [], []
    y = HEAD_Y
    count = len(m["bands"])
    for i, band in enumerate(m["bands"], 1):
        slot = slots[i - 1]
        heights = [max(node_height(n) for n in row) if row else 0 for row in band["rows"]]
        content = sum(heights) + sum(slot["row"][: max(0, len(heights) - 1)])
        top, bottom = slot["pad"]
        if open_style:
            label_height = header_lines(band)[-1][3] + 24 if band["name"] else 0
        else:
            label_height = sum(line[4] for line in label_lines(band)) + 24
        height = max(0 if open_style else BAND_MIN_H, content + top + bottom, label_height)
        if open_style and band["name"]:
            boxes[f"header:{i}"] = header_box(band, x0, x1, y)
        ry = y + top + (height - content - top - bottom) / 2
        edge_y = y
        for r, (row, row_h) in enumerate(zip(band["rows"], heights, strict=True)):
            regions.append((_above(i - 1, r), edge_y, ry))
            regions.append((None, ry, ry + row_h))
            for node in row:
                col, span = node["at"]
                # 旁註照自己的行數取高，不跟著同列的方塊拉高
                height_here = node_height(node) if not node["block"] and node["callout"] else row_h
                boxes[node["id"]] = Box(cx0 + (col - 1) * unit, ry + (row_h - height_here) / 2, span * unit, height_here)
                nodes[node["id"]] = node
            edge_y = ry + row_h
            ry += row_h + (slot["row"][r] if r < len(heights) - 1 else 0)
        regions.append((("pad", i - 1, 1), edge_y, y + height))
        for group in band["groups"]:
            boxes[group["id"]] = group_box(group, boxes)
            members[group["id"]] = tuple(group["wraps"])
            groups.append((group, boxes[group["id"]]))
        frames.append((y, height, band, i))
        if i < count:
            regions.append((("gap", i - 1), y + height, y + height + slot["gap"]))
            y += height + slot["gap"]
        else:
            y += height
    # 層框不是障礙物，只當連線的接點
    ports = {band["id"]: Box(x0, top, x1 - x0, height) for top, height, band, _ in frames if band["id"]}
    for rail in m["rails"]:
        first, last = frames[rail["bands"][0] - 1], frames[rail["bands"][1] - 1]
        rx = MARGIN if rail["side"] == "left" else w - MARGIN - RAIL_W
        boxes[rail["id"]] = Box(rx, first[0], RAIL_W, last[0] + last[1] - first[0])
    return Layout(w, x0, x1, open_style, boxes, ports, nodes, members, groups, frames, regions, y)


def _seg_box(p, q) -> Box:
    return Box(min(p[0], q[0]), min(p[1], q[1]), abs(p[0] - q[0]), abs(p[1] - q[1]))


def _span(values) -> tuple[float, float]:
    return min(values), max(values)


class _RouteContext:
    """替一條線找走法時用到的周遭：只收它可能經過的範圍附近的節點、線與層框。"""

    def __init__(self, i: int, m: dict, lay: Layout, paths: list, reach: Box, strict: bool = False):
        edge = m["edges"][i]
        self.ends = (edge["from"][0], edge["to"][0])
        self.boxes = []
        for name, box in lay.boxes.items():
            if not box.hits(reach, 16):
                continue
            # 連到群組成員的線本來就要穿過群組外框
            if name not in self.ends and set(self.ends) & set(lay.members.get(name, ())):
                continue
            self.boxes.append((name in self.ends, box))
        self.others = []
        for j, other in enumerate(paths):
            if j == i:
                continue
            # strict：接點還沒定，不能先當成和別條線共用一點
            same = not strict and same_port(edge, paths[i], m["edges"][j], other)
            segs = [s for s in segments(other) if _seg_box(*s).hits(reach, LANE)]
            if segs:
                self.others.append((same, segs))
        self.frames = [f for f in lay.band_frames if f.hits(reach, FRAME_AIR)]
        self.panel_right = lay.panel_right
        _, head, _ = WEIGHTS[edge["weight"]]
        self.edge, self.head = edge, head


def _route_cost(ctx: _RouteContext, points) -> tuple[int, float]:
    """(硬傷數, 軟代價)：硬傷是守門會擋的（穿過節點、疊線、箭頭前太短、進到層名面板），
    軟代價是交叉、平行線太近、貼著節點或層框邊線。"""
    hard, soft = 0, 0.0
    segs = segments(points)
    for p, q in segs:
        for is_end, box in ctx.boxes:
            if edge_hits_box(p, q, box, is_end):
                hard += 1
            elif not is_end and box.crossed_by(p, q, 14):
                soft += HUG_COST
        if in_panel(p, q, ctx.panel_right):
            hard += 1
        flat = horizontal(p, q)
        for f in ctx.frames:
            if flat and min(p[0], q[0]) < f.x + f.w and max(p[0], q[0]) > f.x:
                d = min(abs(p[1] - f.y), abs(p[1] - f.y - f.h))
            elif not flat and min(p[1], q[1]) < f.y + f.h and max(p[1], q[1]) > f.y:
                d = min(abs(p[0] - f.x), abs(p[0] - f.x - f.w))
            else:
                continue
            soft += max(0.0, FRAME_AIR - d) * 4
        for same, others in ctx.others:
            for r, s in others:
                if same:
                    continue
                if stacked(p, q, r, s):
                    hard += 1
                    continue
                other_flat = horizontal(r, s)
                if flat == other_flat:
                    axis, other = (0, 1) if flat else (1, 0)
                    overlap = min(max(p[axis], q[axis]), max(r[axis], s[axis])) - max(
                        min(p[axis], q[axis]), min(r[axis], s[axis]))
                    d = abs(p[other] - r[other])
                    if overlap > 0 and d < LANE:
                        soft += (LANE - d) * 3
                else:
                    h, v = ((p, q), (r, s)) if flat else ((r, s), (p, q))
                    if (min(h[0][0], h[1][0]) + 1 < v[0][0] < max(h[0][0], h[1][0]) - 1
                            and min(v[0][1], v[1][1]) + 1 < h[0][1] < max(v[0][1], v[1][1]) - 1):
                        soft += CROSS_COST
    if arrow_too_short(ctx.edge, points):
        hard += 1
    return hard, soft


def _search(evaluate, low: float, high: float) -> float:
    """在 [low, high] 先每 COARSE 像素粗找，再在最佳值附近逐像素細找；evaluate 回傳可比較的代價。"""
    count = max(1, int((high - low) // COARSE))
    coarse = [low + (high - low) * k / count for k in range(count + 1)]
    best = min(coarse, key=evaluate)
    fine = [v for v in range(math.floor(best - COARSE), math.ceil(best + COARSE) + 1) if low <= v <= high]
    return min([best, *fine], key=evaluate)


def _lane_cost(lay: Layout, value: float, flat: bool, a: float, b: float) -> float:
    """三段折線的中段偏好：橫的中段放在層間距、列距或留白的正中，不穿過節點列；直的中段放在兩端中間。"""
    if not flat:
        return abs(value - (a + b) / 2) * 0.05
    region = lay.region(value)
    if region is None:
        return 0.0
    key, y0, y1 = region
    penalty = 24 if key is None else 6 if key[0] == "pad" else 0
    return penalty + abs(value - (y0 + y1) / 2) * 0.15


def best_route(i: int, the_plan, m: dict, lay: Layout, paths: list) -> list:
    """三段折線的中段與ㄩ字回路的深度：在可行範圍裡找守門擋不到、交叉最少、間距最勻的走法。"""
    edge = m["edges"][i]
    kind, start, end, info = the_plan
    _, head, _ = WEIGHTS[edge["weight"]]
    tip = head + ARROW_RUN if edge["arrow"] != "none" else BARE_END
    tail = head + ARROW_RUN if edge["arrow"] == "both" else BARE_END
    if kind == "z":
        axis = 1 if info else 0
        a, b = start[axis], end[axis]
        d = 1 if b > a else -1
        low, high = sorted((a + d * tail, b - d * tip))
        if (b - d * tip - (a + d * tail)) * d < 0:
            return paths[i]
        middle = (a + b) / 2
        # 有標籤的橫向中段離層框要留得下半個標籤，標籤才能放在中段上
        air = pill_size(edge)[1] / 2 + FRAME_GAP + COMFORT + 2 if edge["label"] and info else FRAME_AIR

        def extra(v):
            near = min((abs(v - y) for f in ctx.frames for y in (f.y, f.y + f.h)), default=air)
            return _lane_cost(lay, v, info, a, b) + abs(v - middle) * DRIFT + max(0.0, air - near) * 4
    else:
        pill_h = pill_size(edge)[1] if edge["label"] else 0
        low, high = max(tip, tail, pill_h / 2 + 6), LOOP_MAX
        prefer = max(DEPTH, pill_h / 2 + 24)

        def extra(v):
            return abs(v - prefer) * 0.6
    shapes = [shape(kind, start, end, info, v) for v in (low, high)]
    xs, ys = _span([p[0] for s in shapes for p in s]), _span([p[1] for s in shapes for p in s])
    ctx = _RouteContext(i, m, lay, paths, Box(xs[0], ys[0], xs[1] - xs[0], ys[1] - ys[0]))
    cache = {}

    def evaluate(v):
        if v not in cache:
            hard, soft = _route_cost(ctx, shape(kind, start, end, info, v))
            cache[v] = (hard, soft + extra(v))
        return cache[v]

    return shape(kind, start, end, info, _search(evaluate, low, high))


def _corner_ends(edge: dict, boxes: dict[str, Box]) -> list[tuple[Box, str, int]]:
    """轉一次彎的線的兩端：(方框, 邊, 0 起點／1 終點)。"""
    (a_id, a_side, _), (b_id, b_side, _) = edge["from"], edge["to"]
    a, b = boxes[a_id], boxes[b_id]
    auto_a, auto_b = auto_sides(a, b)
    return [(a, a_side or auto_a, 0), (b, b_side or auto_b, 1)]


def best_corner(i: int, the_plan, m: dict, lay: Layout, paths: list) -> list:
    """轉一次彎的線：沿著兩端那一邊找接點，讓轉彎落在空處、不穿過節點也不和別的線疊在一起。"""
    edge = m["edges"][i]
    _, start, end, info = the_plan
    free = _corner_ends(edge, {**lay.boxes, **lay.ports})

    def ends(values):
        points = [start, end]
        for (_, side, k), v in zip(free, values, strict=True):
            points[k] = (v, points[k][1]) if side in ("top", "bottom") else (points[k][0], v)
        return points

    ranges = []
    for box, side, _ in free:
        lo, size = (box.x, box.w) if side in ("top", "bottom") else (box.y, box.h)
        ranges.append((lo + 18, lo + size - 18))
    corners = [shape("corner", *ends(v), info, None) for v in ((r[0] for r in ranges), (r[1] for r in ranges))]
    xs, ys = _span([p[0] for s in corners for p in s]), _span([p[1] for s in corners for p in s])
    ctx = _RouteContext(i, m, lay, paths, Box(xs[0], ys[0], xs[1] - xs[0], ys[1] - ys[0]), strict=True)
    defaults = [(lo + hi) / 2 for lo, hi in ranges]
    # 別條線的端點：自己選的接點離它們遠一點，箭頭才不會擠在一起或併成一個
    taken = [p for j, other in enumerate(paths) if j != i for p in (other[0], other[-1])]
    cache = {}

    def evaluate(values):
        values = tuple(values)
        if values not in cache:
            points = shape("corner", *ends(values), info, None)
            hard, soft = _route_cost(ctx, points)
            for _, _, k in free:
                for q in taken:
                    d = seg_len(points[-1 if k else 0], q)
                    soft += max(0.0, PORT_AIR - d) * 3
            flat = (points[0], points[1]) if info is False else (points[1], points[2])
            soft += _lane_cost(lay, flat[0][1], True, 0, 0) * min(1.0, seg_len(*flat) / STUB_RUN)
            soft += sum(seg_len(*s) for s in segments(points)) * LENGTH_COST
            soft += sum(abs(v - d) / max(1.0, (hi - lo) / 2) for v, d, (lo, hi) in zip(values, defaults, ranges)) * CENTER_COST
            cache[values] = (hard, soft)
        return cache[values]

    best = list(defaults)
    for _ in range(2):
        for k, (lo, hi) in enumerate(ranges):
            best[k] = _search(lambda v, k=k: evaluate(best[:k] + [v] + best[k + 1:]), lo, hi)
    return shape("corner", *ends(best), info, None)


def route_all(m: dict, lay: Layout) -> tuple[list, list]:
    """先照起點走法走每條線，再輪流替有選擇的線（不是一段直線的）找更好的走法，直到不再變動。"""
    boxes = {**lay.boxes, **lay.ports}
    edges = m["edges"]
    plans = [plan(e, boxes) for e in edges]
    paths = [route(e, boxes) for e in edges]
    free = [i for i, the_plan in enumerate(plans) if the_plan[0] != "straight"]
    for _ in range(3):
        moved = False
        for i in free:
            search = best_corner if plans[i][0] == "corner" else best_route
            better = search(i, plans[i], m, lay, paths)
            if better != paths[i]:
                paths[i], moved = better, True
        if not moved:
            break
    return plans, paths


def _pill_ok(pill: Box, boxes, heads, segs, frames, pills, corners, panel_right: float, area: Box, slack: float) -> bool:
    """標籤放在這裡守門會不會擋：slack 為 0 時和 lint 的標籤規則逐條相同；自動找位置先多留 slack 的空氣，
    也不蓋住自己這條線的轉角（corners），讀者才看得出線往哪裡轉。"""
    return (
        not any(pill_hits_node(pill, b, slack) for b in boxes)
        and inside(pill, panel_right, area, slack)
        and all(clear_of_frame(pill, f, slack) for f in frames)
        and not any(pill_hits_head(pill, h, slack) for h in heads)
        and not any(pill_on_line(pill, p, q, slack) for p, q in segs)
        and not any(pill_hits_pill(pill, o, slack) for o in pills)
        and not any(pill.hits(c, CORNER_AIR) for c in corners)
    )


def _label_runs(i: int, m: dict, lay: Layout, paths: list, heads: list, placed: list, slack: float,
                corners: bool) -> list:
    """沿著線每 LABEL_STEP 像素試放標籤（中心落在線上），回傳連續可放的區段：(沿線起點, 段起點, 段終點, [s0, s1])。"""
    edge, points = m["edges"][i], paths[i]
    w, h = pill_size(edge)
    area, panel_right = lay.area, lay.panel_right
    # 從同一點分岔或匯流的線共用一段：標籤放在共用段上就分不出是哪一條的，所以 corners 時也要避開它們
    others = [
        segs for j, segs in enumerate(segments(p) for p in paths)
        if j != i and (corners or not same_port(edge, points, m["edges"][j], paths[j]))
    ]
    bends = [Box(x, y, 0, 0) for x, y in points[1:-1]] if corners else []
    runs, offset = [], 0.0
    for p, q in segments(points):
        size = seg_len(p, q)
        if size < 1:
            continue
        ux, uy = direction(p, q)
        zone = Box(min(p[0], q[0]) - w / 2, min(p[1], q[1]) - h / 2, abs(q[0] - p[0]) + w, abs(q[1] - p[1]) + h)
        reach = 6 + slack
        near_boxes = [b for b in lay.boxes.values() if b.hits(zone, reach)]
        near_heads = [b for b in heads if b.hits(zone, reach)]
        near_segs = [s for segs in others for s in segs if _seg_box(*s).hits(zone, reach)]
        near_frames = [f for f in lay.band_frames if f.hits(zone, FRAME_GAP + reach)]
        near_pills = [b for b in placed if b.hits(zone, reach + 4)]
        near_bends = [b for b in bends if b.hits(zone, CORNER_AIR + 1)]
        steps = [k * LABEL_STEP for k in range(int(size // LABEL_STEP) + 1)]
        if size - steps[-1] > 0.5:
            steps.append(size)
        current = None
        for s in steps:
            cx, cy = p[0] + ux * s, p[1] + uy * s
            pill = Box(cx - w / 2, cy - h / 2, w, h)
            if _pill_ok(pill, near_boxes, near_heads, near_segs, near_frames, near_pills, near_bends, panel_right,
                        area, slack):
                current = [s, s] if current is None else [current[0], s]
            elif current:
                runs.append((offset, p, q, current))
                current = None
        if current:
            runs.append((offset, p, q, current))
        offset += size
    return runs


def _pick(edge: dict, points, runs: list) -> Box:
    """挑最寬裕、離預設位置（最長那一段的中點）最近的區段，標籤放在區段正中，前後留白一樣多。"""
    spot = default_spot(points)

    def score(run):
        offset, _, _, (s0, s1) = run
        a0, a1 = offset + s0, offset + s1
        drift = 0 if a0 <= spot <= a1 else min(abs(spot - a0), abs(spot - a1))
        return min((s1 - s0) / 2, ROOM_CAP) - DRIFT * drift

    _, p, q, (s0, s1) = max(runs, key=score)
    ux, uy = direction(p, q)
    s = (s0 + s1) / 2
    w, h = pill_size(edge)
    return Box(p[0] + ux * s - w / 2, p[1] + uy * s - h / 2, w, h)


# 自動找標籤位置的三個層級：先要寬裕（守門間距再加 COMFORT，不蓋自己的轉角，也不放在和別條線共用的段上），
# 再退到守門的最低間距，最後才放寬轉角與共用段；沒在第一級放下的標籤會讓所在的空間加大
TIERS = ((COMFORT, True), (0, True), (0, False))


def place_labels(m: dict, lay: Layout, paths: list) -> tuple[list, list[int]]:
    """選擇最少的標籤先放，各自挑沿線最寬裕的位置；放不下時試著把擋住它的另一個標籤挪到別處。
    回傳每條線的標籤框，以及沒能放得寬裕的標籤（給下一輪加大空間用）。"""
    edges = m["edges"]
    heads = [head_box(e, tail, tip) for e, points in zip(edges, paths, strict=True) for tail, tip in arrow_tips(e, points)]
    pills: list = [None] * len(edges)
    free = [i for i, edge in enumerate(edges) if edge["label"]]
    options = {}
    for i in free:
        runs = _label_runs(i, m, lay, paths, heads, [], *TIERS[0])
        options[i] = (len(runs), sum(s1 - s0 for _, _, _, (s0, s1) in runs))

    def place(i, tier):
        placed = [p for k, p in enumerate(pills) if p and k != i]
        runs = _label_runs(i, m, lay, paths, heads, placed, *TIERS[tier])
        pills[i] = _pick(edges[i], paths[i], runs) if runs else None
        return pills[i] is not None

    order = sorted(free, key=lambda i: (*options[i], i))
    tight = [i for i in order if not place(i, 0)]
    for i in list(tight):
        for j in free:
            if j == i or pills[j] is None:
                continue
            saved = pills[j]
            pills[j] = None
            if place(i, 0) and place(j, 0):
                tight.remove(i)
                break
            pills[i], pills[j] = None, saved
    for i in tight:
        if not (place(i, 1) or place(i, 2)):
            pills[i] = pill_box(edges[i], paths[i])  # 交給守門逐條回報
    return pills, tight


def _label_room(i: int, m: dict, lay: Layout, paths: list) -> tuple | None:
    """找不到位置的標籤，加大哪個空間最可能放得下：沿線經過的層間距、列距或留白裡，
    左右不碰層名面板、節點與別條直線的那些，挑要加最少的（同樣多時挑層間距）。回傳 (空間鍵, 現高, 需高, 標籤高)。"""
    edge, points = m["edges"][i], paths[i]
    w, h = pill_size(edge)
    _, head, _ = WEIGHTS[edge["weight"]]
    uprights_and_lanes = [
        (r, s) for j, other in enumerate(paths) if j != i for r, s in segments(other)
    ]
    uprights = [
        (r, s) for j, other in enumerate(paths)
        if j != i and not same_port(edge, points, m["edges"][j], other)
        for r, s in segments(other) if not horizontal(r, s)
    ]
    options = []
    for p, q in segments(points):
        if horizontal(p, q):
            region = lay.region(p[1])
            if region is None or region[0] is None:
                continue
            key, y0, y1 = region
            lo, hi = sorted((p[0], q[0]))
            if max(lo, lay.panel_right + PANEL_AIR + w / 2) > min(hi, lay.w - w / 2):
                continue
            hosts = [(key, y0, y1, 0)]
        else:
            lo, hi = sorted((p[1], q[1]))
            hosts = []
            for key, y0, y1 in lay.regions:
                if key is None or y0 < lo - 0.5 or y1 > hi + 0.5:
                    continue
                # 上下緣是節點或層框；只看左右會不會碰到東西
                mid = (y0 + y1) / 2
                slab = Box(p[0] - w / 2, min(y0 + 4, mid), w, max(1, y1 - y0 - 8))
                if (slab.x < lay.panel_right + PANEL_AIR or slab.x + slab.w > lay.w
                        or any(b.hits(slab, LABEL_NODE_GAP) for b in lay.boxes.values())
                        or any(slab.crossed_by(r, s, LABEL_LINE_GAP) and min(r[1], s[1]) <= y0 and max(r[1], s[1]) >= y1
                               for r, s in uprights)):
                    continue
                arrows = sum(1 for _, tip in arrow_tips(edge, points) if abs(tip[0] - p[0]) < 1 and min(
                    abs(tip[1] - y0), abs(tip[1] - y1)) < 1)
                hosts.append((key, y0, y1, head * arrows))
        for key, y0, y1, extra in hosts:
            need = h + 2 * (FRAME_GAP + COMFORT) + 4 + extra
            have = y1 - y0
            lanes = sum(1 for r, s in uprights_and_lanes if horizontal(r, s) and y0 < r[1] < y1)
            options.append((max(need - have, GROW_MIN), key[0] != "gap", key, have, need, need + h * (1 + lanes)))
    if not options:
        return None
    _, _, key, have, need, cap = min(options)
    return key, have, need, cap


def _demands(m: dict, lay: Layout, plans: list, paths: list, failed: list[int]) -> dict[tuple, float]:
    """這一輪放不下的東西各要哪個空間加大多少：層內標題壓到節點、ㄩ字回路超出所在空間、找不到位置的標籤。"""
    wants: dict[tuple, float] = {}

    def want(key, amount):
        wants[key] = max(wants.get(key, 0.0), amount)

    for i, (_, _, band, n) in enumerate(lay.frames):
        header = lay.boxes.get(f"header:{n}")
        for r, row in enumerate(band["rows"] if header else []):
            ids = {node["id"] for node in row}
            # 群組外框比成員高出一截標題列，也要讓在層名下方
            boxes = [lay.boxes[n] for n in ids] + [lay.boxes[g["id"]] for g in band["groups"] if ids & set(g["wraps"])]
            if any(b.x < header.x + header.w + 8 and header.x < b.x + b.w + 8 for b in boxes):
                deficit = header.y + header.h + HEADER_AIR - min(b.y for b in boxes)
                if deficit > 0.5:
                    want(_above(i, r), deficit)
                break
    for edge, (kind, start, end, info), points in zip(m["edges"], plans, paths, strict=True):
        if kind != "loop" or not info[1]:
            continue
        sign = info[0]
        base = (max if sign == 1 else min)(start[1], end[1])
        region = lay.region(base + sign)
        if region is None or region[0] is None:
            continue
        key, y0, y1 = region
        far = points[1][1]
        air = pill_size(edge)[1] / 2 + FRAME_GAP + 8 if edge["label"] else LOOP_AIR
        deficit = (far + air - y1) if sign == 1 else (y0 - (far - air))
        if deficit > 0.5:
            want(key, deficit)
    for i in failed:
        best = _label_room(i, m, lay, paths)
        if best:
            key, have, need, cap = best
            # 夠高卻還是放不下（被別的標籤或橫線擋住）時，一次加大一點，最多加到每條橫線各讓出一個標籤高
            if have < need:
                want(key, need - have)
            elif have < cap:
                want(key, GROW_MIN)
    return wants


def settle(m: dict) -> tuple[Layout, list, list, list[int]]:
    """擺節點 → 走線 → 放標籤；有東西放不下就加大它所在的空間再重排，直到放得下或空間都已到上限。"""
    slots = initial_slots(m)
    for _ in range(PASSES):
        lay = arrange(m, slots)
        plans, paths = route_all(m, lay)
        pills, failed = place_labels(m, lay, paths)
        grown = False
        for key, amount in _demands(m, lay, plans, paths, failed).items():
            grown |= _grow(slots, key, _slot(slots, key) + amount)
        if not grown:
            break
    return lay, paths, pills, failed

