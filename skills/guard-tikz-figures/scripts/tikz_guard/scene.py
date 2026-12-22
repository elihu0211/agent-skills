"""把量到的路徑與字分類成節點、外框（容器）、邊標籤、裸字標籤、連線與箭頭；分類規則見 ../../references/rules.md〈量法〉，
容差由 settings 讀進來，以 tol 傳入。"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field


@dataclass
class Shape:
    """節點或外框。poly 是框線中心線圍出的多邊形；outline 是判斷壓疊用的外形：
    圓角矩形、膠囊這類近似矩形的取外框，菱形、橢圓取多邊形本身。"""

    poly: object
    outline: object
    lw: float
    seq: int
    texts: list = field(default_factory=list)
    members: list = field(default_factory=list)
    container: bool = False

    def name(self) -> str:
        if self.container:
            inner = [m.name() for m in self.members if m.texts][:2]
            return f"外框（含 {'、'.join(inner) or '節點'}{'等' if len(self.members) > len(inner) else ''}）"
        if not self.texts:
            x0, y0, _, _ = self.poly.bounds
            return f"無字節點（左上 {x0:.0f},{y0:.0f}pt）"
        text = join_text(self.texts)
        return f"「{text[:18]}{'…' if len(text) > 18 else ''}」"


@dataclass
class Label:
    rect: tuple
    text: str
    seq: int
    boxed: bool


@dataclass
class Edge:
    pts: list
    straight: list
    seq: int
    dashed: bool = False
    ends: list = field(default_factory=list)
    tips: list = field(default_factory=list)
    labels: list = field(default_factory=list)

    @property
    def guide(self) -> bool:
        """沒有箭頭、最多一端接到節點的虛線：生命線、時間軸，不是節點之間的連線。"""
        return self.dashed and not self.tips and sum(e is not None for e in self.ends) <= 1

    def name(self) -> str:
        a, b = (e.name() if e else "（線端）" for e in self.ends)
        if self.tips and all(math.dist(self.pts[0], t.centroid.coords[0]) < math.dist(self.pts[-1], t.centroid.coords[0])
                             for t in self.tips):
            a, b = b, a
        tag = f"（標籤「{self.labels[0].text}」）" if self.labels else ""
        return f"連線 {a}→{b}{tag}"


@dataclass
class Scene:
    size: tuple
    nodes: list
    containers: list
    labels: list
    edges: list
    tips: list
    texts: list


def classify(raw: dict, tol) -> Scene:
    from shapely import make_valid
    from shapely.geometry import LineString, MultiPoint, Point, Polygon, box
    from shapely.ops import unary_union

    def white(c):  # 白線用來遮住底下的線（preaction），不是連線；留一點給色彩轉換的誤差
        return c is not None and min(c) >= 0.97

    closed, opens = [], []
    for p in raw["paths"]:
        for s in p["subs"]:
            pts = [tuple(x) for x in s["pts"]]
            if len(pts) < 2:
                continue
            if s["closed"] or (p["fill"] is not None and p["stroke"] is None and len(pts) >= 3):
                if len(pts) < 3:
                    continue
                poly = Polygon(pts)
                if not poly.is_valid:
                    poly = make_valid(poly)
                    poly = max(getattr(poly, "geoms", [poly]), key=lambda g: g.area)
                    if poly.geom_type != "Polygon":
                        continue
                if poly.area < 0.5:  # 退化成線或點的封閉路徑
                    continue
                closed.append((p, poly))
            elif p["stroke"] is not None and not white(p["stroke"]):
                opens.append((p, pts, s["straight"]))

    # 開放的小筆畫接在別條線的端點上（-> 的 to 箭頭）：是箭頭，不是線
    def small(pts) -> bool:
        xs, ys = [q[0] for q in pts], [q[1] for q in pts]
        return max(max(xs) - min(xs), max(ys) - min(ys)) <= tol.stub_size

    long_ends = [pt for _, pts, _ in opens if not small(pts) for pt in (pts[0], pts[-1])]
    tips, kept = [], []
    for item in opens:
        if small(item[1]):
            hull = MultiPoint(item[1]).convex_hull.buffer(0.3)  # 筆畫沒有面積，撐開才能算重疊
            if any(hull.buffer(tol.tip_reach).contains(Point(pt)) for pt in long_ends):
                tips.append(hull)
                continue
        kept.append(item)
    edges: list[Edge] = []
    seen = set()
    for p, pts, straight in kept:
        key = tuple((round(x, 1), round(y, 1)) for x, y in pts)
        if key in seen or key[::-1] in seen:
            continue  # double、preaction 之類同一條線畫兩次
        seen.add(key)
        edges.append(Edge(pts, straight, p["seq"], dashed=p["dash"]))

    texts = [{**t, "box": box(*t["rect"])} for t in raw["spans"]]
    nodes, boxes = [], []
    for p, poly in closed:
        x0, y0, x1, y1 = poly.bounds
        if max(x1 - x0, y1 - y0) <= tol.tip_size:
            # 小圖形：字大半落在它裡面才是帶字的小節點（編號圓圈）；否則是箭頭或記號，
            # 標籤壓在上面一樣要擋（線太短時只剩箭頭，也要看得到）
            own = any(poly.intersection(t["box"]).area > 0.5 * t["box"].area for t in texts)
            if not own:
                tips.append(poly)
                continue
        if p["stroke"] is not None:
            outline = box(x0, y0, x1, y1) if poly.area >= tol.rect_like * (x1 - x0) * (y1 - y0) else poly
            nodes.append(Shape(poly, outline, p["lw"], p["seq"]))
        else:
            boxes.append((p, poly))  # 只有填色：包住節點就是背景容器，有字是邊標籤，其餘忽略

    # 容器：完全包住其他節點的框
    for a in nodes:
        grown = a.poly.buffer(tol.frame_slack)
        a.members = [b for b in nodes if b is not a and b.poly.area < a.poly.area and grown.contains(b.poly)]
        a.container = bool(a.members)
    labels_boxes = []
    containers = [n for n in nodes if n.container]
    for p, poly in boxes:
        grown = poly.buffer(tol.frame_slack)
        members = [b for b in nodes if grown.contains(b.poly)]
        if members:
            x0, y0, x1, y1 = poly.bounds
            containers.append(Shape(poly, box(x0, y0, x1, y1), 0.0, p["seq"], members=members, container=True))
        elif any(poly.contains(Point(t["box"].centroid)) for t in texts):
            labels_boxes.append((p, poly))
    nodes = [n for n in nodes if not n.container]

    # 文字歸屬：最小的包住字中心的節點或標籤框；都不在就是裸字標籤
    labels: list[Label] = [Label(poly.bounds, "", p["seq"], True) for p, poly in labels_boxes]
    boxed: list[list] = [[] for _ in labels_boxes]
    # 以「一行字」為單位歸屬（同一行裡隔太開的再拆開），裸字標籤的各個字詞才不會被拆到兩旁的節點
    lines: dict[str, list] = {}
    for t in texts:
        lines.setdefault(t["line"], []).append(t)
    for group in lines.values():
        for run in _split_runs(group):
            rect = (min(t["rect"][0] for t in run), min(t["rect"][1] for t in run),
                    max(t["rect"][2] for t in run), max(t["rect"][3] for t in run))
            c = Point((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2)
            hosts = [(n.poly.area, "node", n) for n in nodes if n.poly.contains(c)]
            hosts += [(poly.area, "label", i) for i, (_, poly) in enumerate(labels_boxes) if poly.contains(c)]
            if not hosts:
                labels.append(Label(rect, join_text(run), 10**9, False))
                continue
            _, kind, host = min(hosts, key=lambda h: h[0])
            if kind == "node":
                host.texts += run
            else:
                boxed[host] += run
    for lab, group in zip(labels, boxed):
        lab.text = join_text(group)
    for c in containers:
        c.texts = [t for t in texts if c.poly.contains(Point(t["box"].centroid))]
    for lab in labels:
        lab.text = lab.text or "（無字）"

    # 線的兩端接到哪個節點：線端加上接在那裡的箭頭，離節點外形 edge-end 以內就算接到。
    # 兩個相鄰節點之間的短線也會被當成箭頭，同時碰到兩個節點；一樣近時取離線端本身近的，另一個才會照常檢查有沒有被穿過
    for e in edges:
        for pt in (e.pts[0], e.pts[-1]):
            attached = [t for t in tips if t.buffer(tol.tip_reach).contains(Point(pt))]
            e.tips += attached
            probe = unary_union([Point(pt), *attached])
            near = [(n.poly.distance(probe), n.poly.distance(Point(pt)), n) for n in nodes]
            near = [x for x in near if x[0] <= tol.edge_end]
            e.ends.append(min(near, key=lambda x: x[:2])[2] if near else None)
    for lab in labels:
        rect = box(*lab.rect)
        near = [(LineString(e.pts).distance(rect), e) for e in edges]
        near = [x for x in near if x[0] <= tol.label_reach]
        if near:
            min(near, key=lambda x: x[0])[1].labels.append(lab)
    return Scene(tuple(raw["size"]), nodes, containers, labels, edges, tips, texts)


def join_text(spans: list) -> str:
    """依閱讀順序串起一組字：先按 PyMuPDF 的行（取行的最高點）再按 x；字距明顯時補空白。"""
    tops: dict[str, float] = {}
    for t in spans:
        tops[t["line"]] = min(tops.get(t["line"], 1e9), t["rect"][1])
    out, prev = "", None
    for t in sorted(spans, key=lambda t: (round(tops[t["line"]], 1), t["line"], t["rect"][0])):
        if prev is not None and (prev["line"] != t["line"] or t["rect"][0] - prev["rect"][2] > 1.5):
            out += " "
        out += t["text"]
        prev = t
    return re.sub(r"\s+", " ", out).strip()


def _split_runs(spans: list) -> list[list]:
    """同一行的裸字，水平距離超過一個字高（全形字的字寬）就拆成不同標籤。"""
    spans = sorted(spans, key=lambda t: t["rect"][0])
    runs = [[spans[0]]]
    for t in spans[1:]:
        prev = runs[-1][-1]
        height = prev["rect"][3] - prev["rect"][1]
        if t["rect"][0] - prev["rect"][2] > height:
            runs.append([t])
        else:
            runs[-1].append(t)
    return runs
