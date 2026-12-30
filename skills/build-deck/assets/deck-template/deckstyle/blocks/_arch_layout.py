"""`arch-graph` 的佈局：欄寬、欄距、列高、列距與字級，只依「要放的東西」與配到的高度算，規格不寫尺寸。

配到的高度夠時每列等高、列距一致。不夠時依序讓步，先讓看不出差別的、最後才動字級：

1. 方框上下的留白縮到 `t.box.air_min`。
2. 列距縮到還放得下經過的連線與標籤（沒有連線經過的縮得最多）。
3. 各列改依自己的字取高度，字少的列讓出高度。
4. 標題下的小字（`en`）併到標題同一行，再來才用字級表小一階的字。

處理層（`gates`）不占列：它放在兩列之間，那一個列距是它的一行字加上下兩截箭頭（寬裕時各一個 `row-gap`，擠的時候
各一個 `zone-pad`，分層圖裡正好填在兩條層帶之間）。
方框裡放不下一行的字先在標點與詞界換行（`linebreak.balance`），換行仍排不下才換小一階字，規格不必手寫換行。
任何一種都放不下就停在建置並說出差多少；不會畫出字壓在框線上的方框。同一張圖的單列方框共用一種字級，跨列的大方框放得下時
維持原字級。欄寬同理：字會折行時先把欄距縮到剛好放得下標籤，再換小一階。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import product
from typing import Any

from ..draw import card_text_height, split, stack_need
from ..flowlayout import Rect
from ..linebreak import balance
from ..measure import text_em, text_line_h
from ..spec import SpecError, as_lines
from ..theme import Theme
from . import _fields
from ._base import side_col

_SAME_COLUMN = 0.35  # 兩節點中心的水平差小於此值時，連線走直向
_EDGE_MARGIN = 0.1  # 垂直線落在寬節點的邊上時，離左右角至少這麼遠（英吋）
_TOL = 0.01  # 邊界相貼不算重疊（英吋）
_HEADER_CLEAR = 0.04  # 欄標題的字與下方徽章至少隔這麼遠（英吋）

#: 菱形裡文字可用的寬占菱形寬的比例；內接矩形的寬高比例相加為 1，文字高因此只能用到菱形高的 1 − 此值
DIAMOND_TEXT_W = 0.6
#: 剪影形狀（外形另畫、文字疊在內框）：箭頭只有桿身放字，屋頂兩側斜邊讓出的寬度不放字
SILHOUETTES = ("arrow-down", "arrow-up", "roof")

Node = Mapping[str, Any]
Slots = Mapping[str, tuple[float, float]]  # 節點 id → 在自己那一格裡的（左緣, 寬），都是格寬的比例


# ---- 字級 ----


@dataclass(frozen=True)
class Tier:
    """一種字級：標題與內文（pt），`inline` 是標題下的小字（`en`）併到標題同一行。"""

    title: float
    body: float
    inline: bool = False


def tiers(t: Theme, nodes: Sequence[Node]) -> list[Tier]:
    """依序試的字級：設計參數的大字，再來小一階；有 `en` 的圖各多一種併行的排法。"""
    size = lambda name: t.size("arch-graph", name)
    sizes = [(size("title"), size("body")), (size("small_title"), size("small_body"))]
    inline = (False, True) if any(nd.get("en") and not nd.get("fields") for nd in nodes) else (False,)
    return [Tier(title, body, way) for title, body in sizes for way in inline]


def node_text(nd: Node, tier: Tier) -> dict[str, Any]:
    """節點的文字參數（`card` 與 `card_text_height` 共用）；規格寫了 `tfs`、`bfs` 就照它。"""
    return {
        "title": nd["title"],
        "body": nd.get("sub"),
        "tfs": nd.get("tfs", tier.title),
        "bfs": nd.get("bfs", tier.body),
        "en": nd.get("en"),
        "en_inline": tier.inline,
    }


def fit_node(t: Theme, nd: Node, w: float, tier: Tier, pad: float) -> Node:
    """寬 `w` 的方框放不下一行時，在標點與詞界換行後的節點；放得下的字原樣不動。

    欄位清單自己驗寬，剪影的內框隨高度變，都不在這裡換行。
    """
    if nd.get("fields") or nd.get("shape") in SILHOUETTES:
        return nd
    room = (w * DIAMOND_TEXT_W if nd.get("shape") == "decision" else w - 2 * pad) * t.lint.safety
    text = node_text(nd, tier)
    title_size = text["tfs"] * (1 + t.lint.bold_extra)
    out = {**nd, "title": balance(str(text["title"]), title_size, room)}
    if text["body"]:
        out["sub"] = [balance(item, text["bfs"], room) for item in as_lines(text["body"])]
    if text["en"] and not tier.inline:
        out["en"] = balance(text["en"], t.type.label, room)
    return out


def line_widths(t: Theme, nd: Node, tier: Tier) -> list[float]:
    """方框節點每一行的估寬（英吋，未除安全係數），與零折行檢查同一套估法。"""
    text = node_text(nd, tier)
    widths = [text_em(ln) * text["tfs"] * (1 + t.lint.bold_extra) for ln in str(text["title"]).split("\n")]
    if text["en"]:
        en = [text_em(ln) * t.type.label for ln in str(text["en"]).split("\n")]
        if tier.inline:
            widths[-1] += t.type.label + en[0]  # 標題與小字之間空一個全形
        else:
            widths += en
    widths += [text_em(ln) * text["bfs"] for item in as_lines(text["body"]) for ln in item.split("\n")]
    return [w / 72 for w in widths]


def line_w(t: Theme, nd: Node, tier: Tier) -> float:
    """方框節點每一行都不折行所需的寬。"""
    return max(line_widths(t, nd, tier)) / t.lint.safety + 2 * t.box.node_pad_x + 0.02


def _text_pad(t: Theme, kw: Mapping[str, Any]) -> float:
    """量折行時方框文字的左右內距：置中的方框不寫內距，零折行檢查扣的是 `box-pad`。"""
    return t.lint.box_pad if kw.get("align") == "center" else t.box.node_pad_x


def _fits_width(t: Theme, nd: Node, w: float, tier: Tier, pad: float) -> bool:
    """每一行都排得進方框、不折行。欄位清單自己驗寬，剪影的內框隨高度變，都不在這裡判斷。"""
    if nd.get("fields") or nd.get("shape") in SILHOUETTES:
        return True
    room = w * DIAMOND_TEXT_W if nd.get("shape") == "decision" else w - 2 * pad
    return max(line_widths(t, nd, tier)) <= room * t.lint.safety + 1e-6


# ---- 節點的高度 ----


def diamond_pad_x(w: float) -> float:
    return w * (1 - DIAMOND_TEXT_W) / 2


def silhouette_frame(t: Theme, nd: Node, w: float, h: float) -> tuple[float, float, float]:
    """剪影裡放字的內框：（文字可用寬, 左緣內縮, 箭頭頭部或屋頂以外要讓出的高度）。

    箭頭只有桿身放字（寬 = 箭頭寬 × `arrow-shaft`，頭部那一段不放字）；屋頂放字的寬是兩側斜邊內縮後的寬。
    """
    if nd.get("shape") == "roof":
        inset = h * t.diagram.roof_slope
        return w - 2 * inset, inset, 0.0
    shaft = t.diagram.arrow_shaft
    return w * shaft, w * (1 - shaft) / 2, min(t.diagram.arrow_head_h, t.diagram.arrow_head_frac * h)


def node_need_h(t: Theme, nd: Node, w: float, tier: Tier) -> float:
    """節點放得下文字、上下各留 `t.box.air` 的高度；菱形的文字只能用到高的 1 − `DIAMOND_TEXT_W`。"""
    if nd.get("fields"):
        return _fields.need_h(t, nd)
    text = node_text(nd, tier)
    if nd.get("shape") == "decision":
        need = card_text_height(t, w, pad_x=diamond_pad_x(w), **text)
        return need / (1 - DIAMOND_TEXT_W) + 2 * t.diagram.diamond_air
    if nd.get("shape") in SILHOUETTES:
        # 屋頂兩側斜邊的內縮隨高度變、高度又隨字折行變：從方框高度起算，逼近三次就穩定
        h = card_text_height(t, w, pad_x=t.diagram.shape_pad, **text) + 2 * t.box.air
        for _ in range(3):
            text_w, _, head = silhouette_frame(t, nd, w, h)
            h = card_text_height(t, text_w, pad_x=t.diagram.shape_pad, **text) + head + 2 * t.box.air
        return h
    return card_text_height(t, w, pad_x=t.box.node_pad_x, **text) + 2 * t.box.air


def dot_fits(t: Theme, text: str) -> bool:
    """`badges` 的一項放不放得進圓形：一個中文字或兩個半形字可以，兩個中文字太寬，改畫成膠囊。"""
    return text_em(text) * t.type.label * (1 + t.lint.bold_extra) <= t.box.badge_d * 72


def badge_items(nd: Node) -> list[tuple[str, str | None]]:
    """節點 `badges` 的每個徽章 →（文字, kind）；只寫文字的 kind 為 None，沿用節點的顏色。"""
    return [(str(b[0]), b[1]) if isinstance(b, list) else (str(b), None) for b in nd.get("badges") or ()]


def badge_is_pill(nd: Node) -> bool:
    """節點的 `badge` 畫成膠囊：三個字以上，或寫了欄位清單（不論字數都畫膠囊）。"""
    text = str(nd.get("badge") or "")
    return len(text) > 2 or bool(text and nd.get("fields"))


def has_pill(t: Theme, nd: Node) -> bool:
    """方框上緣騎著膠囊：`badge` 那一個，或 `badges` 裡放不進圓形的。"""
    return badge_is_pill(nd) or any(not dot_fits(t, text) for text, _ in badge_items(nd))


def badge_drop(t: Theme, nd: Node) -> float:
    """徽章伸進方框上緣的深度（英吋）：膠囊與圓形並用時取較深的；沒有徽章是 0。"""
    pill = t.diagram.pill_h / 2 if badge_is_pill(nd) else 0.0
    dot = nd.get("badges") or (nd.get("badge") and not badge_is_pill(nd))
    return max(pill, t.diagram.badge_inset + t.box.badge_d / 2 if dot else 0.0)


def node_min_h(t: Theme, nd: Node, w: float, tier: Tier, air: float) -> float:
    """節點壓到最矮的高度：上下各留 `air`；有徽章時上緣另讓出徽章，與 `pad_top_below_badge` 的放得下條件一致。"""
    if nd.get("shape") == "decision" or nd.get("shape") in SILHOUETTES or nd.get("fields"):
        return node_need_h(t, nd, w, tier)
    need = card_text_height(t, w, pad_x=t.box.node_pad_x, **node_text(nd, tier))
    h = need + 2 * air
    if drop := badge_drop(t, nd):
        h = max(h, need + drop + t.box.badge_clear + t.diagram.node_pad_y)
    return h


# ---- 橫向：欄寬與欄距 ----


@dataclass(frozen=True)
class Grid:
    """節點網格的橫向佈局：第一欄左緣、欄寬與各欄間隙。"""

    left: float
    cw: float
    gaps: Sequence[float]

    def x(self, col: int) -> float:
        return self.left + col * self.cw + sum(self.gaps[:col])

    def span(self, col: int, n: int) -> float:
        return n * self.cw + sum(self.gaps[col : col + n - 1])

    def node_w(self, nd: Node) -> float:
        return self.span(nd["col"], nd.get("col_span", 1))

    def node_x(self, nd: Node, slots: Slots) -> tuple[float, float]:
        """節點的（左緣, 寬）：金字塔與同格並排的節點只占自己那一格的一段。"""
        left, frac = slots[nd["id"]]
        w = self.node_w(nd)
        return self.x(nd["col"]) + w * left, w * frac


def rows_of(it: Mapping[str, Any]) -> range:
    """節點、層帶或分組框占的列。"""
    return range(it["row"], it["row"] + it.get("row_span", 1))


def _share_rows(a: range, b: range) -> bool:
    return max(a.start, b.start) < min(a.stop, b.stop)


def is_adjacent_horizontal(a: Node, b: Node) -> bool:
    """兩節點是否為相鄰欄且以水平線相連（含跨列節點）。"""
    if not _share_rows(rows_of(a), rows_of(b)):
        return False
    left_nd, right_nd = (a, b) if a["col"] < b["col"] else (b, a)
    if right_nd["col"] != left_nd["col"] + left_nd.get("col_span", 1):
        return False
    return a["row"] == b["row"] or a.get("row_span", 1) != b.get("row_span", 1)


def horizontal_zone_pads(t: Theme, a: Node, b: Node, zones: Sequence[Mapping[str, Any]] | None) -> tuple[float, float]:
    """水平跨欄邊兩側是否緊鄰區域容器（zone）的外擴邊框：回傳 `(左擴, 右擴)`（英吋）。"""
    shared = range(max(a["row"], b["row"]), min(rows_of(a).stop, rows_of(b).stop))
    left_nd, right_nd = (a, b) if a["col"] < b["col"] else (b, a)
    left_end = left_nd["col"] + left_nd.get("col_span", 1)
    if not shared or left_end > right_nd["col"]:
        return 0.0, 0.0
    beside = [z for z in zones or () if _share_rows(rows_of(z), shared)]
    left = any(z["col"] + z.get("col_span", 1) == left_end for z in beside)
    right = any(z["col"] == right_nd["col"] for z in beside)
    return t.diagram.zone_pad if left else 0.0, t.diagram.zone_pad if right else 0.0


def _column_gaps(t: Theme, kw: Mapping[str, Any], has_side: bool, tight: bool) -> list[float]:
    """各欄間隙：依實際經過該間隙的邊標籤與區域邊框決定，再從較鬆的間隙回收餘裕，免得單一長標籤擠窄全圖的卡片。
    `tight` 時沒有標籤的間隙都縮到 `col-gap-min`，把寬度讓給節點的字。"""
    cols = kw.get("cols", 3)
    placed = {nd["id"]: nd for nd in kw["nodes"]}
    base_gap = t.diagram.col_gap_3 if (not has_side and cols == 3) else t.diagram.col_gap
    if any(nd.get("shape") == "decision" for nd in placed.values()):
        base_gap = t.diagram.col_gap_flow
    if tight:
        base_gap = min(base_gap, t.diagram.col_gap_min)
    need = [0.0] * max(cols - 1, 0)
    for ed in kw.get("edges") or ():
        a, b = placed.get(ed["from"]), placed.get(ed["to"])
        if ed.get("label") and a is not None and b is not None and is_adjacent_horizontal(a, b):
            left_nd = a if a["col"] < b["col"] else b
            gap_idx = left_nd["col"] + left_nd.get("col_span", 1) - 1
            lp, rp = horizontal_zone_pads(t, a, b, kw.get("zones"))
            w_em = text_em(str(ed["label"])) * t.type.label * (1 + t.lint.bold_extra) / 72
            need[gap_idx] = max(need[gap_idx], w_em + 2 * t.diagram.label_margin + lp + rp)
    gaps = [max(base_gap, n) for n in need]
    excess = sum(gaps) - base_gap * len(gaps)
    for i, least in enumerate(need):
        take = max(0.0, min(gaps[i] - max(t.diagram.col_gap_min, least), excess))
        gaps[i] -= take
        excess -= take
    return gaps


def band_label_w(t: Theme, bands: Sequence[Mapping[str, Any]]) -> float:
    """層名欄的寬：最長的層名與副標一行放得下，最寬到泳道的角色欄；再長就由零折行檢查擋下。"""
    tfs, bfs = t.size("arch-graph", "zone_title"), t.size("arch-graph", "zone_body")
    widths = [0.0]
    for band in bands:
        widths += [text_em(ln) * tfs * (1 + t.lint.bold_extra) for ln in str(band["title"]).split("\n")]
        widths += [text_em(ln) * bfs for ln in as_lines(band.get("sub"))]
    return min(max(widths) / 72 / t.lint.safety + 0.02, t.diagram.lane_label_w)


def _grid(t: Theme, kw: Mapping[str, Any], has_side: bool, graph_w: float, tight: bool) -> Grid:
    """橫向佈局。分組框比節點外擴一圈：貼著圖左右緣的分組，網格往內縮同樣的寬，框才不會突出版心。"""
    cols, bands = kw.get("cols", 3), kw.get("bands") or ()
    gaps = _column_gaps(t, kw, has_side, tight)
    if bands:
        left, right = t.diagram.frame_pad_x + band_label_w(t, bands) + t.diagram.band_label_gap, t.diagram.frame_pad_x
    else:
        zones = kw.get("zones") or ()
        left = t.diagram.zone_pad if any(z["col"] == 0 for z in zones) else 0.0
        right = t.diagram.zone_pad if any(z["col"] + z.get("col_span", 1) == cols for z in zones) else 0.0
    return Grid(t.layout.left + left, (graph_w - left - right - sum(gaps)) / cols, gaps)


def cell_of(it: Mapping[str, Any]) -> tuple[int, int, int, int]:
    """節點或分組框在網格上的（欄, 列, 跨欄數, 跨列數）。"""
    return it["col"], it["row"], it.get("col_span", 1), it.get("row_span", 1)


def _slots(
    t: Theme, nodes: Sequence[Node], pyramid: Sequence[str] | None, tier: Tier, cell_w: Callable[[Node], float]
) -> Slots:
    """每個節點占自己那一格的哪一段：一般占滿；同一格的幾個左右平分；金字塔由上而下等差加寬、置中。

    金字塔最上層是 `design.yml` 的 `pyramid-top`，任何一層的字放不下時整座加寬，層與層的差仍相等。
    """
    out = {nd["id"]: (0.0, 1.0) for nd in nodes}
    cells: dict[tuple[int, int, int, int], list[Node]] = {}
    for nd in nodes:
        cells.setdefault(cell_of(nd), []).append(nd)
    for group in cells.values():
        if len(group) > 1:
            w = cell_w(group[0])
            for nd, (x, part) in zip(group, split(0.0, w, len(group), t.diagram.cell_gap), strict=True):
                out[nd["id"]] = (x / w, part / w)
    by_id = {nd["id"]: nd for nd in nodes}
    levels = [by_id[i] for i in pyramid or ()]
    steps = [i / (len(levels) - 1) for i in range(len(levels))]
    top = t.diagram.pyramid_top
    for nd, step in list(zip(levels, steps, strict=True))[:-1]:
        top = max(top, (line_w(t, nd, tier) / cell_w(nd) - step) / (1 - step))
    top = min(top, 1.0)
    for nd, step in zip(levels, steps, strict=True):
        frac = top + (1 - top) * step
        out[nd["id"]] = ((1 - frac) / 2, frac)
    return out


# ---- 縱向：列高與列距 ----


@dataclass(frozen=True)
class Rows:
    """節點網格的縱向佈局：各列的高與列間的距離（英吋）。"""

    heights: tuple[float, ...]
    gaps: tuple[float, ...]

    def top(self, row: int) -> float:
        return sum(self.heights[:row]) + sum(self.gaps[:row])

    def span(self, row: int, n: int) -> float:
        return sum(self.heights[row : row + n]) + sum(self.gaps[row : row + n - 1])

    @property
    def total(self) -> float:
        return sum(self.heights) + sum(self.gaps)

    @property
    def channels(self) -> list[float]:
        """每個列距的中線（以網格上緣為 0）：繞線走這裡。"""
        return [self.top(r) + self.heights[r] + gap / 2 for r, gap in enumerate(self.gaps)]


def plumb(a: Rect, b: Rect) -> float | None:
    """上下兩個節點直接拉垂直線時的 x；拉不成直線回 `None`。

    中心對齊就走中間；一寬一窄（跨欄節點接單欄節點）時走窄的那一端的中心，落在寬的那一端的邊上。
    照中心判斷會從寬節點的側邊折回自己底下，線就穿過節點。
    """
    (ax, ay, aw, ah), (bx, by, bw, bh) = a, b
    if ay + ah > by + _TOL and by + bh > ay + _TOL:  # 高度重疊的不是上下鄰居
        return None
    a_mid, b_mid = ax + aw / 2, bx + bw / 2
    if abs(a_mid - b_mid) < _SAME_COLUMN:
        return (a_mid + b_mid) / 2
    (wide_x, wide_w), mid = ((ax, aw), b_mid) if aw > bw else ((bx, bw), a_mid)
    return mid if wide_x + _EDGE_MARGIN <= mid <= wide_x + wide_w - _EDGE_MARGIN else None


def _crossed_gaps(a: Node, b: Node, nodes: Sequence[Node], rows: int) -> tuple[range, bool]:
    """一條邊經過哪幾個列距，以及它是不是從上下繞過去的（兩端在同一列、中間隔著別的節點）。"""
    at_a, at_b = rows_of(a), rows_of(b)
    if at_a.stop <= at_b.start:
        return range(at_a.stop - 1, at_b.start), False
    if at_b.stop <= at_a.start:
        return range(at_b.stop - 1, at_a.start), False
    level = min(at_a, at_b, key=len)  # 水平線走列數少的那一端的高度
    left, right = sorted((a, b), key=lambda nd: nd["col"])
    between = range(left["col"] + left.get("col_span", 1), right["col"])
    clear = not any(
        nd["col"] < between.stop
        and nd["col"] + nd.get("col_span", 1) > between.start
        and _share_rows(rows_of(nd), level)
        for nd in nodes
        if nd is not a and nd is not b
    )
    return (range(0), False) if clear else (range(max(0, level.start - 1), min(rows - 1, level.stop)), True)


def _row_gaps(t: Theme, kw: Mapping[str, Any], grid: Grid, slots: Slots) -> tuple[list[float], list[float]]:
    """每個列距的（一般值, 最多縮到多少）。

    一般值整張圖一致：層與層之間用 `band-gap`（含兩層底帶各自的外擴），同一層裡與不分層的圖用 `row-gap`；有直向阻斷邊時
    加大到標準大小的「✕」放在連線中點、箭頭仍完整露出。擠的時候各列距只留給真的經過它的東西。
    """
    rows, d = kw.get("rows", 3), t.diagram
    placed = {nd["id"]: nd for nd in kw["nodes"]}
    layer = {r: i for i, b in enumerate(kw.get("bands") or ()) for r in rows_of(b)}
    same_layer = [layer.get(r, -1 - r) == layer.get(r + 1, -2 - r) for r in range(rows - 1)]
    plain = d.row_gap if rows >= 3 else d.row_gap_2
    normal = [plain if not layer or same else d.band_gap for same in same_layer]
    least = [d.row_gap_min if not layer or same else 2 * d.zone_pad + d.row_gap_min for same in same_layer]
    mark = d.blocked_mark_d + 2 * (t.diagram.arrow_room + t.diagram.edge_inset)

    def cell(nd: Node) -> Rect:  # 高度以列為單位，只用來判斷誰在上、誰在下
        x, w = grid.node_x(nd, slots)
        return x, nd["row"], w, nd.get("row_span", 1)

    for ed in kw.get("edges") or ():
        a, b = placed.get(ed["from"]), placed.get(ed["to"])
        if a is None or b is None:
            continue
        crossed, detour = _crossed_gaps(a, b, kw["nodes"], rows)
        straight = not detour and not (ed.get("from_side") or ed.get("to_side")) and plumb(cell(a), cell(b)) is not None
        if ed.get("kind") == "blocked" and straight:
            normal = [max(gap, mark) for gap in normal]
            if len(crossed) == 1:
                least[crossed[0]] = max(least[crossed[0]], mark)
        if not straight:
            room = 2 * t.diagram.stub + 0.04
        elif ed.get("label") and len(crossed) == 1:  # 跨好幾列的直線，標籤落在它經過的空格裡，不占列距
            room = d.row_gap_line
        else:
            room = d.row_gap_min + 2 * t.diagram.edge_inset
        for g in crossed:
            least[g] = max(least[g], room)
    for z in kw.get("zones") or ():
        for g in (z["row"] - 1, rows_of(z).stop - 1):
            if 0 <= g < rows - 1:
                least[g] = max(least[g], d.zone_pad + d.row_gap_min)
    for nd in kw["nodes"]:
        if nd["row"] and has_pill(t, nd):  # 膠囊徽章騎在方框上緣，伸進上面的列距
            least[nd["row"] - 1] = max(least[nd["row"] - 1], d.pill_h / 2 + d.row_gap_min)
    return normal, [min(lo, hi) for lo, hi in zip(least, normal, strict=True)]


def fit_rows(
    natural: float, floors: Sequence[float], gaps: Sequence[float], least: Sequence[float], avail: float
) -> Rows | None:
    """把高度 `avail` 分給各列：`natural` 是不擠時每列的高，`floors` 是各列最矮的高，`gaps`、`least` 是列距的一般值與下限。

    先等高（高到 `natural` 為止），再縮列距，最後各列依自己的下限取高度、剩下的平分；全部用上仍放不下回 `None`。
    """
    n, need = len(floors), max(floors)
    even = (avail - sum(gaps)) / n
    if even >= need - 1e-9:
        return Rows((min(natural, even),) * n, tuple(gaps))
    if n * need + sum(least) <= avail:
        room = sum(gaps) - sum(least)
        k = (avail - n * need - sum(least)) / room if room > 0 else 0.0
        return Rows((need,) * n, tuple(lo + k * (hi - lo) for lo, hi in zip(least, gaps, strict=True)))
    spare = avail - sum(floors) - sum(least)
    if spare < -1e-9:
        return None
    return Rows(tuple(f + max(spare, 0.0) / n for f in floors), tuple(least))


# ---- 整張圖 ----


@dataclass(frozen=True)
class Layout:
    """一張圖排好的佈局；`nodes` 是換好行的節點（`fit_node`），`tiers` 是每個節點的字級，`pad_top`、`pad_bottom` 是網格上下讓給底帶或分組框外擴的高度。"""

    grid: Grid
    slots: Slots
    rows: Rows
    nodes: Mapping[str, Node]
    tiers: Mapping[str, Tier]
    header: float
    pad_top: float
    pad_bottom: float
    tier: Tier  # 整張圖的字級；處理層的層名照它

    @property
    def total(self) -> float:
        return self.header + self.pad_top + self.rows.total + self.pad_bottom


@dataclass(frozen=True)
class _Plan:
    """一種字級與欄距的組合：各列不擠時與最矮的高度、列距的上下限。還沒有決定配到多高。"""

    tier: Tier
    grid: Grid
    slots: Slots
    natural: float
    floors: list[float]
    gaps: list[float]
    least: list[float]
    fits_width: bool
    nodes: Mapping[str, Node]  # 這種組合下換好行的節點
    wrap: bool

    @property
    def min_total(self) -> float:
        return sum(self.floors) + sum(self.least)


def _badge_rise(t: Theme, nd: Node) -> float:
    """徽章突出方框上緣的高度（英吋）：膠囊騎在框線上，圓形的圓心在框線附近；沒有徽章是 0。"""
    pill = t.diagram.pill_h / 2 if has_pill(t, nd) else 0.0
    if not nd.get("badges") and (badge_is_pill(nd) or not nd.get("badge")):
        return pill
    return max(pill, t.box.badge_d / 2 - (0.0 if nd.get("shape") == "decision" else t.diagram.badge_inset))


def _frame(t: Theme, kw: Mapping[str, Any]) -> tuple[float, float, float]:
    """網格以外的高度：（欄標題, 上緣外擴, 下緣外擴）。欄標題下方本來就有空間，分組框的外擴不另留。"""
    header = t.diagram.header_h if kw.get("col_headers") else 0.0
    if kw.get("bands"):
        return header, t.diagram.zone_pad, t.diagram.zone_pad
    zones, rows = kw.get("zones") or (), kw.get("rows", 3)
    top = t.diagram.zone_pad if not header and any(z["row"] == 0 for z in zones) else 0.0
    bottom = t.diagram.zone_pad if any(rows_of(z).stop == rows for z in zones) else 0.0
    return header, top, bottom


def header_lift(t: Theme, col_headers: Sequence[str], nodes: Sequence[Node], pad_top: float) -> float:
    """欄標題的字要往上提多少（英吋），才和第一列突出的徽章隔開；只挪用字上方的空白，圖的位置與高度都不變。"""
    size = t.size("arch-graph", "header")
    text_h = max(h.count("\n") + 1 for h in col_headers) * text_line_h(t, size)
    rise = max((_badge_rise(t, nd) for nd in nodes if nd["row"] == 0), default=0.0)
    blank = max(0.0, (t.diagram.header_h - text_h) / 2)  # 字在標題列裡置中，上下各有這麼多空白
    return min(blank, max(0.0, rise + _HEADER_CLEAR - blank - pad_top)) if rise else 0.0


def _zone_title_h(t: Theme, z: Mapping[str, Any], grid: Grid) -> float:
    """分組框標題與副標的高度（英吋）。"""
    tfs, bfs = t.size("arch-graph", "zone_title"), t.size("arch-graph", "zone_body")
    w = grid.span(z["col"], z.get("col_span", 1)) + 2 * t.diagram.zone_pad
    return card_text_height(t, w, z["title"], z.get("sub"), tfs, bfs, pad_x=t.diagram.frame_pad_x)


def gate_h(t: Theme, gate: Mapping[str, Any], w: float, tier: Tier, gap: float) -> float:
    """處理層在列距 `gap` 裡的高：一行層名加上下內距（箭頭停在它的上緣）；列距不夠時先收內距，箭頭留 `zone-pad`。"""
    text = card_text_height(t, w, gate["title"], None, tier.title, tier.body, pad_x=t.box.node_pad_x)
    return max(text, min(text + 2 * t.diagram.node_pad_y, gap - 2 * t.diagram.zone_pad))


def _plan(
    t: Theme, kw: Mapping[str, Any], has_side: bool, graph_w: float, tier: Tier, tight: bool, air: float, wrap: bool
) -> _Plan:
    nodes, rows = kw["nodes"], kw.get("rows", 3)
    grid = _grid(t, kw, has_side, graph_w, tight)
    slots = _slots(t, nodes, kw.get("pyramid"), tier, grid.node_w)
    width = {nd["id"]: grid.node_x(nd, slots)[1] for nd in nodes}
    if wrap:
        nodes = [fit_node(t, nd, width[nd["id"]], tier, _text_pad(t, kw)) for nd in nodes]
    gaps, least = _row_gaps(t, kw, grid, slots)
    for gate in kw.get("gates") or ():
        g = gate["above"] - 1
        # 上下各一截箭頭：寬裕時取一般列距，擠的時候縮到 `zone-pad`、層名不留內距
        gaps[g] = max(gaps[g], gate_h(t, gate, graph_w, tier, math.inf) + 2 * t.diagram.row_gap)
        least[g] = max(least[g], gate_h(t, gate, graph_w, tier, 0.0) + 2 * t.diagram.zone_pad)
    single = [nd for nd in nodes if nd.get("row_span", 1) == 1]
    natural = max((node_need_h(t, nd, width[nd["id"]], tier) for nd in single), default=2 * t.box.air)
    floors = [
        max((node_min_h(t, nd, width[nd["id"]], tier, air) for nd in single if nd["row"] == r), default=2 * air)
        for r in range(rows)
    ]
    for z in kw.get("zones") or ():  # 分組框的標題自己占一列：那一列沒有節點也要放得下標題
        if z.get("title"):
            floors[z["row"]] = max(floors[z["row"]], _zone_title_h(t, z, grid))
    for nd in nodes:  # 跨列節點的字比它跨的幾列還高時，那幾列平均加高
        if (n := nd.get("row_span", 1)) > 1:
            r, need = nd["row"], node_min_h(t, nd, width[nd["id"]], tier, air)
            if (short := need - sum(floors[r : r + n]) - sum(least[r : r + n - 1])) > 0:
                floors[r : r + n] = [f + short / n for f in floors[r : r + n]]
    fits = all(_fits_width(t, nd, width[nd["id"]], tier, _text_pad(t, kw)) for nd in nodes)
    fitted = {nd["id"]: nd for nd in nodes}
    return _Plan(tier, grid, slots, max(natural, *floors), floors, gaps, least, fits, fitted, wrap)


def _plans(t: Theme, kw: Mapping[str, Any], has_side: bool, graph_w: float) -> Iterator[_Plan]:
    """由最寬鬆到最緊湊的組合：留白、字級依序收緊；同一字級先試整行排、調欄距，仍放不下才換行。"""
    airs, ways = (t.box.air_min, t.diagram.air_tight), (False, True)
    for air, tier, wrap, tight in product(airs, tiers(t, kw["nodes"]), ways, ways):
        yield _plan(t, kw, has_side, graph_w, tier, tight, air, wrap)


def _graph_w(t: Theme, kw: Mapping[str, Any]) -> tuple[bool, float, float]:
    """（有沒有論證欄, 圖的寬, 論證欄的寬）。"""
    side = kw.get("side_thesis")
    side_w = side_col(t, side, bullet=True, min_w=t.layout.side_w)  # 預設欄寬，文字需要時加寬
    return bool(side), t.layout.width - side_w - (t.layout.side_gap if side else 0.0), side_w


def plan(t: Theme, kw: Mapping[str, Any], height: float) -> tuple[Layout, float, float]:
    """在高度 `height` 裡排出整張圖，回傳（佈局, 圖的寬, 論證欄的寬）。

    取第一個高度放得下、每行字也不折行的組合；字怎麼排都會折行時，取第一個高度放得下的，由零折行檢查點名要縮短哪一行。
    """
    has_side, graph_w, side_w = _graph_w(t, kw)
    header, top, bottom = _frame(t, kw)
    avail = height - header - top - bottom
    spare: tuple[_Plan, Rows] | None = None
    for p in _plans(t, kw, has_side, graph_w):
        rows = fit_rows(p.natural, p.floors, p.gaps, p.least, avail)
        if rows is None:
            continue
        spare = spare or (p, rows)
        if p.fits_width:
            spare = p, rows
            break
    if spare is None:
        raise too_tall(t, kw, height)
    p, rows = spare
    nodes, node_tiers = _node_tiers(t, kw, p, rows)
    return Layout(p.grid, p.slots, rows, nodes, node_tiers, header, top, bottom, p.tier), graph_w, side_w


def _node_tiers(t: Theme, kw: Mapping[str, Any], p: _Plan, rows: Rows) -> tuple[Mapping[str, Node], Mapping[str, Tier]]:
    """每個節點換好行的文字與字級：單列方框一致；圖縮小一階時，跨列的大方框放得下原字級就維持，主從才分得清楚。"""
    big, pad = tiers(t, kw["nodes"])[0], _text_pad(t, kw)
    nodes, sizes = dict(p.nodes), {nd["id"]: p.tier for nd in kw["nodes"]}
    if p.tier == big:
        return nodes, sizes
    for nd in (nd for nd in kw["nodes"] if nd.get("row_span", 1) > 1):
        w, h = p.grid.node_x(nd, p.slots)[1], rows.span(nd["row"], nd["row_span"])
        large = fit_node(t, nd, w, big, pad) if p.wrap else nd
        if node_min_h(t, large, w, big, t.box.air_min) <= h and _fits_width(t, large, w, big, pad):
            nodes[nd["id"]], sizes[nd["id"]] = large, big
    return nodes, sizes


def too_tall(t: Theme, kw: Mapping[str, Any], room: float) -> SpecError:
    """整張圖縮到最緊仍放不下：說出差多少、哪個節點的字最多與改法。"""
    has_side, graph_w, _ = _graph_w(t, kw)
    p = min(_plans(t, kw, has_side, graph_w), key=lambda p: p.min_total)
    height = {
        nd["id"]: node_min_h(t, p.nodes[nd["id"]], p.grid.node_x(nd, p.slots)[1], p.tier, t.diagram.air_tight)
        for nd in kw["nodes"]
    }
    top = max(kw["nodes"], key=lambda nd: height[nd["id"]] / nd.get("row_span", 1))
    what = f"，{len(top['fields'])} 列欄位" if top.get("fields") else ""
    return SpecError(
        f"{kw.get('rows', 3)} 列的圖放不下文字：最矮也要 {sum(_frame(t, kw)) + p.min_total:.2f} 吋，這裡只有 {room:.2f} 吋。"
        f"字最多的是節點「{top['title']}」（{height[top['id']]:.2f} 吋{what}）：縮短它的文字、把副標寫成一行、合併或減少幾列，"
        "或拆成兩頁"
    )


def min_height(t: Theme, kw: Mapping[str, Any]) -> float:
    """整張圖最矮能畫到多高（英吋）：所有組合裡最緊的一種，優先取每行字都不折行的。"""
    has_side, graph_w, _ = _graph_w(t, kw)
    plans = list(_plans(t, kw, has_side, graph_w))
    fits = [p for p in plans if p.fits_width] or plans
    return sum(_frame(t, kw)) + min(p.min_total for p in fits)


def natural_height(t: Theme, kw: Mapping[str, Any]) -> float:
    """不擠時整塊的高度（英吋）：每列等高、留白足夠；論證欄比圖高時取論證欄。"""
    has_side, graph_w, side_w = _graph_w(t, kw)
    plans = _plans(t, kw, has_side, graph_w)
    first = next(plans)
    p = first if first.fits_width else next((q for q in plans if q.fits_width), first)  # 與 `plan` 取同一種組合
    h = sum(_frame(t, kw)) + kw.get("rows", 3) * p.natural + sum(p.gaps)
    return max(h, stack_need(t, side_w, kw["side_thesis"], True)) if has_side else h
