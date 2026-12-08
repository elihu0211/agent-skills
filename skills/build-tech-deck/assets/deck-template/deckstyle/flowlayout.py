"""流程圖的自動排版（`flowchart` 區塊用）：比照 Graphviz dot、dagre 與 ELK layered 的 Sugiyama 四步，再正交繞線。

1. 去環：依規格順序做深度優先搜尋，指回搜尋路徑上祖先的邊（重審、補正後回到前一步）記為回頭邊，不參與分層。
2. 分層：最長路徑法，節點的層 = 前驅的層 + 1；只有出邊的起點往下拉到緊貼後繼；`rank` 可把節點往後釘。
3. 層內排序：跨越多層的邊插入虛擬節點，重心法上下來回掃，再做相鄰交換，取交叉最少的順序；同一分組的節點排在一起。
4. 座標：層內位置以加權保序回歸（pool adjacent violators）求最接近鄰居、又不重疊的位置。每個節點跟著它的
   「主線」對齊：規格裡第一條出邊連到的節點，判斷的第一個分支因此直走，其餘分支往旁邊開；三條以上奇數條的分岔與
   匯流改以中間那條當主線（Brandes–Köpf 的中位數對齊）。最後再拉直一次：主線與長邊的虛擬節點對齊主線鄰居。

座標先在抽象軸上算：u 沿層前進（TB 向下、LR 向右），v 是層內方向；最後依 `direction` 換成投影片座標。
連線全是正交折線：一般邊沿層間通道走；同一節點分岔出去的、匯進同一節點的邊共用一軌（主幹），其餘範圍重疊的橫段
分軌。回頭邊走圖外側的回頭道，兩側與各種進出法都試，取最短、交叉最少的一條；首尾通道只在回頭邊用到時才留。
本模組只算幾何，不畫圖、不讀字級；字的尺寸由呼叫端換算成節點大小與標籤大小傳進來。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise

from .spec import SpecError

Point = tuple[float, float]
Rect = tuple[float, float, float, float]  # x, y, 寬, 高

DIRECTIONS = ("TB", "BT", "LR", "RL")

_EPS = 1e-6
_TOL = 0.01  # 邊界相貼不算重疊（英吋）
_SWEEPS = 12  # 重心法來回掃的次數
_PLACE_ITERS = 24  # 座標回歸的輪數


@dataclass(frozen=True)
class Spacing:
    """排版間距（英吋）。node 與 virtual 是層內方框之間、虛擬節點旁的間隙；rank 是層與層之間的基本間隙。"""

    node: float = 0.34
    virtual: float = 0.14
    rank: float = 0.42
    track: float = 0.09  # 同一通道裡並行橫段的間距
    lane: float = 0.18  # 回頭道與圖、回頭道彼此的間距
    stub: float = 0.16  # 從菱形側頂點或回頭邊出口先直走的長度
    inset: float = 0.03  # 連線端點離節點邊框的距離
    label_gap: float = 0.06  # 標籤離連線與出口的距離
    group_pad: float = 0.12
    group_title: float = 0.28


@dataclass(frozen=True)
class Node:
    """排版輸入的節點：大小是投影片上的寬與高（英吋）。decision 是判斷菱形（出邊從三個頂點出）。"""

    id: str
    w: float
    h: float
    decision: bool = False
    rank: int | None = None  # 釘住的最小層
    side_room: float = 0.0  # 層內方向兩側另外要留的空間（菱形側出口的標籤）


@dataclass(frozen=True)
class Edge:
    """排版輸入的邊：label 是標籤字框的寬與高（英吋），沒有標籤寫 None。"""

    src: str
    dst: str
    label: tuple[float, float] | None = None


@dataclass
class Layout:
    """排版結果，座標以圖的左上角為原點（英吋）。"""

    width: float
    height: float
    nodes: dict[str, Rect]
    routes: list[list[Point]]  # 依輸入邊的順序；每條是正交折線，最後一點是箭頭
    back: list[bool]  # 依輸入邊的順序：是否為回頭邊
    groups: list[Rect]  # 依輸入分組的順序
    group_titles: list[Rect]  # 分組標題列的位置（框內左上）


@dataclass
class _Item:
    """層內的一格：真節點或虛擬節點（長邊經過的位置）。"""

    key: str
    rank: int
    lo: float  # 中心往 v− 方向的半寬（含旁邊要留的空間）
    hi: float
    virtual: bool = False
    edge: int = -1  # 虛擬節點屬於哪條邊
    group: int = -1
    preds: list[str] = field(default_factory=list)
    succs: list[str] = field(default_factory=list)
    main_pred: str | None = None
    main_succ: str | None = None


# ---- 1、2：去環與分層 ----


def _back_edges(ids: Sequence[str], edges: Sequence[Edge]) -> set[int]:
    """深度優先：指回搜尋路徑上祖先（含自己）的邊是回頭邊。起點依規格順序，先從沒有入邊的節點開始。"""
    out: dict[str, list[int]] = {i: [] for i in ids}
    indeg = dict.fromkeys(ids, 0)
    for k, e in enumerate(edges):
        out[e.src].append(k)
        indeg[e.dst] += 1
    state = dict.fromkeys(ids, 0)  # 0 未訪、1 在路徑上、2 完成
    back: set[int] = set()

    def visit(root: str) -> None:
        stack: list[tuple[str, int]] = [(root, 0)]
        state[root] = 1
        while stack:
            node, i = stack[-1]
            if i < len(out[node]):
                stack[-1] = (node, i + 1)
                k = out[node][i]
                nxt = edges[k].dst
                if state[nxt] == 1:
                    back.add(k)
                elif state[nxt] == 0:
                    state[nxt] = 1
                    stack.append((nxt, 0))
            else:
                state[node] = 2
                stack.pop()

    for start in [i for i in ids if indeg[i] == 0] + list(ids):
        if state[start] == 0:
            visit(start)
    return back


def _ranks(nodes: Sequence[Node], edges: Sequence[Edge], back: set[int]) -> dict[str, int]:
    """最長路徑分層；沒有前驅的節點往下拉到緊貼它的後繼，`rank` 釘的是最小層。"""
    ids = [n.id for n in nodes]
    pins = {n.id: n.rank for n in nodes if n.rank is not None}
    fwd = [(e.src, e.dst) for k, e in enumerate(edges) if k not in back]
    preds: dict[str, list[str]] = {i: [] for i in ids}
    succs: dict[str, list[str]] = {i: [] for i in ids}
    for s, d in fwd:
        preds[d].append(s)
        succs[s].append(d)
    # 拓撲順序（Kahn），同時可用時依規格順序
    indeg = {i: len(preds[i]) for i in ids}
    order: list[str] = []
    ready = [i for i in ids if indeg[i] == 0]
    while ready:
        node = ready.pop(0)
        order.append(node)
        for nxt in succs[node]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(nxt)
    rank: dict[str, int] = {}
    for node in order:
        rank[node] = max([rank[p] + 1 for p in preds[node]] + [pins.get(node, 0)])
    for node in reversed(order):
        if not preds[node] and succs[node] and node not in pins:
            rank[node] = min(rank[s] for s in succs[node]) - 1
    low = min(rank.values(), default=0)
    return {k: r - low for k, r in rank.items()}


# ---- 3：層內排序 ----


def _crossings(upper: Sequence[str], lower: Sequence[str], items: Mapping[str, _Item]) -> int:
    pos_u = {k: i for i, k in enumerate(upper)}
    pos_l = {k: i for i, k in enumerate(lower)}
    pairs = [(pos_u[k], pos_l[s]) for k in upper for s in items[k].succs if s in pos_l]
    return sum(1 for i, (a1, b1) in enumerate(pairs) for a2, b2 in pairs[i + 1 :] if (a1 - a2) * (b1 - b2) < 0)


def _total_crossings(layers: Sequence[Sequence[str]], items: Mapping[str, _Item]) -> int:
    return sum(_crossings(a, b, items) for a, b in pairwise(layers))


def _sort_layer(layer: list[str], ref: Sequence[str], items: Mapping[str, _Item], down: bool) -> list[str]:
    """重心法：依鄰層鄰居的平均位置排序；沒有鄰居的留在原位，同一分組的以組平均排在一起。"""
    pos = {k: i for i, k in enumerate(ref)}
    bary: dict[str, float] = {}
    for i, k in enumerate(layer):
        nbrs = [pos[n] for n in (items[k].preds if down else items[k].succs) if n in pos]
        bary[k] = sum(nbrs) / len(nbrs) if nbrs else float(i)
    group_mean: dict[int, float] = {}
    for g in {items[k].group for k in layer if items[k].group >= 0}:
        members = [bary[k] for k in layer if items[k].group == g]
        group_mean[g] = sum(members) / len(members)
    return sorted(layer, key=lambda k: (group_mean.get(items[k].group, bary[k]), bary[k]))


def _transpose(layers: list[list[str]], items: Mapping[str, _Item]) -> None:
    """相鄰交換：換了能減少與上下兩層的交叉就換（不拆散分組）。"""
    improved = True
    rounds = 0
    while improved and rounds < 8:
        improved = False
        rounds += 1
        for r, layer in enumerate(layers):
            for i in range(len(layer) - 1):
                a, b = layer[i], layer[i + 1]
                if items[a].group != items[b].group:
                    continue

                def local(lay: list[str], r: int = r) -> int:
                    up = _crossings(layers[r - 1], lay, items) if r > 0 else 0
                    dn = _crossings(lay, layers[r + 1], items) if r + 1 < len(layers) else 0
                    return up + dn

                before = local(layer)
                swapped = [*layer[:i], b, a, *layer[i + 2 :]]
                if local(swapped) < before:
                    layer[i], layer[i + 1] = b, a
                    improved = True


def _order(layers: list[list[str]], items: Mapping[str, _Item]) -> list[list[str]]:
    best = [list(layer) for layer in layers]
    best_cross = _total_crossings(best, items)
    cur = [list(layer) for layer in layers]
    for sweep in range(_SWEEPS):
        down = sweep % 2 == 0
        rng = range(1, len(cur)) if down else range(len(cur) - 2, -1, -1)
        for r in rng:
            cur[r] = _sort_layer(cur[r], cur[r - 1] if down else cur[r + 1], items, down)
        _transpose(cur, items)
        cross = _total_crossings(cur, items)
        if cross < best_cross:
            best, best_cross = [list(layer) for layer in cur], cross
    return best


# ---- 4：座標 ----


def _pav(desired: Sequence[float], weights: Sequence[float], seps: Sequence[float]) -> list[float]:
    """min Σ w(x − d)² 且 x[i+1] − x[i] ≥ seps[i]：換成 y = x − 累計間距後是保序回歸，用 pool adjacent violators 解。"""
    offset = [0.0]
    for s in seps:
        offset.append(offset[-1] + s)
    blocks: list[list[float]] = []  # [值, 權重, 個數]
    for d, w, c in zip(desired, weights, offset, strict=True):
        blocks.append([d - c, w, 1.0])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0] + _EPS:
            v2, w2, n2 = blocks.pop()
            v1, w1, n1 = blocks.pop()
            blocks.append([(v1 * w1 + v2 * w2) / (w1 + w2), w1 + w2, n1 + n2])
    ys = [v for v, _, n in blocks for _ in range(int(n))]
    return [y + c for y, c in zip(ys, offset, strict=True)]


# ---- 繞線輔助 ----


def _simplify(points: Sequence[Point]) -> list[Point]:
    out: list[Point] = []
    for p in points:
        if out and abs(out[-1][0] - p[0]) < _EPS and abs(out[-1][1] - p[1]) < _EPS:
            continue
        if len(out) >= 2:
            (ax, ay), (bx, by) = out[-2], out[-1]
            if (abs(ax - bx) < _EPS and abs(bx - p[0]) < _EPS) or (abs(ay - by) < _EPS and abs(by - p[1]) < _EPS):
                out[-1] = p
                continue
        out.append(p)
    return out


def _hits(a: Rect, b: Rect) -> bool:
    return (
        a[0] < b[0] + b[2] - _TOL
        and b[0] < a[0] + a[2] - _TOL
        and a[1] < b[1] + b[3] - _TOL
        and b[1] < a[1] + a[3] - _TOL
    )


def _seg_rect(p: Point, q: Point) -> Rect:
    return (min(p[0], q[0]), min(p[1], q[1]), max(abs(q[0] - p[0]), 2 * _TOL), max(abs(q[1] - p[1]), 2 * _TOL))


def _crosses(a: Point, b: Point, c: Point, d: Point) -> bool:
    """兩段正交線段是否交叉（端點相接不算）或共線重疊。"""
    a_u = abs(a[0] - b[0]) < _EPS  # u 固定、沿 v 走
    c_u = abs(c[0] - d[0]) < _EPS
    if a_u != c_u:
        (p, q), (r, s) = ((a, b), (c, d)) if a_u else ((c, d), (a, b))
        u, v = p[0], r[1]
        return (
            min(r[0], s[0]) + _TOL < u < max(r[0], s[0]) - _TOL and min(p[1], q[1]) + _TOL < v < max(p[1], q[1]) - _TOL
        )
    axis = 0 if a_u else 1  # 固定的那一軸
    if abs(a[axis] - c[axis]) > _TOL:
        return False
    run = 1 - axis
    lo = max(min(a[run], b[run]), min(c[run], d[run]))
    hi = min(max(a[run], b[run]), max(c[run], d[run]))
    return hi - lo > _TOL


class _Plan:
    """一次排版的中間狀態：抽象座標（u, v）上的節點、層、通道與路線。"""

    def __init__(
        self, nodes: Sequence[Node], edges: Sequence[Edge], groups: Sequence[Sequence[str]], direction: str, sp: Spacing
    ):
        self.sp = sp
        self.direction = direction
        self.vertical = direction in ("TB", "BT")
        self.nodes = {n.id: n for n in nodes}
        self.edges = list(edges)
        self.groups = [list(g) for g in groups]
        self.back = _back_edges([n.id for n in nodes], self.edges)
        self.rank = _ranks(nodes, self.edges, self.back)
        self.group_of = {nid: gi for gi, members in enumerate(self.groups) for nid in members}
        self.items: dict[str, _Item] = {}
        self.chains: dict[int, list[str]] = {}  # 邊 → 依層排列的格（含兩端節點）
        self._build_items()
        nranks = max(self.rank.values()) + 1
        layers: list[list[str]] = [[] for _ in range(nranks)]
        for key, it in self.items.items():  # 依建立順序（規格順序）放進各層，當作排序的起點
            layers[it.rank].append(key)
        self.layers = _order(layers, self.items)
        self._center_fans()
        self.pos: dict[str, float] = {}
        self._place()

    # -- 尺寸換算：抽象軸上的長（沿 u）與寬（沿 v） --
    def length(self, nid: str) -> float:
        n = self.nodes[nid]
        return n.h if self.vertical else n.w

    def breadth(self, nid: str) -> float:
        n = self.nodes[nid]
        return n.w if self.vertical else n.h

    def label_u(self, k: int) -> float:
        """邊的標籤沿 u 佔多長（標籤貼在沿 u 的第一段旁）。"""
        lab = self.edges[k].label
        if lab is None:
            return 0.0
        return lab[1] if self.vertical else lab[0]

    def label_v(self, k: int) -> float:
        """邊的標籤沿 v 佔多寬（標籤貼在沿 v 的第一段旁：菱形側出口、回頭邊）。"""
        lab = self.edges[k].label
        if lab is None:
            return 0.0
        return lab[0] if self.vertical else lab[1]

    def _build_items(self) -> None:
        for nid, n in self.nodes.items():
            half = self.breadth(nid) / 2
            self.items[nid] = _Item(
                nid, self.rank[nid], half + n.side_room, half + n.side_room, group=self.group_of.get(nid, -1)
            )
        for k, e in enumerate(self.edges):
            if k in self.back:
                continue
            chain = [e.src]
            for r in range(self.rank[e.src] + 1, self.rank[e.dst]):
                key = f"\0v{k}:{r}"
                self.items[key] = _Item(key, r, 0.0, 0.0, virtual=True, edge=k)
                chain.append(key)
            chain.append(e.dst)
            self.chains[k] = chain
            for a, b in pairwise(chain):
                self.items[a].succs.append(b)
                self.items[b].preds.append(a)
        # 主線：節點規格裡的第一條（非回頭）出邊；後繼的主前驅是第一個把它當主線的節點
        for k in sorted(self.chains):
            chain = self.chains[k]
            src = self.items[chain[0]]
            if src.main_succ is None:
                src.main_succ = chain[1]
                for a, b in pairwise(chain[1:]):
                    self.items[a].main_succ = b
                for a, b in pairwise(chain):
                    if self.items[b].main_pred is None:
                        self.items[b].main_pred = a
            else:
                for a, b in pairwise(chain[1:]):
                    self.items[a].main_succ = b
                for a, b in pairwise(chain[:-1]):
                    self.items[b].main_pred = a

    def _center_fans(self) -> None:
        """三條以上（奇數條）的分岔與匯流改由中間那條當主線：父節點對齊中間的子節點，匯流點對齊中間的來源。

        同 Brandes–Köpf 的中位數對齊；偶數條時沒有中間那條，維持規格裡的第一條，讓其中一條是直線。
        """
        at = {key: i for layer in self.layers for i, key in enumerate(layer)}
        for nid, n in self.nodes.items():
            it = self.items[nid]
            if not n.decision and len(it.succs) >= 3 and len(it.succs) % 2:  # 判斷的出口另有規則
                mid = sorted(it.succs, key=at.__getitem__)[len(it.succs) // 2]
                if len(self.items[mid].preds) == 1:
                    it.main_succ, self.items[mid].main_pred = mid, nid
            if len(it.preds) >= 3 and len(it.preds) % 2:
                mid = sorted(it.preds, key=at.__getitem__)[len(it.preds) // 2]
                if len(self.items[mid].succs) == 1:
                    it.main_pred, self.items[mid].main_succ = mid, nid

    def _sep(self, a: str, b: str) -> float:
        ia, ib = self.items[a], self.items[b]
        gap = self.sp.virtual if (ia.virtual or ib.virtual) else self.sp.node
        if ia.group != ib.group:
            gap += self.sp.group_pad * ((ia.group >= 0) + (ib.group >= 0))
            if ib.group >= 0 and not self.vertical:  # 橫向流程的分組標題在組的上緣（v−）
                gap += self.sp.group_title
        return ia.hi + ib.lo + gap

    def _mutual(self, a: str | None, b: str) -> bool:
        """a 與 b 互為主線（a 的主線後繼是 b，b 的主線前驅是 a）。"""
        return a is not None and self.items[a].main_succ == b and self.items[b].main_pred == a

    def _desired(self, key: str, use: str) -> tuple[float, float] | None:
        """層內這一格想去的位置與權重：主線上的節點緊跟主線鄰居（權重高），旁支只輕輕靠向前驅。"""
        it = self.items[key]
        if it.virtual:
            nbrs = [self.pos[n] for n in (*it.preds, *it.succs) if n in self.pos]
            return (sum(nbrs) / len(nbrs), 4.0) if nbrs else None
        if use == "pred":
            if self._mutual(it.main_pred, key):
                return self.pos[it.main_pred], 10.0  # type: ignore[index]
            vals = [self.pos[n] for n in it.preds]
            return (sum(vals) / len(vals), 0.1) if vals else None
        if it.main_succ is not None and self._mutual(key, it.main_succ):
            return self.pos[it.main_succ], 10.0
        return None

    def _relax(self, r: int, use: str) -> None:
        layer = self.layers[r]
        desired, weights = [], []
        for key in layer:
            want = self._desired(key, use)
            desired.append(self.pos[key] if want is None else want[0])
            weights.append(0.05 if want is None else want[1])
        seps = [self._sep(a, b) for a, b in pairwise(layer)]
        for key, x in zip(layer, _pav(desired, weights, seps), strict=True):
            self.pos[key] = x

    def _straighten(self, r: int, down: bool) -> None:
        """最後拉直：主線上的節點與虛擬節點對齊主線鄰居（權重壓倒性），其他格只守住目前位置。"""
        layer = self.layers[r]
        desired, weights = [], []
        for key in layer:
            it = self.items[key]
            anchor = None
            if it.virtual:
                # 長邊的虛擬節點只在主線上才拉直；旁支（判斷的另一個出口）讓位給主線，不和它平分位移
                # 往回拉時，終點沒有主線前驅（只收旁支）就讓虛擬節點對齊終點，旁支直直進去
                nb = (it.preds if down else it.succs)[0]
                free = not self.items[nb].virtual and not self._mutual(self.items[nb].main_pred, nb)
                if self._mutual(nb, key) if down else (self._mutual(key, nb) or free):
                    anchor = nb
            elif down and self._mutual(it.main_pred, key):
                anchor = it.main_pred
            elif not down and it.main_succ is not None and self._mutual(key, it.main_succ) and not it.preds:
                anchor = it.main_succ
            if anchor is not None and anchor in self.pos:
                desired.append(self.pos[anchor])
                weights.append(1000.0)
            else:
                desired.append(self.pos[key])
                weights.append(1.0)
        seps = [self._sep(a, b) for a, b in pairwise(layer)]
        for key, x in zip(layer, _pav(desired, weights, seps), strict=True):
            self.pos[key] = x

    def _place(self) -> None:
        for layer in self.layers:
            x = 0.0
            for i, key in enumerate(layer):
                if i:
                    x += self._sep(layer[i - 1], key)
                self.pos[key] = x
            mid = (self.pos[layer[0]] + self.pos[layer[-1]]) / 2
            for key in layer:
                self.pos[key] -= mid
        n = len(self.layers)
        for it in range(_PLACE_ITERS):
            down = it % 2 == 0
            for r in range(n) if down else range(n - 1, -1, -1):
                self._relax(r, "pred" if down else "succ")
        for r in range(n):
            self._straighten(r, down=True)
        for r in range(n - 1, -1, -1):
            self._straighten(r, down=False)


def _assign_tracks(spans: Sequence[tuple[float, float]], pitch: float) -> list[float]:
    """同一通道的橫段分軌：範圍重疊的放不同軌（區間著色），回傳每段相對通道中線的位移。"""
    order = sorted(range(len(spans)), key=lambda i: (min(spans[i]), max(spans[i])))
    ends: list[float] = []
    track = [0] * len(spans)
    for i in order:
        lo, hi = min(spans[i]), max(spans[i])
        for t_idx, end in enumerate(ends):
            if lo > end + pitch:
                track[i] = t_idx
                ends[t_idx] = hi
                break
        else:
            track[i] = len(ends)
            ends.append(hi)
    n = len(ends)
    return [(t_idx - (n - 1) / 2) * pitch for t_idx in track]


def layout(
    nodes: Sequence[Node],
    edges: Sequence[Edge],
    *,
    direction: str = "TB",
    groups: Sequence[Sequence[str]] = (),
    spacing: Spacing | None = None,
) -> Layout:
    """排版一張流程圖。節點與邊依規格順序傳入；回傳以左上角為原點的節點框、連線折線與分組框。"""
    sp = spacing or Spacing()
    if direction not in DIRECTIONS:
        raise SpecError(f"direction 只能是 {'、'.join(DIRECTIONS)}：{direction}")
    plan = _Plan(nodes, edges, groups, direction, sp)
    return _Router(plan).run()


class _Router:
    """在排好的層與位置上決定出入口、通道位置與每條邊的折線，最後換成投影片座標。"""

    def __init__(self, plan: _Plan):
        self.p = plan
        self.sp = plan.sp
        self.nranks = len(plan.layers)
        self.edge_chans = (False, False)  # 第一層之前、最後一層之後的通道有沒有留

    # -- 出口分配 --
    def _first_target(self, k: int) -> str:
        return self.p.chains[k][1]

    def _exits(self) -> dict[int, str]:
        """每條一般邊從起點哪裡出：down（u+ 那一邊的中點，非菱形的多條出邊共用）、minus、plus（菱形的兩個側頂點）。"""
        exits: dict[int, str] = {}
        by_src: dict[str, list[int]] = {}
        for k in sorted(self.p.chains):
            by_src.setdefault(self.p.edges[k].src, []).append(k)
        for src, ks in by_src.items():
            if not self.p.nodes[src].decision:
                for k in ks:
                    exits[k] = "down"
                continue
            if len(ks) > 3:
                raise SpecError(f"判斷節點「{src}」最多三條出邊（兩側頂點與下方頂點）")
            delta = {k: self.p.pos[self._first_target(k)] - self.p.pos[src] for k in ks}
            if len(ks) == 1:
                exits[ks[0]] = "down"
            elif len(ks) == 2:
                a, b = ks
                if abs(delta[a]) < 0.05 or abs(delta[b]) < 0.05:
                    straight, other = (a, b) if abs(delta[a]) <= abs(delta[b]) else (b, a)
                    exits[straight] = "down"
                    exits[other] = "minus" if delta[other] < 0 else "plus"
                elif delta[a] * delta[b] < 0:
                    exits[a] = "minus" if delta[a] < 0 else "plus"
                    exits[b] = "minus" if delta[b] < 0 else "plus"
                else:
                    straight, other = (a, b) if abs(delta[a]) <= abs(delta[b]) else (b, a)
                    exits[straight] = "down"
                    exits[other] = "minus" if delta[other] < 0 else "plus"
            else:
                for k, side in zip(sorted(ks, key=lambda k: delta[k]), ("minus", "down", "plus"), strict=True):
                    exits[k] = side
        return exits

    def run(self) -> Layout:
        p, sp = self.p, self.sp
        exits = self._exits()
        # 每一層出口標籤沿 u 要多佔的長度：標籤貼在出口第一段旁，出口到通道中線本來就有半個層距，只補不夠的部分。
        # 直走的邊（下一格就在正前方、起點只有這一個出口）不在通道轉彎，整個層距都能放標籤
        downs = Counter(p.edges[k].src for k, side in exits.items() if side == "down")
        label_ext = [0.0] * self.nranks
        for k, side in exits.items():
            e = p.edges[k]
            if side == "down" and e.label:
                r = p.rank[e.src]
                straight = downs[e.src] == 1 and abs(p.pos[self._first_target(k)] - p.pos[e.src]) < _TOL
                room = sp.rank if straight else sp.rank / 2
                label_ext[r] = max(label_ext[r], p.label_u(k) + 2 * sp.label_gap - room)
        length = [max((p.length(k) for k in layer if not p.items[k].virtual), default=0.0) for layer in p.layers]
        # 分組在 u 方向的額外間距：組頭在組的第一層之前、組尾在最後一層之後（標籤區與通道之前，出組的標籤落在組外）。
        # 直向流程的標題列在組頭（BT 時在組尾，因為畫面上方是 u 的尾端）
        title_side_minus = p.direction != "BT"
        head = [0.0] * self.nranks
        tail = [0.0] * self.nranks
        for members in p.groups:
            rs = [p.rank[m] for m in members]
            first, last = min(rs), max(rs)
            title = sp.group_title if p.vertical else 0.0
            head[first] += sp.group_pad + (title if title_side_minus else 0.0)
            tail[last] += sp.group_pad + (0.0 if title_side_minus else title)

        def u_layout(
            need: Mapping[int, float], lead_on: bool, trail_on: bool
        ) -> tuple[list[float], list[float], float]:
            """各層起點與各通道中線：通道 c 在第 c 層之前（c = 0 是第一層之前，c = 層數 是最後一層之後）。

            第一層之前與最後一層之後的通道只給回頭邊繞行用，沒用到就不留，免得圖平白變高。
            """
            n = self.nranks
            lead = max(sp.rank, need.get(0, 0.0) + 2 * sp.stub) if lead_on else 0.0
            chans = [lead / 2]
            starts: list[float] = []
            u = lead + head[0]
            for r in range(n):
                starts.append(u)
                u += length[r] + tail[r]
                if r < n - 1:
                    body = max(sp.rank, need.get(r + 1, 0.0) + 2 * sp.stub)
                    chans.append(u + label_ext[r] + body / 2)
                    u += label_ext[r] + body + head[r + 1]
            if trail_on:
                body = max(sp.rank, need.get(n, 0.0) + 2 * sp.stub)
                chans.append(u + label_ext[-1] + body / 2)
                u += label_ext[-1] + body
            else:
                chans.append(u)
                u += label_ext[-1]
            return starts, chans, u

        def one_pass(
            need: Mapping[int, float], lead_on: bool, trail_on: bool
        ) -> tuple[list[float], float, list[list[Point]], dict[tuple[int, int], float], dict[int, float]]:
            """排一次：依通道需要的寬算 u 位置、繞線、分軌；回傳分軌後各通道實際需要的寬，第二次照它重排。"""
            starts, chans, total_u = u_layout(need, lead_on, trail_on)
            self.edge_chans = (lead_on, trail_on)
            routes, chan_segs = self._route_all(exits, starts, chans)
            offsets: dict[tuple[int, int], float] = {}
            used: dict[int, float] = {}
            for c, segs in chan_segs.items():
                nets: dict[tuple[object, ...], list[tuple[int, int, tuple[float, float]]]] = {}
                for k, idx, span, key in segs:
                    nets.setdefault(key, []).append((k, idx, span))
                spans = [
                    (min(min(sp_) for _, _, sp_ in members), max(max(sp_) for _, _, sp_ in members))
                    for members in nets.values()
                ]
                shift = _assign_tracks(spans, sp.track)
                for members, d in zip(nets.values(), shift, strict=True):
                    for k, idx, _ in members:
                        offsets[(k, idx)] = d
                used[c] = (max(shift) - min(shift)) if shift else 0.0
            return starts, total_u, routes, offsets, used

        has_back = any(k in p.back for k in range(len(p.edges)))
        need = one_pass({}, has_back, has_back)[4]
        lead_on, trail_on = 0 in need, self.nranks in need
        starts, total_u, routes, offsets, _ = one_pass(need, lead_on, trail_on)
        for (k, idx), d in offsets.items():
            pts = routes[k]
            (u1, v1), (u2, v2) = pts[idx], pts[idx + 1]
            pts[idx], pts[idx + 1] = (u1 + d, v1), (u2 + d, v2)
        return self._to_slide(starts, length, total_u, routes, title_side_minus)

    # -- 路線 --
    def _box(self, nid: str, starts: Sequence[float]) -> tuple[float, float, float, float]:
        """抽象座標的節點框：(u0, v0, u 長, v 寬)。"""
        r = self.p.rank[nid]
        L, B = self.p.length(nid), self.p.breadth(nid)
        band = max((self.p.length(k) for k in self.p.layers[r] if not self.p.items[k].virtual), default=L)
        u0 = starts[r] + (band - L) / 2
        return (u0, self.p.pos[nid] - B / 2, L, B)

    def _blocked(self, a: Point, b: Point, starts: Sequence[float], skip: Sequence[str]) -> bool:
        seg = _seg_rect(a, b)
        for nid in self.p.nodes:
            if nid in skip:
                continue
            u0, v0, L, B = self._box(nid, starts)
            if _hits(seg, (u0, v0, L, B)):
                return True
        return False

    def _route_all(
        self, exits: Mapping[int, str], starts: Sequence[float], chans: Sequence[float]
    ) -> tuple[list[list[Point]], dict[int, list[tuple[int, int, tuple[float, float], tuple[object, ...]]]]]:
        p, sp = self.p, self.sp
        routes: list[list[Point]] = [[] for _ in p.edges]
        for k, chain in p.chains.items():
            e = p.edges[k]
            su0, _, sL, sB = self._box(e.src, starts)
            tu0, _, _, _ = self._box(e.dst, starts)
            sr = p.rank[e.src]
            t_v = p.pos[e.dst]
            t_in = (tu0 - sp.inset, t_v)
            way = [p.pos[key] for key in chain[1:-1]]  # 虛擬節點的 v
            side = exits[k]
            pts: list[Point] = []
            if side == "down":
                pv = p.pos[e.src]  # 同一節點的多條出邊共用下緣中點，在通道裡分岔（主幹）
                pts = [(su0 + sL + sp.inset, pv), (chans[sr + 1], pv)]
                next_v = [*way, t_v]
            else:
                sign = -1.0 if side == "minus" else 1.0
                uc = su0 + sL / 2
                vertex = (uc, p.pos[e.src] + sign * (sB / 2 + sp.inset))
                first_v = way[0] if way else t_v
                direct_ok = (
                    sign * (first_v - vertex[1]) >= sp.stub
                    and not self._blocked(vertex, (uc, first_v), starts, (e.src,))
                    and not self._blocked((uc, first_v), (chans[sr + 1], first_v), starts, (e.src,))
                )
                if direct_ok:
                    pts = [vertex, (uc, first_v), (chans[sr + 1], first_v)]
                else:
                    sv = vertex[1] + sign * sp.stub
                    pts = [vertex, (uc, sv), (chans[sr + 1], sv)]
                next_v = [*way, t_v]
            for i, v in enumerate(next_v):
                c = sr + 1 + i  # 目前所在通道
                pts.append((chans[c], v))
                if i < len(way):
                    pts.append((chans[c + 1], v))
                else:
                    pts.append(t_in)
            routes[k] = _simplify(pts)
        self._back_routes(routes, exits, starts, chans)
        for k, pts in enumerate(routes):
            for a, b in pairwise(pts):
                ends = (p.edges[k].src, p.edges[k].dst)
                if self._blocked(a, b, starts, ends):
                    raise SpecError(
                        f"連線 {p.edges[k].src}→{p.edges[k].dst} 找不到不穿過節點的路線：調整邊的順序、分組或改用另一個 direction"
                    )
        # 通道裡的橫段依所屬的線網分軌：同一節點分岔出去的、匯進同一節點上緣的，共用一軌
        downs = Counter(p.edges[k].src for k in exits if exits[k] == "down")
        forks = {src for src, n in downs.items() if n > 1}
        chan_segs: dict[int, list[tuple[int, int, tuple[float, float], tuple[object, ...]]]] = {}
        for k, pts in enumerate(routes):
            e = p.edges[k]
            tu0 = self._box(e.dst, starts)[0]
            enters_top = abs(pts[-1][1] - p.pos[e.dst]) < _EPS and abs(pts[-1][0] - (tu0 - sp.inset)) < _EPS
            found = []
            for idx, (a, b) in enumerate(pairwise(pts)):
                if abs(a[0] - b[0]) < _EPS and abs(a[1] - b[1]) > _EPS:
                    for c, cu in enumerate(chans):
                        if abs(a[0] - cu) < _EPS:
                            found.append((c, idx, (a[1], b[1])))
                            break
            for n, (c, idx, span) in enumerate(found):
                key: tuple[object, ...] = ("e", k, idx)
                if n == len(found) - 1 and enters_top and c == p.rank[e.dst]:
                    key = ("t", e.dst, c)
                if n == 0 and exits.get(k) == "down" and e.src in forks and c == p.rank[e.src] + 1:
                    key = ("s", e.src, c)
                chan_segs.setdefault(c, []).append((k, idx, span, key))
        return routes, chan_segs

    def _back_routes(
        self, routes: list[list[Point]], exits: Mapping[int, str], starts: Sequence[float], chans: Sequence[float]
    ) -> None:
        """回頭邊：從起點側邊出、走圖外側的回頭道，從終點側邊進或繞到終點上方與其他入邊會合。

        兩側與各種進出法都試過，取最短、交叉最少、不必另留首尾通道的那一條。
        """
        p, sp = self.p, self.sp
        lead_ok, trail_ok = self.edge_chans
        last = len(chans) - 1
        used: dict[str, set[str]] = {}
        for k, side in exits.items():
            if side in ("minus", "plus"):
                used.setdefault(p.edges[k].src, set()).add(side)
        back_ks = sorted((k for k in p.back), key=lambda k: p.rank[p.edges[k].src] - p.rank[p.edges[k].dst])
        lane_count = {"minus": 0, "plus": 0}
        for k in back_ks:
            e = p.edges[k]
            if e.src == e.dst:
                raise SpecError(f"連線 {e.src}→{e.dst} 指回自己：流程圖不畫自環，改成經過一個「重做」節點")
            others = [(j, r) for j, r in enumerate(routes) if r and j != k]
            best: tuple[float, list[Point], str, bool] | None = None
            for side in ("minus", "plus"):
                if side in used.get(e.src, set()):
                    continue
                sign = -1.0 if side == "minus" else 1.0
                lo, hi = sorted((p.rank[e.src], p.rank[e.dst]))
                extent = 0.0
                for r in range(lo, hi + 1):
                    for key in p.layers[r]:
                        it = p.items[key]
                        extent = max(extent, sign * (p.pos[key] + (it.hi if sign > 0 else -it.lo)))
                room = max(sp.lane, p.label_v(k) + 2 * sp.label_gap) + lane_count[side] * sp.lane
                lane_v = sign * (extent + room)
                su0, _, sL, sB = self._box(e.src, starts)
                tu0, _, tL, tB = self._box(e.dst, starts)
                s_port = (su0 + sL / 2, p.pos[e.src] + sign * (sB / 2 + sp.inset))
                t_port = (tu0 + tL / 2, p.pos[e.dst] + sign * (tB / 2 + sp.inset))
                c_after, c_before = p.rank[e.src] + 1, p.rank[e.dst]
                outs: list[list[Point]] = [[s_port, (s_port[0], lane_v)]]
                if c_after < last or trail_ok:
                    sv = s_port[1] + sign * sp.stub
                    outs.append([s_port, (s_port[0], sv), (chans[c_after], sv), (chans[c_after], lane_v)])
                ins: list[tuple[list[Point], bool]] = []
                if side not in used.get(e.dst, set()):
                    ins.append(([(t_port[0], lane_v), t_port], True))
                    if c_before > 0 or lead_ok:
                        tv = t_port[1] + sign * sp.stub
                        ins.append(([(chans[c_before], lane_v), (chans[c_before], tv), (t_port[0], tv), t_port], True))
                if c_before > 0 or lead_ok:
                    t_in = (tu0 - sp.inset, p.pos[e.dst])
                    ins.append(([(chans[c_before], lane_v), (chans[c_before], t_in[1]), t_in], False))
                for out in outs:
                    for tail, side_in in ins:
                        pts = _simplify(out + tail)
                        if any(self._blocked(a, b, starts, (e.src, e.dst)) for a, b in pairwise(pts)):
                            continue
                        score = sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in pairwise(pts))
                        score += 0.1 * (len(pts) - 2)
                        edge_chan = any(
                            abs(a[0] - chans[c]) < _EPS and abs(b[0] - chans[c]) < _EPS
                            for c in (0, last)
                            for a, b in pairwise(pts)
                        )
                        score += 1.5 * edge_chan
                        for j, other in others:
                            merge = p.edges[j].dst == e.dst
                            for a, b in pairwise(pts):
                                for c, d in pairwise(other):
                                    if _crosses(a, b, c, d) and not (
                                        merge and abs(b[0] - d[0]) + abs(b[1] - d[1]) < _EPS
                                    ):
                                        score += 1.0
                        if best is None or score < best[0] - _EPS:
                            best = (score, pts, side, side_in)
            if best is None:
                raise SpecError(f"回頭邊 {e.src}→{e.dst} 找不到不穿過節點的路線：把回頭邊接到別的節點或調整邊的順序")
            _, pts, side, side_in = best
            lane_count[side] += 1
            used.setdefault(e.src, set()).add(side)
            if side_in:
                used.setdefault(e.dst, set()).add(side)
            routes[k] = pts

    # -- 換成投影片座標 --
    def _to_slide(
        self,
        starts: Sequence[float],
        length: Sequence[float],
        total_u: float,
        routes: list[list[Point]],
        title_side_minus: bool,
    ) -> Layout:
        p, sp = self.p, self.sp
        boxes = {nid: self._box(nid, starts) for nid in p.nodes}
        # 分組框（抽象座標）
        gboxes: list[tuple[float, float, float, float]] = []
        gtitles: list[tuple[float, float, float, float]] = []
        for members in p.groups:
            u_lo = min(boxes[m][0] for m in members) - sp.group_pad
            u_hi = max(boxes[m][0] + boxes[m][2] for m in members) + sp.group_pad
            v_lo = min(boxes[m][1] for m in members) - sp.group_pad
            v_hi = max(boxes[m][1] + boxes[m][3] for m in members) + sp.group_pad
            if p.vertical:
                if title_side_minus:
                    u_lo -= sp.group_title
                else:
                    u_hi += sp.group_title
            else:
                v_lo -= sp.group_title
            gboxes.append((u_lo, v_lo, u_hi - u_lo, v_hi - v_lo))
        v_vals = [b[1] for b in boxes.values()] + [b[1] + b[3] for b in boxes.values()]
        v_vals += [pt[1] for pts in routes for pt in pts]
        v_vals += [g[1] for g in gboxes] + [g[1] + g[3] for g in gboxes]
        v_min, v_max = min(v_vals), max(v_vals)
        u_vals = [0.0, total_u] + [g[0] for g in gboxes] + [g[0] + g[2] for g in gboxes]
        u_min, u_max = min(u_vals), max(u_vals)
        span_u, span_v = u_max - u_min, v_max - v_min

        def pt(u: float, v: float) -> Point:
            uu, vv = u - u_min, v - v_min
            if p.direction == "TB":
                return (vv, uu)
            if p.direction == "BT":
                return (vv, span_u - uu)
            if p.direction == "LR":
                return (uu, vv)
            return (span_u - uu, vv)

        def rect(box: tuple[float, float, float, float]) -> Rect:
            u0, v0, L, B = box
            (x1, y1), (x2, y2) = pt(u0, v0), pt(u0 + L, v0 + B)
            return (min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))

        node_rects = {nid: rect(b) for nid, b in boxes.items()}
        group_rects = [rect(g) for g in gboxes]
        for g in group_rects:
            gtitles.append(
                (
                    g[0] + sp.group_pad,
                    g[1] + sp.group_pad / 2,
                    g[2] - 2 * sp.group_pad,
                    sp.group_title - sp.group_pad / 2,
                )
            )
        for gi, (members, g) in enumerate(zip(p.groups, group_rects, strict=True)):
            for nid, r in node_rects.items():
                if nid not in members and _hits(g, r):
                    raise SpecError(
                        f"第 {gi + 1} 個分組的框會圈到組外的節點「{nid}」：讓組內節點彼此相連、或調整邊的順序讓它們排在一起"
                    )
        slide_routes = [[pt(u, v) for u, v in pts] for pts in routes]
        width, height = (span_v, span_u) if p.vertical else (span_u, span_v)
        return Layout(
            width=width,
            height=height,
            nodes=node_rects,
            routes=slide_routes,
            back=[k in p.back for k in range(len(p.edges))],
            groups=group_rects,
            group_titles=gtitles,
        )
