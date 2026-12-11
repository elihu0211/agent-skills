"""`formula`：把一條算式畫成置中的大字，附代入數字與逐項符號說明；高度依內容。

一塊淡底面板，由上而下：公式名稱（語義字色）、算式（粗體墨色大字）、代入數字（一般字）、符號說明列
（每項是粗體符號加灰字白話）。每個區塊都選填，只留 `expr`；面板寬等於版心，算式不折行，放不下就縮短或拆成兩行，
不調字級。面板只包住這些字：它是主圖下面的輔助，不做成和第二張主圖一樣高的方塊。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN

from ..draw import note_colors, outline, text_box
from ..measure import line_height
from ..schema import STR, TEXT
from ..spec import SpecError, as_lines
from ..theme import Theme
from ._base import Block, Context

MAX_TERMS = 5  # 符號說明最多幾項：再多每格窄到放不下一句白話
MAX_EXPR_LINES = 2  # 算式最多幾行（分段式、左右兩式並列用）
MAX_PLUG_LINES = 2  # 代入數字最多幾行
MAX_MEANS_LINES = 2  # 每項符號的白話最多幾行

_PAD_X = 0.30  # 面板左右內距
_PAD_Y = 0.08  # 面板上下內距：只包住算式，多的高度讓給同頁的主圖
_PAD_Y_MIN = 0.04  # 頁面擠的時候面板上下內距壓到的最小值（下限用它算）
_SPACING = 1.15  # 面板內各行的行距倍數
_GAP_TITLE = 0.06  # 公式名稱到算式
_GAP_PLUG = 0.10  # 算式到代入數字
_GAP_TERMS = 0.20  # 算式（或代入數字）到符號說明列
_GAP_SYM = 0.03  # 符號到白話
_TERM_GAP = 0.30  # 符號說明各項之間
_TERM_COLS = 3  # 項數少於它時，每項仍占 1/3 版寬，整排置中，不把兩三項拉到滿版


def _lh(t: Theme, size: float) -> float:
    return line_height(size, t.type.line_em, _SPACING)


def _sizes(t: Theme) -> tuple[float, float, float, float, float]:
    """（公式名稱、算式、代入數字、符號、白話）的字級。"""
    return tuple(t.size("formula", k) for k in ("title", "expr", "plug", "sym", "means"))  # type: ignore[return-value]


def _term_h(t: Theme, term: Mapping[str, Any]) -> float:
    _, _, _, sym, means = _sizes(t)
    return _lh(t, sym) + _GAP_SYM + len(as_lines(term.get("means"))) * _lh(t, means)


def formula_box_h(t: Theme, kw: Mapping[str, Any], pad: float = _PAD_Y) -> float:
    """面板高度：各段文字高度加上段距與上下各 `pad` 的內距（頁面擠的時候用 `_PAD_Y_MIN`）；沒寫的段落不占高度。"""
    title, expr, plug, _, _ = _sizes(t)
    h = 2 * pad
    if kw.get("title"):
        h += _lh(t, title) + _GAP_TITLE
    h += len(as_lines(kw["expr"])) * _lh(t, expr)
    if kw.get("plug"):
        h += _GAP_PLUG + len(as_lines(kw["plug"])) * _lh(t, plug)
    if kw.get("terms"):
        h += _GAP_TERMS + max(_term_h(t, term) for term in kw["terms"])
    return h


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    expr: str | Sequence[str],
    title: str | None = None,
    plug: str | Sequence[str] | None = None,
    terms: Sequence[Mapping[str, Any]] | None = None,
    kind: str = "gray",
) -> float:
    """算式面板：淡底、置中。`terms` 每項是 `{sym: 符號, means: 白話}`，並排在最下方，整排置中。"""
    kw = {"expr": expr, "title": title, "plug": plug, "terms": terms}
    natural = formula_box_h(t, kw)
    box_h = max(formula_box_h(t, kw, _PAD_Y_MIN), min(natural, height))  # 擠的時候壓內距，字不縮
    pad = _PAD_Y - (natural - box_h) / 2
    t_size, e_size, p_size, s_size, m_size = _sizes(t)
    x, w = t.layout.left, t.layout.width
    panel = outline(t, slide, MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, box_h, kind)
    panel.adjustments[0] = min(0.5, t.radius_pt / 72.0 / box_h)  # 圓角同卡片：半徑取 geometry.radius-pt
    inner_x, inner_w = x + _PAD_X, w - 2 * _PAD_X
    _, head = note_colors(t, kind)
    cy = y + pad

    def put(
        lines: str | Sequence[str], size: float, color: Any, bold: bool, left: float, width: float, top: float
    ) -> float:
        rows = as_lines(lines)
        height_ = len(rows) * _lh(t, size)
        text_box(
            t, slide, left, top, width, height_, rows, size=size, color=color, bold=bold,
            align=PP_ALIGN.CENTER, space=0, line_spacing=_SPACING,
        )  # fmt: skip
        return height_

    if title:
        cy += put(title, t_size, head, True, inner_x, inner_w, cy) + _GAP_TITLE
    cy += put(expr, e_size, t.ink, True, inner_x, inner_w, cy)
    if plug:
        cy += _GAP_PLUG + put(plug, p_size, t.ink, False, inner_x, inner_w, cy + _GAP_PLUG)
    if terms:
        cy += _GAP_TERMS
        cols = max(len(terms), _TERM_COLS)
        cell = (inner_w - _TERM_GAP * (cols - 1)) / cols
        start = inner_x + (inner_w - (len(terms) * cell + (len(terms) - 1) * _TERM_GAP)) / 2
        for i, term in enumerate(terms):
            left = start + i * (cell + _TERM_GAP)
            sym_h = put(term["sym"], s_size, t.ink, True, left, cell, cy)
            put(term["means"], m_size, t.gray, False, left, cell, cy + sym_h + _GAP_SYM)
    return box_h


def _check(where: str, kw: Mapping[str, Any]) -> None:
    for field, limit in (("expr", MAX_EXPR_LINES), ("plug", MAX_PLUG_LINES)):
        n = len(as_lines(kw.get(field)))
        if n > limit:
            raise SpecError(f"{where}：{field} 最多 {limit} 行，這裡有 {n} 行；多的移進講稿備註")
    terms = kw.get("terms") or []
    if len(terms) > MAX_TERMS:
        raise SpecError(
            f"{where}：terms 最多 {MAX_TERMS} 項，這裡有 {len(terms)} 項；只留讀算式必需的符號，其餘移進講稿備註"
        )
    for i, term in enumerate(terms, 1):
        n = len(as_lines(term.get("means")))
        if n > MAX_MEANS_LINES:
            raise SpecError(f"{where}：terms[{i}] 的 means 最多 {MAX_MEANS_LINES} 行，這裡有 {n} 行；縮短成一句白話")


def _outline(kw: Mapping[str, Any]) -> str:
    head = f"**{kw['title']}**　" if kw.get("title") else ""
    out = [f"> {head}{'；'.join(as_lines(kw['expr']))}"]
    if kw.get("plug"):
        out.append(f"> 代入：{'；'.join(as_lines(kw['plug']))}")
    out += [f"- **{term['sym']}**：{'；'.join(as_lines(term.get('means')))}" for term in kw.get("terms") or []]
    return "\n".join(out)


BLOCK = Block(
    name="formula",
    fields={
        "req": ("expr",),
        "opt": ("title", "plug", "terms", "kind"),
        "kinds": ("kind",),
        "lists": {"terms": {"req": ("sym", "means")}},
    },
    types={"expr": TEXT, "plug": TEXT, "sym": STR, "means": TEXT},
    draw=draw,
    outline=_outline,
    check=_check,
    height=lambda t, kw, share: max(formula_box_h(t, kw, _PAD_Y_MIN), min(share, formula_box_h(t, kw))),
    floor=lambda t, kw, ctx: formula_box_h(t, kw, _PAD_Y_MIN),
)
