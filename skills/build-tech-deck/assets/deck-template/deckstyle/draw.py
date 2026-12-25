"""繪製原語：文字、線、圓角卡片、無框註記、徽章、膠囊與註記疊放。區塊（`blocks/`）的形狀多由這裡畫；原生表格、圖表、圖片與
自動折行的文字框沒有對應的原語，區塊直接用 python-pptx。

每個函式的第一個參數是 `Theme`：色票、線寬、字級都從它取，沒有模組層級的全域設定。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn

from ._brand_common import contrast_ratio
from .measure import line_height, text_em, wrap_count
from .spec import SEMANTIC, SpecError, as_lines
from .theme import Theme
from .units import Inches, Pt, adjustment

# ---- 文字 ----

_BOLD = re.compile(r"\*\*(.+?)\*\*")


def runs(t: Theme, par: Any, text: str, size: float, color: RGBColor, bold: bool = False, keep: bool = False) -> None:
    """支援 **粗體** 標記解析：粗體文字凸顯，其餘保留指定色。字型繼承主題，語言標 `t.lang`。

    換行寫成段內換行（`a:br`）：換行字元留在 run 文字裡時，LibreOffice 只把最後一行照段落對齊，前面幾行靠左。
    """
    title_text = (t.accent_text, t.tones["green"].text)  # 這兩種標題色的卡片裡，粗體改墨色
    for i, part in enumerate(_BOLD.split(text)):
        for k, piece in enumerate(part.split("\n")):
            if k:
                par.add_line_break()
            if not piece:
                continue
            r = par.add_run()
            r.text = piece
            r._r.get_or_add_rPr().set("lang", t.lang)  # 語言標記：拼字檢查與朗讀依它選語言
            r.font.size = Pt(size)
            is_bold = bold or (i % 2 == 1)
            r.font.bold = is_bold
            if is_bold and not keep and color in title_text:
                r.font.color.rgb = t.ink  # 標題色卡片裡的粗體段落改墨色；keep=True（語義儲存格）保留語義色
            elif is_bold and color == t.cards["solid_dark"].ink:
                r.font.color.rgb = t.white  # 墨底卡片的內文是淺灰，粗體段落改白字
            else:
                r.font.color.rgb = color


def alt_text(shape: Any, text: str) -> None:
    """圖片、圖表、表格的替代文字（螢幕閱讀器朗讀；寫在 cNvPr 的 descr）。"""
    shape._element.xpath(".//p:cNvPr")[0].set("descr", text)


def plain_box(slide: Any, x: float, y: float, w: float, h: float, anchor: MSO_ANCHOR | None = None) -> Any:
    """沒有內距、會折行的空文字框；`anchor` 省略時不寫垂直對齊。"""
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    if anchor is not None:
        tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    return tb


def text_box(
    t: Theme,
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    paras: str | Sequence[str],
    *,
    size: float,
    color: RGBColor | None = None,
    bold: bool = False,
    align: PP_ALIGN = PP_ALIGN.LEFT,
    anchor: MSO_ANCHOR = MSO_ANCHOR.TOP,
    bullet: bool = False,
    space: float = 4,
    line_spacing: float | None = None,
) -> Any:
    color = color or t.ink
    tb = plain_box(slide, x, y, w, h, anchor)
    tf = tb.text_frame
    items = [paras] if isinstance(paras, str) else list(paras)
    for i, text in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(space if i < len(items) - 1 else 0)
        p.line_spacing = t.type.line_spacing if line_spacing is None else line_spacing
        runs(t, p, ("・" + text) if bullet else text, size, color, bold)
    return tb


# ---- 線 ----


def seg(
    t: Theme,
    slide: Any,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    color: RGBColor | None = None,
    weight: float | None = None,
    dash: bool = False,
    arrow: bool = True,
    start_arrow: bool = False,
) -> Any:
    """繪製由 (x1, y1) 指向 (x2, y2) 的直線或箭頭連線；沒給顏色就是 `design.yml` 一般連線（`forward`）的顏色；`arrow` 是終點箭頭，`start_arrow` 另在起點加箭頭。"""
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = color or edge_style(t, None)[0]
    c.line.width = Pt(weight if weight is not None else t.line_strong)
    if dash:
        c.line.dash_style = MSO_LINE.DASH
    # OOXML 規定 headEnd（起點）排在 tailEnd（終點）之前
    for tag, wanted in (("a:headEnd", start_arrow), ("a:tailEnd", arrow)):
        if wanted:
            ln = c.line._get_or_add_ln()
            for old in ln.findall(qn(tag)):
                ln.remove(old)
            ln.append(ln.makeelement(qn(tag), {"type": "triangle", "w": "med", "len": "med"}))
    return c


def line(
    t: Theme,
    slide: Any,
    x: float,
    y: float,
    w: float,
    color: RGBColor | None = None,
    weight: float | None = None,
    vertical: bool = False,
    h: float = 0.0,
) -> Any:
    """水平線（寬 w）；vertical=True 時是高 h 的垂直線。預設是細分隔線。"""
    return seg(
        t,
        slide,
        x,
        y,
        x + (0 if vertical else w),
        y + (h if vertical else 0),
        color=color or t.rule,
        weight=weight if weight is not None else t.line_hair,
        arrow=False,
    )


def hatch(t: Theme, slide: Any, x: float, y: float, w: float, h: float, pitch: float | None = None) -> None:
    """斜線底紋：由左下往右上的細線，裁在框內；`pitch` 是相鄰兩線的水平間距（英吋），預設 `box.hatch`。"""
    pitch = pitch or t.box.hatch
    k = -h
    while k < w:
        s0, s1 = max(0.0, -k), min(h, w - k)
        if s1 - s0 > 0.02:
            seg(t, slide, x + k + s0, y + h - s0, x + k + s1, y + h - s1, color=t.rule, weight=t.line_hair, arrow=False)
        k += pitch


# ---- 形狀 ----


def _shape(
    slide: Any,
    mso: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    fill: RGBColor | None,
    line_color: RGBColor | None,
    weight: float,
    dash: bool = False,
) -> Any:
    """帶填色與框線的形狀；fill 或 line_color 為 None 表示無填色或無框線。`dash` 把框線改虛線。"""
    sh = slide.shapes.add_shape(mso, Inches(x), Inches(y), Inches(w), Inches(h))
    if fill is None:
        sh.fill.background()
    else:
        sh.fill.solid()
        sh.fill.fore_color.rgb = fill
    if line_color is None:
        sh.line.fill.background()
    else:
        sh.line.color.rgb = line_color
        sh.line.width = Pt(weight)
        if dash:
            sh.line.dash_style = MSO_LINE.DASH
    sh.shadow.inherit = False
    return sh


def rect(
    t: Theme,
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    fill: RGBColor | None = None,
    line_color: RGBColor | None = None,
    weight: float | None = None,
    dash: bool = False,
) -> Any:
    weight = weight if weight is not None else t.line_normal
    return _shape(slide, MSO_SHAPE.RECTANGLE, x, y, w, h, fill, line_color, weight, dash=dash)


def _rounded(
    t: Theme,
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    fill: RGBColor,
    line_color: RGBColor,
    weight: float,
    dash: bool = False,
) -> Any:
    """圓角矩形：半徑取自設計參數（design.yml 的 geometry.radius-pt）。"""
    sh = _shape(slide, MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h, fill, line_color, weight, dash=dash)
    sh.adjustments[0] = adjustment(min(0.5, t.radius_pt / 72.0 / max(0.01, min(w, h))))
    return sh


def outline(
    t: Theme, slide: Any, mso: Any, x: float, y: float, w: float, h: float, kind: str, *, dash: bool = False
) -> Any:
    """只畫外形的語義形狀（填色與框線同 `card` 的 kind），文字另用 `card(..., bare=True)` 疊上去。"""
    spec = t.cards.get(kind, t.cards["gray"])
    return _shape(slide, mso, x, y, w, h, spec.fill, spec.line, spec.weight, dash=dash or spec.dash)


def _insets(tf: Any, pad_x: float, top: float, bottom: float, *, align: PP_ALIGN, valign: MSO_ANCHOR) -> None:
    """設方框的文字內距（英吋）：置中的方向不寫內距，只留上下的差額（徽章把字往下推時才有）。

    左右等寬的內距不影響置中的位置，但 macOS 預覽會把內距算兩次，字就偏向右下。不寫內距，每種程式都排在正中間；
    字離框線的距離由排版估寬與零折行檢查（`design.yml` 的 `lint.box-pad`）守住。
    """
    if valign == MSO_ANCHOR.MIDDLE:
        spare = min(top, bottom)
        top, bottom = top - spare, bottom - spare
    if align == PP_ALIGN.CENTER:
        pad_x = 0.0
    tf.margin_left = tf.margin_right = Inches(pad_x)
    tf.margin_top, tf.margin_bottom = Inches(top), Inches(bottom)


def center_text(t: Theme, shape: Any, text: str, size: float, color: RGBColor) -> None:
    """在形狀正中央寫一行粗體字：不留內距、不折行（徽章、標籤、熱圖的格子）。"""
    tf = shape.text_frame
    tf.word_wrap = False
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    runs(t, p, text, size, color, bold=True)


def badge(
    t: Theme,
    slide: Any,
    cx: float,
    cy: float,
    text: str,
    *,
    d: float,
    fs: float,
    fill: RGBColor | None = None,
    ink: RGBColor | None = None,
    line_color: RGBColor | None = None,
) -> Any:
    """繪製圓形序號或狀態徽章（置中於 cx, cy），直徑 `d` 英吋、字級 `fs` pt。"""
    fill = fill or t.ink
    sh = _shape(slide, MSO_SHAPE.OVAL, cx - d / 2, cy - d / 2, d, d, fill, line_color or fill, t.line_normal)
    center_text(t, sh, text, fs, ink or t.white)
    return sh


def pill_w(t: Theme, text: str) -> float:
    """節點圖上的膠囊徽章放得下這些字的寬（英吋）：全形字算 1.35、半形算 0.72 個 0.11 吋的字寬，兩側共留 `diagram.pill-pad`。"""
    return t.diagram.pill_pad + 0.11 * sum(1.35 if ord(c) > 127 else 0.72 for c in text)


def pill(t: Theme, slide: Any, x: float, y: float, w: float, h: float, text: str, *, kind: str, fs: float) -> Any:
    """繪製狀態標籤：圓角取 geometry.radius-pt（2px 以內），不做膠囊形。"""
    spec = t.cards.get(kind, t.cards["gray"])
    sh = _rounded(t, slide, x, y, w, h, spec.fill, spec.line, t.line_normal)
    center_text(t, sh, text, fs, spec.head)
    return sh


def card(
    t: Theme,
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    kind: str,
    title: str,
    body: str | Sequence[str] | None = None,
    *,
    tfs: float,
    bfs: float,
    bullet: bool = False,
    valign: MSO_ANCHOR = MSO_ANCHOR.TOP,
    pad_x: float | None = None,
    pad_y: float | None = None,
    en: str | None = None,
    en_inline: bool = False,
    pad_top: float | None = None,
    align: PP_ALIGN = PP_ALIGN.LEFT,
    dash: bool = False,
    line_color: RGBColor | None = None,
    diamond: bool = False,
    bare: bool = False,
) -> Any:
    """繪製單一語義卡片：圓角、細線、語義強調色。

    `en` 是標題下一行較小的英文名稱（中英並列的專有名詞，如「生產系譜」下的 Production Genealogy）：
    字級是字級表最小一階（`type.label`）、不加粗、灰字（深底卡片用內文色），與標題之間不留段距。
    `en_inline` 把它接在標題同一行的後面（隔一個全形空白），給高度不夠的圖省一行。
    `pad_top` 單獨指定上邊界（英吋），預設同 `pad_y`；卡片上緣疊著徽章時，用它把文字推到徽章下方。
    `align` 是標題、英文名與內文共用的水平對齊。`dash` 把外框改虛線（如無狀態節點池的分組框）；
    中性 `kind`（如 gray）的框線很淺，虛線看不清楚，這類情形用 `line_color` 另外指定框線色。
    `diamond` 改畫流程圖的判斷菱形：色票與文字排法同卡片；文字放在菱形中央、寬為 `w - 2 * pad_x` 的透明方框，回傳該方框。
    `bare` 只畫文字：透明、無框的方框，字色照 `kind`；流程圖的其他符號先用 `outline` 畫外形，再把字疊在符號的內框。
    """
    pad_x, pad_y = t.box.pad_x if pad_x is None else pad_x, t.box.pad_y if pad_y is None else pad_y
    spec = t.cards.get(kind, t.cards["gray"])
    border = line_color or spec.line
    dash = dash or spec.dash
    if diamond:
        # PowerPoint 與 LibreOffice 會把菱形的文字框先內縮成內接矩形（寬高各一半）再套內距，字會被擠成一行一字。
        # 菱形只畫外形，文字放在疊在上面的透明方框：方框寬就是文字可用寬，零折行檢查量到的也是這個寬。
        _shape(slide, MSO_SHAPE.DIAMOND, x, y, w, h, spec.fill, border, spec.weight, dash=dash)
        sh = _shape(slide, MSO_SHAPE.RECTANGLE, x + pad_x, y, w - 2 * pad_x, h, None, None, 0)
        pad_x = 0.0
    elif bare:
        sh = _shape(slide, MSO_SHAPE.RECTANGLE, x, y, w, h, None, None, 0)
    else:
        sh = _rounded(t, slide, x, y, w, h, spec.fill, border, spec.weight, dash=dash)
    tf = sh.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = valign
    _insets(tf, pad_x, pad_y if pad_top is None else pad_top, pad_y, align=align, valign=valign)

    items = as_lines(body)
    if title:
        p0 = tf.paragraphs[0]
        p0.alignment = align
        p0.space_after = Pt(t.type.para_gap if items and (en_inline or not en) else 0)
        p0.line_spacing = t.type.title_spacing
        runs(t, p0, title, tfs, spec.head, bold=True)
        small = spec.ink if kind == "solid_dark" else t.muted
        if en and en_inline:
            runs(t, p0, "\u3000" + en, t.type.label, small)
        elif en:
            pe = tf.add_paragraph()
            pe.alignment = align
            pe.space_after = Pt(t.type.para_gap if items else 0)
            pe.line_spacing = t.type.en_spacing
            runs(t, pe, en, t.type.label, small)
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if (i == 0 and not title) else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(t.type.para_gap if i < len(items) - 1 else 0)
        p.line_spacing = t.type.body_spacing
        runs(t, p, ("・" + item) if bullet else item, bfs, spec.ink, bold=False)
    return sh


def card_text_height(
    t: Theme,
    w: float,
    title: str,
    body: str | Sequence[str] | None,
    tfs: float,
    bfs: float,
    bullet: bool = False,
    pad_x: float | None = None,
    en: str | None = None,
    en_inline: bool = False,
    title_cut: float = 0.0,
) -> float:
    """`card` 以這些參數排版後，文字佔的高度（英吋）；折行與段距照 `card` 的規則估，偏保守。

    `title_cut` 是標題右側讓給判定徽章的寬度（`note` 的 `badge`），只縮標題的折行寬度，內文不受影響。
    """
    inner = w - 2 * (t.box.pad_x if pad_x is None else pad_x)
    items = as_lines(body)
    lh = lambda size, spacing: line_height(size, t.type.line_em, spacing)
    total = 0.0
    if title:
        if en and en_inline:
            title_cut, en = title_cut + (1 + text_em(en)) * t.type.label / 72, None
        total += wrap_count(title, tfs * (1 + t.lint.bold_extra), inner - title_cut) * lh(tfs, t.type.title_spacing)
        total += t.type.para_gap / 72.0 if items and not en else 0.0
        if en:
            en_size = t.type.label
            total += wrap_count(en, en_size, inner) * lh(en_size, t.type.en_spacing)
            total += t.type.para_gap / 72.0 if items else 0.0
    for i, item in enumerate(items):
        total += wrap_count(("・" + item) if bullet else item, bfs, inner) * lh(bfs, t.type.body_spacing)
        total += t.type.para_gap / 72.0 if i < len(items) - 1 else 0.0
    return total


# ---- 版面分割與疊放 ----


def split(start: float, total: float, n: int, gap: float) -> list[tuple[float, float]]:
    """把長度 total 等分成 n 格、格距 gap；回傳每格的（起點, 長度）。水平與垂直共用。"""
    size = (total - gap * (n - 1)) / n
    return [(start + i * (size + gap), size) for i in range(n)]


def note_color(t: Theme, kind: str | None) -> RGBColor:
    """註記上緣線的顏色：語義 kind（含 `_fill`）取色族本色，`dark`、`solid_dark` 取墨色，其餘（gray、white）是中性灰線。"""
    base = (kind or "gray").removesuffix("_fill")
    if base in t.tones:
        return t.tones[base].line
    return t.ink if base in ("dark", "solid_dark") else t.muted


def badge_reserve(t: Theme, text: str, tfs: float) -> tuple[float, float, float]:
    """註記標題右側判定徽章的（寬, 高, 標題要讓出的寬度），單位英吋。

    徽章字級用 `type.label`、粗體；高度取一行字加上下各 0.03 吋，不高過標題那一行，才能與標題第一行置中對齊。
    """
    fs = min(t.type.label, tfs)
    w = text_em(text) * fs * (1 + t.lint.bold_extra) / 72 + t.box.tag_pad
    h = min(line_height(fs, t.type.line_em, 1.0) + 0.06, line_height(tfs, t.type.line_em, t.type.title_spacing))
    return w, h, w + t.box.tag_gap


def note_height(
    t: Theme, w: float, it: Mapping[str, Any], tfs: float, bfs: float, *, bullet: bool = False, rule: bool = True
) -> float:
    """`note` 以這些參數排版後佔的高度（英吋），含上緣線到標題的距離；有 `badge` 時標題讓出徽章的寬度。"""
    cut = badge_reserve(t, it["badge"], tfs)[2] if it.get("badge") else 0.0
    text_h = card_text_height(t, w, it["title"], it.get("body"), tfs, bfs, bullet, pad_x=0, title_cut=cut)
    return (t.box.note_rule if rule else 0.0) + text_h


def note(
    t: Theme,
    slide: Any,
    x: float,
    y: float,
    w: float,
    it: Mapping[str, Any],
    *,
    tfs: float,
    bfs: float,
    bullet: bool = False,
    rule: bool = True,
) -> float:
    """一則註記：語義色的上緣細線、標題與說明，不畫外框、不填底；回傳佔的高度（英吋）。

    `it` 是規格裡的一則：`title` 與選填的 `kind`、`body`、`badge`。文字卡片一律畫成註記：方框只會把空白框起來，
    還和圖表搶視線。`rule=False` 不畫上緣線（已有連線指過來的說明，如分層圖右側）。`badge` 是標題右側的判定徽章
    （如「未達標」）：顏色跟著 `kind`，與標題第一行垂直置中；標題的折行寬度先扣掉徽章，兩者不會互壓。
    """
    kind, badge = it.get("kind"), it.get("badge")
    if rule:
        line(t, slide, x, y, w, color=note_color(t, kind), weight=t.line_strong)
    top = t.box.note_rule if rule else 0.0
    th = note_height(t, w, it, tfs, bfs, bullet=bullet, rule=False)
    tf = plain_box(slide, x, y + top, w, th).text_frame
    items = as_lines(it.get("body"))
    p0 = tf.paragraphs[0]
    p0.space_after = Pt(t.type.para_gap if items else 0)
    p0.line_spacing = t.type.title_spacing
    bw, bh, cut = badge_reserve(t, badge, tfs) if badge else (0.0, 0.0, 0.0)
    if badge:
        p0._p.get_or_add_pPr().set("marR", str(Inches(cut)))  # 標題段右側讓出徽章，內文段不受影響
    runs(t, p0, it["title"], tfs, t.ink, bold=True)
    for i, item in enumerate(items):
        p = tf.add_paragraph()
        p.space_after = Pt(t.type.para_gap if i < len(items) - 1 else 0)
        p.line_spacing = t.type.body_spacing
        runs(t, p, ("・" + item) if bullet else item, bfs, t.ink, bold=False)
    if badge:
        by = y + top + (line_height(tfs, t.type.line_em, t.type.title_spacing) - bh) / 2
        pill(t, slide, x + w - bw, by, bw, bh, badge, kind=pill_kind(kind), fs=min(t.type.label, tfs))
    return top + th


def _stack_text_h(t: Theme, w: float, items: Sequence[Mapping[str, Any]], bullet: bool) -> float:
    """論證欄各則註記的高度合計（英吋），不含則與則之間的距離。"""
    return sum(note_height(t, w, it, t.type.panel_title, t.type.panel_body, bullet=bullet) for it in items)


def stack_need(t: Theme, w: float, items: Sequence[Mapping[str, Any]], bullet: bool) -> float:
    """寬 w 的論證欄由上往下疊放這些註記，至少要多高（英吋）：各則的高度加上則與則之間的最小距離。

    `card_stack` 放不下就停在建置、各區塊靠它向引擎宣告最矮能畫多高（`Block.floor`），兩處同一個算法。
    """
    return _stack_text_h(t, w, items, bullet) + t.gaps.notes_min * max(0, len(items) - 1)


def stack_too_tall(need: float, room: float) -> SpecError:
    """右側卡片疊起來比能用的高度還高：區塊畫卡片時與向引擎宣告下限時共用同一句，改法一致。"""
    return SpecError(
        f"右側卡片疊起來至少要 {need:.2f} 吋，這裡只有 {room:.2f} 吋，放不下會壓到彼此：縮短卡片文字、拿掉一張卡片，"
        "或減少同頁其他區塊"
    )


def card_stack(
    t: Theme,
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    items: Sequence[Mapping[str, Any]],
    bullet: bool,
) -> None:
    """在 (x, y, w, h) 內由上往下疊放論證註記（右側論證欄），貼著圖表上緣排，讀者的視線從圖直接走到解讀。

    間距是 `t.gaps.notes`，放不下時縮到剛好放得下，最小 `t.gaps.notes_min`；連最小距離都放不下就停在建置（`stack_need`）。
    """
    need = stack_need(t, w, items, bullet)
    if h < need - 1e-6:
        raise stack_too_tall(need, h)
    room = h - _stack_text_h(t, w, items, bullet)
    step = min(t.gaps.notes, room / (len(items) - 1)) if len(items) > 1 else 0.0
    for it in items:
        y += note(t, slide, x, y, w, it, tfs=t.type.panel_title, bfs=t.type.panel_body, bullet=bullet) + step


# ---- 依 kind 取色 ----


def edge_style(t: Theme, kind: str | None) -> tuple[RGBColor, bool]:
    """連線的（顏色, 是否虛線），取自 `design.yml` 的 `edges`；沒寫 kind 就是 `forward`。"""
    style = t.design.edges[kind or "forward"]
    return t.edge_tone(style.tone), style.dash


def edge_label_color(t: Theme, kind: str | None) -> RGBColor:
    """連線標籤的字色：小字要 4.5:1，本色如綠只有 3.6:1，所以語義色取 `-text` 深色
    （藍、綠的粗體再由 `runs` 轉成墨色），其餘同線色。"""
    tone = t.design.edges[kind or "forward"].tone
    return t.tones[tone].text if tone in t.tones else t.edge_tone(tone)


def kind_line(t: Theme, kind: str | None) -> RGBColor:
    """語義 kind 的線色；其餘（含 dark）用墨色。"""
    return t.tones[kind].line if kind is not None and kind in t.tones else t.ink


def kind_head(t: Theme, kind: str | None) -> RGBColor:
    """語義 kind 的白底小字色；其餘用墨色。"""
    return t.tones[kind].text if kind is not None and kind in t.tones else t.ink


def best_ink(t: Theme, fill: RGBColor) -> RGBColor:
    """寫在 `fill` 底色上的字色：墨色與白色中對比較高的那個。"""
    return max((t.ink, t.white), key=lambda c: contrast_ratio(f"#{c}", f"#{fill}"))


def badge_look(t: Theme, kind: str | None) -> dict[str, RGBColor]:
    """圓形徽章的底色、字色與外框，直接傳給 `badge`。語義卡片取 `-text` 深色配白字（要 4.5:1，本色如綠、琥珀不到），
    其餘用墨色；實心墨底上的徽章反白成白底墨字，三個顏色一起換，少換一個數字就隱形。"""
    if kind == "solid_dark":
        return {"fill": t.white, "ink": t.ink, "line_color": t.ink}
    base = (kind or "").removesuffix("_fill")
    fill = t.tones[base].text if base in t.tones else t.ink
    return {"fill": fill, "ink": t.white, "line_color": fill}


def pill_kind(kind: str | None) -> str:
    """節點上膠囊徽章的樣式：語義色用淡底，其餘用墨底。"""
    base = (kind or "").removesuffix("_fill")
    return f"{base}_fill" if base in SEMANTIC else "solid_dark"
