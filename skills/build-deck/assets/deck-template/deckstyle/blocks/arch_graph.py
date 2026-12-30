"""`arch-graph`：系統拓撲、狀態圖與流程圖；網格節點、區域容器、有向與阻斷邊、邊標籤、徽章與右側論證欄。

本檔管規格的驗證與節點、底帶、分組框的繪製。列高、列距、欄距與字級由 `_arch_layout` 依要放的東西算，放不下就停在建置，
不會畫出字壓到框線的方框；連線的路線與標籤位置由 `_arch_edges` 算。

流程圖比照 Mermaid flowchart 與 Graphviz：節點寫 `shape: decision` 畫成判斷菱形（Mermaid 的 `{ }`），邊寫
`from-side`／`to-side` 指定從哪一邊出、從哪一邊進（Graphviz 的連接埠 `:n :e :s :w`）。

圖的語意本來就是形狀時，用外形與寬度說：`shape: arrow-down`／`arrow-up` 是貫穿多列的方向箭頭（IT 向下、OT 向上），
`shape: roof` 是屋頂（TPS 之屋的目標），`pyramid` 列出由上而下的節點，疊成上窄下寬的金字塔。幾個節點寫同一格就左右
並排平分。規格不寫寬度：佈局、外形與線條的數值都在 `design.yml` 的 `diagram` 與 `edges`。

分層架構圖寫 `bands`：一層一條淡底層帶，層名在左欄、節點在右邊的網格。跨層的邊一律上下進出，同一個節點收好幾條邊時
在層與層之間併成一軌；一寬一窄的上下兩個節點（跨欄的中介層接各套系統）各拉一條垂直線，落在窄的那一端的中心。
只交代脈絡、不在本圖系統範圍的層寫 `dash: true`：不畫層帶，方框虛線、灰字，接到它的線也是虛線。

資料表的 ER 圖與本體、程式的類別圖，節點寫 `fields`：一列一個欄位，引擎畫成「名稱列＋對齊的欄位清單」（`_fields`）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from itertools import zip_longest
from types import MappingProxyType
from typing import Any

from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from ..design import EDGE_KINDS
from ..draw import (
    badge,
    badge_look,
    card,
    card_stack,
    card_text_height,
    outline,
    pill,
    pill_kind,
    pill_w,
    rect,
    stack_need,
    text_box,
)
from ..flowlayout import Rect
from ..linebreak import balance
from ..outline import md_edges, md_parts, md_table
from ..schema import BOOL, INT, NUM, SCALAR, STR, STRS
from ..spec import KINDS, SEMANTIC, SpecError, as_lines
from ..theme import Theme
from ..units import Pt, adjustment
from . import _fields
from ._arch_edges import SIDES, draw_wire, through, wires
from ._arch_layout import (
    DIAMOND_TEXT_W,
    SILHOUETTES,
    Tier,
    badge_drop,
    badge_is_pill,
    badge_items,
    band_label_w,
    cell_of,
    diamond_pad_x,
    dot_fits,
    gate_h,
    header_lift,
    min_height,
    natural_height,
    node_text,
    plan,
    rows_of,
    silhouette_frame,
    too_tall,
)
from ._base import (
    ALIGN,
    NODE_ALIGNS,
    TXT,
    Block,
    Context,
    pad_top_below_badge,
    side_col,
    side_floor,
    stop_at_pill,
)

BADGE_DOT_CHARS = 2  # 圓形徽章最多放的字數：圓徑只容得下一、兩個字，再長就畫成膠囊
_OVERLAP_TOL = 0.01  # 邊界相貼不算重疊（英吋）


def _zone_line(t: Theme, zone: Mapping[str, Any]) -> RGBColor | None:
    """分組框的框線色：虛線框用看得清楚的輔助灰；灰底分組不畫框，框線留給裡面的節點，免得框中有框。"""
    if zone.get("dash"):
        return t.muted
    return t.gray_fill if zone.get("kind", "gray") == "gray" else None


#: 節點形狀：方框（預設）、流程圖的判斷菱形、方向箭頭與屋頂
SHAPES = ("box", "decision", "arrow-down", "arrow-up", "roof")
#: 層帶的底色：中性灰或語義色的淡底
BAND_KINDS = ("gray", *SEMANTIC)


def _dimmed(t: Theme) -> Theme:
    """示意層的主題：卡片的字退成輔助灰、框線改輔助灰虛線，底色照舊；墨底卡片的字本來就淺，不動。"""
    cards = {
        k: c if k == "solid_dark" else replace(c, ink=t.muted, head=t.muted, line=t.muted, dash=True)
        for k, c in t.cards.items()
    }
    return replace(t, cards=MappingProxyType(cards))


def _context_nodes(nodes: Sequence[Mapping[str, Any]], bands: Sequence[Mapping[str, Any]]) -> set[str]:
    """示意層（`dash`）裡的節點 id。"""
    rows = {r for b in bands if b.get("dash") for r in rows_of(b)}
    return {nd["id"] for nd in nodes if nd["row"] in rows}


def _draw_band(t: Theme, slide: Any, band: Mapping[str, Any], x: float, y: float, w: float, h: float) -> None:
    """一層的底帶與層名：底帶只有淡色、不畫框，框線留給裡面的節點；層名在左欄垂直置中。
    示意層（`dash`）不上底色也不畫框，只有灰色層名：整層的虛線框會和跨層的虛線、線上的字疊在一起。"""
    if band.get("dash"):
        t = _dimmed(t)
    else:
        kind = band.get("kind", "gray")
        rect(t, slide, x, y, w, h, fill=t.tones[kind].tint if kind in t.tones else t.gray_fill)
    tfs, bfs = t.size("arch-graph", "zone_title"), t.size("arch-graph", "zone_body")
    label_w = band_label_w(t, [band])
    room = label_w * t.lint.safety  # 層名欄有上限，超過的層名與副標在詞界換行
    title = balance(str(band["title"]), tfs * (1 + t.lint.bold_extra), room)
    sub = [balance(line, bfs, room) for line in as_lines(band.get("sub"))]
    card(
        t, slide, x + t.diagram.frame_pad_x, y, label_w, h, "gray", title, sub,
        tfs=tfs, bfs=bfs,
        valign=MSO_ANCHOR.MIDDLE, pad_x=0.0, pad_y=0.0, bare=True,
    )  # fmt: skip


def _draw_node(t: Theme, slide: Any, nd: Mapping[str, Any], box: Rect, tier: Tier, align: str) -> None:
    """一個節點：卡片、徽章列（`badges`）與單一徽章（`badge`：兩字以內圓形、三字以上膠囊）。

    膠囊與徽章列並用時，膠囊在左上、徽章列靠右上；只有徽章列時從左上排起。"""
    nx, ny, nw, nh = box
    b_str = str(nd["badge"]) if nd.get("badge") else ""
    b_kind = nd.get("kind", "dark")
    text = node_text(nd, tier)
    if nd.get("shape") == "decision":
        _draw_decision(t, slide, nd, box, text, b_str, b_kind)
        return
    if nd.get("shape") in SILHOUETTES:
        _draw_silhouette(t, slide, nd, box, text)
        return
    if nd.get("fields"):
        _fields.draw(t, slide, nd, box, t.box.node_pad_x)
        if b_str:
            _draw_pill(t, slide, nd, box)
        return
    pad_top = None
    if drop := badge_drop(t, nd):
        pad_top = pad_top_below_badge(
            t, f"節點「{nd['title']}」", nw, nh, drop, t.box.node_pad_x, t.diagram.node_pad_y, **text
        )
    look = {
        "valign": MSO_ANCHOR.MIDDLE,
        "pad_x": t.box.node_pad_x,
        "pad_y": t.diagram.node_pad_y,
        "pad_top": pad_top,
        "align": ALIGN[align],
    }
    card(t, slide, *box, nd.get("kind", "gray"), **look, **text)
    _draw_dots(t, slide, nd, box, ny + t.diagram.badge_inset)
    if badge_is_pill(nd):
        _draw_pill(t, slide, nd, box)
    elif b_str:
        badge(
            t,
            slide,
            nx + t.diagram.badge_inset,
            ny + t.diagram.badge_inset,
            b_str,
            d=t.box.badge_d,
            fs=t.type.label,
            **badge_look(t, b_kind),
        )


def _dots_beside_pill(t: Theme, nd: Mapping[str, Any], box: Rect, dots: Sequence[tuple[str, str | None]]) -> float:
    """徽章列和膠囊並用時徽章列左緣的 x：整列靠方框右緣，內縮與膠囊離左緣相同；碰到膠囊就停在建置時。"""
    nx, _, nw, _ = box
    pill_x, _, pill_width, _ = _pill_box(t, nd, box)
    gap = t.diagram.badge_row_gap
    left = nx + nw - (pill_x - nx) - sum(_dot_w(t, text) for text, _ in dots) - (len(dots) - 1) * gap
    if left < pill_x + pill_width + gap - 1e-6:
        raise SpecError(
            f"節點「{nd['title']}」的上緣排不下徽章「{nd['badge']}」和 {len(dots)} 個 badges："
            "縮短 badge、減少 badges，或用 col-span 加寬"
        )
    return left


def _dot_w(t: Theme, text: str) -> float:
    """徽章列一項的寬：圓形是直徑，放不進圓形的是膠囊寬。"""
    return t.box.badge_d if dot_fits(t, text) else pill_w(t, text)


def _dot_spans(t: Theme, nd: Mapping[str, Any], box: Rect) -> list[tuple[float, float]]:
    """`badges` 每一項的（左緣, 寬）：由左往右排；和膠囊 `badge` 並用時整列靠方框右緣，判斷菱形從外框左緣排起。"""
    dots = badge_items(nd)
    if nd.get("shape") == "decision":
        x = box[0]
    elif dots and nd.get("badge"):
        x = _dots_beside_pill(t, nd, box, dots)
    else:
        x = box[0] + t.diagram.badge_inset - t.box.badge_d / 2
    spans = []
    for text, _ in dots:
        w = _dot_w(t, text)
        spans.append((x, w))
        x = x + w + t.diagram.badge_row_gap
    return spans


def _draw_dots(t: Theme, slide: Any, nd: Mapping[str, Any], box: Rect, cy: float) -> None:
    """`badges`：圓形的圓心在 cy，放不進圓形的畫成膠囊、騎在方框上緣；各自取 kind 的顏色，沒寫的沿用節點的 `kind`。"""
    kind = nd.get("kind", "dark")
    for (text, own), (left, w) in zip(badge_items(nd), _dot_spans(t, nd, box), strict=True):
        if not dot_fits(t, text):
            h = t.diagram.pill_h
            look = {"kind": pill_kind(own or kind), "fs": t.size("arch-graph", "pill")}
            pill(t, slide, left, box[1] - h / 2, w, h, text, **look)
            continue
        look = badge_look(t, own or kind)
        dot = badge(
            t,
            slide,
            left + w / 2,
            cy,
            text,
            d=t.box.badge_d,
            fs=t.type.label,
            **look,
        )
        # 白色外圈把徽章和卡片隔開：同色的徽章壓在同色卡片或框線上也看得出圓形；白底的徽章留墨色外框
        if look["fill"] != t.white:
            dot.line.color.rgb = t.white
            dot.line.width = Pt(t.line_strong)


def _pill_box(t: Theme, nd: Mapping[str, Any], box: Rect) -> Rect:
    """`badge` 畫成膠囊時的框：壓在方框上緣的左側；判斷菱形從外框左緣起、寬不過半，讓出上方的頂點。"""
    nx, ny, nw, _ = box
    left, room = (0.0, nw / 2 - 0.08) if nd.get("shape") == "decision" else (0.06, nw - 0.16)
    h = t.diagram.pill_h
    return nx + left, ny - h / 2, max(0.62, min(room, pill_w(t, str(nd["badge"])))), h


def _draw_pill(t: Theme, slide: Any, nd: Mapping[str, Any], box: Rect) -> None:
    look = {"kind": pill_kind(nd.get("kind", "dark")), "fs": t.size("arch-graph", "pill")}
    pill(t, slide, *_pill_box(t, nd, box), str(nd["badge"]), **look)


def _badge_boxes(t: Theme, nd: Mapping[str, Any], box: Rect) -> list[Rect]:
    """節點 `nd` 上緣會擋到箭頭的徽章外框：`badges` 的每一項，與畫成膠囊的 `badge`；單一圓形只在左上角，不擋。"""
    d, cy = t.box.badge_d, box[1] + (0.0 if nd.get("shape") == "decision" else t.diagram.badge_inset)
    boxes = []
    for (text, _), (x, w) in zip(badge_items(nd), _dot_spans(t, nd, box), strict=True):
        mid, h = (cy, d) if dot_fits(t, text) else (box[1], t.diagram.pill_h)
        boxes.append((x, mid - h / 2, w, h))
    return [*boxes, _pill_box(t, nd, box)] if badge_is_pill(nd) else boxes


def _draw_silhouette(t: Theme, slide: Any, nd: Mapping[str, Any], box: Rect, text: Mapping[str, Any]) -> None:
    """方向箭頭與屋頂：外形用 `outline` 畫，文字放在疊上去的透明方框（零折行檢查量到的是這個框的寬）。"""
    nx, ny, nw, nh = box
    kind = nd.get("kind", "gray")
    shape = nd["shape"]
    text_w, left, head = silhouette_frame(t, nd, nw, nh)
    if shape == "roof":
        sh = outline(t, slide, MSO_SHAPE.TRAPEZOID, nx, ny, nw, nh, kind)
        sh.adjustments[0] = adjustment(left / min(nw, nh))  # 梯形的斜邊內縮 = 調整值 × 短邊
        ty, th = ny, nh
    else:
        down = shape == "arrow-down"
        sh = outline(t, slide, MSO_SHAPE.DOWN_ARROW if down else MSO_SHAPE.UP_ARROW, nx, ny, nw, nh, kind)
        sh.adjustments[0] = adjustment(t.diagram.arrow_shaft)
        sh.adjustments[1] = adjustment(head / min(nw, nh))  # 頭部長度 = 調整值 × 短邊
        ty, th = (ny, nh - head) if down else (ny + head, nh - head)
    need = card_text_height(t, text_w, pad_x=t.diagram.shape_pad, **text)
    if need > th + _OVERLAP_TOL:
        raise SpecError(
            f"節點「{nd['title']}」放不下文字：約 {need:.2f} 吋，{shape} 的內框只有 {th:.2f} 吋。"
            "縮短文字、加大跨列數，或改成方框"
        )
    look = {
        "valign": MSO_ANCHOR.MIDDLE,
        "align": PP_ALIGN.CENTER,
        "pad_x": t.diagram.shape_pad,
        "pad_y": t.box.node_pad_y,
    }
    card(t, slide, nx + left, ty, text_w, th, kind, bare=True, **look, **text)


def _draw_decision(
    t: Theme,
    slide: Any,
    nd: Mapping[str, Any],
    box: Rect,
    text: Mapping[str, Any],
    b_str: str,
    b_kind: str,
) -> None:
    """判斷菱形：文字置中在內接矩形裡；徽章放在外框左上角的空白處，不擋上方頂點進出的連線與標籤。"""
    nx, ny, nw, nh = box
    pad_x = diamond_pad_x(nw)
    need = card_text_height(t, nw, pad_x=pad_x, **text)
    room = nh * (1 - DIAMOND_TEXT_W)
    if need > room + _OVERLAP_TOL:
        raise SpecError(
            f"判斷節點「{nd['title']}」放不下文字：約 {need:.2f} 吋，菱形只容得下 {room:.2f} 吋。縮短文字或減少列數"
        )
    look = {"valign": MSO_ANCHOR.MIDDLE, "align": PP_ALIGN.CENTER, "pad_x": pad_x, "pad_y": 0.0}
    card(t, slide, *box, nd.get("kind", "gray"), diamond=True, **look, **text)
    _draw_dots(t, slide, nd, box, ny)
    if badge_is_pill(nd):
        _draw_pill(t, slide, nd, box)
    elif b_str:
        badge(
            t,
            slide,
            nx + t.box.badge_d / 2,
            ny,
            b_str,
            d=t.box.badge_d,
            fs=t.type.label,
            **badge_look(t, b_kind),
        )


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
    gates: Sequence[dict[str, Any]] | None = None,
    col_headers: Sequence[str] | None = None,
    side_thesis: Sequence[dict[str, Any]] | None = None,
    cols: int = 3,
    rows: int = 3,
    align: str = "left",
    pyramid: Sequence[str] | None = None,
) -> float:
    """分區容器與有向系統拓撲圖：支援分層底帶、背景區域容器、網格節點、有向／阻斷邊標籤與右側結構化論證面板。"""
    kw = {
        "nodes": nodes,
        "edges": edges,
        "zones": zones,
        "bands": bands,
        "gates": gates,
        "col_headers": col_headers,
        "side_thesis": side_thesis,
        "cols": cols,
        "rows": rows,
        "align": align,
        "pyramid": pyramid,
    }
    layout, graph_w, side_w = plan(t, kw, height)
    grid, rows_at = layout.grid, layout.rows
    header_h = layout.header - 2 * header_lift(t, col_headers, nodes, layout.pad_top) if col_headers else 0.0
    for c_idx, h_text in enumerate(col_headers or []):
        look = {"size": t.size("arch-graph", "header"), "color": t.muted, "anchor": MSO_ANCHOR.MIDDLE}
        text_box(t, slide, grid.x(c_idx), y, grid.cw, header_h, h_text, bold=True, **look)
    gy = y + layout.header + layout.pad_top
    pad = layout.pad_top if bands else 0.0  # 底帶比節點外擴一圈，留在區塊配到的高度裡
    used = layout.total

    def cell_rect(c: int, r: int, cs: int = 1, rs: int = 1) -> Rect:
        return grid.x(c), gy + rows_at.top(r), grid.span(c, cs), rows_at.span(r, rs)

    # 1. 繪製分層底帶（bands）與背景區域容器（zones）
    for band in bands or []:
        _, by, _, bh = cell_rect(0, band["row"], cols, band.get("row_span", 1))
        _draw_band(t, slide, band, t.layout.left, by - pad, graph_w, bh + 2 * pad)
    zone_boxes: list[Rect] = []
    for z in zones or []:
        (zx, zy, zw, zh), out = cell_rect(*cell_of(z)), t.diagram.zone_pad
        zone_boxes.append((zx - out, zy - out, zw + 2 * out, zh + 2 * out))
        card(
            t, slide, *zone_boxes[-1], z.get("kind", "gray"), z.get("title", ""), z.get("sub"),
            tfs=t.size("arch-graph", "zone_title"), bfs=t.size("arch-graph", "zone_body"),
            pad_x=t.diagram.frame_pad_x, pad_y=0.08, dash=z.get("dash", False), line_color=_zone_line(t, z),
        )  # fmt: skip

    # 2. 紀錄所有節點座標並繪製節點
    node_boxes: dict[str, Rect] = {}
    context = _context_nodes(nodes, bands or ())
    faded = _dimmed(t)
    for nd in nodes:
        _, ny, _, nh = cell_rect(*cell_of(nd))
        nx, nw = grid.node_x(nd, layout.slots)
        node_boxes[nd["id"]] = (nx, ny, nw, nh)
        theme, fitted = faded if nd["id"] in context else t, layout.nodes[nd["id"]]
        _draw_node(theme, slide, fitted, node_boxes[nd["id"]], layout.tiers[nd["id"]], align)

    gate_boxes: list[Rect] = []
    for gate in gates or []:
        above, gap = gate["above"], rows_at.gaps[gate["above"] - 1]
        high = gate_h(t, gate, graph_w, layout.tier, gap)
        middle = gy + rows_at.top(above) - gap / 2  # 兩層之間的正中
        gate_boxes.append((t.layout.left, middle - high / 2, graph_w, high))
        card(
            t, slide, *gate_boxes[-1], gate.get("kind", "gray"), gate["title"],
            tfs=layout.tier.title, bfs=layout.tier.body,
            valign=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER, pad_x=t.box.node_pad_x, pad_y=0.0,
        )  # fmt: skip

    # 3. 有向邊與邊標籤：先排好全部的路線再畫，繞線走欄距與列距的中線
    channels = ([grid.x(c) + grid.cw + gap / 2 for c, gap in enumerate(grid.gaps)], [gy + v for v in rows_at.channels])
    nodes_by_id = {nd["id"]: nd for nd in nodes}
    routed = wires(
        t,
        # 接到示意層的關係同樣只是脈絡：沒寫 kind 就畫成虛線
        [{**e, "kind": "dashed"} if not e.get("kind") and context & {e["from"], e["to"]} else e for e in edges or ()],
        nodes_by_id,
        node_boxes,
        zones=zones or (),
        zone_boxes=zone_boxes,
        channels=channels,
        bounds=(grid.x(0), gy, grid.span(0, cols), rows_at.total),
        right=t.layout.left + graph_w,
        layered=bool(bands),
    )
    for wire in through(routed, gate_boxes, node_boxes):
        points = wire.points
        ends = (_badge_boxes(t, nodes_by_id[wire.edge[end]], node_boxes[wire.edge[end]]) for end in ("from", "to"))
        for start, end in zip_longest(*ends):  # 落點上有哪一個徽章，就停在那一個上方
            points = stop_at_pill(points, start, end, gap=t.diagram.edge_inset)
        draw_wire(t, slide, replace(wire, points=points))

    # 4. 右側結構化論證面板（side_thesis）
    if side_thesis:
        used = max(used, stack_need(t, side_w, side_thesis, True))  # 圖比卡片矮時，區塊畫到卡片疊完
        card_stack(t, slide, t.layout.left + graph_w + t.layout.side_gap, y, side_w, used, side_thesis, bullet=True)

    return used


def _check_shapes(where: str, kw: Mapping[str, Any]) -> None:
    """金字塔的層要在同一欄由上而下；方向箭頭與同格並排的節點不能拉連線。"""
    by_id = {nd["id"]: nd for nd in kw["nodes"]}
    cells = [cell_of(nd) for nd in kw["nodes"]]
    if tiers := kw.get("pyramid"):
        if unknown := [i for i in tiers if i not in by_id]:
            raise SpecError(f"{where}的 pyramid：不是節點 id：{'、'.join(unknown)}")
        nds = [by_id[i] for i in tiers]
        rows = [nd["row"] for nd in nds]
        if len(nds) < 2 or rows != sorted(set(rows)) or len({(nd["col"], nd.get("col_span", 1)) for nd in nds}) > 1:
            raise SpecError(f"{where}的 pyramid：由上而下列出同一欄、同樣 col-span 的兩個以上節點")
        for nd in nds:
            if nd.get("shape", "box") != "box" or cells.count(cell_of(nd)) > 1:
                raise SpecError(f"{where}的 pyramid：「{nd['title']}」須為方框，且自己占一格")
    for ed in kw.get("edges") or ():
        a, b = by_id.get(ed["from"]), by_id.get(ed["to"])
        for nd in (a, b):
            if nd and str(nd.get("shape", "")).startswith("arrow-"):
                raise SpecError(f"{where}：方向箭頭「{nd['title']}」本身就表示流向，不接連線")
        if a and b and a is not b and cell_of(a) == cell_of(b):
            raise SpecError(f"{where}：「{a['title']}」與「{b['title']}」並排在同一格，中間沒有連線的位置；分到兩欄")


def _check_bands(where: str, kw: Mapping[str, Any]) -> None:
    """一列最多屬於一層，層帶不超出網格。"""
    rows, seen = kw.get("rows", 3), set[int]()
    for i, band in enumerate(kw.get("bands") or ()):
        at = f"{where}的 bands[{i + 1}]「{band['title']}」"
        if band.get("dash") and "kind" in band:
            raise SpecError(f"{at}：示意層（dash）不上底色，拿掉 kind")
        covered = set(rows_of(band))
        if not covered or min(covered) < 0 or max(covered) >= rows:
            raise SpecError(f"{at}：第 {band['row']} 列起的層帶超出網格，這張圖的列是 0 到 {rows - 1}（rows: {rows}）")
        if covered & seen:
            raise SpecError(f"{at}：第 {min(covered & seen)} 列已經屬於另一層；一列只寫一層")
        seen |= covered


def _check_gates(where: str, kw: Mapping[str, Any]) -> None:
    """處理層放在兩列之間：上下都要有列、一處一條，沒有跨過它的節點、層帶與分組框。"""
    rows, seen = kw.get("rows", 3), set[int]()
    for i, gate in enumerate(kw.get("gates") or ()):
        at, above = f"{where}的 gates[{i + 1}]「{gate['title']}」", gate["above"]
        if not 0 < above < rows:
            raise SpecError(f"{at}：above 是它下面那一列，這張圖可以寫 1 到 {rows - 1}（rows: {rows}）")
        if above in seen:
            raise SpecError(f"{at}：第 {above} 列上方已經有另一個處理層")
        seen.add(above)
        for key, what in (("nodes", "節點"), ("bands", "層帶"), ("zones", "分組框")):
            if any(above in rows_of(o)[1:] for o in kw.get(key) or ()):
                raise SpecError(f"{at}：有{what}跨過第 {above} 列的上緣；處理層要放在整段空隙裡")


def _check(where: str, kw: Mapping[str, Any]) -> None:
    """`badge` 與 `badges` 並用時 `badge` 要是膠囊；`badges` 每項是一兩個字的文字或 [文字, kind]；判斷菱形不跨列。"""
    _check_shapes(where, kw)
    _check_bands(where, kw)
    _check_gates(where, kw)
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
        if "badge" in nd and nd.get("shape", "box") != "box":
            raise SpecError(f"{at}：只有方框能並用 badge 與 badges，{nd['shape']} 請擇一")
        if "badge" in nd and len(str(nd["badge"] or "")) <= BADGE_DOT_CHARS:
            raise SpecError(
                f"{at}：badge 與 badges 並用時，badge 要三個字以上（畫成左上的膠囊）；一兩個字的一起寫進 badges"
            )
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
                    f"{at}：badges 第 {j + 1} 項「{text}」超過 {BADGE_DOT_CHARS} 個字；"
                    "改用一兩個字的代號，在圖例或備註說明"
                )


def _outline(kw: Mapping[str, Any]) -> str:
    names = {n["id"]: n["title"] for n in kw["nodes"]}
    layer = {r: b["title"] for b in kw.get("bands") or () for r in rows_of(b)}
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
    gates = [f"處理層：{g['title']}（連線由上方進、下方出）" for g in kw.get("gates") or ()]
    return md_parts(md_table([head, *rows]), *gates, md_edges(names, kw.get("edges")), side=kw.get("side_thesis"))


#: 連線的箭頭：只在終點（預設）或兩端
EDGE_ARROWS = ("forward", "both")

_BADGE = {"type": "array", "prefixItems": [{"oneOf": [STR, INT]}, {"enum": list(KINDS)}], "items": False, "minItems": 2}


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    """最矮高度：圖縮到最緊湊的高度與論證欄疊起來的高度取大者。比整頁可用高度還高就停下，說出差多少與改法。"""
    side = kw.get("side_thesis")
    cards = side_floor(t, side, side_col(t, side, bullet=True, min_w=t.layout.side_w), bullet=True, avail=ctx.avail)
    own = min_height(t, kw)
    if own > ctx.avail + _OVERLAP_TOL:
        raise too_tall(t, kw, ctx.avail)
    return max(cards, own)


BLOCK = Block(
    name="arch_graph",
    fields={
        "req": ("nodes",),
        "opt": ("edges", "zones", "bands", "gates", "col_headers", "side_thesis", "cols", "rows", "align", "pyramid"),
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
                "opt": ("row_span", "sub", "kind", "dash"),
                "enums": {"kind": BAND_KINDS},
            },
            "gates": {"req": ("above", "title"), "opt": ("kind",), "kinds": ("kind",)},
            "side_thesis": TXT,
        },
    },
    types={
        **dict.fromkeys(("cols", "rows", "col", "row", "col_span", "row_span", "above"), INT),
        **dict.fromkeys(("id", "en", "from", "to", "label", "key", "name", "type", "note"), STR),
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
    height=lambda t, kw, share: min(share, natural_height(t, kw)),
    floor=_floor,
    exhibit=True,
    links=True,
)
