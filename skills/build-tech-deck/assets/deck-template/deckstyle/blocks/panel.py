"""`panel`：並排的分組面板；每個面板是細線外框、語義色上緣線與標題，裡面疊放一組論證註記（標題加說明）。

用在「左邊一組、右邊一組」各自帶標題的對照（如兩種做法各列三點）。`weight` 決定各面板的相對寬度，預設等寬；
外框只有 hairline、方角（`geometry.radius-pt`），不加底色與陰影。面板的高度依字最多的那一個面板取，最高到 `limits.card-max-h`；
面板內的註記排法與右側論證欄相同（`draw.card_stack`）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..draw import card_stack, kind_line, line, rect, stack_need, text_box
from ..measure import require_fit
from ..outline import md_titled
from ..schema import BOOL, NUM
from ..spec import SpecError
from ..theme import Theme
from ._base import TXT, Block, Context

_HEAD_GAP = 0.12  # 標題到第一則註記
_AIR = 0.40  # 內容高度之外最多再多給的高度：註記之間鬆一點，不拉成大方塊


def _head_h(t: Theme) -> float:
    return t.size("panel", "title") / 72 * t.type.line_em + 0.16


def _widths(t: Theme, panels: Sequence[Mapping[str, Any]]) -> list[tuple[float, float]]:
    """各面板的（x, 寬）：依 `weight` 比例分配內容寬扣掉面板間距。"""
    weights = [float(p.get("weight", 1)) for p in panels]
    total = t.layout.width - t.gaps.panels * (len(panels) - 1)
    out, x = [], t.layout.left
    for wt in weights:
        w = total * wt / sum(weights)
        out.append((x, w))
        x += w + t.gaps.panels
    return out


def _check(where: str, kw: Mapping[str, Any]) -> None:
    for p in kw["panels"]:
        wt = p.get("weight", 1)
        if isinstance(wt, bool) or not isinstance(wt, (int, float)) or wt <= 0:
            raise SpecError(f"{where}：「{p['title']}」的 weight 須為正數：{wt!r}")


def _body_h(t: Theme, kw: Mapping[str, Any]) -> float:
    """最高的那個面板需要的總高：標題列、與第一則的距離、註記疊起來的高度與下緣內距。"""
    bullet = kw.get("bullet", False)
    return max(
        _head_h(t) + _HEAD_GAP + stack_need(t, w - 2 * t.box.panel_pad, p["items"], bullet) + t.box.panel_pad
        for (_x, w), p in zip(_widths(t, kw["panels"]), kw["panels"], strict=True)
    )


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    panels: Sequence[dict[str, Any]],
    bullet: bool = False,
) -> float:
    need = _body_h(t, {"panels": panels, "bullet": bullet})
    if height < need - 1e-6:
        raise SpecError(
            f"面板疊起來至少要 {need:.2f} 吋，這裡只有 {height:.2f} 吋：縮短註記文字、拿掉一則，或減少同頁其他區塊"
        )
    h = min(height, need + _AIR)
    head = _head_h(t)
    for (x, w), p in zip(_widths(t, panels), panels, strict=True):
        size = t.size("panel", "title")
        require_fit(p["title"], size * (1 + t.lint.bold_extra), (w - 2 * t.box.panel_pad) * t.lint.safety, "面板標題")
        rect(t, slide, x, y, w, h, fill=t.white, line_color=t.rule, weight=t.line_hair)
        line(t, slide, x, y, w, color=kind_line(t, p.get("kind", "gray")), weight=t.design.geometry.accent_pt)
        text_box(
            t,
            slide,
            x + t.box.panel_pad,
            y + 0.08,
            w - 2 * t.box.panel_pad,
            head - 0.08,
            p["title"],
            size=size,
            color=t.ink,
            bold=True,
        )
        top = y + head + _HEAD_GAP
        card_stack(
            t,
            slide,
            x + t.box.panel_pad,
            top,
            w - 2 * t.box.panel_pad,
            y + h - t.box.panel_pad - top,
            p["items"],
            bullet,
        )
    return h


def _height(t: Theme, kw: Mapping[str, Any], share: float) -> float:
    return min(share, _body_h(t, kw) + _AIR)


def _outline(kw: Mapping[str, Any]) -> str:
    return "\n\n".join(f"**{p['title']}**\n\n{md_titled(p['items'])}" for p in kw["panels"])


BLOCK = Block(
    name="panel",
    fields={
        "req": ("panels",),
        "opt": ("bullet",),
        "lists": {
            "panels": {
                "req": ("title", "items"),
                "opt": ("kind", "weight"),
                "kinds": ("kind",),
                "lists": {"items": TXT},
            }
        },
    },
    types={"bullet": BOOL, "weight": NUM},
    draw=draw,
    outline=_outline,
    check=_check,
    height=_height,
    floor=lambda t, kw, ctx: _body_h(t, kw),
)
