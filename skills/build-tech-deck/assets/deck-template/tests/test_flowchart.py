"""`arch-graph` 的流程圖用法：判斷菱形、指定出入的邊、穿過節點時改走正交繞線。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import one_slide
from pptx import Presentation
from pptx.enum.dml import MSO_FILL_TYPE
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.util import Emu, Inches

from deckstyle.spec import SpecError

Build = Callable[..., Path]


def _shapes(out: Path) -> list[Any]:
    return list(Presentation(str(out)).slides[1].shapes)


def _node(shapes: list[Any], title: str) -> Any:
    return next(sh for sh in shapes if sh.has_text_frame and sh.text_frame.text.startswith(title))


def _lines(shapes: list[Any]) -> list[Any]:
    return [sh for sh in shapes if sh.shape_type == MSO_SHAPE_TYPE.LINE]


def _inside(line: Any, box: Any) -> bool:
    """線段（含端點）有沒有落進方框內部；貼邊不算。"""
    tol = Inches(0.01)
    x1, x2 = sorted((line.begin_x, line.end_x))
    y1, y2 = sorted((line.begin_y, line.end_y))
    return (
        x1 < box.left + box.width - tol
        and x2 > box.left + tol
        and y1 < box.top + box.height - tol
        and y2 > box.top + tol
    )


def test_decision_node_is_a_diamond_with_text_inside(build_spec: Build) -> None:
    """判斷節點畫成菱形；文字放在菱形中央寬六成的透明方框，不靠菱形自己的文字框（應用程式會再內縮一半）。"""
    node = {"id": "d", "col": 0, "row": 0, "title": "面積達門檻", "shape": "decision", "kind": "green"}
    shapes = _shapes(build_spec(one_slide([("arch_graph", {"nodes": [node], "cols": 1, "rows": 1})])))
    diamond = next(
        sh for sh in shapes if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and sh.auto_shape_type == MSO_SHAPE.DIAMOND
    )
    assert not diamond.text_frame.text
    holder = _node(shapes, "面積")
    frame = holder.text_frame
    inner = holder.width - frame.margin_left - frame.margin_right
    assert abs(inner - diamond.width * 0.6) <= Emu(Inches(0.002))
    assert abs((holder.left + holder.width / 2) - (diamond.left + diamond.width / 2)) <= Emu(Inches(0.002))
    assert holder.fill.type == MSO_FILL_TYPE.BACKGROUND
    assert holder.line.fill.type == MSO_FILL_TYPE.BACKGROUND


def test_decision_text_too_tall_for_the_diamond_stops_the_build(build_spec: Build) -> None:
    """菱形容不下文字時停在建置時，不讓字溢出菱形的斜邊。"""
    node = {
        "id": "d",
        "col": 0,
        "row": 0,
        "title": "判斷",
        "shape": "decision",
        "sub": [f"第 {i} 行" for i in range(9)],
    }
    other = {"id": "o", "col": 0, "row": 1, "title": "下一步"}
    with pytest.raises(SpecError, match="判斷節點「判斷」放不下文字"):
        build_spec(one_slide([("arch_graph", {"nodes": [node, other], "cols": 1, "rows": 2})]))


def test_decision_node_cannot_span_rows(build_spec: Build) -> None:
    node = {"id": "d", "col": 0, "row": 0, "row_span": 2, "title": "判斷", "shape": "decision"}
    with pytest.raises(SpecError, match="判斷節點不跨列"):
        build_spec(one_slide([("arch_graph", {"nodes": [node], "cols": 1, "rows": 2})]))


def _decision_graph(**edge: Any) -> dict[str, Any]:
    """左上判斷、右上「是」、左下「否」的最小流程圖。"""
    nodes = [
        {"id": "d", "col": 0, "row": 0, "title": "達門檻", "shape": "decision", "kind": "green"},
        {"id": "yes", "col": 1, "row": 0, "title": "應提", "kind": "dark"},
        {"id": "no", "col": 1, "row": 1, "title": "未達門檻", "kind": "gray"},
    ]
    edges = [{"from": "d", "to": "yes", "label": "是"}, {"from": "d", "to": "no", "label": "否", **edge}]
    return {"nodes": nodes, "edges": edges, "cols": 2, "rows": 2}


def test_edge_leaves_from_the_requested_side(build_spec: Build) -> None:
    """「否」指定從菱形下方頂點出、從左邊進：第一段垂直向下、最後一段水平向右進入目標，箭頭只有一個。"""
    shapes = _shapes(build_spec(one_slide([("arch_graph", _decision_graph(from_side="bottom", to_side="left"))])))
    diamond, target = _node(shapes, "達門檻"), _node(shapes, "未達門檻")
    routed = [ln for ln in _lines(shapes) if ln.begin_y != ln.end_y or ln.begin_y > diamond.top + diamond.height]
    first = min(routed, key=lambda ln: min(ln.begin_y, ln.end_y))
    last = next(ln for ln in routed if "tailEnd" in ln._element.xml)
    apex_x = diamond.left + diamond.width // 2
    assert first.begin_x == first.end_x and abs(first.begin_x - apex_x) <= Inches(0.005)
    assert first.begin_y > diamond.top + diamond.height  # 從下方頂點往下
    assert last.begin_y == last.end_y and last.end_x <= target.left  # 從左邊水平進入
    assert abs(last.end_y - (target.top + target.height // 2)) <= Inches(0.005)
    label = _node(shapes, "否")
    assert label.left > first.begin_x and label.top > diamond.top + diamond.height  # 標籤在出口旁、線的右側


def test_edge_through_a_node_takes_a_detour(build_spec: Build) -> None:
    """同一列跳過中間節點的邊，改走列距繞過去：每段都是水平或垂直，沒有一段穿過中間節點。"""
    nodes = [
        {"id": k, "col": i, "row": 0, "title": name}
        for i, (k, name) in enumerate([("a", "甲站"), ("b", "乙站"), ("c", "丙站")])
    ]
    nodes.append({"id": "d", "col": 1, "row": 1, "title": "丁站"})
    graph = {"nodes": nodes, "edges": [{"from": "a", "to": "c", "label": "跳過"}], "cols": 3, "rows": 2}
    shapes = _shapes(build_spec(one_slide([("arch_graph", graph)])))
    lines = _lines(shapes)
    assert len(lines) >= 3
    assert all(ln.begin_x == ln.end_x or ln.begin_y == ln.end_y for ln in lines)
    for title in ("乙站", "丁站"):
        assert not any(_inside(ln, _node(shapes, title)) for ln in lines)
    assert sum("tailEnd" in ln._element.xml for ln in lines) == 1


def test_forced_sides_without_a_clear_route_stop_the_build(build_spec: Build) -> None:
    """指定的出入邊無論怎麼繞都會穿過節點：停在建置時並說明要調整位置或出入邊。"""
    nodes = [
        {"id": k, "col": i, "row": 0, "title": name}
        for i, (k, name) in enumerate([("a", "甲"), ("b", "乙"), ("c", "丙")])
    ]
    graph = {"nodes": nodes, "edges": [{"from": "a", "to": "c", "from_side": "right"}], "cols": 3, "rows": 1}
    with pytest.raises(SpecError, match="找不到不穿過節點的路線"):
        build_spec(one_slide([("arch_graph", graph)]))


def test_unknown_side_is_rejected(build_spec: Build) -> None:
    graph = _decision_graph(from_side="down")
    with pytest.raises(SpecError, match="down"):
        build_spec(one_slide([("arch_graph", graph)]))


def test_flowchart_columns_sit_closer_than_a_topology(build_spec: Build) -> None:
    """有判斷節點時欄距收窄，比照 Graphviz 的 nodesep：同樣三欄，流程圖的方框比架構圖寬。"""

    def widths(shape: str | None) -> int:
        nodes = [{"id": f"n{c}", "col": c, "row": 0, "title": f"節點{c}"} for c in range(3)]
        if shape:
            nodes[1]["shape"] = shape
        spec = {"nodes": nodes, "cols": 3, "rows": 1, "edges": [{"from": "n0", "to": "n1"}, {"from": "n1", "to": "n2"}]}
        return _node(_shapes(build_spec(one_slide([("arch_graph", spec)]))), "節點0").width

    assert widths("decision") > widths(None)
