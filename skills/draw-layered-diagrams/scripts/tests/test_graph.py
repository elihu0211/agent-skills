"""節點圖模式：規格錯誤與版面守門逐條擋得下、引擎自己排得乾淨的對照組通過、刻意放壞的線與標籤由守門擋下、
自動版面回歸（中段、回路、接點、標籤、留白、長標題斷行）與跳線弧。"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest
from conftest import run_draw, write_spec
from design import DESIGN
from graph import guard, layout, spec
from graph.geometry import GROUP_PAD, Box, pill_box, pill_size, plan, route, shape


def graph_spec(nodes, edges=(), **band):
    return {"title": "守門測試", "bands": [{"color": "blue", "name": "一層", "rows": nodes, **band}], "edges": list(edges)}


def node(i, col, span=6, **extra):
    return {"id": i, "at": [col, span], "text": [i], **extra}


ROW = [node("a", 1), node("b", 16), node("c", 31)]
TWO_ROWS = [[node("a", 1)], [node("b", 31)]]


def two_bands(**edge):
    bands = [{"color": c, "name": n, "rows": [[node(i, 1)]]} for c, n, i in (("blue", "一層", "a"), ("teal", "二層", "b"))]
    return {"title": "守門測試", "bands": bands, "edges": [{"from": "a", "to": "b", "label": "跨層", **edge}]}


def with_rail(body, *edges):
    """層名寫在層內上方、左側一條只跨第一層的側欄。"""
    rail = {"id": "r", "side": "left", "bands": [1, 1], "text": ["欄"]}
    return {**body, "labels": "top", "rails": [rail], "edges": list(edges)}


# 版面由引擎算的鍵：每個都以 schema 擋下，訊息點名那個鍵
COMPUTED = {
    "width": {**graph_spec([ROW]), "width": 2200},
    "pad": graph_spec([ROW], pad=[24, 24]),
    "row_gap": graph_spec(TWO_ROWS, row_gap=90),
    "gap": graph_spec([ROW], gap=20),
    "title_lines": graph_spec([[node("a", 1, title_lines=1)]]),
    "channel": graph_spec(TWO_ROWS, [{"from": "a.bottom@0.3", "to": "b.top@0.3", "channel": 0.5}]),
    "depth": graph_spec([ROW], [{"from": "a.top", "to": "c.top", "depth": 120}]),
    "label_at": two_bands(label_at=0.5),
    "shift": two_bands(shift=[0, 22]),
}
BLOCKED = {
    # 版面：引擎改不了的內容
    "through-node": (graph_spec([ROW], [{"from": "a", "to": "c"}]), "layout", "穿過或貼到節點 b"),
    "node-overlap": (graph_spec([[node("a", 1, 8), node("b", 8)]]), "layout", "重疊"),
    # 標籤寬到畫布放到最寬也塞不進兩個節點之間
    "label-on-node": (graph_spec([ROW], [{"from": "a", "to": "b", "label": "這個標籤比兩個節點之間的空隙寬很多很多，放寬畫布也塞不下"}]),
                      "layout", "壓到節點"),
    "short-arrow": (graph_spec([[node("a", 1), node("b", 7.3)]], [{"from": "a", "to": "b"}]), "layout", "線段太短"),
    "twin-edges": (graph_spec(TWO_ROWS, [{"from": "a.bottom", "to": "b.top"}, {"from": "b.top", "to": "a.bottom"}]),
                   "layout", "整條疊成一條線"),
    # 第一欄的節點往左繞，最淺的回路也比層名面板與內容區之間的空隙深
    "into-panel": (graph_spec([ROW], [{"from": "a.left", "to": "c.left"}]), "layout", "左側層名面板"),
    **{f"computed-{key}": (body, "schema", f"由引擎算，刪掉 {key}") for key, body in COMPUTED.items()},
    # @ 只決定線從方框的哪一段出發；L 形線的接點、側欄對齊同高的層或節點由引擎算
    "computed-corner-at": (graph_spec(TWO_ROWS, [{"from": "a.right@0.3", "to": "b.top"}]), "schema",
                           "L 形線的接點位置由引擎算，刪掉 @0.3"),
    "computed-rail-at": (with_rail(graph_spec([ROW]), {"from": "r.right@0.4", "to": "a.left"}), "schema",
                         "側欄對齊同高的層或節點由引擎算，刪掉 @0.4"),
    # 規格
    "unknown-node": (graph_spec([ROW], [{"from": "a", "to": "zz"}]), "schema", "沒有這個節點"),
    "bad-side": (graph_spec([ROW], [{"from": "a.middle", "to": "b"}]), "schema", "邊只有"),
    "off-grid": (graph_spec([[node("a", 46)]]), "schema", "超出格線"),
    "duplicate-id": (graph_spec([[node("a", 1), node("a", 16)]]), "schema", "id 重複"),
    "bad-accent": (graph_spec([[node("a", 1, accent=3)]]), "schema", "行號"),
    "bad-divider": (graph_spec([[node("a", 1, divider=1)]]), "schema", "分隔線"),
    "bad-fill": (graph_spec([[node("a", 1, fill="blue")]]), "schema", "white, tint"),
    "bad-band-en": (graph_spec([ROW], en=["一", "二", "三"]), "schema", "2 行清單"),
    # 側欄、層內標題版型、條列面板與大型箭頭
    "bad-labels": ({**graph_spec([ROW]), "labels": "bottom"}, "schema", "層名面板"),
    "align-without-top": (graph_spec([ROW], title_align="center"), "schema", "只在 labels: top"),
    "rail-span": ({**graph_spec([ROW]), "rails": [{"id": "r", "side": "left", "bands": [1, 2], "text": ["欄"]}]},
                  "schema", "起始層, 結束層"),
    "rail-duplicate-id": ({**graph_spec([ROW]), "rails": [{"id": "a", "side": "left", "bands": [1, 1], "text": ["欄"]}]},
                          "schema", "id 重複"),
    "bad-bullets": (graph_spec([[node("a", 1, bullets=[["重點", "說明", "pink"]])]]), "schema", "[重點, 說明?, 色族?]"),
    "block-with-text": (graph_spec([[node("a", 1, block="down")]]), "schema", "不放文字"),
    "bridge-in-graph": (graph_spec([ROW], bridge="節點圖模式沒有層間說明框"), "schema", "不認得的鍵"),
}
# 對照組：引擎自己走線、放標籤、加大間距與畫布就要通過，守門才不是一律擋下；決定出發段的 @ 照常接受
PASSES = {
    "between-bands": two_bands(),
    "auto-channels": graph_spec(TWO_ROWS, [{"from": "a.bottom@0.3", "to": "b.top@0.3"},
                                           {"from": "a.bottom@0.7", "to": "b.top@0.7"}]),
    "auto-pad": graph_spec([ROW], [{"from": "a.top", "to": "c.top", "label": "回頭調整"}]),
    "auto-header": {**graph_spec([ROW]), "labels": "top"},
    "auto-widen": graph_spec([ROW], [{"from": "a", "to": "b", "label": "這個標籤比兩個節點之間的空隙寬很多很多"}]),
    "auto-corner": graph_spec(TWO_ROWS, [{"from": "a.right", "to": "b.top", "label": "轉角"}]),
    "rail-aligned": with_rail(graph_spec([ROW]), {"from": "r.right", "to": "a.left"}),
    # 側欄接到不同高的節點：沒有同高的對象可對齊，@ 決定從側欄哪一段出發
    "rail-at-elsewhere": with_rail(two_bands(), {"from": "r.right@0.8", "to": "b.left"}),
}


@pytest.mark.parametrize("name", BLOCKED)
def test_blocked(capsys, tmp_path, name):
    body, rule, needle = BLOCKED[name]
    rc, (record,), _ = run_draw(capsys, write_spec(tmp_path / f"{name}.yml", body), "--check", "--json")
    assert rc == 1 and {i["rule"] for i in record["issues"]} == {rule}, record["issues"]
    assert any(needle in i["message"] for i in record["issues"]), record["issues"]


@pytest.mark.parametrize("name", PASSES)
def test_engine_lays_out_cleanly(capsys, tmp_path, name):
    rc, (record,), _ = run_draw(capsys, write_spec(tmp_path / f"{name}.yml", PASSES[name]), "--check", "--json")
    assert rc == 0, record["issues"]


def _layout(bands, edges=(), **top):
    """照規格擺節點，留白與間距停在預設值、不替放不下的東西加大；回傳模型、版面與每條線的起點走法。"""
    raw = [{"color": c, "name": f"第{k}層", "rows": rows} for k, (c, rows) in enumerate(zip(("blue", "teal"), bands), 1)]
    m, issues = spec.validate({"title": "守門", "bands": raw, "edges": list(edges), **top})
    assert not issues, issues
    m = layout.prepare(m, 2200)
    lay = layout.arrange(m, layout.initial_slots(m))
    return m, lay, [route(e, {**lay.boxes, **lay.ports}) for e in m["edges"]]


def _guard(m, lay, paths, pills=None):
    return [i.message for i in guard.lint(m, lay, paths, pills or [None] * len(paths))]


def _moved(pill, dx=0, dy=0):
    return Box(pill.x + dx, pill.y + dy, pill.w, pill.h)


def _gnode(i, col):
    return {"id": i, "at": [col, 6], "text": [i]}


def test_guard_catches_what_the_engine_would_avoid():
    """引擎走線、放標籤、加大留白時會避開的情形規格寫不出來；改用引擎擺好的節點加上刻意放壞的線與標籤，直接驗守門。"""
    # 兩條折線的中段都在兩端正中：橫段疊在一起
    m, lay, paths = _layout([[[_gnode("a", 1)], [_gnode("b", 31)]]],
                            [{"from": "a.bottom@0.3", "to": "b.top@0.3"}, {"from": "a.bottom@0.7", "to": "b.top@0.7"}])
    assert any("疊在一起" in s for s in _guard(m, lay, paths))
    # ㄩ字回路比上留白深：跑出層帶區域
    m, lay, paths = _layout([[[_gnode("a", 1), _gnode("b", 16), _gnode("c", 31)]]], [{"from": "a.top", "to": "c.top"}])
    kind, start, end, info = plan(m["edges"][0], lay.boxes)
    assert any("跑出層帶區域" in s for s in _guard(m, lay, [shape(kind, start, end, info, 120)]))
    # 層名寫在層內上方，第一列沒往下讓：層名和節點重疊
    m, lay, paths = _layout([[[_gnode("a", 1), _gnode("b", 16)]]], labels="top")
    assert any("重疊" in s for s in _guard(m, lay, paths))
    # 層間標籤往下移到壓住下一層的框線
    m, lay, paths = _layout([[[_gnode("a", 1)]], [[_gnode("b", 1)]]], [{"from": "a", "to": "b", "label": "跨層"}])
    pill = pill_box(m["edges"][0], paths[0])
    assert _guard(m, lay, paths, [pill]) == [], "放在層間正中的標籤應通過"
    assert any("層框邊線" in s for s in _guard(m, lay, paths, [_moved(pill, dy=22)]))
    # 相鄰兩節點之間的標籤：離箭尖 40 像素蓋住箭頭，60 像素就讓得開
    m, lay, paths = _layout([[[_gnode("a", 1), _gnode("b", 10)]]], [{"from": "a", "to": "b", "label": "到達"}])
    tip = paths[0][-1]
    w, h = pill_size(m["edges"][0])
    at_tip = Box(tip[0] - w / 2, tip[1] - h / 2, w, h)
    assert any("蓋住自己的箭頭" in s for s in _guard(m, lay, paths, [_moved(at_tip, dx=-40)]))
    assert _guard(m, lay, paths, [_moved(at_tip, dx=-60)]) == [], "讓開箭頭的標籤應通過"


def test_group_padding_fits_the_longest_arrow():
    """群組框內距要容得下最長的箭頭：從外面接到成員時，箭頭和框線之間還看得到線身。"""
    assert max(weight.head for weight in DESIGN.graph.edge.weight) + DESIGN.graph.guard.arrow_run < GROUP_PAD


AUTO = """\
title: 自動版面回歸
labels: top
bands:
  - color: blue
    name: 計畫層（層名置中）
    title_align: center
    rows:
      - - {id: a, at: [1, 8], text: [主生產排程, 依訂單與預測排出最終產品的數量、交期與優先順序]}
        - {id: b, at: [13, 6], text: [物料需求規劃、淨需求計算與計畫訂單發放, 展開用量算淨需求]}
        - {id: c, at: [25, 8], text: [產能檢查, 檢核關鍵資源負荷]}
        - {id: d, at: [37, 8], text: [發布, 下達指令]}
  - color: yellow
    name: 指令層
    rows:
      - - {id: p, at: [2, 8], text: [採購單, 對外]}
        - {id: q, at: [13, 8], text: [出貨單, 揀貨]}
        - {id: r, at: [25, 8], text: [製令, 對內]}
    groups: [{id: g, title: 對外與出貨, wraps: [p, q]}]
  - color: green
    name: 現場層
    rows:
      - - {id: x, at: [1, 20], text: [倉儲, 收料與庫存]}
        - {id: y, at: [25, 20], text: [製造執行, 派工與追蹤]}
edges:
  - {from: a.top, to: c.top, label: 確定訂單直接進排程}
  - {from: b.bottom, to: p.top, label: 計畫訂單發放（外購）}
  - {from: p.top@0.8, to: b.bottom@0.2, style: dashed, label: 預定接收量}
  - {from: c.bottom, to: r.top, label: [製令下達, 連同途程]}
  - {from: d.left, to: c.right}
  - {from: r.bottom, to: y.top, weight: thick, label: 工單}
  - {from: q.bottom, to: x.top, label: 揀貨指示}
  - {from: y.bottom, to: x.bottom, label: 完工入庫}
"""


def test_auto_layout_regression(capsys, tmp_path):
    """多條帶標籤的跨層折線搶同一個層間距、首層上方與末層下方的ㄩ字回路、群組、層內置中標題、要斷行與放寬畫布的
    長標題與長說明，全部不寫版面數字也要通過，而且畫布寬與標題斷行照預期。"""
    svg = tmp_path / "auto.svg"
    rc, (record,), _ = run_draw(capsys, write_spec(tmp_path / "auto.yml", AUTO), "--check", "--json", "--svg", svg)
    assert rc == 0, record["issues"]
    assert record["size"][0] > 2200, "長說明要讓畫布放寬"
    text = svg.read_text(encoding="utf-8")
    assert ">物料需求規劃、</text>" in text and ">淨需求計算與計畫訂單發放</text>" in text, "長標題要斷在標點後"


def test_crossings_get_hop_arcs(capsys, tmp_path):
    """交叉的線畫跳線弧；從同一點分岔的線不算交叉。"""
    nodes = [[node("a", 1, 10), node("b", 18, 10)], [node("c", 18, 10), node("d", 35, 10)]]
    crossing = [{"from": "a.bottom", "to": "d.top"}, {"from": "b", "to": "c"}]
    fork = [{"from": "a.bottom", "to": "d.top"}, {"from": "a.bottom", "to": "c.top"}]
    hop = DESIGN.graph.edge.hop
    for edges, hops in ((crossing, True), (fork, False)):
        svg = tmp_path / "graph.svg"
        assert run_draw(capsys, write_spec(tmp_path / "x.yml", graph_spec(nodes, edges)), "--check", "--svg", svg)[0] == 0
        assert (f"A{hop},{hop} 0 0" in svg.read_text(encoding="utf-8")) is hops
        ET.parse(svg)


def test_overflow_reports_room_at_the_widest_canvas(capsys, tmp_path):
    """放到最寬還溢出時，訊息裡的可用寬度是最寬畫布的，不是起始寬度的。"""
    body = graph_spec([[node("a", 1, 4, text=["這個節點的標題故意寫得非常非常非常非常非常長，畫布放到最寬也放不下"])]])
    rc, (record,), _ = run_draw(capsys, write_spec(tmp_path / "o.yml", body), "--check", "--json")
    assert rc == 1 and {i["rule"] for i in record["issues"]} == {"overflow"} and record["size"][0] == 3000
