"""`bullet_chart`：目標達成圖；每列一條實際值的粗條，疊在分級底帶上，再用一根豎線標目標。

一眼讀出「實際值有沒有過目標、落在哪一級」，比一組儀表板指針緊湊。位置全由 `actual`、`target`、`ranges` 換算：
`ranges` 是由低到高的各級上界（最多三級，底帶越高越淡），每列可有自己的刻度，整張圖共用同一條數值軸。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..draw import rect, seg
from ..outline import md_parts, md_table
from ..schema import NUM
from ..spec import SpecError
from ..theme import Theme
from ._base import TXT, Context, check_unique
from ._plot import (
    GAP_X,
    Plot,
    box_of,
    chart_block,
    check_axis_args,
    check_numbers,
    color_of,
    floor_of,
    frame,
    head_of,
    mix,
    need_height,
    put_side,
    resolve_axis,
    row_text,
    text_w,
    ticks_h,
    value_text,
    x_axis,
    x_axis_title,
)

_MIN_ROW_H = 0.4
_MAX_ROW_H = 0.78
_MAX_RANGES = 3
_BAND_FRAC = 0.74  # 底帶占列高的比例
_BAR_FRAC = 0.30  # 實際值的粗條占列高的比例
_TARGET_FRAC = 0.58  # 目標豎線占列高的比例
_TARGET_PT = 3.0


def _check(where: str, kw: Mapping[str, Any]) -> None:
    items = kw["items"]
    check_unique(f"{where}：列的名稱", [it["label"] for it in items])
    for it in items:
        name = f"{where} 的「{it['label']}」"
        check_numbers(name, "actual", [it["actual"]])
        if it.get("target") is not None:
            check_numbers(name, "target", [it["target"]])
        ranges = it.get("ranges") or []
        if len(ranges) > _MAX_RANGES:
            raise SpecError(f"{name}：ranges 最多 {_MAX_RANGES} 級（{len(ranges)} 級）")
        check_numbers(name, "ranges", ranges)
        if list(ranges) != sorted(set(ranges)):
            raise SpecError(f"{name}：ranges 須由低到高、不重複：{ranges}")
    check_axis_args(where, kw)
    lo, hi, _ = _range(kw)
    for it in items:
        for key in ("actual", "target"):
            v = it.get(key)
            if v is not None and not lo <= float(v) <= hi:
                raise SpecError(f"{where}：「{it['label']}」的 {key} {v} 超出軸的範圍 {lo:g}–{hi:g}；調 vmin、vmax")


def _range(kw: Mapping[str, Any]) -> tuple[float, float, float]:
    values = [0.0]
    for it in kw["items"]:
        values += [float(v) for v in (it["actual"], it.get("target"), *(it.get("ranges") or ())) if v is not None]
    return resolve_axis(values, kw.get("vmin"), kw.get("vmax"))


def _text(it: Mapping[str, Any], fmt: str) -> str:
    tail = f"／目標 {value_text(float(it['target']), fmt)}" if it.get("target") is not None else ""
    return value_text(float(it["actual"]), fmt) + tail


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    items: Sequence[dict[str, Any]],
    x_title: str | None = None,
    fmt: str = "General",
    vmin: float | None = None,
    vmax: float | None = None,
    side: Sequence[dict[str, Any]] | None = None,
) -> float:
    """目標達成圖：左欄列名、中間底帶加實際值粗條加目標豎線、右欄「實際／目標」數字。"""
    lo, hi, step = _range({"items": items, "vmin": vmin, "vmax": vmax})
    box_h, area_w, side_w = box_of(t, height, ctx, side)
    label_fs, value_fs = t.size("stat", "label"), t.size("stat", "value")
    name_w = max(text_w(t, str(it["label"]), label_fs, bold=True) for it in items)
    num_w = max(text_w(t, _text(it, fmt), value_fs, bold=True) for it in items)
    plot_h = box_h - ticks_h(t, x_title)
    need_height("目標達成圖", plot_h, _MIN_ROW_H * len(items))
    row_h = min(plot_h / len(items), _MAX_ROW_H)
    plot = Plot(t.layout.left + name_w + GAP_X, y, area_w - name_w - num_w - 2 * GAP_X, row_h * len(items))
    frame(t, slide, plot, "目標達成圖：" + "；".join(f"{it['label']} {_text(it, fmt)}" for it in items))
    for k, it in enumerate(items):
        cy = plot.y + (k + 0.5) * row_h
        kind = it.get("kind") or "blue"
        ranges = [float(v) for v in it.get("ranges") or ()]
        band_h = row_h * _BAND_FRAC
        # 由高到低畫，低級的底帶蓋在高級上面：最低級最深
        for i in reversed(range(len(ranges))):
            shade = mix(t.rule, t.gray_fill, i / max(1, len(ranges) - 1)) if len(ranges) > 1 else t.rule
            right = plot.px(ranges[i], lo, hi)
            rect(t, slide, plot.x, cy - band_h / 2, right - plot.x, band_h, fill=shade)
        bar_h, bar_w = row_h * _BAR_FRAC, max(0.02, plot.px(float(it["actual"]), lo, hi) - plot.x)
        rect(t, slide, plot.x, cy - bar_h / 2, bar_w, bar_h, fill=color_of(t, kind))
        if it.get("target") is not None:
            tx, th = plot.px(float(it["target"]), lo, hi), row_h * _TARGET_FRAC
            seg(t, slide, tx, cy - th / 2, tx, cy + th / 2, color=t.ink, weight=_TARGET_PT, arrow=False)
        row_text(t, slide, t.layout.left, cy, name_w, str(it["label"]), label_fs, t.ink)
        row_text(t, slide, plot.right + GAP_X, cy, num_w, _text(it, fmt), value_fs, head_of(t, kind))
    x_axis(t, slide, plot, lo, hi, step, fmt)
    x_axis_title(t, slide, plot, x_title, area_w)
    put_side(t, slide, y, box_h, area_w, side_w, side)
    return box_h


def _outline(kw: Mapping[str, Any]) -> str:
    rows = [["項目", "實際", "目標", "分級上界"]] + [
        [
            it["label"],
            str(it["actual"]),
            "" if it.get("target") is None else str(it["target"]),
            "、".join(str(v) for v in it.get("ranges") or ()),
        ]
        for it in kw["items"]
    ]
    return md_parts(md_table(rows), side=kw.get("side"))


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    return floor_of(t, kw, ctx, _MIN_ROW_H * len(kw["items"]) + ticks_h(t, kw.get("x_title")))


BLOCK = chart_block(
    name="bullet_chart",
    fields={
        "req": ("items",),
        "opt": ("x_title", "fmt", "vmin", "vmax", "side"),
        "lists": {
            "items": {"req": ("label", "actual"), "opt": ("target", "ranges", "kind"), "kinds": ("kind",)},
            "side": TXT,
        },
    },
    types={
        "actual": NUM,
        "target": NUM,
        "ranges": {"type": "array", "items": NUM, "maxItems": _MAX_RANGES},
    },
    draw=draw,
    outline=_outline,
    check=_check,
    floor=_floor,
)
