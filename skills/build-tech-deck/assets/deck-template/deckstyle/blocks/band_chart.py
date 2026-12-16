"""`band_chart`：折線帶圖；幾條折線（實際、預測）加一條信賴帶或誤差帶，可畫水平參考線。

回答「預測落在多寬的帶子裡、實際有沒有跑出帶外」。每個點的位置由數值換算；折線名稱直接寫在線尾，不用圖例，
線尾靠太近時名稱自動錯開。值可寫 `null`（例如預測段之外的實際值），該處折線斷開。
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence
from typing import Any, cast

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches

from ..draw import badge, rect, seg, text_box
from ..outline import md_table, md_titled
from ..schema import NUM, STR
from ..spec import SEMANTIC, SpecError
from ..theme import Theme
from ._base import TXT, Block, Context, side_width
from ._plot import (
    GAP_X,
    PAD,
    REFS,
    TITLE_H,
    Plot,
    axis_title,
    box_of,
    callout_clear,
    callout_size,
    check_axis_args,
    check_numbers,
    check_refs,
    color_of,
    draw_callout,
    draw_refs,
    floor_of,
    frame,
    head_of,
    height_of,
    line_h,
    need_height,
    place_callout,
    plot_min_h,
    put_side,
    refs_reserve,
    resolve_axis,
    text_w,
    tick_label_w,
    tint_of,
    value_text,
    x_axis_title,
    y_axis,
)

_LINE_PT = 2.5
_DASH_PT = 1.5
_GAP_ARROW_PT = 1.75
_DOT_D = 0.11
_SWATCH = 0.10
_SWATCH_GAP = 0.05
_MAX_DOTS = 16  # 點數在這之內才畫資料點
_MIN_POINTS = 3
_MAX_PLOT_RATIO = 0.58  # 繪圖區最大高寬比，避免窄圖把時間序列拉成尖刺正方形


def _resolve_point(where: str, x: Sequence[Any], point: Any) -> int:
    """把標註的 `point`（0 起算整數索引或 x 軸標籤字串）轉成資料點索引。"""
    if isinstance(point, int) and not isinstance(point, bool):
        if 0 <= point < len(x):
            return point
        raise SpecError(f"{where}：標註的 point 索引 {point} 超出範圍 0–{len(x) - 1}")
    if isinstance(point, str):
        labels = [str(v) for v in x]
        if point in labels:
            return labels.index(point)
        raise SpecError(f"{where}：標註的 point {point!r} 不在 x 裡")
    raise SpecError(f"{where}：標註的 point 須為整數索引或 x 軸標籤字串：{point!r}")


def _check(where: str, kw: Mapping[str, Any]) -> None:
    x, series, band = kw["x"], kw["series"], kw.get("band")
    n = len(x)
    if n < _MIN_POINTS:
        raise SpecError(f"{where}：x 至少 {_MIN_POINTS} 個點（{n} 個）")
    names = [str(s["name"]) for s in series]
    if dup := sorted({v for v in names if names.count(v) > 1}):
        raise SpecError(f"{where}：折線名稱重複：{'、'.join(dup)}")
    for s in series:
        if len(s["values"]) != n:
            raise SpecError(f"{where}：「{s['name']}」有 {len(s['values'])} 個值，x 有 {n} 個；兩者要一樣長")
        check_numbers(f"{where} 的「{s['name']}」", "values", s["values"], allow_none=True)
        if all(v is None for v in s["values"]):
            raise SpecError(f"{where}：「{s['name']}」全是 null，沒有線可畫")
    if band:
        if extra := sorted(set(band) - {"name", "kind", "lo", "hi"}):
            raise SpecError(f"{where}：band 不認得 {'、'.join(extra)}；只有 name、kind、lo、hi")
        if band.get("kind") not in (None, "gray", *SEMANTIC):
            raise SpecError(f"{where}：band 的 kind 須是 gray 或語義色（{'、'.join(SEMANTIC)}）：{band['kind']!r}")
        for key in ("lo", "hi"):
            if len(band[key]) != n:
                raise SpecError(f"{where}：band 的 {key} 有 {len(band[key])} 個值，x 有 {n} 個")
            check_numbers(where, f"band.{key}", band[key], allow_none=True)
        if any((a is None) != (b is None) for a, b in zip(band["lo"], band["hi"], strict=True)):
            raise SpecError(f"{where}：band 的 lo 與 hi 要在同樣的位置為 null")
        if any(a is not None and a > b for a, b in zip(band["lo"], band["hi"], strict=True)):
            raise SpecError(f"{where}：band 每一點都要 lo ≤ hi")
    check_axis_args(where, kw)
    lo, hi, _ = _range(kw)
    check_refs(where, kw.get("refs"), lo, hi)
    series_map = {str(s["name"]): s for s in series}
    for ann in kw.get("annotations") or ():
        idx = _resolve_point(where, x, ann["point"])
        sname = str(ann["series"])
        if sname not in series_map:
            raise SpecError(f"{where}：標註的 series {sname!r} 不在折線名單內（可用：{'、'.join(series_map)}）")
        if series_map[sname]["values"][idx] is None:
            raise SpecError(f"{where}：標註位置 x[{idx}] 在折線「{sname}」上是 null，沒有資料點可標")
        if not [ln for ln in str(ann["label"]).split("\n") if ln.strip()]:
            raise SpecError(f"{where}：標註的 label 不可空白")
        if ann.get("to_series") is not None:
            tname = str(ann["to_series"])
            if tname not in series_map:
                raise SpecError(f"{where}：標註的 to-series {tname!r} 不在折線名單內（可用：{'、'.join(series_map)}）")
            if tname == sname:
                raise SpecError(f"{where}：標註的 to-series 與 series 不能相同（{sname!r}）")
            if series_map[tname]["values"][idx] is None:
                raise SpecError(f"{where}：標註位置 x[{idx}] 在折線「{tname}」上是 null，沒有資料點可標")


def _range(kw: Mapping[str, Any], top: float | None = None) -> tuple[float, float, float]:
    """數值軸 `(下限, 上限, 刻度間距)`；`top` 是引擎為標註框留白時指定的上限。"""
    values = [float(v) for s in kw["series"] for v in s["values"] if v is not None]
    if band := kw.get("band"):
        values += [float(v) for key in ("lo", "hi") for v in band[key] if v is not None]
    values += [float(r["at"]) for r in kw.get("refs") or ()]
    return resolve_axis(values, kw.get("vmin"), kw.get("vmax") if top is None else top)


def _axes(kw: Mapping[str, Any]) -> list[tuple[float, float, float]]:
    """可用的數值軸，由緊到鬆。有標註而規格沒寫 `vmax` 時，上限可以一次加半格、最多到兩倍範圍，替標註框騰出空白。"""
    lo, hi, step = _range(kw)
    if not kw.get("annotations") or kw.get("vmax") is not None:
        return [(lo, hi, step)]
    more = int((hi - lo) / (step / 2))
    return [(lo, hi, step), *(_range(kw, hi + step / 2 * k) for k in range(1, more + 1))]


def _xs(plot: Plot, n: int) -> list[float]:
    return [plot.x + plot.w * (k + 0.5) / n for k in range(n)]


def _targets(
    plot: Plot,
    lo: float,
    hi: float,
    x: Sequence[Any],
    series: Sequence[Mapping[str, Any]],
    annotations: Sequence[Mapping[str, Any]],
) -> list[tuple[float, float, float]]:
    """每個標註指的位置 `(x, y1, y2)`：單點時 y1＝y2，`to-series` 是兩線之間的差距。"""
    xs = _xs(plot, len(x))
    values = {str(s["name"]): s["values"] for s in series}
    out = []
    for ann in annotations:
        idx = _resolve_point("", x, ann["point"])
        y1 = plot.py(float(values[str(ann["series"])][idx]), lo, hi)
        y2 = plot.py(float(values[str(ann["to_series"])][idx]), lo, hi) if ann.get("to_series") else y1
        out.append((xs[idx], y1, y2))
    return out


def _place_callouts(
    t: Theme,
    plot: Plot,
    lo: float,
    hi: float,
    x: Sequence[Any],
    series: Sequence[Mapping[str, Any]],
    band: Mapping[str, Any] | None,
    refs: Sequence[Mapping[str, Any]] | None,
    annotations: Sequence[Mapping[str, Any]],
) -> tuple[list[tuple[float, float, float, float]] | None, bool]:
    """各標註框的 `(bx, by, bw, bh)` 與「是否都不壓資料線」；有框找不到不蓋住標註點的位置時回 `(None, False)`。"""
    xs = _xs(plot, len(x))
    segments = [(plot.x, ry, plot.right, ry) for ry in (plot.py(float(r["at"]), lo, hi) for r in refs or ())]
    for s in series:
        pts = [None if v is None else (xs[k], plot.py(float(v), lo, hi)) for k, v in enumerate(s["values"])]
        segments += [(*a, *b) for a, b in itertools.pairwise(pts) if a and b]
    band_spans = []
    if band:
        band_spans = [
            (xs[k], plot.py(float(band["hi"][k]), lo, hi), plot.py(float(band["lo"][k]), lo, hi))
            for k in range(len(x))
            if band["lo"][k] is not None
        ]
    targets = _targets(plot, lo, hi, x, series, annotations)
    segments += [(gx, y1, gx, y2) for gx, y1, y2 in targets if abs(y1 - y2) > 1e-6]
    boxes: list[tuple[float, float, float, float]] = []
    occupied: list[tuple[float, float, float, float]] = []
    clear = True
    for ann, (gx, y1, y2) in zip(annotations, targets, strict=True):
        bw, bh = callout_size(t, _lines(ann))
        pos = place_callout(
            plot, bw, bh, (gx, (y1 + y2) / 2), segments=segments, band_spans=band_spans, occupied=occupied
        )
        if pos is None:
            return None, False
        box = (pos[0], pos[1], pos[0] + bw, pos[1] + bh)
        clear = clear and callout_clear(box, segments, occupied)
        occupied.append(box)
        boxes.append((*pos, bw, bh))
    return boxes, clear


def _lines(ann: Mapping[str, Any]) -> list[str]:
    return [ln for ln in str(ann["label"]).split("\n") if ln.strip()]


def _spread(ys: list[float], gap: float, lo: float, hi: float) -> list[float]:
    """線尾名稱的垂直位置：靠得太近的名稱以各自想去的位置為中心對稱撐開到至少隔 `gap`，最後整組限制在 `[lo, hi]` 內。"""
    order = sorted(range(len(ys)), key=lambda k: ys[k])
    groups: list[list[int]] = []  # 每組是互相擠在一起的名稱，由上而下
    for k in order:
        groups.append([k])
        while len(groups) > 1:
            prev, cur = groups[-2], groups[-1]
            top_prev = sum(ys[j] for j in prev) / len(prev) - gap * (len(prev) - 1) / 2
            top_cur = sum(ys[j] for j in cur) / len(cur) - gap * (len(cur) - 1) / 2
            if top_cur >= top_prev + gap * len(prev) - 1e-9:
                break
            groups[-2:] = [prev + cur]  # 兩組疊到了，併成一組再算
    out = list(ys)
    for g in groups:
        top = sum(ys[j] for j in g) / len(g) - gap * (len(g) - 1) / 2
        top = min(max(top, lo), hi - gap * (len(g) - 1))
        for i, j in enumerate(g):
            out[j] = top + i * gap
    return out


def _polygon(slide: Any, pts: Sequence[tuple[float, float]], fill: Any) -> Any:
    """多邊形（折線帶）：頂點以英吋給。"""
    emu = [(int(Inches(px)), int(Inches(py))) for px, py in pts]
    fb = slide.shapes.build_freeform(emu[0][0], emu[0][1], scale=1.0)
    fb.add_line_segments(emu[1:], close=True)
    shape = fb.convert_to_shape()
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    x: Sequence[str],
    series: Sequence[dict[str, Any]],
    band: dict[str, Any] | None = None,
    x_title: str | None = None,
    y_title: str | None = None,
    fmt: str = "General",
    vmin: float | None = None,
    vmax: float | None = None,
    refs: Sequence[dict[str, Any]] | None = None,
    annotations: Sequence[dict[str, Any]] | None = None,
    side: Sequence[dict[str, Any]] | None = None,
) -> float:
    """折線帶圖：淡色帶在底、折線在上，折線名稱與帶名寫在線尾，可加無碰撞點／差距標註。"""
    kw = {"series": series, "band": band, "refs": refs, "vmin": vmin, "vmax": vmax, "annotations": annotations}
    box_h, area_w, side_w = box_of(t, height, ctx, side)
    label_fs, tick = t.size("stat", "label"), t.size("stat", "tick")
    lh = line_h(t, label_fs)
    tags = [(str(s["name"]), s.get("kind") or "blue", s) for s in series]
    if band:
        tags.append((str(band.get("name") or "區間"), band.get("kind") or "gray", band))
    name_w = max(
        text_w(t, n, label_fs, bold=True) + (_SWATCH + _SWATCH_GAP if (band is not None and s is band) else 0.0)
        for n, _, s in tags
    )
    top = y + (TITLE_H if y_title else 0.0) + (0.1 if refs else 0.0)
    tick_lh = line_h(t, tick)
    x_h = 0.04 + tick_lh + (TITLE_H if x_title else 0.0)
    raw_plot_h = box_h - (top - y) - x_h

    def layout(lo: float, hi: float, step: float) -> tuple[Plot, float, float]:
        ylab_w = tick_label_w(t, [lo, hi], fmt)
        min_h = plot_min_h(t, lo, hi, step)
        need_height("折線帶圖", raw_plot_h, min_h)
        plot_w = area_w - ylab_w - PAD - name_w - GAP_X - refs_reserve(t, refs)
        plot_h = min(raw_plot_h, max(min_h, plot_w * _MAX_PLOT_RATIO))
        y_off = (raw_plot_h - plot_h) / 2
        return Plot(t.layout.left + ylab_w + PAD, top + y_off, plot_w, plot_h), ylab_w, y_off

    axes = _axes(kw)
    lo, hi, step = axes[0]
    plot, ylab_w, y_off = layout(lo, hi, step)
    boxes: list[tuple[float, float, float, float]] | None = []
    if annotations:
        boxes, clear = _place_callouts(t, plot, lo, hi, x, series, band, refs, annotations)
        for axis in axes[1:]:
            if clear:
                break
            trial = layout(*axis)
            found, clear = _place_callouts(t, trial[0], axis[0], axis[1], x, series, band, refs, annotations)
            if found is not None and (clear or boxes is None):
                (lo, hi, step), (plot, ylab_w, y_off), boxes = axis, trial, found
        if boxes is None:
            fix = "拿掉 vmax 讓引擎留白，或" if vmax is not None else ""
            raise SpecError(f"折線帶圖：標註框會蓋住它指的點；{fix}縮短 label、換行")
    if y_title:
        axis_title(t, slide, t.layout.left, y + y_off, area_w, y_title)
    n = len(x)
    xs = _xs(plot, n)
    desc = "；".join(
        f"{s['name']}："
        + "、".join("無" if v is None else value_text(float(v), fmt) for v in s["values"][:8])
        + ("…" if n > 8 else "")
        for s in series
    )
    frame(
        t,
        slide,
        plot,
        f"折線帶圖（{x[0]}–{x[-1]}，{n} 點）：{desc}" + (f"；含「{band.get('name') or '區間'}」帶" if band else ""),
    )
    y_axis(t, slide, plot, lo, hi, step, fmt, ylab_w)
    if band:
        # 連續非 null 的一段畫成一塊多邊形
        run: list[int] = []
        for k in [*range(n), None]:
            if k is not None and band["lo"][k] is not None:
                run.append(k)
                continue
            if len(run) >= 2:
                upper = [(xs[j], plot.py(float(band["hi"][j]), lo, hi)) for j in run]
                lower = [(xs[j], plot.py(float(band["lo"][j]), lo, hi)) for j in reversed(run)]
                _polygon(slide, [*upper, *lower], tint_of(t, band.get("kind") or "gray"))
            run = []
    draw_refs(t, slide, plot, refs, lo, hi)
    # 虛線次要基準先畫，實線主序列後畫在前
    ordered_series = [s for s in series if s.get("dash")] + [s for s in series if not s.get("dash")]
    for s in ordered_series:
        kind = s.get("kind") or "blue"
        col = color_of(t, kind)
        is_dash = bool(s.get("dash"))
        weight = _DASH_PT if is_dash else _LINE_PT
        prev: tuple[float, float] | None = None
        for k, v in enumerate(s["values"]):
            if v is None:
                prev = None
                continue
            pt = (xs[k], plot.py(float(v), lo, hi))
            if prev:
                seg(t, slide, *prev, *pt, color=col, weight=weight, dash=is_dash, arrow=False)
            prev = pt
        if n <= _MAX_DOTS:
            for k, v in enumerate(s["values"]):
                if v is not None:
                    badge(
                        t,
                        slide,
                        xs[k],
                        plot.py(float(v), lo, hi),
                        "",
                        d=_DOT_D,
                        fs=label_fs,
                        fill=col,
                        line_color=t.white,
                    )
    ends: list[tuple[float, float, str, str, bool]] = []
    for name, kind, s in tags:
        is_band = band is not None and s is band
        if band is not None and s is band:
            vals: Sequence[Any] = [
                None if a is None else (float(a) + float(b)) / 2 for a, b in zip(band["lo"], band["hi"], strict=True)
            ]
        else:
            vals = s["values"]
        last = max(k for k, v in enumerate(vals) if v is not None)
        ends.append((plot.py(float(cast(float, vals[last])), lo, hi), xs[last], name, kind, is_band))
    ys = _spread([e[0] - lh / 2 for e in ends], lh, plot.y - lh / 2, plot.bottom - lh / 2)
    label_x = plot.right + refs_reserve(t, refs) + GAP_X / 2
    for ty, (y_end, x_end, name, kind, is_band) in zip(ys, ends, strict=True):
        label_cy = ty + lh / 2
        if not is_band and abs(label_cy - y_end) > 0.06:
            seg(
                t,
                slide,
                x_end,
                y_end,
                label_x - 0.02,
                label_cy,
                color=color_of(t, kind),
                weight=t.line_hair,
                arrow=False,
            )
        if is_band:
            rect(
                t,
                slide,
                label_x,
                ty + (lh - _SWATCH) / 2,
                _SWATCH,
                _SWATCH,
                fill=tint_of(t, kind),
                line_color=color_of(t, kind),
                weight=t.line_hair,
            )
            text_box(
                t,
                slide,
                label_x + _SWATCH + _SWATCH_GAP,
                ty,
                name_w - (_SWATCH + _SWATCH_GAP),
                lh,
                name,
                size=label_fs,
                color=head_of(t, kind),
                bold=True,
                anchor=MSO_ANCHOR.MIDDLE,
            )
        else:
            text_box(
                t,
                slide,
                label_x,
                ty,
                name_w,
                lh,
                name,
                size=label_fs,
                color=head_of(t, kind),
                bold=True,
                anchor=MSO_ANCHOR.MIDDLE,
            )
    # 橫軸類別：太密時隔幾個印一個，第一個與最後一個一定印，並檢查左右兩緣標籤不與鄰居互撞
    slot = plot.w / n
    widest = max(text_w(t, str(v), tick) for v in x) + 0.08
    every = max(1, math.ceil(widest / slot))
    shown = list(range(0, n, every))
    if (n - 1) not in shown:
        if shown and n - 1 - shown[-1] < every:
            shown.pop()
        shown.append(n - 1)
    tick_boxes = [
        (min(max(xs[k] - (w := text_w(t, str(x[k]), tick) + 0.06) / 2, plot.x), plot.right - w), w, str(x[k]))
        for k in shown
    ]
    if len(tick_boxes) >= 2 and tick_boxes[0][0] + tick_boxes[0][1] + 0.06 > tick_boxes[1][0]:
        tick_boxes.pop(1)
    if len(tick_boxes) >= 2 and tick_boxes[-2][0] + tick_boxes[-2][1] + 0.06 > tick_boxes[-1][0]:
        tick_boxes.pop(-2)
    for left, w, lbl in tick_boxes:
        text_box(
            t,
            slide,
            left,
            plot.bottom + 0.04,
            w,
            tick_lh,
            lbl,
            size=tick,
            color=t.gray,
            align=PP_ALIGN.CENTER,
        )
    if x_title:
        x_axis_title(t, slide, plot, plot.bottom + 0.04 + tick_lh, x_title, t.layout.left, t.layout.left + area_w)
    if annotations and boxes:
        targets = _targets(plot, lo, hi, x, series, annotations)
        for ann, (gx, y1, y2) in zip(annotations, targets, strict=True):
            acol = color_of(t, ann.get("kind") or "red")
            if abs(y1 - y2) > 1e-6:
                seg(t, slide, gx, y1, gx, y2, color=acol, weight=_GAP_ARROW_PT, arrow=True, start_arrow=True)
            else:
                badge(t, slide, gx, y1, "", d=0.10, fs=label_fs, fill=acol, line_color=t.white)
        # 引線與框畫在全部的點之後，後一個標註的點不會蓋在前一個框上
        for ann, (gx, y1, y2), (bx, by, bw, bh) in zip(annotations, targets, boxes, strict=True):
            draw_callout(t, slide, bx, by, bw, bh, (gx, (y1 + y2) / 2), _lines(ann), ann.get("kind") or "red")
    put_side(t, slide, y, box_h, area_w, side_w, side)
    return box_h


def _outline(kw: Mapping[str, Any]) -> str:
    head = ["", *(str(s["name"]) for s in kw["series"])]
    if kw.get("band"):
        head += [f"{kw['band'].get('name') or '區間'}下限", f"{kw['band'].get('name') or '區間'}上限"]
    rows = [head]
    for k, label in enumerate(kw["x"]):
        row = [label, *("" if s["values"][k] is None else str(s["values"][k]) for s in kw["series"])]
        if kw.get("band"):
            row += ["" if kw["band"][key][k] is None else str(kw["band"][key][k]) for key in ("lo", "hi")]
        rows.append(row)
    out = [md_table(rows)]
    if kw.get("refs"):
        out.append("參考線：" + "、".join(f"{r['label']}（{r['at']}）" for r in kw["refs"]))
    if kw.get("annotations"):
        out.append(
            "標註："
            + "；".join(
                f"{a['point']}（{a['series']}"
                + (f"→{a['to_series']}" if a.get("to_series") else "")
                + f"）：{' '.join(str(a['label']).splitlines())}"
                for a in kw["annotations"]
            )
        )
    if kw.get("side"):
        out.append(md_titled(kw["side"]))
    return "\n\n".join(out)


_VALUES = {"type": "array", "items": {"type": ["number", "null"]}}


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    top = (TITLE_H if kw.get("y_title") else 0.0) + (0.1 if kw.get("refs") else 0.0)
    x_h = 0.04 + line_h(t, t.size("stat", "tick")) + (TITLE_H if kw.get("x_title") else 0.0)
    lo, hi, step = _range(kw)
    return floor_of(t, kw, ctx, top + x_h + plot_min_h(t, lo, hi, step))


BLOCK = Block(
    name="band_chart",
    fields={
        "req": ("x", "series"),
        "opt": ("band", "x_title", "y_title", "fmt", "vmin", "vmax", "refs", "annotations", "side"),
        "lists": {
            "series": {"req": ("name", "values"), "opt": ("kind", "dash"), "kinds": ("kind",)},
            "refs": REFS,
            "annotations": {"req": ("point", "series", "label"), "opt": ("to_series", "kind"), "kinds": ("kind",)},
            "side": TXT,
        },
    },
    types={
        "x": {"type": "array", "items": {"type": ["string", "number"]}},
        "values": _VALUES,
        "dash": {"type": "boolean"},
        "band": {
            "type": "object",
            "properties": {"name": STR, "kind": STR, "lo": _VALUES, "hi": _VALUES},
            "required": ["lo", "hi"],
            "additionalProperties": False,
        },
        "x_title": STR,
        "y_title": STR,
        "fmt": STR,
        "vmin": NUM,
        "vmax": NUM,
        "at": NUM,
        "point": {"type": ["integer", "string"]},
        "series": STR,
        "to_series": STR,
        "label": STR,
    },
    draw=draw,
    outline=_outline,
    check=_check,
    height=height_of,
    side=lambda t, kw: side_width(t, kw["side"]) if kw.get("side") else 0.0,
    floor=_floor,
    data=True,
    exhibit=True,
)
