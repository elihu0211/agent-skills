"""設計參數：讀 ../assets/design.yml，巢狀對照表轉成屬性取值的唯讀物件（DESIGN.graph.edge.corner）。

鍵是行數（1、2、3）的對照表維持用 [] 取值；清單轉成 tuple。數字原樣保留：2 和 2.0 印進 SVG 不同，會改變 PNG 的指紋。
"""

from __future__ import annotations

from collections import namedtuple
from pathlib import Path
from types import MappingProxyType

import specs

SOURCE = Path(__file__).resolve().parent.parent / "assets" / "design.yml"


def _freeze(value):
    if isinstance(value, list):
        return tuple(_freeze(v) for v in value)
    if not isinstance(value, dict):
        return value
    if all(isinstance(key, str) for key in value):
        return namedtuple("Params", value)(**{key: _freeze(v) for key, v in value.items()})
    return MappingProxyType({key: _freeze(v) for key, v in value.items()})


DESIGN = _freeze(specs.load(SOURCE.read_text(encoding="utf-8")))
