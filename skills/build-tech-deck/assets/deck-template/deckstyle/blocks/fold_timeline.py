"""`fold_timeline`：滾動起點評估（時間序列交叉驗證）的階梯條；每次模擬考一列，看得出學到哪、隔離幾天、考哪段。

訓練期切成若干段（`segments`，寬度依天數），第 k 次模擬考學前 `learn` 段、考緊接著的下一段。學習條在該段交界前
`gap` 天結束（這幾天畫斜線，答案落進考試段、不拿來學），考試條從交界起 `exam` 天，之後 `rest` 天不再出題。
所有位置由天數換算，不手擺。段可寫 `start`（段首日，顯示在天數前）。每次模擬考可寫一句 `caption`：放在該列條的右側、階梯留出的空位（單行、放不下就停；段界虛線畫到說明左緣為止）。同一頁的資料劃分（訓練期、測試期）與回測由旁邊的 `kpi`、`cards` 或 `banner` 說明。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from ..draw import hatch, rect, seg, text_box
from ..outline import md_table
from ..schema import INT, STR
from ..spec import SpecError
from ..theme import Theme
from ._base import Block, Context
from ._plot import GAP_X, line_h, need_height, text_w

_MIN_ROW_H = 0.30
_MAX_ROW_H = 0.52
_BAR_FRAC = 0.70
_BAR_MAX = 0.30
_STRIP_GAP = 0.06  # 段落條與第一列之間
_LEGEND_GAP = 0.12  # 最後一列與圖例之間
_SWATCH = 0.18
_LEGEND_ITEM_GAP = 0.28


def _check(where: str, kw: Mapping[str, Any]) -> None:
    segs, folds = kw["segments"], kw["folds"]
    if not isinstance(kw.get("unit", ""), str) or not isinstance(kw.get("legend", True), bool):
        raise SpecError(f"{where}：unit 須為字串、legend 須為 true 或 false")
    if len(segs) < 2:
        raise SpecError(f"{where}：segments 至少兩段（學的一段、考的一段）")
    for i, s in enumerate(segs, 1):
        if s.get("start") is not None and not str(s["start"]).strip():
            raise SpecError(f"{where}：第 {i} 段的 start 不能是空字串，不需要就整個拿掉")
        if not _pos_int(s["days"]):
            raise SpecError(f"{where}：第 {i} 段的 days 須為正整數：{s['days']!r}")
    labels = [str(f["label"]) for f in folds]
    if dup := sorted({x for x in labels if labels.count(x) > 1}):
        raise SpecError(f"{where}：模擬考名稱重複：{'、'.join(dup)}")
    for f in folds:
        name = f"{where}的「{f['label']}」"
        learn = f["learn"]
        if not _pos_int(learn) or learn >= len(segs):
            raise SpecError(f"{name}：learn 須為 1 到 {len(segs) - 1} 的整數（後面要留一段考試）：{learn!r}")
        if f.get("caption") is not None and not str(f["caption"]).strip():
            raise SpecError(f"{name}：caption 不能是空字串，不需要就整個拿掉")
        if not _pos_int(f["exam"]):
            raise SpecError(f"{name}：exam 須為正整數：{f['exam']!r}")
        for key in ("gap", "rest"):
            if not _nonneg_int(f.get(key, 0)):
                raise SpecError(f"{name}：{key} 須為不小於 0 的整數：{f.get(key)!r}")
        learned = sum(s["days"] for s in segs[:learn])
        if f.get("gap", 0) >= learned:
            raise SpecError(f"{name}：gap {f['gap']} 天不小於前 {learn} 段的 {learned} 天，學習條不見了")
        room = segs[learn]["days"]
        if f["exam"] + f.get("rest", 0) > room:
            raise SpecError(f"{name}：exam {f['exam']} ＋ rest {f.get('rest', 0)} 天超過考試段的 {room} 天")


def _pos_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def _nonneg_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _learn_text(learn: int) -> str:
    return "學 1 段" if learn == 1 else f"學前 {learn} 段"


def _uniform(folds: Sequence[Mapping[str, Any]], key: str) -> int | None:
    """所有模擬考同一個天數就回傳它，各自不同或沒有就回 None（圖例不寫天數）。"""
    values = {f.get(key, 0) for f in folds}
    return (values.pop() or None) if len(values) == 1 else None


def _legend(folds: Sequence[Mapping[str, Any]], unit: str) -> list[tuple[str, str]]:
    """圖例：（色塊種類, 文字）。沒有任何模擬考用到的種類不列。"""
    gap, rest, exam = _uniform(folds, "gap"), _uniform(folds, "rest"), _uniform(folds, "exam")
    out = [("learn", "拿來學的日子")]
    if any(f.get("gap", 0) for f in folds):
        out.append(("gap", f"隔離 {gap} {unit}（不學）" if gap else "隔離（不學）"))
    out.append(("exam", f"出題日 {exam} {unit}" if exam else "出題日"))
    if any(f.get("rest", 0) for f in folds):
        out.append(("rest", f"不出題 {rest} {unit}" if rest else "不出題"))
    return out


def _heights(t: Theme, kw: Mapping[str, Any]) -> tuple[float, float, float]:
    """（段落條高, 圖例高, 最矮總高）。"""
    strip = line_h(t, t.size("stat", "label")) + line_h(t, t.size("stat", "tick")) + 0.04
    legend = line_h(t, t.size("stat", "tick")) if kw.get("legend", True) else 0.0
    tail = (_LEGEND_GAP + legend) if legend else 0.0
    return strip, legend, strip + _STRIP_GAP + _MIN_ROW_H * len(kw["folds"]) + tail


def _floor(t: Theme, kw: Mapping[str, Any], _ctx: Context) -> float:
    return _heights(t, kw)[2]


def _height(t: Theme, kw: Mapping[str, Any], share: float) -> float:
    strip, legend, _least = _heights(t, kw)
    most = strip + _STRIP_GAP + _MAX_ROW_H * len(kw["folds"]) + ((_LEGEND_GAP + legend) if legend else 0.0)
    return min(share, most)


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    segments: Sequence[dict[str, Any]],
    folds: Sequence[dict[str, Any]],
    unit: str = "天",
    legend: bool = True,
) -> float:
    """階梯條：左欄模擬考名稱，右邊先一條段落條，再每次模擬考一列學習、隔離、出題與不出題的條。"""
    lay = t.layout
    label_fs, tick_fs = t.size("stat", "label"), t.size("stat", "tick")
    strip_h, legend_h, least = _heights(t, {"folds": folds, "legend": legend})
    need_height("滾動起點評估", height, least)
    box_h = _height(t, {"folds": folds, "legend": legend}, height)
    name_w = max(text_w(t, str(f["label"]), label_fs, bold=True) for f in folds)
    x0, w = lay.left + name_w + GAP_X, lay.width - name_w - GAP_X
    total = sum(s["days"] for s in segments)
    bounds = [0]
    for s in segments:
        bounds.append(bounds[-1] + s["days"])

    def px(day: float) -> float:
        return x0 + w * day / total

    # 段落條：寬度依天數，每格寫段名與天數
    for i, s in enumerate(segments):
        cell_w = px(bounds[i + 1]) - px(bounds[i])
        label, days = str(s["label"]), f"{s['days']} {unit}"
        if s.get("start"):  # 段首日寫在天數前，讀者看得出虛線與出題起點是哪一天
            days = f"{s['start']} 起｜{days}"
        for text, size, bold in ((label, label_fs, True), (days, tick_fs, False)):
            if text_w(t, text, size, bold) > cell_w:
                raise SpecError(
                    f"段落「{text}」寬 {text_w(t, text, size, bold):.2f} 吋，格子只有 {cell_w:.2f} 吋；縮短段名"
                )
        rect(t, slide, px(bounds[i]), y, cell_w, strip_h, fill=t.gray_fill, line_color=t.rule, weight=t.line_hair)
        text_box(
            t, slide, px(bounds[i]), y + 0.01, cell_w, line_h(t, label_fs), label,
            size=label_fs, color=t.ink, bold=True, align=PP_ALIGN.CENTER, space=0,
        )  # fmt: skip
        text_box(
            t, slide, px(bounds[i]), y + 0.01 + line_h(t, label_fs), cell_w, line_h(t, tick_fs), days,
            size=tick_fs, color=t.gray, align=PP_ALIGN.CENTER, space=0,
        )  # fmt: skip

    rows_top = y + strip_h + _STRIP_GAP
    n = len(folds)
    tail = (_LEGEND_GAP + legend_h) if legend else 0.0
    row_h = min((box_h - strip_h - _STRIP_GAP - tail) / n, _MAX_ROW_H)
    bar_h = min(row_h * _BAR_FRAC, _BAR_MAX)
    cap_x = [  # 每列說明的左緣：條（含不出題段）右端再空一點；沒寫說明的列為 None
        px(bounds[f["learn"]] + f["exam"] + f.get("rest", 0)) + 0.10 if f.get("caption") else None for f in folds
    ]
    for b in bounds[1:-1]:  # 段界的細虛線，讓每列的條對得上上面的段；說明占住的那一列只畫到說明左緣
        for i in range(n):
            left = cap_x[i]
            if left is not None and px(b) >= left:
                continue
            seg(
                t,
                slide,
                px(b),
                rows_top + row_h * i,
                px(b),
                rows_top + row_h * (i + 1),
                color=t.rule,
                weight=t.line_hair,
                dash=True,
                arrow=False,
            )
    green = t.tones["green"]
    for i, f in enumerate(folds):
        cy = rows_top + (i + 0.5) * row_h
        top = cy - bar_h / 2
        text_box(
            t, slide, lay.left, cy - line_h(t, label_fs) / 2, name_w, line_h(t, label_fs), str(f["label"]),
            size=label_fs, color=t.ink, bold=True, anchor=MSO_ANCHOR.MIDDLE,
        )  # fmt: skip
        k, gap = f["learn"], f.get("gap", 0)
        learn_end = bounds[k] - gap
        _bar(t, slide, px(0), px(learn_end), top, bar_h, t.muted, _learn_text(k), t.white, label_fs)
        if gap:
            hatch(t, slide, px(learn_end), top, px(bounds[k]) - px(learn_end), bar_h)
            rect(
                t,
                slide,
                px(learn_end),
                top,
                px(bounds[k]) - px(learn_end),
                bar_h,
                line_color=t.muted,
                weight=t.line_hair,
            )
        exam_end = bounds[k] + f["exam"]
        _bar(t, slide, px(bounds[k]), px(exam_end), top, bar_h, green.line, f"考 {f['exam']} {unit}", t.white, label_fs)
        if f.get("rest", 0):
            rect(t, slide, px(exam_end), top, px(exam_end + f["rest"]) - px(exam_end), bar_h, fill=green.tint)
        cap_left = cap_x[i]
        if cap_left is not None:
            cap = str(f["caption"])
            room = x0 + w - cap_left
            if text_w(t, cap, tick_fs) > room:
                raise SpecError(
                    f"「{f['label']}」的 caption 寬 {text_w(t, cap, tick_fs):.2f} 吋，條右側只剩 {room:.2f} 吋；縮短說明"
                )
            text_box(
                t, slide, cap_left, cy - line_h(t, tick_fs) / 2, room, line_h(t, tick_fs), cap,
                size=tick_fs, color=t.gray, anchor=MSO_ANCHOR.MIDDLE, space=0,
            )  # fmt: skip
    if legend:
        _draw_legend(t, slide, x0, x0 + w, rows_top + row_h * n + _LEGEND_GAP, folds, unit, tick_fs)
    return box_h


def _bar(
    t: Theme, slide: Any, x1: float, x2: float, top: float, h: float, fill: Any, text: str, ink: Any, size: float
) -> None:
    rect(t, slide, x1, top, x2 - x1, h, fill=fill)
    need = text_w(t, text, size, bold=True)
    if need > x2 - x1:
        raise SpecError(f"條上的字「{text}」寬 {need:.2f} 吋，條只有 {x2 - x1:.2f} 吋；縮短文字或減少段數")
    text_box(
        t, slide, x1, top, x2 - x1, h, text, size=size, color=ink, bold=True, align=PP_ALIGN.CENTER,
        anchor=MSO_ANCHOR.MIDDLE, space=0,
    )  # fmt: skip


def _draw_legend(
    t: Theme, slide: Any, x: float, right: float, y: float, folds: Sequence[Mapping[str, Any]], unit: str, size: float
) -> None:
    green = t.tones["green"]
    h = line_h(t, size)
    for kind, text in _legend(folds, unit):
        w = text_w(t, text, size)
        if x + _SWATCH + 0.06 + w > right + 1e-6:
            raise SpecError("圖例放不下一行；縮短隔離、不出題的說明或拿掉 legend")
        sw_y = y + (h - _SWATCH) / 2
        fill = {"learn": t.muted, "exam": green.line, "rest": green.tint}.get(kind)
        rect(
            t,
            slide,
            x,
            sw_y,
            _SWATCH,
            _SWATCH,
            fill=fill,
            line_color=t.muted if kind == "gap" else None,
            weight=t.line_hair,
        )
        if kind == "gap":
            hatch(t, slide, x, sw_y, _SWATCH, _SWATCH, 0.08)
        text_box(
            t, slide, x + _SWATCH + 0.06, y, w, h, text, size=size, color=t.gray, anchor=MSO_ANCHOR.MIDDLE, space=0
        )
        x += _SWATCH + 0.06 + w + _LEGEND_ITEM_GAP


def _outline(kw: Mapping[str, Any]) -> str:
    unit = kw.get("unit", "天")
    start = any(s.get("start") for s in kw["segments"])
    segs = md_table(
        [["段", f"天數（{unit}）", *(["起日"] if start else [])]]
        + [[str(s["label"]), str(s["days"]), *([str(s.get("start", ""))] if start else [])] for s in kw["segments"]]
    )
    cap = any(f.get("caption") for f in kw["folds"])
    rows = [
        ["模擬考", "學前幾段", f"隔離（{unit}）", f"出題（{unit}）", f"不出題（{unit}）", *(["說明"] if cap else [])]
    ] + [
        [
            str(f["label"]),
            str(f["learn"]),
            str(f.get("gap", 0)),
            str(f["exam"]),
            str(f.get("rest", 0)),
            *([str(f.get("caption", ""))] if cap else []),
        ]
        for f in kw["folds"]
    ]
    return segs + "\n\n" + md_table(rows)


BLOCK = Block(
    name="fold_timeline",
    fields={
        "req": ("segments", "folds"),
        "opt": ("unit", "legend"),
        "lists": {
            "segments": {"req": ("label", "days"), "opt": ("start",)},
            "folds": {"req": ("label", "learn", "exam"), "opt": ("gap", "rest", "caption")},
        },
    },
    types={
        "unit": STR,
        "legend": {"type": "boolean"},
        "days": INT,
        "learn": INT,
        "exam": INT,
        "gap": INT,
        "rest": INT,
    },
    draw=draw,
    outline=_outline,
    check=_check,
    height=_height,
    floor=_floor,
    data=True,
    exhibit=True,
)
