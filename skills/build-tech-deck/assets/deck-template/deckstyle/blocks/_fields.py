"""帶欄位清單的方框：上方一列寫名稱，下方逐列寫欄位，畫資料表的 ER 圖與本體、程式的類別圖。

欄位排成對齊的幾欄（鍵、名稱、型別、說明），一欄一個文字框、固定行高，同一列在每種程式都落在同一高度
（不用定位點：macOS 預覽不認）。
表名與欄名本來就是識別字，文字框以 `measure.FIELDS` 命名，白話命名檢查不把它們當成看不懂的代號。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from ..draw import card, rect, runs, seg
from ..measure import FIELDS, require_fit, text_width_in
from ..spec import SpecError
from ..theme import Theme

#: 欄位的欄序；規格沒有任何一列寫到的欄不占寬
COLUMNS = ("key", "name", "type", "note")
_TINT_INSET = 0.015  # 名稱列的淡底離框線這麼遠（英吋），不蓋住框線


def _size(t: Theme) -> float:
    return t.size("arch-graph", "field")


def _line_h(t: Theme) -> float:
    return _size(t) * t.diagram.field_line / 72


def head_h(t: Theme, nd: Mapping[str, Any]) -> float:
    """名稱列的高；上緣貼著徽章時多讓出徽章壓進來的那一半。"""
    return t.diagram.field_head_h + (t.diagram.pill_h / 2 if nd.get("badge") else 0.0)


def need_h(t: Theme, nd: Mapping[str, Any]) -> float:
    """放得下名稱列與每一列欄位的高度。"""
    return head_h(t, nd) + 2 * t.diagram.field_pad + len(nd["fields"]) * _line_h(t)


def _columns(t: Theme, nd: Mapping[str, Any], avail: float) -> list[tuple[str, float, float]]:
    """用到的每一欄（欄名, 左緣, 寬），英吋；寬依那一欄最長的字，整列放不進方框就停在建置。

    文字框寬到下一欄的左緣（最後一欄到方框右緣），字型比估寬略寬時有地方放。
    """
    starts: list[tuple[str, float]] = []
    x = 0.0
    for column in COLUMNS:
        texts = [str(f[column]) for f in nd["fields"] if f.get(column)]
        if not texts:
            continue
        size = _size(t) * (1 + t.lint.bold_extra if column == "key" else 1)
        longest = max(texts, key=lambda s: text_width_in(s, size))
        w = require_fit(longest, size, avail - x, f"節點「{nd['title']}」的欄位")
        starts.append((column, x))
        x += w + t.diagram.field_gap
    ends = [*(left for _, left in starts[1:]), avail]
    return [(column, left, end - left) for (column, left), end in zip(starts, ends, strict=True)]


def draw(t: Theme, slide: Any, nd: Mapping[str, Any], box: tuple[float, float, float, float], pad_x: float) -> None:
    """畫一個帶欄位清單的方框：外框、淡底的名稱列、分隔線與欄位。"""
    x, y, w, h = box
    kind, title = nd.get("kind", "gray"), str(nd["title"])
    if need_h(t, nd) > h + 0.01:
        raise SpecError(
            f"節點「{title}」的 {len(nd['fields'])} 列欄位要 {need_h(t, nd):.2f} 吋，這一列只有 {h:.2f} 吋："
            "只留和這一頁結論有關的欄位，或減少圖的列數"
        )
    spec, avail = t.cards.get(kind, t.cards["gray"]), w - 2 * pad_x
    card(t, slide, x, y, w, h, kind, "", tfs=_size(t), bfs=_size(t))
    top, drop = head_h(t, nd), t.diagram.pill_h / 2 if nd.get("badge") else 0.0
    if kind != "solid_dark":
        tint = t.tones[kind].tint if kind in t.tones else t.gray_fill
        rect(t, slide, x + _TINT_INSET, y + _TINT_INSET, w - 2 * _TINT_INSET, top - _TINT_INSET, fill=tint)
    seg(t, slide, x, y + top, x + w, y + top, color=spec.line, weight=t.line_normal, arrow=False)

    tfs, en = t.size("arch-graph", "title"), str(nd.get("en") or "")
    en_w = text_width_in(en, t.type.label) + t.diagram.field_gap if en else 0.0
    require_fit(title, tfs * (1 + t.lint.bold_extra), avail - en_w, "方框的名稱列")
    head_y, head_room, left = y + drop, top - drop, x + pad_x
    name = _frame(slide, left, head_y, avail - en_w, head_room, MSO_ANCHOR.MIDDLE)
    runs(t, name.paragraphs[0], title, tfs, spec.head, bold=True)
    muted = spec.ink if kind == "solid_dark" else t.muted
    if en:
        sub = _frame(slide, left + avail - en_w, head_y, en_w, head_room, MSO_ANCHOR.MIDDLE)
        sub.paragraphs[0].alignment = PP_ALIGN.RIGHT
        runs(t, sub.paragraphs[0], en, t.type.label, muted)

    for column, dx, w_col in _columns(t, nd, avail):
        body = _frame(
            slide, left + dx, y + top + t.diagram.field_pad, w_col, len(nd["fields"]) * _line_h(t), MSO_ANCHOR.TOP
        )
        for i, f in enumerate(nd["fields"]):
            par = body.paragraphs[0] if i == 0 else body.add_paragraph()
            par.line_spacing = Pt(_size(t) * t.diagram.field_line)
            ink = muted if column in ("key", "type") else spec.ink
            runs(t, par, str(f.get(column) or ""), _size(t), ink, bold=column == "key")


def _frame(slide: Any, x: float, y: float, w: float, h: float, anchor: MSO_ANCHOR) -> Any:
    """沒有內距、不折行的文字框：寬度已在建置時驗過，字型略寬也不會折到下一列、讓後面的欄位錯位。"""
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tb.name = FIELDS
    tf = tb.text_frame
    tf.word_wrap, tf.vertical_anchor = False, anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    return tf
