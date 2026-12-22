"""`note`：底部一行總結（對策、取捨）；一頁最多一個，釘在內容區底部。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.util import Inches

from ..draw import runs
from ..schema import BOOL, NUM, STRS
from ..spec import SpecError
from ..theme import Theme
from ._base import Block, Context


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    lines: Sequence[str],
    size: float | None = None,
    bold: bool = False,
) -> float:
    """頁底的重點總結列：輔助灰一行，和上方內容只靠留白分開。"""
    size = t.type.note if size is None else size
    tb = slide.shapes.add_textbox(
        Inches(t.layout.left), Inches(y + 0.08), Inches(t.layout.width), Inches(t.layout.note_h - 0.08)
    )
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.line_spacing = t.type.line_spacing
    runs(t, p, lines[0], size, t.ink if bold else t.gray, bold=bold)  # 驗證保證只有一行
    return t.layout.note_h


def _check(where: str, kw: Mapping[str, Any]) -> None:
    if len(kw["lines"]) != 1:
        raise SpecError(f"{where}：lines 只放一行（底部一行總結），這裡有 {len(kw['lines'])} 行；多的移進講稿備註")


BLOCK = Block(
    name="note",
    fields={"req": ("lines",), "opt": ("size", "bold")},
    types={"lines": {**STRS, "minItems": 1, "maxItems": 1}, "size": NUM, "bold": BOOL},
    draw=draw,
    outline=lambda kw: f"_{kw['lines'][0]}_",
    check=_check,
    placement="bottom",
)
