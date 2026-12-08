"""`bench-chart`：量化實測的橫向長條圖（左）加結構化論證面板（右）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR

from ..draw import card_stack, kind_head, rect, split, text_box
from ..outline import md_table, md_titled
from ..schema import NUM, STR
from ..theme import Theme
from ._base import TXT, Block, Context


def _bar_color(t: Theme, kind: str) -> Any:
    """長條色：語義 kind 取線色，dark 用墨色，其餘（含 gray）用次要灰。"""
    if kind in t.tones:
        return t.tones[kind].line
    return t.ink if kind == "dark" else t.muted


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
    """量化實測橫向長條圖（左）＋ 結構化論證面板（右）。"""
    left_w = 6.65
    gap = 0.30
    right_w = t.layout.width - left_w - gap
    rx = t.layout.left + left_w + gap

    for (gy, gh), grp in zip(split(y, height, len(groups), 0.18), groups, strict=True):
        # 繪製圖表外框容器
        rect(t, slide, t.layout.left, gy, left_w, gh, fill=t.white, line_color=t.rule)

        # 標題與出處副標
        text_box(
            t,
            slide,
            t.layout.left + 0.14,
            gy + 0.08,
            left_w - 0.28,
            0.28,
            grp["title"],
            size=t.size("bench-chart", "title"),
            color=t.ink,
            bold=True,
        )
        bars = grp["bars"]
        nb = len(bars)
        avail_h = gh - 0.42
        bh = min(0.30, (avail_h - 0.08 * (nb - 1)) / nb)
        bar_gap = (avail_h - bh * nb) / max(1, nb)

        lab_w = 1.50
        track_w = 2.25
        val_w = left_w - 0.28 - lab_w - track_w - 0.12

        for bi, b in enumerate(bars):
            by = gy + 0.38 + bi * (bh + bar_gap)
            # 左側項目名
            text_box(
                t,
                slide,
                t.layout.left + 0.14,
                by,
                lab_w,
                bh,
                b["label"],
                size=t.size("bench-chart", "label"),
                color=t.gray,
                bold=True,
                anchor=MSO_ANCHOR.MIDDLE,
            )
            # 軌道底條與比例實心長條
            tx = t.layout.left + 0.14 + lab_w
            rect(t, slide, tx, by + 0.02, track_w, bh - 0.04, fill=t.gray_fill)
            ratio = max(0.05, min(1.0, float(b["ratio"])))
            b_kind = b.get("kind", "gray")
            rect(t, slide, tx, by + 0.02, track_w * ratio, bh - 0.04, fill=_bar_color(t, b_kind))

            # 右側數值與改善幅度標籤
            text_box(
                t,
                slide,
                tx + track_w + 0.12,
                by,
                val_w,
                bh,
                b["value"],
                size=t.size("bench-chart", "label"),
                color=kind_head(t, b_kind),
                bold=True,
                anchor=MSO_ANCHOR.MIDDLE,
            )

    # 右側結構化論證面板
    card_stack(t, slide, rx, y, right_w, height, thesis, bullet=True)

    return height


def _outline(kw: Mapping[str, Any]) -> str:
    out = [md_table([[g["title"], "數值"], *([b["label"], b["value"]] for b in g["bars"])]) for g in kw["groups"]]
    out.append(md_titled(kw["thesis"]))
    return "\n\n".join(out)


BLOCK = Block(
    data=True,
    name="bench_chart",
    fields={
        "req": ("groups", "thesis"),
        "lists": {
            "groups": {
                "req": ("title", "bars"),
                "lists": {"bars": {"req": ("label", "ratio", "value"), "opt": ("kind",), "kinds": ("kind",)}},
            },
            "thesis": TXT,
        },
    },
    types={"label": STR, "ratio": NUM, "value": STR},
    draw=draw,
    outline=_outline,
    exhibit=True,
)
