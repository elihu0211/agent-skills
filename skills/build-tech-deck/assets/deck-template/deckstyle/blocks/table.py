"""`table`：細線表格；表頭粗體墨字加下緣線，內容列只以細橫線分隔，數字欄靠右，儲存格可寫 `[文字, kind]` 做語義高亮。

寫法依 Schwabish〈Ten Guidelines for Better Tables〉（2020）、英國政府 Analysis Function 表格指引與 IBCS SI 3.2：
不畫直線、不填底色與斑馬紋，數字與它的表頭靠右、文字靠左。

列高依內容估算（見 `table_rows`），總高照實際列高加總，頁面的置中與溢出檢查都算得準。"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from pptx.enum.text import MSO_ANCHOR
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

from ..draw import alt_text, kind_head, runs
from ..measure import line_height, wrap_count
from ..outline import md_table
from ..schema import INT, NUM, STR
from ..spec import KINDS, SpecError, check_table
from ..theme import Theme
from ._base import ALIGN, Block, Context


def _cell_text(cell: Any) -> str:
    return cell[0] if isinstance(cell, list) else str(cell)


_CELL_PAD_X, _CELL_PAD_Y = 0.10, 0.04  # 儲存格左右、上下內距（英吋）

_CELL_SPACING = 1.15  # 儲存格段落的行距倍數


_BIG_ROW = 0.56  # 基準列高達此值用內文的第一階字級，否則第二階

_HEAD_EXTRA = 0.10  # 首列在字高之外多留的上下空白（英吋）：表頭緊湊，高度留給內容列


def _row_need(t: Theme, row: Sequence[Any], widths: Sequence[float], size: float, bold: bool) -> float:
    """一列放得下它最多行的儲存格所需的高度（英吋）：明確換行與（lint 會擋的）自動折行都算進去。"""
    lines = max(
        wrap_count(_cell_text(c), size * (1 + t.lint.bold_extra if bold or isinstance(c, list) else 1.0), w)
        for c, w in zip(row, widths, strict=True)
    )
    return lines * line_height(size, t.type.line_em, _CELL_SPACING) + 2 * _CELL_PAD_Y


def table_rows(
    t: Theme,
    rows: Sequence[Sequence[Any]],
    col_w: Sequence[float],
    height: float,
    highlight: set[int] | None = None,
) -> tuple[float, list[float]]:
    """回傳（內文字級, 每列高度）。

    首列（欄名）緊湊：只留字高加 `_HEAD_EXTRA` 的上下空白，不跟內容列一起被拉高。內容列的基準列高照列數均分
    剩下的高度（至多 t.limits.row_max_h）；放不下內容的列（儲存格有兩三行）撐高到剛好放得下。撐高後總高超過
    `height` 時壓低基準列高，讓整張表仍在 `height` 內；基準列高低於 `_BIG_ROW` 時內文改用第二階字級重算。
    連每列都只留內容所需還放不下，就照所需高度回傳，由頁面的溢出檢查回報。
    """
    scale = t.layout.width / sum(col_w)
    widths = [w * scale - 2 * _CELL_PAD_X for w in col_w]
    head = _row_need(t, rows[0], widths, t.size("table", "head"), True) + _HEAD_EXTRA
    body = rows[1:]
    big, small = t.size("table", "body", 0), t.size("table", "body", 1)
    if not body:
        return big, [head]
    avail = height - head
    start = max(0.0, min(t.limits.row_max_h, avail / len(body)))
    for size in (big, small):
        need = [_row_need(t, r, widths, size, bool(highlight and i in highlight)) for i, r in enumerate(body, 1)]
        lo, hi = 0.0, start  # 基準列高 b 越小總高越小：二分找放得進剩餘高度的最大 b
        if sum(max(hi, n) for n in need) > avail:
            for _ in range(40):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if sum(max(mid, n) for n in need) <= avail else (lo, mid)
            base = lo
        else:
            base = hi
        if base >= _BIG_ROW or size == small:
            return size, [head, *(max(base, n) for n in need)]
    raise AssertionError("unreachable")


def draw(
    t: Theme,
    slide: Any,
    y: float,
    height: float,
    ctx: Context,
    *,
    rows: list[list[str]],
    col_w: list[float],
    highlight: set[int] | None = None,
    aligns: Sequence[str] | None = None,
) -> float:
    """細線表格：表頭粗體墨字、下緣墨線，內容列透明底、只畫細橫線，最後一列下緣收一條墨線。

    儲存格可寫字串，或 `(字串, kind)` 做語義高亮（kind：green、red、blue、indigo、amber，字色隨語義、粗體）；
    `highlight` 的列加淡灰底與粗體。`aligns` 每欄一個 left／center／right；省略時數字欄（內容列全是數字）
    連同表頭靠右，其餘靠左。高度上限是頁面配給它的高度。列高見 `table_rows`：
    首列緊湊；內容列單行的等高，有兩三行的撐高到放得下，總高照實際列高加總，所以置中與結論列的位置都算得準。
    每列只留一行字的高度還放不進配到的高度時照所需高度畫，頁面放不下才由溢出檢查報錯。
    """
    check_table(rows, col_w)
    nr, nc = len(rows), len(rows[0])
    size, heights = table_rows(t, rows, col_w, height, highlight)
    scale = t.layout.width / sum(col_w)
    h = sum(heights)
    gs = slide.shapes.add_table(nr, nc, Inches(t.layout.left), Inches(y), Inches(t.layout.width), Inches(h))
    alt_text(gs, "表格：" + "、".join(_cell_text(c) for c in rows[0]))
    tbl = gs.table
    tbl_pr = gs._element.graphic.graphicData.tbl.tblPr
    tbl_pr.set("bandRow", "0")
    tbl_pr.set("firstRow", "0")
    for j, w in enumerate(col_w):
        tbl.columns[j].width = Inches(w * scale)
    aligns = list(aligns) if aligns else ["right" if numeric_column(rows, j) else "left" for j in range(nc)]

    def line_of(i: int) -> tuple[Any, float]:  # 第 i 列下緣的線：表頭與最後一列用墨線，其餘細灰線
        return (t.ink, _RULE_STRONG) if i in (0, nr - 1) else (t.rule, t.design.geometry.cell_pt)

    for i in range(nr):
        tbl.rows[i].height = Inches(heights[i])
        for j in range(nc):
            c = tbl.cell(i, j)
            c.margin_left = c.margin_right = Inches(_CELL_PAD_X)
            c.margin_top = c.margin_bottom = Inches(_CELL_PAD_Y)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf = c.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.alignment = ALIGN[aligns[j]]
            p.line_spacing = _CELL_SPACING
            head = i == 0
            hl = bool(highlight and i in highlight)
            text, tone = rows[i][j] if isinstance(rows[i][j], list) else (rows[i][j], None)
            text_color = t.ink if head else kind_head(t, tone)
            runs(
                t,
                p,
                text,
                t.size("table", "head") if head else size,
                text_color,
                bold=head or hl or tone is not None,
                keep=tone is not None,
            )
            if hl:
                c.fill.solid()
                c.fill.fore_color.rgb = t.gray_fill
            else:
                c.fill.background()
            _rules(c, top=line_of(i - 1) if i else None, bottom=line_of(i))
    return h


_RULE_STRONG = 1.0  # 表頭下緣與表格最下緣的線寬（pt）

#: 數字儲存格：可帶「<」「約」等前綴、正負號、千分位、小數、百分比與短單位（「分」「次」「萬」「ms」）
_NUMERIC = re.compile(r"^(?:[<>≤≥≈~約]\s*)?[+\-−]?\d[\d,]*(?:\.\d+)?\s*(?:%|[^\d\s]{1,2})?$")


def numeric_column(rows: Sequence[Sequence[Any]], j: int) -> bool:
    """第 j 欄的內容列（表頭以外）全是數字：這欄連同表頭靠右對齊。"""
    body = [_cell_text(r[j]).strip() for r in rows[1:]]
    return bool(body) and all(_NUMERIC.match(v) for v in body)


def _rules(cell: Any, top: tuple[Any, float] | None, bottom: tuple[Any, float]) -> None:
    """儲存格的橫線：上緣與上一列的下緣寫成同一條（相鄰儲存格共用邊框，兩邊不一致時 PowerPoint 擇一），
    左右不畫。框線元素須排在 tcPr 的最前面（填色之前）。"""
    tc_pr = cell._tc.get_or_add_tcPr()
    for tag in ("a:lnL", "a:lnR", "a:lnT", "a:lnB"):
        for old in tc_pr.findall(qn(tag)):
            tc_pr.remove(old)
    for i, (tag, spec) in enumerate((("a:lnL", None), ("a:lnR", None), ("a:lnT", top), ("a:lnB", bottom))):
        ln = tc_pr.makeelement(qn(tag), {"w": str(Pt(spec[1]) if spec else 0)})
        if spec:
            solid = ln.makeelement(qn("a:solidFill"), {})
            solid.append(solid.makeelement(qn("a:srgbClr"), {"val": str(spec[0])}))
            ln.append(solid)
        else:
            ln.append(ln.makeelement(qn("a:noFill"), {}))
        tc_pr.insert(i, ln)


#: 儲存格的水平對齊
ALIGNS = ("left", "center", "right")


def _check(where: str, kw: Mapping[str, Any]) -> None:
    """表格形狀：至少一列、每列欄數等於欄寬數；儲存格是字串或 [文字, kind]；aligns 只用三種對齊。"""
    try:
        check_table(kw["rows"], kw["col_w"])
    except SpecError as e:
        raise SpecError(f"{where}：{e}") from None
    for i, row in enumerate(kw["rows"]):
        for j, cell in enumerate(row):
            if isinstance(cell, list):
                if len(cell) != 2 or cell[1] not in KINDS:
                    raise SpecError(f"{where}：表格第 {i + 1} 列第 {j + 1} 欄的 [文字, kind] 不合法：{cell!r}")
            elif not isinstance(cell, str):
                raise SpecError(f"{where}：表格第 {i + 1} 列第 {j + 1} 欄須為字串或 [文字, kind]：{cell!r}")
    for a in kw.get("aligns") or ():
        if a not in ALIGNS:
            raise SpecError(f"{where}：aligns 只能是 {', '.join(ALIGNS)}：{a!r}")


def _height(t: Theme, kw: Mapping[str, Any], share: float) -> float:
    """列高依內容估算，配到的高度是上限。"""
    if not kw.get("rows") or not kw.get("col_w"):
        return share  # 空表格由 draw 回報
    return sum(table_rows(t, kw["rows"], kw["col_w"], share, set(kw.get("highlight") or ()))[1])


_CELL = {"oneOf": [STR, {"type": "array", "prefixItems": [STR, {"enum": list(KINDS)}], "items": False, "minItems": 2}]}


def _floor(t: Theme, kw: Mapping[str, Any], ctx: Context) -> float:
    """每列都只留內容所需（內文用第二階字級）的總高；再矮字就放不下。空表格交給 draw 報出來。"""
    if not kw.get("rows") or not kw.get("col_w"):
        return 0.0
    return sum(table_rows(t, kw["rows"], kw["col_w"], 0.0, set(kw.get("highlight") or ()))[1])


BLOCK = Block(
    name="table",
    fields={"req": ("rows", "col_w"), "opt": ("highlight", "aligns")},
    types={
        "rows": {"type": "array", "minItems": 1, "items": {"type": "array", "items": _CELL}},
        "col_w": {"type": "array", "items": NUM, "minItems": 1},
        "highlight": {"type": "array", "items": INT},
        "aligns": {"type": "array", "items": {"enum": list(ALIGNS)}},
    },
    draw=draw,
    outline=lambda kw: md_table(kw["rows"]),
    check=_check,
    height=_height,
    floor=_floor,
    exhibit=True,
)
