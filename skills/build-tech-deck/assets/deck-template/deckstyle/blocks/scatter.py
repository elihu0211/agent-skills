"""`scatter`：散佈圖；寫 `split` 就畫十字分成四象限，成為 2×2 矩陣。

每個點的位置都由規格裡的數值算出（`x`、`y`），不手擺：2×2 矩陣的座標軸因此必須是量得到的兩個維度，
每個項目落在哪一格都經得起追問。軸只標起訖值與軸名，點旁直接寫名稱，不用圖例。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from ..draw import alt_text, badge, card_stack, kind_line, line, rect, seg, text_box
from ..measure import text_em
from ..outline import md_table, md_titled
from ..schema import NUM, STR, STRS
from ..spec import SpecError
from ..theme import Theme
from ._base import TXT, Block, Context, side_col, side_floor, side_width
from .chart import _value_text

_DOT = 0.16  # 點的直徑（英吋）
_GAP = 0.08  # 點與名稱之間
_TITLE_H = 0.30  # 縱軸名稱列（在繪圖區上方，橫寫）
_TICK_H = 0.26  # 橫軸起訖值列
_AXIS_H = 0.30  # 橫軸名稱列
_PAD = 0.10


def nice_max(v: float) -> float:
    """不小於 v 的「好讀」上限：1、2、2.5、5 乘 10 的次方。"""
    if v <= 0:
        return 1.0
    mag = 10 ** math.floor(math.log10(v))
    return next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= v)


def _range(axis: Mapping[str, Any], values: Sequence[float]) -> tuple[float, float]:
    if "range" in axis:
        lo, hi = (float(v) for v in axis["range"])
        return lo, hi
    return 0.0, nice_max(max(values) * 1.1)


def _check(where: str, kw: Mapping[str, Any]) -> None:
    items = kw["items"]
    if len(items) < 2:
        raise SpecError(f"{where}：items 至少兩個點；只有一個數字用 kpi")
    for key in ("x_axis", "y_axis"):
        axis = kw[key]
        if not isinstance(axis, Mapping) or not isinstance(axis.get("title"), str) or set(axis) - {"title", "range"}:
            raise SpecError(
                f"{where}：{key.replace('_', '-')} 須寫成 {{title: 軸名（含單位）, range: [下限, 上限]（選填）}}"
            )
    if kw["x_axis"]["title"] == kw["y_axis"]["title"]:
        raise SpecError(f"{where}：兩軸的名稱相同；橫軸與縱軸須是兩個不同、可分別量測的維度")
    labels = [str(it["label"]) for it in items]
    if dup := sorted({x for x in labels if labels.count(x) > 1}):
        raise SpecError(f"{where}：點的名稱重複：{'、'.join(dup)}")
    for key in ("x", "y"):
        axis = kw[f"{key}_axis"]
        values = [it[key] for it in items]
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
            raise SpecError(f"{where}：每個點的 {key} 須為數字（位置由數值算出，不手擺）")
        if "range" in axis:
            rng = axis["range"]
            if len(rng) != 2 or not rng[0] < rng[1]:
                raise SpecError(f"{where}：{key}.range 須為 [下限, 上限] 且下限小於上限：{rng!r}")
        lo, hi = _range(axis, [float(v) for v in values])
        if out := [it["label"] for it in items if not lo <= float(it[key]) <= hi]:
            raise SpecError(f"{where}：{'、'.join(map(str, out))} 的 {key} 超出軸的範圍 {lo:g}–{hi:g}")
    split = kw.get("split")
    if kw.get("quadrants") and not split:
        raise SpecError(f"{where}：quadrants 要搭配 split（兩條分界線的位置）")
    if split is not None:
        if len(split) != 2:
            raise SpecError(f"{where}：split 須為 [橫軸分界, 縱軸分界]：{split!r}")
        for key, at in zip(("x", "y"), split, strict=True):
            lo, hi = _range(kw[f"{key}_axis"], [float(it[key]) for it in items])
            if not lo < float(at) < hi:
                raise SpecError(f"{where}：split 的 {key} 分界 {at} 須在軸的範圍 {lo:g}–{hi:g} 之內")
    if (q := kw.get("quadrants")) is not None and len(q) != 4:
        raise SpecError(f"{where}：quadrants 須為四個，依序是左上、右上、左下、右下")


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    x_axis: Mapping[str, Any],
    y_axis: Mapping[str, Any],
    items: Sequence[dict[str, Any]],
    split: Sequence[float] | None = None,
    quadrants: Sequence[str] | None = None,
    fmt: str = "General",
    side: Sequence[dict[str, Any]] | None = None,
) -> float:
    """散佈圖或 2×2 矩陣：白底繪圖區、起訖值與軸名、點加名稱；`split` 畫虛線十字，`quadrants` 標四格名稱。"""
    x, ya = x_axis, y_axis
    box_h = min(height, t.limits.chart_max_h)
    side_w = side_col(t, side, ctx.side_min)
    area_w = t.layout.width - ((side_w + t.layout.side_gap) if side else 0.0)
    tick = t.size("scatter", "tick")
    xs, ys = [float(it["x"]) for it in items], [float(it["y"]) for it in items]
    (x0, x1), (y0, y1) = _range(x, xs), _range(ya, ys)
    ticks_w = max(text_em(_value_text(v, fmt)) for v in (y0, y1)) * tick / 72 / t.lint.safety + _PAD  # 照 lint 估寬
    px, py = t.layout.left + ticks_w, y + _TITLE_H
    pw, ph = area_w - ticks_w, box_h - _TITLE_H - _TICK_H - _AXIS_H
    if ph <= 0.5:
        raise SpecError(f"高度不夠畫散佈圖（繪圖區只剩 {ph:.2f} in）；減少同頁區塊或拆頁")

    def at(vx: float, vy: float) -> tuple[float, float]:
        return px + pw * (vx - x0) / (x1 - x0), py + ph * (1 - (vy - y0) / (y1 - y0))

    frame = rect(t, slide, px, py, pw, ph, fill=t.white, line_color=t.rule, weight=t.line_hair)
    desc = "；".join(f"{it['label']}（{it['x']}, {it['y']}）" for it in items)
    kind = "2×2 矩陣" if split else "散佈圖"
    alt_text(frame, f"{kind}：橫軸 {x['title']}（{x0:g}–{x1:g}），縱軸 {ya['title']}（{y0:g}–{y1:g}）；{desc}")
    axis_fs, label_fs = t.size("scatter", "axis"), t.size("scatter", "label")
    text_box(t, slide, t.layout.left, y, area_w, _TITLE_H - 0.04, ya["title"], size=axis_fs, color=t.ink, bold=True)
    for v, ty in ((y1, py), (y0, py + ph - tick / 72 * t.type.line_em)):
        text_box(
            t,
            slide,
            t.layout.left,
            ty,
            ticks_w - _PAD / 2,
            0.24,
            _value_text(v, fmt),
            size=tick,
            color=t.gray,
            align=PP_ALIGN.RIGHT,
        )
    for v, align, tx in ((x0, PP_ALIGN.LEFT, px), (x1, PP_ALIGN.RIGHT, px + pw - 1.2)):
        text_box(t, slide, tx, py + ph + 0.04, 1.2, _TICK_H, _value_text(v, fmt), size=tick, color=t.gray, align=align)
    text_box(
        t,
        slide,
        px,
        py + ph + _TICK_H,
        pw,
        _AXIS_H,
        x["title"],
        size=axis_fs,
        color=t.ink,
        bold=True,
        align=PP_ALIGN.CENTER,
    )

    if split:
        sx, sy = at(float(split[0]), float(split[1]))
        seg(t, slide, sx, py, sx, py + ph, color=t.muted, weight=t.line_hair, dash=True, arrow=False)
        seg(t, slide, px, sy, px + pw, sy, color=t.muted, weight=t.line_hair, dash=True, arrow=False)
        qfs = t.size("scatter", "quadrant")
        qh = qfs / 72 * t.type.line_em + 0.02
        for name, (qx, qy, qw, align) in zip(
            quadrants or (),
            (
                (px + _PAD, py + _PAD, sx - px - 2 * _PAD, PP_ALIGN.LEFT),
                (sx + _PAD, py + _PAD, px + pw - sx - 2 * _PAD, PP_ALIGN.RIGHT),
                (px + _PAD, py + ph - _PAD - qh, sx - px - 2 * _PAD, PP_ALIGN.LEFT),
                (sx + _PAD, py + ph - _PAD - qh, px + pw - sx - 2 * _PAD, PP_ALIGN.RIGHT),
            ),
            strict=False,
        ):
            text_box(t, slide, qx, qy, qw, qh, name, size=qfs, color=t.gray, bold=True, align=align)
    else:
        line(t, slide, px, py + ph, pw)  # 沒有十字時，零軸以外不加格線

    label_h = label_fs / 72 * t.type.line_em + 0.04
    for it in items:
        cx, cy = at(float(it["x"]), float(it["y"]))
        kind = it.get("kind") or "blue"
        color = t.muted if kind == "gray" else kind_line(t, kind)  # gray 是淡化的點：讓上色的點成為焦點
        badge(t, slide, cx, cy, "", d=_DOT, fs=label_fs, fill=color, line_color=t.white)
        width = text_em(str(it["label"])) * label_fs / 72 * (1 + t.lint.bold_extra) / t.lint.safety + 0.02
        left_side = cx + _DOT / 2 + _GAP + width > px + pw  # 靠右緣的點，名稱改寫在左邊
        lx = cx - _DOT / 2 - _GAP - width if left_side else cx + _DOT / 2 + _GAP
        align = PP_ALIGN.RIGHT if left_side else PP_ALIGN.LEFT
        text_box(
            t,
            slide,
            lx,
            cy - label_h / 2,
            width,
            label_h,
            it["label"],
            size=label_fs,
            color=t.ink,
            bold=True,
            align=align,
            anchor=MSO_ANCHOR.MIDDLE,
        )
    if side:
        card_stack(t, slide, t.layout.left + area_w + t.layout.side_gap, y, side_w, box_h, side, bullet=False)
    return box_h


def _outline(kw: Mapping[str, Any]) -> str:
    rows = [["項目", kw["x_axis"]["title"], kw["y_axis"]["title"]]] + [
        [it["label"], str(it["x"]), str(it["y"])] for it in kw["items"]
    ]
    out = [md_table(rows)]
    if kw.get("split"):
        quad = "、".join(kw.get("quadrants") or ())
        xt, yt = kw["x_axis"]["title"], kw["y_axis"]["title"]
        out.append(f"分界：{xt} = {kw['split'][0]}，{yt} = {kw['split'][1]}" + (f"（{quad}）" if quad else ""))
    if kw.get("side"):
        out.append(md_titled(kw["side"]))
    return "\n\n".join(out)


#: 軸：名稱（含單位）與選填的範圍；省略範圍時從 0 到不小於最大值 1.1 倍的好讀上限
_AXIS = {
    "type": "object",
    "properties": {"title": STR, "range": {"type": "array", "items": NUM, "minItems": 2, "maxItems": 2}},
    "required": ["title"],
    "additionalProperties": False,
}


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    """卡片欄疊起來的高度與繪圖區至少 `chart-min-plot-h` 的圖高取大者。"""
    own = _TITLE_H + t.limits.chart_min_plot_h + _TICK_H + _AXIS_H
    if own > ctx.avail + 1e-6:
        raise SpecError(f"散佈圖要讀得清楚至少 {own:.2f} 吋，整頁只有 {ctx.avail:.2f} 吋：減少同頁區塊或拆頁")
    return max(side_floor(t, kw.get("side"), side_col(t, kw.get("side"), ctx.side_min), avail=ctx.avail), own)


BLOCK = Block(
    name="scatter",
    fields={
        "req": ("x_axis", "y_axis", "items"),
        "opt": ("split", "quadrants", "fmt", "side"),
        "lists": {"items": {"req": ("label", "x", "y"), "opt": ("kind",), "kinds": ("kind",)}, "side": TXT},
    },
    types={
        "x_axis": _AXIS,
        "y_axis": _AXIS,
        "label": STR,
        "fmt": STR,
        "quadrants": {**STRS, "minItems": 4, "maxItems": 4},
        "split": {"type": "array", "items": NUM, "minItems": 2, "maxItems": 2},
    },
    draw=draw,
    outline=_outline,
    check=_check,
    height=lambda t, kw, share: min(share, t.limits.chart_max_h),
    side=lambda t, kw: side_width(t, kw["side"]) if kw.get("side") else 0.0,
    floor=_floor,
    data=True,
    exhibit=True,
)
