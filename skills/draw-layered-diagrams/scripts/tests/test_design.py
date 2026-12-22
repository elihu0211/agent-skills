"""設計參數：每個值都有程式在用，而且同一份規格畫出來的內容不變。"""

from __future__ import annotations

import brand
import export
import layered
import pytest
import specs
from conftest import SCRIPTS
from design import DESIGN
from graph import pipeline
from graph import spec as graph_spec

LAYERED = """\
title: 層帶
subtitle: （副標）
footer: 結論
label: 欄
columns: [{title: 甲, note: 附註}, {title: 乙, color: green}]
bands:
  - {color: blue, name: 一層, en: One, note: 說明, cells: [[[標題, 重點, 補充], [標題, 重點]], [單行]], bridge: {text: 往下, arrow: both}}
  - {color: rose, name: 二層, en: Two, dashed: true, cells: [[單行], [單行]], bridge: 說明框}
  - {color: gray, name: 三層, cells: [[單行], [單行]]}
"""

GRAPH = """\
title: 節點圖
labels: top
rails:
  - {id: rail, side: left, bands: [1, 2], title_lines: 2, text: [側欄, 第二行標題, 說明]}
bands:
  - id: top
    color: blue
    name: 上層
    en: Top
    rows:
      - - {id: a, at: [2, 12], text: [標題, 說明, 說明, 說明], strong: true, divider: 1, accent: true}
        - {id: b, at: [18, 10], text: [標題, 說明], dashed: true, align: left}
        - {id: c, at: [34, 12], callout: true, text: [旁註, 第二行], accent: 2, accent_color: rose}
    groups: [{id: g, title: 群組, wraps: [b], dashed: true}]
  - color: teal
    rows:
      - - {id: p, at: [1, 18], text: [條列], bullets: [[重點, 說明, orange], [重點]]}
        - {id: down, at: [21, 4], block: down, color: orange}
        - {id: d, at: [30, 14], text: [標題], fill: tint}
edges:
  - {from: a, to: b, label: 送出}
  - {from: a.bottom, to: d.top, style: dashed, color: purple, label: [兩行, 標籤]}
  - {from: d.right, to: c.bottom, weight: thick, arrow: both}
  - {from: rail.right, to: top.left, arrow: none}
  - {from: p.bottom, to: d.bottom, label: 回饋}
"""


def leaves(value, path=()):
    if hasattr(value, "_fields"):
        for name in value._fields:
            yield from leaves(getattr(value, name), (*path, name))
    elif isinstance(value, tuple) and value and hasattr(value[0], "_fields"):
        for item in value:
            yield from leaves(item, path)
    else:
        yield path


def test_every_parameter_is_used():
    """design.yml 裡沒有程式不讀的值：改了卻沒有作用的參數會誤導人。"""
    source = "\n".join(p.read_text(encoding="utf-8") for p in SCRIPTS.rglob("*.py") if "tests" not in p.parts)
    # 箭頭與線寬依規格的 weight 取值，鍵名不會出現在程式裡
    unused = {".".join(path) for path in leaves(DESIGN) if f".{path[-1]}" not in source}
    assert not unused - {"graph.edge.weight.normal.stroke", "graph.edge.weight.thick.stroke"}


@pytest.mark.parametrize(("mode", "text", "digest"), [
    (layered, LAYERED, "b34c636f11fcb60ca4bc3a422efb59611eff3ab4eb6915a3daf9a2f32b13d150"),
    (pipeline, GRAPH, "43cfa8ad4dbfd29812f509b2ad9a34d91ded5e6e8ca5a41ee7eb6b519e4bb778"),
], ids=["layered", "graph"])
def test_redrawing_the_same_spec_gives_the_same_picture(mode, text, digest):
    """指紋變了代表消費端已提交的 PNG 全部過期：是有意改變畫面才更新這裡的值，並在發布說明寫明要重畫。"""
    model, issues = (graph_spec if mode is pipeline else mode).validate(specs.load(text))
    assert not issues
    svg, issues, _ = mode.render(model, brand.load(brand.FALLBACK, fallback=True))
    assert not issues
    assert export.fingerprint(svg) == digest
