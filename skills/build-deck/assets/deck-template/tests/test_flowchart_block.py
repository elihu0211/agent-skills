"""`flowchart` 區塊與它的排版核心（`flowlayout`）：分層、主線、回頭邊、分岔匯流、分組、四個方向與建置時的檢查。"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import partial
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from conftest import one_slide
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.util import Emu, Inches

from deckstyle import design, flowlayout
from deckstyle.blocks import REGISTRY
from deckstyle.flowlayout import Edge, Layout, Node
from deckstyle.ortho import Rect, overlaps
from deckstyle.spec import SpecError

Build = Callable[..., Path]
TOL = 1e-6


layout = partial(flowlayout.layout, spacing=design.load().flowchart)


def _n(nid: str, *, w: float = 1.2, h: float = 0.5, decision: bool = False) -> Node:
    return Node(nid, w, h, decision=decision)


def _e(src: str, dst: str, label: tuple[float, float] | None = None) -> Edge:
    return Edge(src, dst, label)


def _cx(r: Rect) -> float:
    return r[0] + r[2] / 2


def _cy(r: Rect) -> float:
    return r[1] + r[3] / 2


def _inside(seg: tuple[tuple[float, float], tuple[float, float]], box: Rect) -> bool:
    (x1, y1), (x2, y2) = seg
    lo_x, hi_x = sorted((x1, x2))
    lo_y, hi_y = sorted((y1, y2))
    return (
        lo_x < box[0] + box[2] - 0.01
        and hi_x > box[0] + 0.01
        and lo_y < box[1] + box[3] - 0.01
        and hi_y > box[1] + 0.01
    )


def _assert_clear(lay: Layout, edges: Sequence[Edge]) -> None:
    """每條連線都不穿過兩端以外的節點，而且只走水平與垂直線段。"""
    for e, pts in zip(edges, lay.routes, strict=True):
        for a, b in pairwise(pts):
            assert abs(a[0] - b[0]) < TOL or abs(a[1] - b[1]) < TOL, f"{e.src}→{e.dst} 有斜線"
            for nid, box in lay.nodes.items():
                if nid not in (e.src, e.dst):
                    assert not _inside((a, b), box), f"{e.src}→{e.dst} 穿過 {nid}"


# ---- 排版核心 ----


def test_chain_ranks_downward_on_one_straight_line() -> None:
    lay = layout([_n("a"), _n("b"), _n("c")], [_e("a", "b"), _e("b", "c")])
    a, b, c = (lay.nodes[k] for k in "abc")
    assert a[1] < b[1] < c[1]
    assert _cx(a) == pytest.approx(_cx(b)) == pytest.approx(_cx(c))
    assert all(len(r) == 2 for r in lay.routes)  # 主線是一段直線


@pytest.mark.parametrize("direction", ["TB", "LR"])
def test_skipped_rank_leaves_no_empty_layer(direction: str) -> None:
    """不相連的節點 `rank` 跳號：中間沒有東西的層不留空，畫出來和緊接著排的一樣。"""

    def build(pin: int) -> Layout:
        nodes = [_n("a"), _n("b"), Node("c", 1.2, 0.5, rank=pin), _n("d")]
        return layout(nodes, [_e("a", "b"), _e("c", "d")], direction=direction)

    assert build(5).nodes == build(2).nodes


def test_skipped_rank_keeps_the_layers_an_edge_passes() -> None:
    """跳過的層有連線經過時照留：兩端都釘住，就是要把它們拉開。"""

    def gap(pin: int) -> float:
        lay = layout([Node("a", 1.2, 0.5, rank=0), Node("b", 1.2, 0.5, rank=pin)], [_e("a", "b")])
        return lay.nodes["b"][1] - lay.nodes["a"][1]

    assert gap(3) > gap(1)


@pytest.mark.parametrize(
    ("direction", "axis", "sign"),
    [("TB", 1, 1), ("BT", 1, -1), ("LR", 0, 1), ("RL", 0, -1)],
)
def test_direction_sets_which_way_ranks_advance(direction: str, axis: int, sign: int) -> None:
    lay = layout([_n("a"), _n("b"), _n("c")], [_e("a", "b"), _e("b", "c")], direction=direction)
    pos = [lay.nodes[k][axis] for k in "abc"]
    assert sign * pos[0] < sign * pos[1] < sign * pos[2]
    cross = 1 - axis
    mids = [lay.nodes[k][cross] + lay.nodes[k][cross + 2] / 2 for k in "abc"]
    assert mids[0] == pytest.approx(mids[1]) == pytest.approx(mids[2])


def test_unknown_direction_is_rejected() -> None:
    with pytest.raises(SpecError, match="direction"):
        layout([_n("a")], [], direction="UP")


def test_decision_first_branch_runs_straight_and_the_other_leaves_from_a_side_vertex() -> None:
    nodes = [_n("s"), _n("d", w=1.5, h=0.9, decision=True), _n("yes"), _n("no")]
    edges = [_e("s", "d"), _e("d", "yes"), _e("d", "no")]
    lay = layout(nodes, edges)
    d = lay.nodes["d"]
    assert _cx(lay.nodes["yes"]) == pytest.approx(_cx(d))
    assert _cx(lay.nodes["no"]) != pytest.approx(_cx(d))
    start = lay.routes[2][0]
    assert start[1] == pytest.approx(_cy(d))  # 從菱形的左或右頂點出
    assert start[0] < d[0] or start[0] > d[0] + d[2]
    _assert_clear(lay, edges)


def test_decision_with_more_than_three_exits_is_rejected() -> None:
    nodes = [_n("d", decision=True), *(_n(k) for k in "wxyz")]
    with pytest.raises(SpecError, match="最多三條出邊"):
        layout(nodes, [_e("d", k) for k in "wxyz"])


def test_back_edge_loops_outside_without_crossing_nodes() -> None:
    nodes = [_n("s"), _n("d", w=1.5, h=0.9, decision=True), _n("ok"), _n("fix"), _n("end")]
    edges = [_e("s", "d"), _e("d", "ok"), _e("d", "fix"), _e("fix", "d"), _e("ok", "end")]
    lay = layout(nodes, edges)
    assert lay.back == [False, False, False, True, False]
    _assert_clear(lay, edges)
    loop = lay.routes[3]
    xs = [p[0] for p in loop]
    boxes = list(lay.nodes.values())
    outside = min(xs) <= min(b[0] for b in boxes) + TOL or max(xs) >= max(b[0] + b[2] for b in boxes) - TOL
    assert outside, "回頭邊要走在所有節點外側"


def test_back_edge_merges_into_the_top_when_the_side_is_taken() -> None:
    """判斷的側頂點已被「否」用掉，補件後的回頭邊改從上方併入，與原本的入邊同一點。"""
    nodes = [_n("s"), _n("d", w=1.5, h=0.9, decision=True), _n("ok"), _n("fix")]
    edges = [_e("s", "d"), _e("d", "ok"), _e("d", "fix"), _e("fix", "d")]
    lay = layout(nodes, edges)
    assert lay.routes[3][-1] == pytest.approx(lay.routes[0][-1])


def test_loop_reserves_no_empty_channel_above_or_below() -> None:
    """首尾通道只給需要它的回頭邊用；這張圖用不到，第一層貼齊頂端、最後一層貼齊底端。"""
    nodes = [_n("s"), _n("d", w=1.5, h=0.9, decision=True), _n("ok"), _n("fix"), _n("end")]
    edges = [_e("s", "d"), _e("d", "ok"), _e("d", "fix"), _e("fix", "d"), _e("ok", "end")]
    lay = layout(nodes, edges)
    assert lay.nodes["s"][1] == pytest.approx(0.0)
    end = lay.nodes["end"]
    assert end[1] + end[3] == pytest.approx(lay.height)


def test_self_loop_is_rejected() -> None:
    with pytest.raises(SpecError, match="指回自己"):
        layout([_n("a")], [_e("a", "a")])


def test_fork_and_join_share_one_trunk_and_center_on_the_middle_branch() -> None:
    nodes = [_n("f"), _n("x"), _n("y"), _n("z"), _n("j")]
    edges = [_e("f", "x"), _e("f", "y"), _e("f", "z"), _e("x", "j"), _e("y", "j"), _e("z", "j")]
    lay = layout(nodes, edges)
    _assert_clear(lay, edges)
    assert len({lay.routes[k][0] for k in range(3)}) == 1  # 三條出邊同一個出口
    fork_y = {p[1] for k in range(3) for p in lay.routes[k][1:-1]}
    assert len(fork_y) == 1  # 在通道裡同一軌分岔
    join_y = {p[1] for k in range(3, 6) for p in lay.routes[k][1:-1]}
    assert len(join_y) == 1
    assert _cx(lay.nodes["f"]) == pytest.approx(_cx(lay.nodes["y"]))
    assert _cx(lay.nodes["j"]) == pytest.approx(_cx(lay.nodes["y"]))


def test_long_edge_does_not_cut_through_the_rank_it_skips() -> None:
    nodes = [_n("a"), _n("b"), _n("c")]
    edges = [_e("a", "b"), _e("b", "c"), _e("a", "c")]
    lay = layout(nodes, edges)
    _assert_clear(lay, edges)


def test_group_box_holds_its_members_and_nothing_else() -> None:
    nodes = [_n("a"), _n("b"), _n("c"), _n("d")]
    edges = [_e("a", "b"), _e("b", "c"), _e("c", "d")]
    lay = layout(nodes, edges, direction="LR", groups=[["a", "b"], ["c", "d"]])
    for box, members in zip(lay.groups, (["a", "b"], ["c", "d"]), strict=True):
        for nid, r in lay.nodes.items():
            inside = (
                box[0] <= r[0] and r[0] + r[2] <= box[0] + box[2] and box[1] <= r[1] and r[1] + r[3] <= box[1] + box[3]
            )
            assert inside == (nid in members)
    for title, box in zip(lay.group_titles, lay.groups, strict=True):
        assert box[1] <= title[1] and title[1] + title[3] <= box[1] + box[3]


def test_edge_label_reserves_room_beside_its_first_segment() -> None:
    nodes = [_n("s"), _n("d", w=1.5, h=0.9, decision=True), _n("yes"), _n("no")]
    plain = layout(nodes, [_e("s", "d"), _e("d", "yes"), _e("d", "no")])
    labelled = layout(nodes, [_e("s", "d"), _e("d", "yes", (0.6, 0.25)), _e("d", "no", (0.6, 0.25))])
    assert labelled.height >= plain.height


# ---- 區塊 ----

ALL_SHAPES = [
    {"id": "t", "shape": "terminal", "title": "開始"},
    {"id": "p", "title": "處理"},
    {"id": "d", "shape": "decision", "title": "通過"},
    {"id": "i", "shape": "io", "title": "讀入"},
    {"id": "s", "shape": "subprocess", "title": "子流程"},
    {"id": "doc", "shape": "document", "title": "報告"},
    {"id": "db", "shape": "database", "title": "主檔"},
    {"id": "m", "shape": "manual", "title": "人工"},
    {"id": "pr", "shape": "preparation", "title": "分派"},
    {"id": "c", "shape": "connector", "title": "A"},
]
ALL_EDGES = [
    {"from": "t", "to": "d"},
    {"from": "d", "to": "i", "label": "是"},
    {"from": "d", "to": "m", "label": "否", "kind": "blocked"},
    {"from": "i", "to": "s"},
    {"from": "i", "to": "doc"},
    {"from": "i", "to": "db"},
    {"from": "m", "to": "pr"},
    {"from": "m", "to": "p"},
    {"from": "m", "to": "c"},
]


def _flow(**kw: Any) -> dict[str, Any]:
    return one_slide([("flowchart", kw)], title="流程圖示範")


def _shapes(out: Path) -> list[Any]:
    return list(Presentation(str(out)).slides[1].shapes)


def _autoshapes(shapes: list[Any]) -> list[Any]:
    return [sh for sh in shapes if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE]


def test_each_symbol_is_the_native_flowchart_shape(build_spec: Build) -> None:
    shapes = _shapes(build_spec(_flow(nodes=ALL_SHAPES, edges=ALL_EDGES)))
    kinds = {sh.auto_shape_type for sh in _autoshapes(shapes)}
    assert {
        MSO_SHAPE.FLOWCHART_TERMINATOR,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        MSO_SHAPE.DIAMOND,
        MSO_SHAPE.FLOWCHART_DATA,
        MSO_SHAPE.FLOWCHART_PREDEFINED_PROCESS,
        MSO_SHAPE.FLOWCHART_DOCUMENT,
        MSO_SHAPE.CAN,
        MSO_SHAPE.FLOWCHART_MANUAL_OPERATION,
        MSO_SHAPE.FLOWCHART_PREPARATION,
        MSO_SHAPE.FLOWCHART_CONNECTOR,
    } <= kinds


def test_symbol_text_sits_in_a_holder_inside_the_shape(build_spec: Build) -> None:
    """非方框的符號，字放在符號內框的透明方框；符號本身不帶字（應用程式會再內縮，字會被擠成一欄）。"""
    shapes = _shapes(build_spec(_flow(nodes=ALL_SHAPES, edges=ALL_EDGES)))
    diamond = next(sh for sh in _autoshapes(shapes) if sh.auto_shape_type == MSO_SHAPE.DIAMOND)
    assert not diamond.text_frame.text
    holder = next(sh for sh in shapes if sh.has_text_frame and sh.text_frame.text == "通過")
    tol = Emu(Inches(0.005))
    assert holder.left >= diamond.left - tol and holder.left + holder.width <= diamond.left + diamond.width + tol
    assert holder.top >= diamond.top - tol and holder.top + holder.height <= diamond.top + diamond.height + tol


def test_labels_and_lines_stay_off_the_nodes(build_spec: Build) -> None:
    shapes = _shapes(build_spec(_flow(nodes=ALL_SHAPES, edges=ALL_EDGES)))
    symbols = [sh for sh in _autoshapes(shapes) if sh.auto_shape_type != MSO_SHAPE.OVAL]
    labels = [sh for sh in shapes if sh.has_text_frame and sh.text_frame.text in ("是", "否")]
    assert len(labels) == 2
    for lab in labels:
        for sym in symbols:
            overlap = (
                lab.left < sym.left + sym.width
                and sym.left < lab.left + lab.width
                and lab.top < sym.top + sym.height
                and sym.top < lab.top + lab.height
            )
            assert not overlap, f"標籤「{lab.text_frame.text}」壓到符號"


@pytest.mark.parametrize("direction", ["TB", "LR", "BT", "RL"])
def test_label_of_a_fork_sits_beside_its_own_branch(build_spec: Build, direction: str) -> None:
    """同一節點分岔出去的兩條邊共用出口那一截線；標籤寫在分開之後，才看得出屬於哪一條。"""
    nodes = [{"id": "a", "title": "主檔"}, {"id": "b", "title": "影像"}, {"id": "c", "title": "規則"}]
    edges = [{"from": "a", "to": "b"}, {"from": "a", "to": "c", "label": "同版本", "kind": "dashed"}]
    shapes = _shapes(build_spec(_flow(nodes=nodes, edges=edges, direction=direction)))
    label = next(sh for sh in shapes if sh.has_text_frame and sh.text_frame.text == "同版本")
    solid = [sh for sh in shapes if sh.shape_type == MSO_SHAPE_TYPE.LINE and sh.line.dash_style is None]
    assert len(solid) == 1  # 主線一條直線；虛線是分岔出去的那一條
    near = Inches(0.1)
    line = solid[0]
    assert (
        label.left > line.left + line.width + near
        or label.left + label.width < line.left - near
        or label.top > line.top + line.height + near
        or label.top + label.height < line.top - near
    )


def test_blocked_edge_carries_a_cross_mark(build_spec: Build) -> None:
    shapes = _shapes(build_spec(_flow(nodes=ALL_SHAPES, edges=ALL_EDGES)))
    assert any(sh.has_text_frame and sh.text_frame.text == "✕" for sh in shapes)


@pytest.mark.parametrize("direction", ["TB", "BT", "LR", "RL"])
def test_a_label_keeps_clear_of_the_cross_mark(direction: str, build_spec: Build) -> None:
    """✕ 與標籤都想放在最長那一段的中點：標籤讓開。"""
    nodes = [{"id": k, "title": title} for k, title in zip("abc", ("收件", "建檔", "退件"), strict=True)]
    edges = [{"from": "a", "to": "b"}, {"from": "a", "to": "c", "label": "逾期", "kind": "blocked"}]
    shapes = _shapes(build_spec(_flow(nodes=nodes, edges=edges, direction=direction)))
    mark, label = (next(sh for sh in shapes if sh.has_text_frame and sh.text_frame.text == s) for s in ("✕", "逾期"))
    boxes = [(sh.left, sh.top, sh.width, sh.height) for sh in (mark, label)]
    assert not overlaps(*boxes)


def test_groups_draw_titled_dashed_boxes(build_spec: Build) -> None:
    nodes = [{"id": k, "title": f"步驟{k}"} for k in "abcd"]
    edges = [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}, {"from": "c", "to": "d"}]
    groups = [{"title": "申請人", "members": ["a", "b"]}, {"title": "審查端", "members": ["c", "d"], "kind": "blue"}]
    shapes = _shapes(build_spec(_flow(nodes=nodes, edges=edges, groups=groups, direction="LR")))
    texts = {sh.text_frame.text for sh in shapes if sh.has_text_frame}
    assert {"申請人", "審查端"} <= texts


def test_too_wide_a_chart_names_the_other_direction(build_spec: Build) -> None:
    nodes = [{"id": f"n{i}", "title": f"第{i}個步驟"} for i in range(12)]
    edges = [{"from": f"n{i}", "to": f"n{i + 1}"} for i in range(11)]
    with pytest.raises(SpecError, match="direction: TB"):
        build_spec(_flow(nodes=nodes, edges=edges, direction="LR"))


def test_too_tall_a_chart_names_the_other_direction(build_spec: Build) -> None:
    nodes = [{"id": f"n{i}", "title": f"第{i}個步驟"} for i in range(9)]
    edges = [{"from": f"n{i}", "to": f"n{i + 1}"} for i in range(8)]
    with pytest.raises(SpecError, match="direction: LR"):
        build_spec(_flow(nodes=nodes, edges=edges))


@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"nodes": [{"id": "a", "title": "甲"}, {"id": "a", "title": "乙"}]}, "節點代號重複"),
        ({"nodes": [{"id": "a", "title": "甲"}], "edges": [{"from": "a", "to": "b"}]}, "不存在的節點「b」"),
        (
            {"nodes": [{"id": "a", "title": "甲"}], "groups": [{"title": "組", "members": ["x"]}]},
            "members 指到不存在的節點「x」",
        ),
        (
            {
                "nodes": [{"id": "a", "title": "甲"}],
                "groups": [{"title": "一", "members": ["a"]}, {"title": "二", "members": ["a"]}],
            },
            "一個節點只放一組",
        ),
        ({"nodes": [{"id": "c", "shape": "connector", "title": "接到下一頁"}]}, "接點"),
    ],
)
def test_spec_mistakes_stop_the_build(build_spec: Build, kw: dict[str, Any], message: str) -> None:
    with pytest.raises(SpecError, match=message):
        build_spec(_flow(**kw))


def test_outline_lists_symbols_edges_and_groups() -> None:
    sample = {
        "nodes": [{"id": "a", "title": "收件", "shape": "terminal"}, {"id": "b", "title": "審查", "sub": "三日內"}],
        "edges": [{"from": "a", "to": "b", "label": "送出"}],
        "groups": [{"title": "審查端", "members": ["b"]}],
    }
    text = REGISTRY["flowchart"].outline(sample)
    assert "收件" in text and "審查" in text and "送出" in text and "審查端" in text


def test_straight_labelled_exit_needs_no_extra_gap() -> None:
    """直走的邊整個層距都能放標籤，短標籤不必把層距撐開；要轉彎的邊才補不夠的部分。"""
    nodes = [_n("d", w=1.5, h=0.9, decision=True), _n("yes"), _n("no")]
    plain = layout(nodes, [_e("d", "yes"), _e("d", "no")], direction="LR")
    short = layout(nodes, [_e("d", "yes", (0.25, 0.2)), _e("d", "no", (0.25, 0.2))], direction="LR")
    assert short.width == pytest.approx(plain.width)
    wide = layout(nodes, [_e("d", "yes", (0.9, 0.2)), _e("d", "no")], direction="LR")
    assert wide.width > plain.width
