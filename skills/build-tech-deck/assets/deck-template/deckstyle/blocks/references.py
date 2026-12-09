"""`references`：參考文獻；每筆書目一段、自動折行、懸掛縮排，高度依折行估算。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

from ..draw import runs
from ..measure import REFLOW, line_height, wrap_count
from ..schema import NUM, STRS
from ..spec import SpecError, as_lines
from ..theme import Theme
from ._base import Block, Context

_REF_HANG = 0.40  # 懸掛縮排（英吋）：續行比首行內縮這麼多

_REF_SPACING = 1.15

_REF_GAP = 7.0  # 書目之間的段距（pt）

_REF_TITLE_GAP = 8.0  # 標題列之後的段距（pt）


def _references_height(t: Theme, items: Sequence[str], title: str | None, size: float) -> float:
    """參考文獻區塊的估算高度：每筆依懸掛縮排折行後的行數加總，加上段距與標題列。"""
    w = t.layout.width
    lh = line_height(size, t.type.line_em, _REF_SPACING)
    lines = sum(wrap_count(it, size, w - _REF_HANG, first_in=w) for it in items)
    h = lines * lh + _REF_GAP / 72.0 * max(0, len(items) - 1)
    if title:
        h += line_height(size, t.type.line_em, _REF_SPACING) + _REF_TITLE_GAP / 72.0
    return h


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    items: Sequence[str],
    title: str | None = None,
    size: float | None = None,
) -> float:
    """參考文獻：每筆書目一段、自動折行、懸掛縮排（首行齊左、續行內縮，APA 第 7 版的格式）。

    書目照原文寫成一整行，不手動斷行：折在哪裡由 PowerPoint 依字寬決定，所以不會留下只有一兩個詞的殘行。
    高度依折行估算（`measure.wrap_count`）；文字框命名為 `measure.REFLOW`，零折行檢查不把它的折行當違規。
    `title` 是一行灰色小標（如「APA 第 7 版，依第一作者字母排序」）；`size` 預設取 `design.yml` 的 `blocks.references.size`。
    """
    size = t.size("references", "size") if size is None else size
    entries = as_lines(items)
    if not entries:
        raise SpecError("references 沒有書目")
    est = _references_height(t, entries, title, size)
    tb = slide.shapes.add_textbox(Inches(t.layout.left), Inches(y), Inches(t.layout.width), Inches(max(est, 0.3)))
    tb.name = REFLOW
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    first = True
    if title:
        p = tf.paragraphs[0]
        p.space_after = Pt(_REF_TITLE_GAP)
        p.line_spacing = _REF_SPACING
        runs(t, p, title, size, t.muted, bold=True)
        first = False
    for i, text in enumerate(entries):
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.alignment = PP_ALIGN.LEFT
        p.line_spacing = _REF_SPACING
        p.space_after = Pt(_REF_GAP if i < len(entries) - 1 else 0)
        ppr = p._p.get_or_add_pPr()
        ppr.set("marL", str(Inches(_REF_HANG)))
        ppr.set("indent", str(-Inches(_REF_HANG)))
        runs(t, p, text, size, t.ink)
    return est


def _outline(kw: Mapping[str, Any]) -> str:
    head = [f"**{kw['title']}**"] if kw.get("title") else []
    return "\n\n".join([*head, "\n".join(f"- {r}" for r in as_lines(kw["items"]))])


BLOCK = Block(
    name="references",
    fields={"req": ("items",), "opt": ("title", "size")},
    types={"items": {**STRS, "minItems": 1}, "size": NUM},  # 每筆書目一個字串
    draw=draw,
    outline=_outline,
    height=lambda t, kw, share: _references_height(
        t, as_lines(kw["items"]), kw.get("title"), kw.get("size") or t.size("references", "size")
    ),
    floor=lambda t, kw, ctx: _references_height(
        t, as_lines(kw["items"]), kw.get("title"), kw.get("size") or t.size("references", "size")
    ),
    exhibit=True,  # 出處清單本身就是附錄的證據，不算鋪陳
)
