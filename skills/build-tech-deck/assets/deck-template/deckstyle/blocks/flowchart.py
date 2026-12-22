"""`flowchart`：自動排版的流程圖。規格只寫節點、邊與分組，位置與連線由引擎算（`flowlayout`）。

寫法比照 Mermaid flowchart：`direction` 是 TB、BT、LR、RL；節點的 `shape` 用 ISO 5807 的流程圖符號，畫成
PowerPoint 內建的流程圖圖案（`terminal` 開始與結束、`process` 處理、`decision` 判斷、`io` 輸入輸出、
`subprocess` 已定義的子流程、`document` 文件、`database` 資料庫、`manual` 人工作業、`preparation` 準備、
`connector` 接點）。邊的 `label` 先貼出口第一段，放不下就沿路線往後找；`kind` 同其他圖（`forward`、`green`、
`dashed`、`blocked`），`arrow` 是 `forward`、`both` 或 `none`；`groups` 是 Mermaid 的 subgraph，畫成虛線框加標題。

排版照 Graphviz dot 與 dagre 的分層法：主線是每個節點規格裡的第一條出邊，判斷的第一個分支因此直走，其餘分支往旁邊開；
分岔與匯流共用一條主幹，奇數條時對齊中間那條。指回前面步驟的邊（補正後重審）走圖外側的回頭道。字一律放在符號的
內框裡，零折行檢查量到的寬就是字真正能用的寬；字被擋住、連線穿過節點、圖超出版面都停在建置時。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from ..design import EDGE_KINDS
from ..draw import (
    badge,
    badge_fill,
    card,
    card_text_height,
    edge_label_color,
    edge_style,
    outline,
    pill,
    pill_kind,
    pill_w,
    seg,
    text_box,
)
from ..flowlayout import (
    DIRECTIONS,
    Edge,
    Layout,
    Node,
    Point,
    Rect,
    Segment,
    layout,
    overlaps,
    segment_rect,
    shares,
)
from ..measure import text_em, text_line_h
from ..outline import md_edges, md_parts, md_table
from ..schema import INT, STR, STRS
from ..spec import SpecError, as_lines
from ..theme import Theme
from ._base import Block, Context, check_unique, stop_at_pill

#: 節點符號 → PowerPoint 圖案（process 用品牌的圓角卡片）
SHAPES: dict[str, Any] = {
    "process": None,
    "terminal": MSO_SHAPE.FLOWCHART_TERMINATOR,
    "decision": MSO_SHAPE.DIAMOND,
    "io": MSO_SHAPE.FLOWCHART_DATA,
    "subprocess": MSO_SHAPE.FLOWCHART_PREDEFINED_PROCESS,
    "document": MSO_SHAPE.FLOWCHART_DOCUMENT,
    "database": MSO_SHAPE.CAN,
    "manual": MSO_SHAPE.FLOWCHART_MANUAL_OPERATION,
    "preparation": MSO_SHAPE.FLOWCHART_PREPARATION,
    "connector": MSO_SHAPE.FLOWCHART_CONNECTOR,
}
EDGE_ARROWS = ("forward", "both", "none")

#: 各符號的字能用的內框：左右各內縮寬的比例、上緣與下緣各內縮高的比例（照 PowerPoint 圖案的斜邊與曲線）
_INSET: dict[str, tuple[float, float, float]] = {
    "process": (0.0, 0.0, 0.0),
    "terminal": (0.14, 0.0, 0.0),
    "decision": (0.2, 0.3, 0.3),
    "io": (0.2, 0.0, 0.0),
    "subprocess": (0.125, 0.0, 0.0),
    "document": (0.0, 0.0, 0.2),
    "database": (0.0, 0.0, 0.0),  # 圓柱的上下弧依 min(寬, 高) 算，另外處理
    "manual": (0.2, 0.0, 0.0),
    "preparation": (0.2, 0.0, 0.0),
    "connector": (0.15, 0.15, 0.15),
}
_SLACK = 0.02  # 估寬剛好等於可用寬時，浮點誤差會讓零折行檢查判成超出


@dataclass(frozen=True)
class _Text:
    title: str
    body: list[str]
    tfs: float
    bfs: float


def _text(t: Theme, nd: Mapping[str, Any]) -> _Text:
    return _Text(nd["title"], as_lines(nd.get("sub")), t.size("flowchart", "title"), t.size("flowchart", "body"))


def _line_w(t: Theme, text: str, size: float, bold: bool) -> float:
    """一行字不折行需要的寬（英吋），照零折行檢查的估寬與安全係數。"""
    return text_em(text) * size * ((1 + t.lint.bold_extra) if bold else 1) / 72 / t.lint.safety


def _text_w(t: Theme, tx: _Text) -> float:
    return max(
        [_line_w(t, line, tx.tfs, True) for line in tx.title.split("\n")]
        + [_line_w(t, b, tx.bfs, False) for b in tx.body]
    )


def _text_h(t: Theme, tx: _Text, w: float) -> float:
    return card_text_height(t, w, tx.title, tx.body, tx.tfs, tx.bfs, pad_x=0.0)


def _inner(t: Theme, shape: str, x: float, y: float, w: float, h: float) -> Rect:
    """符號裡放字的內框（投影片座標）。"""
    if shape == "database":
        ss = min(w, h)
        top, bottom = ss / 4, ss / 8
        return (x + t.box.node_pad_x, y + top, w - 2 * t.box.node_pad_x, h - top - bottom)
    fx, ft, fb = _INSET[shape]
    pad = 0.0 if shape in ("decision", "connector") else t.box.node_pad_x
    return (x + w * fx + pad, y + h * ft, w * (1 - 2 * fx) - 2 * pad, h * (1 - ft - fb))


def _need_w(t: Theme, shape: str, tx: _Text) -> float:
    """放得下最長一行的符號寬。"""
    fx = _INSET[shape][0]
    pad = 0.0 if shape in ("decision", "connector") else t.box.node_pad_x
    return (_text_w(t, tx) + 2 * pad + _SLACK) / (1 - 2 * fx)


def _need_h(t: Theme, shape: str, tx: _Text, w: float) -> float:
    """寬為 w 時放得下文字的符號高。"""
    _, _, iw, _ = _inner(t, shape, 0, 0, w, 1.0)
    th = _text_h(t, tx, iw)
    if shape == "decision":
        return (th + 2 * t.diagram.diamond_air) / (1 - 2 * _INSET["decision"][1])
    if shape == "database":
        # 圓柱上弧占 min(寬, 高)／4、下弧占／8：比寬矮時字的內框是高的 5/8，比寬高時是高減 3·寬／8
        tall = (th + 2 * t.flowchart.air) / (1 - 3 / 8)
        return tall if tall <= w else th + 2 * t.flowchart.air + 3 * w / 8
    _, ft, fb = _INSET[shape]
    return (th + 2 * t.flowchart.air) / (1 - ft - fb)


def _label_size(t: Theme, label: str) -> tuple[float, float]:
    w = _line_w(t, label, t.type.label, True) + 0.04
    return w, text_line_h(t, t.type.label)


def _sizes(t: Theme, nodes: Sequence[Mapping[str, Any]]) -> dict[str, tuple[float, float]]:
    """節點大小：寬依各自最長一行（至少 `t.flowchart.min_w`），一般方框類同高；判斷、文件、資料庫依自己的字取高。"""
    needs: dict[str, tuple[float, float]] = {}  # 各自放得下字的寬與高
    shapes = {nd["id"]: nd.get("shape", "process") for nd in nodes}
    for nd in nodes:
        shape, tx = shapes[nd["id"]], _text(t, nd)
        if shape == "connector":
            needs[nd["id"]] = t.flowchart.connector_d, t.flowchart.connector_d
            continue
        w = max(t.flowchart.min_w * (1.25 if shape == "decision" else 1.0), _need_w(t, shape, tx))
        needs[nd["id"]] = w, _need_h(t, shape, tx, w)
    own = ("connector", "decision", "document", "database")
    box_h = max((h for i, (_, h) in needs.items() if shapes[i] not in own), default=0.0)
    return {i: (w, h if shapes[i] == "connector" else max(box_h, h)) for i, (w, h) in needs.items()}


def _plan(t: Theme, kw: Mapping[str, Any]) -> Layout:
    nodes = kw["nodes"]
    edges = kw.get("edges") or []
    direction = kw.get("direction", "TB")
    sizes = _sizes(t, nodes)
    labels = {i: _label_size(t, ed["label"]) for i, ed in enumerate(edges) if ed.get("label")}
    vertical = direction in ("TB", "BT")
    room: dict[str, float] = {}  # 判斷兩側的出口要留給標籤的空間
    for i, (lw, lh) in labels.items():
        src = edges[i]["from"]
        room[src] = max(room.get(src, 0.0), (lw if vertical else lh) + 2 * t.flowchart.label_gap)
    lay_nodes = [
        Node(
            nd["id"],
            *sizes[nd["id"]],
            decision=nd.get("shape") == "decision",
            rank=nd.get("rank"),
            side_room=room.get(nd["id"], 0.0) if nd.get("shape") == "decision" else 0.0,
        )
        for nd in nodes
    ]
    lay_edges = [Edge(ed["from"], ed["to"], labels.get(i)) for i, ed in enumerate(edges)]
    groups = [g["members"] for g in kw.get("groups") or []]
    return layout(lay_nodes, lay_edges, direction=direction, groups=groups, spacing=t.flowchart)


def _height(t: Theme, kw: Mapping[str, Any], share: float) -> float:
    try:
        return min(share, _plan(t, kw).height)
    except SpecError:
        return share  # 規格錯誤交給 draw 報出來


def _check_fit(t: Theme, lay: Any, direction: str, room: float) -> None:
    """排定的流程圖比版心寬、或比能用的高度高就停在建置時，並說出改法；畫圖與向引擎宣告下限時共用。"""
    if lay.width > t.layout.width + 0.01:
        other = "TB" if direction in ("LR", "RL") else "LR"
        raise SpecError(
            f"流程圖寬 {lay.width:.2f} 吋，超出版面 {t.layout.width:.2f} 吋：改用 direction: {other}、縮短節點文字或拆成兩頁"
        )
    if lay.height > room + 0.01:
        other = "LR" if direction in ("TB", "BT") else "TB"
        raise SpecError(
            f"流程圖高 {lay.height:.2f} 吋，這一頁只剩 {room:.2f} 吋：改用 direction: {other}、減少節點或拆成兩頁"
        )


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    """流程圖版面排定的高度：圖不能縮，配到的比它矮就壓到別的區塊；比整頁還高由 `_check_fit` 說出改法。"""
    lay = _plan(t, kw)
    _check_fit(t, lay, kw.get("direction", "TB"), ctx.avail)
    return lay.height


def _label_spots(segs: Sequence[Segment], w: float, h: float, g: float, prefer_left: bool) -> list[tuple[Rect, int]]:
    """標籤的候選位置與它貼著的線段：先第一段，再沿路線往後；直段寫在線的兩側，橫段寫在線的上下。

    第一段依序試起點（出口旁）、終點、中間；後面幾段先試中間，離分岔與轉角最遠。`g` 是標籤與線、與出口的距離。
    """
    out: list[tuple[Rect, int]] = []
    for j, ((x0, y0), (x1, y1)) in enumerate(segs):
        if abs(x1 - x0) < 1e-6:  # 直段
            down = y1 > y0
            ys = [y0 + g if down else y0 - g - h, y1 - g - h if down else y1 + g]
            ys.insert(0 if j else 2, (y0 + y1) / 2 - h / 2)
            xs = [x0 - g - w, x0 + g] if prefer_left or j else [x0 + g, x0 - g - w]
            out += [((x, yy, w, h), j) for yy in ys for x in xs]
        else:
            right = x1 > x0
            xs = [x0 + g if right else x0 - g - w, x1 - g - w if right else x1 + g]
            xs.insert(0 if j else 2, (x0 + x1) / 2 - w / 2)
            out += [((x, yy, w, h), j) for x in xs for yy in (y0 - g - h, y0 + g)]
    return out


def _blocked_mark(pts: Sequence[Point], d: float) -> Rect:
    """`kind: blocked` 的 ✕ 佔的框：畫在路線最長那一段的中點，`d` 是直徑。"""
    (x0, y0), (x1, y1) = max(pairwise(pts), key=lambda s: abs(s[1][0] - s[0][0]) + abs(s[1][1] - s[0][1]))
    return (x0 + x1 - d) / 2, (y0 + y1 - d) / 2, d, d


def _beside(s: Segment, label: Rect) -> Segment:
    """標籤旁邊那一截線：這一截若與別條邊共線，讀者分不出標籤屬於哪一條，候選就排到後面。"""
    (x0, y0), (x1, y1) = s
    if abs(x1 - x0) < 1e-6:
        return (x0, max(min(y0, y1), label[1])), (x1, min(max(y0, y1), label[1] + label[3]))
    return (max(min(x0, x1), label[0]), y0), (min(max(x0, x1), label[0] + label[2]), y1)


def _check_routes(
    boxes: Mapping[str, Rect],
    routes: Sequence[Sequence[Point]],
    edges: Sequence[Mapping[str, Any]],
    titles: Mapping[str, str],
) -> None:
    """連線不能穿過兩端以外的節點（排版已避開，這裡再守一次）。"""
    for ed, pts in zip(edges, routes, strict=True):
        for a, b in pairwise(pts):
            for nid, box in boxes.items():
                if nid not in (ed["from"], ed["to"]) and overlaps(segment_rect(a, b), box):
                    raise SpecError(f"邊 {ed['from']}→{ed['to']} 的連線穿過節點「{titles[nid]}」：調整邊的順序或分組")


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    nodes: Sequence[dict[str, Any]],
    edges: Sequence[dict[str, Any]] | None = None,
    groups: Sequence[dict[str, Any]] | None = None,
    direction: str = "TB",
) -> float:
    """自動排版的流程圖：符號、連線、標籤、分組框；超出版面、字被擋住都停在建置時。"""
    edges = list(edges or [])
    kw = {"nodes": nodes, "edges": edges, "groups": groups, "direction": direction}
    lay = _plan(t, kw)
    _check_fit(t, lay, direction, height)
    ox = t.layout.left + (t.layout.width - lay.width) / 2

    def shift(r: Rect) -> Rect:
        return (r[0] + ox, r[1] + y, r[2], r[3])

    boxes = {nid: shift(r) for nid, r in lay.nodes.items()}
    routes = [[(px + ox, py + y) for px, py in pts] for pts in lay.routes]
    titles = {nd["id"]: nd["title"].replace("\n", "") for nd in nodes}
    _check_routes(boxes, routes, edges, titles)

    # 1. 分組框與標題
    obstacles: list[Rect] = list(boxes.values())
    segments = [seg_ for pts in routes for seg_ in pairwise(pts)]
    borders: list[tuple[Point, Point]] = []
    size = t.size("flowchart", "group")
    for g, box, title_box in zip(groups or [], lay.groups, lay.group_titles, strict=True):
        gx, gy, gw, gh = shift(box)
        g_kind = g.get("kind", "gray")
        border = t.muted if g_kind == "gray" else None
        card(t, slide, gx, gy, gw, gh, g_kind, "", tfs=size, bfs=size, dash=True, line_color=border)
        corners = [(gx, gy), (gx + gw, gy), (gx + gw, gy + gh), (gx, gy + gh)]
        borders += pairwise([*corners, corners[0]])
        tx, ty, tw, th = shift(title_box)
        need = _line_w(t, g["title"], size, True)
        if need > tw + 0.01:
            raise SpecError(f"分組「{g['title']}」的標題比框寬：縮短標題")
        # 標題先靠左；被連線穿過就改靠右、再改置中
        spots = [(tx, ty, need, th), (tx + tw - need, ty, need, th), (tx + (tw - need) / 2, ty, need, th)]
        title_rect = next((r for r in spots if not any(overlaps(segment_rect(*s), r) for s in segments)), None)
        if title_rect is None:
            raise SpecError(f"分組「{g['title']}」的標題被連線穿過：縮短標題或調整組內節點")
        align = (PP_ALIGN.LEFT, PP_ALIGN.RIGHT, PP_ALIGN.CENTER)[spots.index(title_rect)]
        look = {"size": size, "color": t.muted, "bold": True, "anchor": MSO_ANCHOR.MIDDLE, "align": align}
        text_box(t, slide, tx, ty, tw, th, g["title"], **look)
        obstacles.append(title_rect)

    pills: dict[str, Rect] = {}  # 三字以上的徽章：膠囊騎在節點上緣
    for nd in nodes:
        if len(b_str := str(nd.get("badge", ""))) > 2:
            x, yy, _, _ = boxes[nd["id"]]
            pills[nd["id"]] = x, yy - t.diagram.pill_h / 2, pill_w(t, b_str), t.diagram.pill_h

    # 2. 連線
    d = t.diagram.blocked_mark_d
    marks = [_blocked_mark(p, d) if e.get("kind") == "blocked" else None for e, p in zip(edges, routes, strict=True)]
    for ed, pts, mark in zip(edges, routes, marks, strict=True):
        color, dash = edge_style(t, ed.get("kind"))
        arrow = ed.get("arrow", "forward")
        segs = list(pairwise(pts))
        drawn = stop_at_pill(pts, pills.get(ed["from"]), pills.get(ed["to"]), t.diagram.edge_inset)
        for j, (a, b) in enumerate(pairwise(drawn)):
            end, start = arrow != "none" and j == len(segs) - 1, arrow == "both" and j == 0
            seg(t, slide, *a, *b, color=color, dash=dash, arrow=end, start_arrow=start)
        if mark:
            look = {"fill": t.tones["red"].line, "ink": t.white, "d": d}
            badge(t, slide, mark[0] + d / 2, mark[1] + d / 2, "✕", fs=t.size("flowchart", "blocked_mark"), **look)
        if not ed.get("label"):
            continue
        lw, lh = _label_size(t, ed["label"])
        src = boxes[ed["from"]]
        prefer_left = segs[0][0][0] < src[0] + src[2] / 2 - 0.01
        others = [s for other in routes if other is not pts for s in pairwise(other)]
        spots = _label_spots(segs, lw, lh, t.flowchart.label_gap, prefer_left)
        # 壓到 ✕ 的排最後而不是排除：擠到沒有別的位置時仍畫得出來，由 lint 回報互壓
        spots.sort(
            key=lambda spot: (
                any(m and overlaps(spot[0], m) for m in marks),
                any(shares(_beside(segs[spot[1]], spot[0]), s) for s in others),
            )
        )
        for rect, j in spots:
            lines = [segment_rect(*s) for s in [s for s in segments if s != segs[j]] + borders]
            if not any(overlaps(rect, r) for r in obstacles + lines):
                break
        else:
            raise SpecError(f"邊 {ed['from']}→{ed['to']} 的標籤「{ed['label']}」放不下：縮短標籤或調整邊的順序")
        obstacles.append(rect)
        align = PP_ALIGN.RIGHT if rect[0] + rect[2] <= min(segs[j][0][0], segs[j][1][0]) + 1e-6 else PP_ALIGN.LEFT
        color = edge_label_color(t, ed.get("kind"))
        text_box(t, slide, *rect, ed["label"], size=t.type.label, color=color, bold=True, align=align)

    # 3. 節點（畫在連線之上；連線端點離邊框一小段，不會被蓋住）
    for nd in nodes:
        x, yy, w, h = boxes[nd["id"]]
        shape = nd.get("shape", "process")
        kind = nd.get("kind", "white")
        tx = _text(t, nd)
        look = {"tfs": tx.tfs, "bfs": tx.bfs, "valign": MSO_ANCHOR.MIDDLE, "align": PP_ALIGN.CENTER, "pad_y": 0.0}
        if shape == "process":
            card(t, slide, x, yy, w, h, kind, tx.title, tx.body, pad_x=t.box.node_pad_x, **look)
        else:
            outline(t, slide, SHAPES[shape], x, yy, w, h, kind)
            card(t, slide, *_inner(t, shape, x, yy, w, h), kind, tx.title, tx.body, pad_x=0.0, bare=True, **look)
        b_str = str(nd.get("badge", ""))
        if not b_str:
            continue
        if len(b_str) <= 2:
            badge(
                t,
                slide,
                x + t.box.badge_d / 2,
                yy,
                b_str,
                fill=badge_fill(t, kind),
                ink=t.white,
                d=t.box.badge_d,
                fs=t.type.label,
            )
        else:
            pill(t, slide, *pills[nd["id"]], b_str, kind=pill_kind(kind), fs=t.size("flowchart", "pill"))
    return lay.height


def _check(where: str, kw: Mapping[str, Any]) -> None:
    """節點代號不重複、邊與分組指到存在的節點、一個節點只屬於一個分組、接點只寫一兩個字。"""
    known = {nd["id"] for nd in kw["nodes"]}
    check_unique(f"{where}：節點代號", [nd["id"] for nd in kw["nodes"]])
    for i, ed in enumerate(kw.get("edges") or []):
        for end in ("from", "to"):
            if ed[end] not in known:
                raise SpecError(f"{where}的 edges[{i + 1}]：{end} 指到不存在的節點「{ed[end]}」")
    seen: dict[str, int] = {}
    for gi, g in enumerate(kw.get("groups") or []):
        if not g["members"]:
            raise SpecError(f"{where}的 groups[{gi + 1}]：分組至少要有一個節點")
        for nid in g["members"]:
            if nid not in known:
                raise SpecError(f"{where}的 groups[{gi + 1}]：members 指到不存在的節點「{nid}」")
            if nid in seen:
                raise SpecError(
                    f"{where}：節點「{nid}」同時在第 {seen[nid] + 1} 與第 {gi + 1} 個分組，一個節點只放一組"
                )
            seen[nid] = gi
    for i, nd in enumerate(kw["nodes"]):
        if nd.get("shape") == "connector" and (len(nd["title"]) > 2 or nd.get("sub")):
            raise SpecError(f"{where}的 nodes[{i + 1}]：接點（connector）只寫一兩個字的代號，說明放在連線標籤")
        if nd.get("rank") is not None and nd["rank"] < 0:
            raise SpecError(f"{where}的 nodes[{i + 1}]：rank 是從 0 起算的層")


def _outline(kw: Mapping[str, Any]) -> str:
    names = {n["id"]: n["title"].replace("\n", "") for n in kw["nodes"]}
    rows = [["節點", "符號", "說明"]]
    rows += [[names[n["id"]], n.get("shape", "process"), "；".join(as_lines(n.get("sub")))] for n in kw["nodes"]]
    groups = [f"- 分組「{g['title']}」：{'、'.join(names[n] for n in g['members'])}" for g in kw.get("groups") or ()]
    return md_parts(md_table(rows), md_edges(names, kw.get("edges")), *groups)


BLOCK = Block(
    name="flowchart",
    fields={
        "req": ("nodes",),
        "opt": ("edges", "groups", "direction"),
        "enums": {"direction": DIRECTIONS},
        "lists": {
            "nodes": {
                "req": ("id", "title"),
                "opt": ("shape", "kind", "sub", "badge", "rank"),
                "kinds": ("kind",),
                "enums": {"shape": tuple(SHAPES)},
            },
            "edges": {
                "req": ("from", "to"),
                "opt": ("label", "kind", "arrow"),
                "enums": {"kind": EDGE_KINDS, "arrow": EDGE_ARROWS},
            },
            "groups": {"req": ("title", "members"), "opt": ("kind",), "kinds": ("kind",)},
        },
    },
    types={**dict.fromkeys(("id", "from", "to", "label", "badge"), STR), "rank": INT, "members": STRS},
    draw=draw,
    outline=_outline,
    check=_check,
    height=_height,
    floor=_floor,
    exhibit=True,
    links=True,
)
