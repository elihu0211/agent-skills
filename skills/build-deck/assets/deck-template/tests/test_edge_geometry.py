"""連線、標籤、徽章與欄標題的幾何性質：從建好的投影片量回來，斷言「誰不壓到誰」，不比對固定座標。

佈局的常數（欄距、列距、字級）調整後座標都會變，這些性質不變；路線或避讓的邏輯壞掉時，壞的是性質。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from itertools import combinations, pairwise
from pathlib import Path
from typing import Any

import pytest
from conftest import one_slide
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from deckstyle.blocks._arch_layout import min_height, plan
from deckstyle.draw import edge_style
from deckstyle.flowlayout import Rect, Segment, overlaps, segment_rect, shares, simplify
from deckstyle.measure import text_width_in
from deckstyle.theme import Theme

Build = Callable[..., Path]
EMU = 914400


# ---- 量回投影片 ----
class Drawing:
    """一頁圖解量回來的東西，單位英吋：連線（含顏色）與每個有字的方框。"""

    def __init__(self, out: Path) -> None:
        shapes = list(Presentation(str(out)).slides[1].shapes)
        self.lines: list[tuple[Segment, RGBColor]] = [
            (((s.begin_x / EMU, s.begin_y / EMU), (s.end_x / EMU, s.end_y / EMU)), s.line.color.rgb)
            for s in shapes
            if s.shape_type == MSO_SHAPE_TYPE.LINE
        ]
        self.texts = [s for s in shapes if s.has_text_frame and s.text_frame.text]

    def shape(self, text: str) -> Any:
        found = [s for s in self.texts if s.text_frame.text == text]
        assert len(found) == 1, f"「{text}」要剛好一個：{len(found)}"
        return found[0]

    def rect(self, text: str) -> Rect:
        s = self.shape(text)
        return s.left / EMU, s.top / EMU, s.width / EMU, s.height / EMU

    def ink(self, text: str) -> Rect:
        """單行文字實際落在框裡的範圍：文字框常比字寬，位置由對齊與垂直錨點決定。"""
        s = self.shape(text)
        x, y, w, h = self.rect(text)
        par = s.text_frame.paragraphs[0]
        size = par.runs[0].font.size.pt
        iw, ih = text_width_in(text, size), size / 72
        left = {PP_ALIGN.CENTER: (w - iw) / 2, PP_ALIGN.RIGHT: w - iw}.get(par.alignment, 0.0)
        spare = max(0.0, h - ih)
        top = {MSO_ANCHOR.MIDDLE: spare / 2, MSO_ANCHOR.BOTTOM: spare}.get(s.text_frame.vertical_anchor, 0.0)
        return x + left, y + top, iw, ih

    def segments(self, color: RGBColor | None = None) -> list[Segment]:
        return [seg for seg, c in self.lines if color is None or c == color]


def strikes(segments: Iterable[Segment], box: Rect) -> bool:
    """有沒有任何一段線經過矩形內部。"""
    return any(overlaps(segment_rect(*s), box) for s in segments)


def _mid(box: Rect) -> float:
    return box[0] + box[2] / 2


def _graph(nodes: list[dict[str, Any]], edges: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    return one_slide([("arch_graph", {"nodes": nodes, "edges": edges, **kw})])


def _node(name: str, col: int, row: int, **kw: Any) -> dict[str, Any]:
    return {"id": name, "title": name, "col": col, "row": row, **kw}


def _edge(a: str, b: str, **kw: Any) -> dict[str, Any]:
    return {"from": a, "to": b, **kw}


# ---- 標籤避讓 ----
GRAPHS = {
    "併軌": _graph(
        [_node("樞紐", 0, 0), _node("訂單", 0, 1), _node("倉儲", 1, 1)],
        [_edge("訂單", "樞紐", label="出貨單"), _edge("倉儲", "樞紐")],
        cols=2,
        rows=2,
        bands=[{"row": 0, "title": "上層"}, {"row": 1, "title": "下層"}],
    ),
    "繞過中間的節點": _graph(
        [_node(n, c, r) for n, c, r in (("收單", 0, 0), ("排程", 1, 0), ("出貨", 2, 0), ("報表", 1, 1))],
        [
            _edge("收單", "排程", label="工單"),
            _edge("排程", "出貨", label="完工"),
            _edge("收單", "出貨", label="急件"),
            _edge("出貨", "報表", label="日結"),
        ],
        cols=3,
        rows=2,
    ),
    "上下左右都有標籤": _graph(
        [_node(n, c, r) for n, c, r in (("設備", 0, 0), ("閘道", 1, 0), ("規則", 1, 1), ("看板", 0, 1))],
        [
            _edge("設備", "閘道", label="讀值"),
            _edge("閘道", "規則", label="查詢"),
            _edge("規則", "看板", label="警示"),
            _edge("看板", "設備", label="停機"),
        ],
        cols=2,
        rows=2,
    ),
}


def _flow(direction: str) -> dict[str, Any]:
    nodes = [
        {"id": "a", "title": "掃描", "shape": "terminal"},
        {"id": "b", "title": "條碼相符", "shape": "decision"},
        {"id": "c", "title": "放行"},
        {"id": "d", "title": "隔離", "kind": "red"},
        {"id": "e", "title": "結案", "shape": "terminal"},
    ]
    edges = [
        _edge("a", "b"),
        _edge("b", "c", label="是"),
        _edge("b", "d", label="否"),
        _edge("d", "a", label="重掃"),
        _edge("c", "e"),
    ]
    return one_slide([("flowchart", {"nodes": nodes, "edges": edges, "direction": direction})])


GRAPHS |= {f"流程圖 {d}": _flow(d) for d in ("LR", "TB")}


@pytest.mark.parametrize("name", GRAPHS)
def test_labels_touch_no_node_no_label_and_no_foreign_line(build_spec: Build, name: str) -> None:
    """每個標籤都讀得到：不壓節點、不壓別的標籤，也沒有任何連線從字上劃過。"""
    block = GRAPHS[name]["slides"][0]["blocks"][0]
    page = Drawing(build_spec(GRAPHS[name]))
    labels = {e["label"]: page.ink(e["label"]) for e in block["edges"] if e.get("label")}
    nodes = {n["title"]: page.rect(n["title"]) for n in block["nodes"]}
    assert labels
    for label, box in labels.items():
        assert not [n for n, r in nodes.items() if overlaps(box, r)], f"「{label}」壓到節點"
        assert not strikes(page.segments(), box), f"「{label}」被連線劃過"
    assert not [pair for pair in combinations(labels, 2) if overlaps(labels[pair[0]], labels[pair[1]])]


# ---- 同向幹線合併 ----
def _fan(*kinds: str | None) -> dict[str, Any]:
    """分層圖：下層每個節點各接一條邊到上層的樞紐，kind 依序給。"""
    names = [f"來源{i}" for i in range(len(kinds))]
    return _graph(
        [_node("樞紐", 1, 0), *(_node(n, i, 1) for i, n in enumerate(names))],
        [_edge(n, "樞紐", **({"kind": k} if k else {})) for n, k in zip(names, kinds, strict=True)],
        cols=len(kinds),
        rows=2,
        bands=[{"row": 0, "title": "上層"}, {"row": 1, "title": "下層"}],
    )


def _shared(page: Drawing) -> list[tuple[RGBColor, RGBColor]]:
    """疊在同一軌上的線段對，各以顏色表示。"""
    return [(ca, cb) for (a, ca), (b, cb) in combinations(page.lines, 2) if shares(a, b)]


def test_edges_of_one_kind_into_one_node_share_a_trunk(build_spec: Build) -> None:
    """分層圖裡同一種連線併成一條幹線：進樞紐的箭頭只有一個落點。"""
    page = Drawing(build_spec(_fan(None, None, None)))
    top = page.rect("樞紐")
    ends = {round(x, 2) for (_, (x, y)) in page.segments() if abs(y - (top[1] + top[3])) < 0.1}
    assert _shared(page)
    assert len(ends) == 1


@pytest.mark.parametrize("other", ["blocked", "dashed", "green"])
def test_edges_of_different_kinds_never_share_a_trunk(build_spec: Build, theme: Theme, other: str) -> None:
    """紅色虛線疊在實線上，讀者分不出哪一條被擋下：種類不同就各走各的軌、各有落點。"""
    page = Drawing(build_spec(_fan(None, other, None)))
    plain, special = edge_style(theme, None)[0], edge_style(theme, other)[0]
    assert page.segments(plain) and page.segments(special)
    assert not [pair for pair in _shared(page) if pair[0] != pair[1]]


# ---- 膠囊徽章 ----
@pytest.mark.parametrize("badge", ["共用表", "三班輪替中"])
@pytest.mark.parametrize(
    "graph",
    [
        lambda badge: _graph(
            [_node("上游", 0, 0), _node("下游", 0, 1, badge=badge)], [_edge("上游", "下游")], cols=6, rows=2
        ),
        lambda badge: one_slide(
            [
                (
                    "flowchart",
                    {
                        "nodes": [{"id": "上游", "title": "上游"}, {"id": "下游", "title": "下游", "badge": badge}],
                        "edges": [_edge("上游", "下游")],
                        "direction": "TB",
                    },
                )
            ]
        ),
    ],
    ids=["arch-graph", "flowchart"],
)
def test_arrow_stops_short_of_a_pill(build_spec: Build, graph: Callable[[str], dict[str, Any]], badge: str) -> None:
    """箭頭從上方進入帶膠囊的節點：不劃過徽章，也仍然落在節點上緣附近。"""
    page = Drawing(build_spec(graph(badge)))
    pill, node = page.rect(badge), page.rect("下游")
    end = max(y for _, (_, y) in page.segments())
    assert not strikes(page.segments(), pill)
    assert pill[1] - 0.1 < end <= node[1]


FOUR = ["推論", "訓練", "部署", "監控"]


@pytest.mark.parametrize(
    ("cols", "extra", "pills"),
    [
        (3, {"badges": FOUR}, FOUR),
        (3, {"badges": FOUR, "shape": "decision"}, FOUR),
        (8, {"badge": "共用表", "shape": "decision"}, ["共用表"]),
        (6, {"badge": "主檔", "fields": [{"name": "編號"}]}, ["主檔"]),
        (6, {"badges": ["甲", "乙", "丙"]}, ["甲", "乙", "丙"]),
        (6, {"badges": ["甲", "推論", "乙"]}, ["甲", "推論", "乙"]),
    ],
    ids=[
        "badges 的膠囊",
        "菱形上 badges 的膠囊",
        "窄菱形的 badge",
        "欄位清單的兩字膠囊",
        "排到中線的圓形",
        "膠囊與圓形混排",
    ],
)
def test_arrow_stops_short_of_every_kind_of_badge(
    build_spec: Build, theme: Theme, cols: int, extra: dict[str, Any], pills: list[str]
) -> None:
    """不管哪一種寫法畫出的徽章，擋在落點上箭頭就停在它上方。"""
    nodes = [_node("上游", 0, 0), _node("下游", 0, 1, **extra)]
    page = Drawing(build_spec(_graph(nodes, [_edge("上游", "下游")], cols=cols, rows=2)))
    boxes, wire = [page.rect(p) for p in pills], page.segments(edge_style(theme, None)[0])
    end = max(y for _, (_, y) in wire)
    assert not [p for p, box in zip(pills, boxes, strict=True) if strikes(wire, box)]
    assert boxes[0][1] - 0.1 < end < boxes[0][1]


@pytest.mark.parametrize(
    "extra", [{"badge": "共用表"}, {"badges": ["推論"]}, {"badge": "主檔", "fields": [{"name": "編號"}]}]
)
def test_the_tightest_row_gap_still_clears_a_pill(theme: Theme, extra: dict[str, Any]) -> None:
    """圖縮到最矮時，騎在方框上緣的膠囊離上一列仍有最小列距，哪一種寫法畫出來的膠囊都一樣。"""
    kw = {"nodes": [_node("上游", 0, 0), _node("下游", 0, 1, **extra)], "rows": 2}
    layout, *_ = plan(theme, kw, min_height(theme, kw))
    assert layout.rows.gaps[0] >= theme.diagram.pill_h / 2 + theme.diagram.row_gap_min - 1e-9


# ---- 欄標題 ----
@pytest.mark.parametrize("bands", [None, [{"row": 0, "title": "上層"}, {"row": 1, "title": "下層"}]])
def test_column_headers_sit_centred_above_their_column(
    build_spec: Build, theme: Theme, bands: list[dict[str, Any]] | None
) -> None:
    """欄標題落在標題列正中、對準自己那一欄，一行放得下，也不碰到下面的節點與底帶。"""
    heads = ["現況", "三個月後", "一年後"]
    nodes = [_node(f"節點{c}{r}", c, r) for c in range(3) for r in range(2)]
    page = Drawing(
        build_spec(_graph(nodes, [], cols=3, rows=2, col_headers=heads, **({"bands": bands} if bands else {})))
    )
    boxes = [page.rect(h) for h in heads]
    assert all(a[0] + a[2] <= b[0] for a, b in pairwise(boxes))
    assert len({round(b[1], 3) for b in boxes}) == 1
    for c, (head, box) in enumerate(zip(heads, boxes, strict=True)):
        node = page.rect(f"節點{c}0")
        assert _mid(box) == pytest.approx(_mid(node), abs=0.01)
        assert box[1] + box[3] <= node[1]
        assert box[3] == pytest.approx(theme.diagram.header_h, abs=0.01)
        assert page.shape(head).text_frame.vertical_anchor == MSO_ANCHOR.MIDDLE


# ---- 幾何判斷本身 ----
def test_touching_edges_do_not_count_as_overlap() -> None:
    assert overlaps((0, 0, 1, 1), (0.5, 0.5, 1, 1))
    assert not overlaps((0, 0, 1, 1), (1, 0, 1, 1))
    assert not overlaps((0, 0, 1, 1), (0, 1.0, 1, 1))


def test_a_line_strikes_only_boxes_it_enters() -> None:
    box = (1.0, 1.0, 2.0, 1.0)
    assert strikes([((0, 1.5), (4, 1.5))], box)
    assert not strikes(
        [((0, 1.0), (4, 1.0)), ((0, 2.0), (4, 2.0)), ((1, 0), (1, 3)), ((3, 0), (3, 3))], box
    )  # 沿著邊走
    assert not strikes([((0, 1.5), (1.0, 1.5))], box)  # 停在邊上


def test_lines_share_a_path_only_when_they_run_together() -> None:
    across = ((0, 1), (2, 1))
    assert not shares(across, ((1, 0), (1, 2)))  # 交叉不是共線
    assert shares(across, ((1, 1), (3, 1))) and not shares(across, ((2, 1), (3, 1)))
    assert shares(across, ((0, 1.04), (2, 1.04)), near=0.05) and not shares(across, ((0, 1.04), (2, 1.04)))


def test_simplify_drops_points_that_do_not_turn() -> None:
    assert simplify([(0, 0), (1, 0), (2, 0), (2, 0), (2, 3)]) == [(0, 0), (2, 0), (2, 3)]
