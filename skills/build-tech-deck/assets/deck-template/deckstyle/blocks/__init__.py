"""區塊：規格裡的每個 `{block: 名稱, ...}` 畫成一組形狀。每種區塊一個模組，在模組裡以 `BLOCK = Block(...)` 宣告一次
它的欄位表、繪圖函式、大綱文字，以及需要時的額外驗證、高度估算、卡片欄寬與標籤欄寬（見 `_base.Block`）。

`REGISTRY` 依序收齊所有區塊；驗證（`spec`）、JSON Schema（`schema`）、大綱（`outline`）與版面配置（`engine`）都從它讀，
新增區塊只要加一個模組、登記進 `REGISTRY`，再在預設範本（`templates/default/deck.yml`）加一頁示範。`BLOCKS`、`planned_height`、
`side_need`、`bar_label_need` 是給既有呼叫端的同名入口。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..theme import Theme
from . import (
    arch_graph,
    band_chart,
    banner,
    bench_chart,
    boxplot,
    bullet_chart,
    cards,
    chart,
    columns,
    diagnostic_plot,
    flow,
    flowchart,
    fold_timeline,
    formula,
    heatmap,
    histogram,
    interval_chart,
    kpi,
    layers,
    note,
    panel,
    references,
    scatter,
    shots,
    steps,
    swimlane,
    table,
    timeline_diagram,
)
from ._base import Block, Context, Draw
from .chart import bar_label_need

__all__ = ["BLOCKS", "REGISTRY", "Block", "Context", "bar_label_need", "floor_height", "planned_height", "side_need"]

#: 區塊名稱（內部 snake_case）→ 宣告；順序就是錯誤訊息與 JSON Schema 列出的順序
REGISTRY: dict[str, Block] = {
    m.BLOCK.name: m.BLOCK
    for m in (
        banner,
        cards,
        flow,
        swimlane,
        flowchart,
        arch_graph,
        bench_chart,
        timeline_diagram,
        table,
        steps,
        columns,
        shots,
        layers,
        kpi,
        formula,
        chart,
        scatter,
        interval_chart,
        histogram,
        boxplot,
        band_chart,
        bullet_chart,
        fold_timeline,
        heatmap,
        diagnostic_plot,
        references,
        panel,
        note,
    )
}
#: 區塊名稱 → 繪圖函式
BLOCKS: dict[str, Draw] = {name: b.draw for name, b in REGISTRY.items()}


def planned_height(t: Theme, kind: str, kw: Mapping[str, Any], share: float) -> float:
    """區塊在可用高度 share 下實際會畫多高（Deck 據以分配高度與置中）。"""
    estimate = REGISTRY[kind].height
    return estimate(t, kw, share) if estimate else share


def floor_height(t: Theme, kind: str, kw: Mapping[str, Any], ctx: Context) -> float:
    """區塊最矮能畫到多高（英吋）而不壓疊、不截字（Deck 據以分配高度）；沒有下限的區塊回 0。"""
    floor = REGISTRY[kind].floor
    return floor(t, kw, ctx) if floor else 0.0


def side_need(t: Theme, kind: str, kw: Mapping[str, Any]) -> float:
    """區塊自己的右側卡片欄需要多寬（英吋）；沒有卡片欄、或卡片欄另有算法（大圖、架構圖）的區塊回 0。"""
    need = REGISTRY[kind].side
    return need(t, kw) if need else 0.0
