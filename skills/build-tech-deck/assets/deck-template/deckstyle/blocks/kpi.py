"""`kpi`：大數字列；每項頂端一條語義色粗線，下面是大數字、白話標題與副說明，高度依內容。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..draw import kind_head, kind_line, line, split, text_box
from ..measure import text_line_h
from ..schema import STR, TEXT
from ..spec import as_lines
from ..theme import Theme
from ._base import Block, Context

_TOP = 0.14  # 語義色粗線到大數字（英吋）
_VALUE_EM = 1.3  # 大數字那一行的高（字級的倍數）
_VALUE_GAP = 0.10  # 大數字到標題
_LABEL_H = 0.40  # 標題一行，含與副說明的間距
_SUB_SPACE = 4.0  # 副說明的段距（pt）


def _kpi_value_size(t: Theme, n: int) -> float:
    return t.type.kpi_value * (1.0 if n <= 3 else 0.85 if n == 4 else 0.70)


def _label_y(vsize: float) -> float:
    """標題離上緣線多遠（英吋）。"""
    return _TOP + vsize / 72 * _VALUE_EM + _VALUE_GAP


def kpi_box_h(t: Theme, items: Sequence[dict[str, Any]], air: bool = True) -> float:
    """大數字列依內容取高度：粗線、大數字、標題，加上最多行的副說明；文字畫多高就配多高，不設上限截斷。
    `air` 是副說明下方的留白；頁面擠的時候不留（下限）。"""
    head = _label_y(_kpi_value_size(t, len(items))) + _LABEL_H
    subs = max((len(as_lines(it.get("sub"))) for it in items), default=0)
    sub_h = subs * text_line_h(t, t.size("kpi", "sub")) + max(0, subs - 1) * _SUB_SPACE / 72
    return head + sub_h + (t.box.air / 2 if subs and air else 0.0)


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    items: Sequence[dict[str, Any]],
) -> float:
    """大數字列：每項頂端一條語義色粗線，下面是大數字、白話標題與一行副說明。

    items：`{"value": 大數字, "label": 標題, "sub": 副說明（選填）, "kind": 語義色（選填，預設墨色）}`。
    項數越多數字越小（4 項縮到 85%、5 項以上縮到 70%），讓一列放得下。
    """
    n = len(items)
    box_h = min(height, kpi_box_h(t, items))
    vsize = _kpi_value_size(t, n)
    for (x, cw), it in zip(split(t.layout.left, t.layout.width, n, t.gaps.kpi), items, strict=True):
        kind = it.get("kind")
        line(t, slide, x, y, cw, color=kind_line(t, kind), weight=t.design.geometry.accent_pt)
        text_box(
            t,
            slide,
            x,
            y + _TOP,
            cw,
            vsize / 72 * _VALUE_EM,
            it["value"],
            size=vsize,
            color=kind_head(t, kind),
            bold=True,
            line_spacing=1.0,
        )
        ty = y + _label_y(vsize)
        text_box(t, slide, x, ty, cw, 0.36, it["label"], size=t.size("kpi", "label"), color=t.ink, bold=True)
        if it.get("sub"):
            text_box(
                t,
                slide,
                x,
                ty + _LABEL_H,
                cw,
                max(0.3, box_h - (ty - y) - _LABEL_H),
                as_lines(it["sub"]),
                size=t.size("kpi", "sub"),
                color=t.gray,
                space=_SUB_SPACE,
            )
    return box_h


def _outline(kw: Mapping[str, Any]) -> str:
    return "\n".join(
        f"- **{it['value']}**　{it['label']}" + (f"：{'；'.join(as_lines(it.get('sub')))}" if it.get("sub") else "")
        for it in kw["items"]
    )


BLOCK = Block(
    data=True,
    name="kpi",
    fields={
        "req": ("items",),
        "lists": {"items": {"req": ("value", "label"), "opt": ("kind", "sub"), "kinds": ("kind",)}},
    },
    types={"value": STR, "label": STR, "sub": TEXT},
    draw=draw,
    outline=_outline,
    height=lambda t, kw, share: min(share, kpi_box_h(t, kw["items"])),
    floor=lambda t, kw, ctx: kpi_box_h(t, kw["items"], air=False),
)
