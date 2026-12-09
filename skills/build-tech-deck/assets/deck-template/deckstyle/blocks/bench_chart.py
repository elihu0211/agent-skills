"""`bench-chart`：幾組實測的原生橫條圖疊在左側，右側是論證卡片欄。

每組是一張 PowerPoint 原生橫條圖（資料在 PowerPoint 裡可編輯），欄位沿用 `chart`：`categories`、`values`、`fmt`、
`kind`、`highlight`。長條長度由數值算出；各組的類別標籤欄取最寬者，長條起點上下對齊。單位與「越低越好」寫在組標題。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from ..draw import card_stack, split
from ..outline import md_table, md_titled
from ..schema import NUM, STR, STRS
from ..spec import SpecError
from ..theme import Theme
from ._base import TXT, Block, Context, side_col, side_floor, side_width
from .chart import _value_text, bar_label_need, plot

_GROUP_GAP = 0.18  # 組與組之間（英吋）


def _check(where: str, kw: Mapping[str, Any]) -> None:
    for g in kw["groups"]:
        cats, values = g["categories"], g["values"]
        name = f"{where}的「{g['title']}」"
        if len(values) != len(cats):
            raise SpecError(f"{name}：values 有 {len(values)} 個，categories 有 {len(cats)} 個，須一樣多")
        if bad := [v for v in values if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0]:
            raise SpecError(
                f"{name}：values 須為 ≥ 0 的數字（長條長度由它算出），拿到 {bad!r}；單位寫在 title，格式寫 fmt"
            )
        if unknown := [c for c in g.get("highlight") or () if c not in cats]:
            raise SpecError(f"{name}：highlight 有不在 categories 的類別：{'、'.join(map(str, unknown))}")


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    groups: Sequence[dict[str, Any]],
    thesis: Sequence[dict[str, Any]],
) -> float:
    """各組實測疊成原生橫條圖（左）＋ 論證卡片欄（右）。"""
    side_w = side_col(t, thesis, ctx.side_min, bullet=True)
    area_w = t.layout.width - side_w - t.layout.side_gap
    shared = replace(ctx, label_min=max(ctx.label_min, _label_need(t, groups)))
    for (gy, gh), g in zip(split(y, height, len(groups), _GROUP_GAP), groups, strict=True):
        plot(
            t,
            slide,
            t.layout.left,
            gy,
            area_w,
            gh,
            shared,
            categories=g["categories"],
            series=[{"name": g["title"], "values": g["values"], "kind": g.get("kind")}],
            type="bar",
            title=g["title"],
            fmt=g.get("fmt", "General"),
            legend=False,
            vmin=0,
            highlight=g.get("highlight"),
        )
    card_stack(t, slide, t.layout.left + area_w + t.layout.side_gap, y, side_w, height, thesis, bullet=True)
    return height


def _label_need(t: Theme, groups: Sequence[Mapping[str, Any]]) -> float:
    """各組類別標籤欄取最寬者：長條起點上下對齊。"""
    return max(bar_label_need(g["categories"], t.size("chart", "text")) for g in groups)


def _outline(kw: Mapping[str, Any]) -> str:
    out = []
    for g in kw["groups"]:
        fmt = g.get("fmt", "General")
        rows = [[c, _value_text(float(v), fmt)] for c, v in zip(g["categories"], g["values"], strict=True)]
        out.append(md_table([[g["title"], "數值"], *rows]))
    out.append(md_titled(kw["thesis"]))
    return "\n\n".join(out)


BLOCK = Block(
    name="bench_chart",
    fields={
        "req": ("groups", "thesis"),
        "lists": {
            "groups": {
                "req": ("title", "categories", "values"),
                "opt": ("fmt", "kind", "highlight"),
                "kinds": ("kind",),
            },
            "thesis": TXT,
        },
    },
    types={
        "fmt": STR,
        **dict.fromkeys(("categories", "highlight"), STRS),
        "values": {"type": "array", "items": NUM},
    },
    draw=draw,
    outline=_outline,
    check=_check,
    side=lambda t, kw: side_width(t, kw["thesis"], bullet=True),
    floor=lambda t, kw, ctx: side_floor(
        t, kw["thesis"], side_col(t, kw["thesis"], ctx.side_min, bullet=True), bullet=True, avail=ctx.avail
    ),
    label=lambda t, kw: _label_need(t, kw["groups"]),
    data=True,
    exhibit=True,
)
