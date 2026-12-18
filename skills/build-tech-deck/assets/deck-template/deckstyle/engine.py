"""版面配置與整份簡報的產出：由宣告式規格直接畫出 PPTX。

每一頁建在 `template.py` 產生的具名版面上：標題、章節標籤、頁尾與頁碼是真正的 placeholder，
繪圖原語（`draw.py`）與區塊（`blocks/`：架構拓撲、跨泳道時序、量化長條、原生圖表、大數字、表格…）畫在其上。
本檔負責一頁一頁的版面配置（`Deck`）與由規格產出整份簡報（`render`、`build`）。
規格寫錯（欄位缺漏、未知區塊、邊引用不存在的節點、內容超出頁面…）丟 `SpecError`，訊息帶頁碼與區塊名稱。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from lxml import etree
from pptx.oxml import parse_xml
from pptx.util import Inches

from . import config, mathfont, template
from . import cover as cover_figure
from . import legend as legend_mod
from .blocks import REGISTRY, Context, floor_height, planned_height
from .draw import text_box
from .spec import SpecError, slides_of, validate
from .theme import Theme

__all__ = ["Deck", "SpecError", "build", "render"]

_TRANSITIONS = {
    "fade": '<p:transition xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" spd="med"><p:fade/></p:transition>',
}
_OVERFLOW_TOLERANCE = 0.02  # 英吋（約 1.5 pt）：容許浮點與手調的微小誤差，再多就是規格寫太滿
_NSDECL = (
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
)


def _context(t: Theme, main: Sequence[tuple[str, dict[str, Any]]], assets: Path, avail: float = math.inf) -> Context:
    """同一頁疊放的區塊共用的欄寬：右側卡片欄取最寬者，橫條圖的類別標籤欄取最寬者，
    讓卡片左緣與長條起點上下對齊。"""
    blocks = [(REGISTRY[k], kw) for k, kw in main]
    side = max((b.side(t, kw) for b, kw in blocks if b.side), default=0.0)
    label = max((b.label(t, kw) for b, kw in blocks if b.label), default=0.0)
    return Context(assets=assets, side_min=side, label_min=label, avail=avail)


def _blame(
    main: Sequence[tuple[str, dict[str, Any]]], heights: Sequence[float], shares: Sequence[float] | None = None
) -> str:
    """超出可用範圍時點名占高度的區塊：由高到矮列出各區塊的高度；畫出來比配到的高的（內容撐開了）註明配到多少。"""
    parts = []
    for i in sorted(range(len(main)), key=lambda i: -heights[i])[:4]:
        grown = f"，配到 {shares[i]:.2f}" if shares is not None and heights[i] > shares[i] + _OVERFLOW_TOLERANCE else ""
        parts.append(f"{main[i][0]} {heights[i]:.2f} in{grown}")
    return "、".join(parts)


def _floors(t: Theme, main: Sequence[tuple[str, dict[str, Any]]], ctx: Context, where: str = "") -> list[float]:
    """各區塊最矮能畫到多高（`Block.floor`）。比整頁還高的下限由區塊自己拋出具體的改法，這裡補上頁碼與區塊名。"""
    out = []
    for kind, kw in main:
        try:
            out.append(floor_height(t, kind, kw, ctx))
        except SpecError as e:
            raise SpecError(f"{where}的 {kind} 區塊：{e}") from None
    return out


def _shares(
    t: Theme,
    main: Sequence[tuple[str, dict[str, Any]]],
    avail: float,
    gap: float,
    floors: Sequence[float],
    where: str = "",
) -> list[float]:
    """各區塊配到的高度：`fixed` 的區塊（banner）照自己的內容高度，其餘區塊在剩下的高度裡取同一個水位 L，
    區塊的高度是 `max(下限, 水位 L 下它畫得出的高度)`，各區塊加起來剛好用完剩下的高度。

    這個解唯一：每個區塊的高度隨 L 單調不減，水位用二分法求。依內容取高度的區塊（表格、流程、卡片…）
    在 L 夠高時只拿自己要的、其餘讓給撐滿配額的區塊（圖表、截圖、架構圖…）；L 低於內容的下限時拿下限，
    所以內容取高度的區塊不會被均分壓成放不下，撐得開的區塊也不會在別人用不完時空著。沒有任何區塊宣告下限
    且都撐滿配額時，就是均分。

    各區塊的下限加起來比剩下的高度還高，頁面不可能放得下：直接停在建置並點名占高度的區塊，不畫出疊在一起的頁面。
    """
    fixed = {i: planned_height(t, k, kw, avail) for i, (k, kw) in enumerate(main) if REGISTRY[k].placement == "fixed"}
    rem = max(0.5, avail - sum(fixed.values()) - gap * max(0, len(main) - 1))
    flowing = [i for i in range(len(main)) if i not in fixed]
    need = sum(floors[i] for i in flowing)
    if need > rem + _OVERFLOW_TOLERANCE:
        total = need + sum(fixed.values()) + gap * max(0, len(main) - 1)
        raise SpecError(
            f"{where}：區塊疊起來最矮也要 {total:.2f} in，超出可用範圍（{avail:.2f} in）："
            f"{_blame(main, [floors[i] if i in flowing else fixed[i] for i in range(len(main))])}；減少區塊、精簡內容或拆頁"
        )

    def at(level: float) -> dict[int, float]:
        return {i: max(floors[i], planned_height(t, *main[i], level)) for i in flowing}

    out = at(rem)  # 水位拉到頂都放得下：各取自己要的，沒有誰需要讓
    if sum(out.values()) > rem + 1e-9:
        lo, hi = 0.0, rem
        for _ in range(48):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if sum(at(mid).values()) <= rem else (lo, mid)
        out = at(lo)
    return [fixed[i] if i in fixed else out[i] for i in range(len(main))]


def _shift(shapes: Sequence[Any], dy: float) -> None:
    """把剛畫好的區塊整組往下移 dy 英吋（小於 0.01 吋不動）。"""
    if dy < 0.01:
        return
    off = Inches(dy)
    for sh in shapes:
        sh.top = sh.top + off


def _placeholder(slide: Any, idx: int) -> Any | None:
    return next((p for p in slide.placeholders if p.placeholder_format.idx == idx), None)


def _set_text(t: Theme, ph: Any, text: str) -> None:
    """寫入 placeholder：`\\n` 是同一段內的換行；字級、粗細與顏色繼承版面。"""
    par = ph.text_frame.paragraphs[0]
    for i, part in enumerate(text.split("\n")):
        if i:
            par.add_line_break()
        run = par.add_run()
        run.text = part
        run._r.get_or_add_rPr().set("lang", t.lang)


def _fill(t: Theme, slide: Any, idx: int, text: str) -> None:
    """填版面上的 placeholder；沒有內容就移除它，不留下「按一下以新增文字」的空框。"""
    ph = _placeholder(slide, idx)
    if ph is None:
        return
    if text:
        _set_text(t, ph, text)
    else:
        ph._element.getparent().remove(ph._element)


def _narrow(slide: Any, idx: int, w: float) -> None:
    """把版面帶來的 placeholder 在這一頁縮到 w 英吋寬，位置與高度照版面（四個值要一起寫，少一個就變 0）。"""
    ph = _placeholder(slide, idx)
    if ph is None:
        return
    left, top, height = ph.left, ph.top, ph.height
    ph.left, ph.top, ph.width, ph.height = left, top, Inches(w), height


def _fill_meta(t: Theme, slide: Any, meta: str) -> None:
    """底部說明：每行一段，第一行是署名（版面第一層樣式），其餘行用第二層樣式。"""
    ph = _placeholder(slide, template.IDX_META)
    lines = [ln for ln in meta.split("\n") if ln.strip()]
    if ph is None or not lines:
        _fill(t, slide, template.IDX_META, "")
        return
    tf = ph.text_frame
    for i, text in enumerate(lines):
        par = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        par.level = min(i, 1)
        run = par.add_run()
        run.text = text
        run._r.get_or_add_rPr().set("lang", t.lang)


class Deck:
    def __init__(
        self, t: Theme, short_title: str, assets: Path | None = None, legend: Mapping[str, str] | None = None
    ) -> None:
        """`assets` 是簡報目錄：規格裡的圖片路徑相對於它（省略則用目前目錄）。`legend` 是整份共用的圖例（見 `legend.py`）。"""
        self.t = t
        self.prs = template.build(t)
        self.layouts = {layout.name: layout for layout in self.prs.slide_layouts}
        self.short = short_title
        self.assets = assets or Path.cwd()
        self.legend = legend or {}
        self.n = 0

    # ---- 頁面骨架 ----

    def _new(self, layout: str, title: str, notes: str = "") -> Any:
        self.n += 1
        s = self.prs.slides.add_slide(self.layouts[layout])
        if xml := _TRANSITIONS.get(self.t.page.transition):
            s._element.append(etree.fromstring(xml))
        assert s.shapes.title is not None  # 每個內容與封面版面都有標題 placeholder
        _set_text(self.t, s.shapes.title, title)
        if notes:
            frame = s.notes_slide.notes_text_frame
            assert frame is not None  # 剛建立的備註頁一定有文字框
            frame.text = notes
        return s

    def _footer(self, s: Any) -> None:
        """頁尾文字與頁碼：版面 placeholder 的頁面版本。頁碼是欄位，換頁序會自動更新。"""
        if not self.t.page.footer:
            return
        lang = self.t.lang
        tree = s.shapes._spTree
        ftr_id = s.shapes._next_shape_id
        tree.append(
            parse_xml(
                f'<p:sp {_NSDECL}><p:nvSpPr><p:cNvPr id="{ftr_id}" name="頁尾"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
                f'<p:nvPr><p:ph type="ftr" sz="quarter" idx="{template.IDX_FTR}"/></p:nvPr></p:nvSpPr><p:spPr/>'
                f'<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="{lang}"/><a:t>{escape(self.short)}</a:t></a:r></a:p></p:txBody></p:sp>'
            )
        )
        tree.append(
            parse_xml(
                f'<p:sp {_NSDECL}><p:nvSpPr><p:cNvPr id="{ftr_id + 1}" name="頁碼"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
                f'<p:nvPr><p:ph type="sldNum" sz="quarter" idx="{template.IDX_SLDNUM}"/></p:nvPr></p:nvSpPr><p:spPr/>'
                f'<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:fld id="{{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}}" type="slidenum">'
                f'<a:rPr lang="{lang}"/><a:t>{self.n}</a:t></a:fld></a:p></p:txBody></p:sp>'
            )
        )

    # ---- 頁面 ----

    def cover(
        self,
        title: str,
        subtitle: str,
        category: str,
        meta: str = "",
        notes: str = "",
        figure: Mapping[str, Any] | None = None,
    ) -> None:
        """封面：眉標、靠下對齊的大標題、限寬副標，左下署名；不畫分隔線。

        宣告 `cover-figure` 時用分割封面版面：文字留在左側 `frame.cover-split`，右側淡底面板畫架構縮影。
        """
        t, lay = self.t, self.t.layout
        s = self._new("Split Cover" if figure else "Title Slide", title, notes)
        _fill(t, s, template.IDX_SUB, subtitle)
        _fill(t, s, template.IDX_REF, category)
        _fill_meta(t, s, meta)
        if figure:
            cover_figure.draw(t, s, lay.slide_w * t.frame.cover_split, lay.slide_w, figure)

    def divider(self, title: str, sub: str = "", ref: str = "", notes: str = "") -> None:
        """章節分隔頁：章號小標、章名大字、一句說明。"""
        s = self._new("Section Header", title, notes)
        _fill(self.t, s, template.IDX_SUB, sub)
        _fill(self.t, s, template.IDX_REF, ref)
        self._footer(s)

    def closing(self, title: str, sub: str = "", meta: str = "", notes: str = "") -> None:
        """結語頁：一句話（謝謝、歡迎提問）加聯絡資訊，版型同封面。"""
        s = self._new("Closing", title, notes)
        _fill(self.t, s, template.IDX_SUB, sub)
        _fill_meta(self.t, s, meta)

    def slide(
        self,
        ref: str,
        title: str,
        blocks: Sequence[tuple[str, dict[str, Any]]],
        notes: str = "",
        source: str = "",
        lede: str = "",
    ) -> None:
        """內容頁：區塊依序疊放、整組垂直置中，`note` 釘在內容區底部；有 `source` 時資料來源釘在內容區最下緣，
        每頁同一位置，內容區與 `note` 一起上移 `layout.source-h`；有 `lede` 時標題下多一行資料列，內容區上緣下移 `layout.lede-h`。"""
        t, lay = self.t, self.t.layout
        s = self._new("Title Only", title, notes)
        _fill(t, s, template.IDX_REF, ref)
        where = f"第 {self.n} 頁「{title}」"
        try:
            ref_room = legend_mod.draw(t, s, self.legend, blocks, ref)
        except SpecError as e:
            raise SpecError(f"{where}：{e}") from None
        if ref_room is not None:
            _narrow(s, template.IDX_REF, ref_room)
        main = [b for b in blocks if REGISTRY[b[0]].placement != "bottom"]
        tail = [b for b in blocks if REGISTRY[b[0]].placement == "bottom"]  # 驗證保證最多一個
        tail_h = (lay.note_h + lay.gap) if tail else 0.0
        bottom = lay.bottom - (lay.source_h if source else 0.0)
        top = lay.top + (lay.lede_h if lede else 0.0)
        avail = bottom - top - tail_h

        diagrams = sum(REGISTRY[k].links for k, _ in main)
        gap = max(lay.gap, t.diagram.row_gap) if diagrams > 1 else lay.gap  # 兩張圖解疊放：間距不小於圖內的列距
        ctx = _context(t, main, self.assets, avail)
        floors = _floors(t, main, ctx, where)
        shares = _shares(t, main, avail, gap, floors, where)
        first = len(s.shapes)
        y = top
        used_by: list[float] = []
        for (kind, kw), share in zip(main, shares, strict=True):
            try:
                h = REGISTRY[kind].draw(t, s, y, share, ctx, **kw)
            except SpecError as e:
                raise SpecError(f"{where}的 {kind} 區塊：{e}") from None
            used_by.append(h)
            y += h + gap
        used = y - gap - top if main else 0.0
        if used > avail + _OVERFLOW_TOLERANCE:
            raise SpecError(
                f"{where}：內容畫到 y={top + used:.2f} in，超出可用範圍（到 {top + avail:.2f} in）："
                f"{_blame(main, used_by, shares)}；減少區塊、精簡內容或拆頁"
            )
        _shift(list(s.shapes)[first:], (avail - used) / 2)  # 內容比可用高度矮時整組垂直置中

        for kind, kw in tail:
            REGISTRY[kind].draw(t, s, bottom - lay.note_h, lay.note_h, ctx, **kw)
        if lede:
            box = text_box(
                t, s, lay.left, t.frame.lede_y, lay.width, lay.lede_h, lede, size=t.type.lede, color=t.gray, space=0
            )
            box.name = "標題下資料列"
        if source:
            pad = lay.source_h - t.type.source / 72 * t.type.line_em
            box = text_box(
                t,
                s,
                lay.left,
                lay.bottom - lay.source_h + pad,
                lay.width,
                lay.source_h - pad,
                source,
                size=t.type.source,
                color=t.gray,
                space=0,
            )
            box.name = "資料來源"
        self._footer(s)

    def save(self, path: str | Path) -> None:
        mathfont.apply(self.prs, mathfont.face_of(self.t.brand.fonts))
        self.prs.save(str(path))


def render(spec: Mapping[str, Any], base_dir: Path | None = None, theme: Theme | None = None) -> Deck:
    """由規格產出簡報。`base_dir` 是簡報目錄：規格裡的圖片路徑相對於它，品牌（`_brand.yml`）也從這裡往上找。

    `theme` 省略時由 `base_dir`（或目前目錄）往上找品牌。先 `validate` 再畫，錯誤都是 `SpecError`。
    """
    validate(spec)
    base = Path(base_dir) if base_dir else None
    lang = spec.get("lang", config.DEFAULT_LANG)
    t = theme or Theme.load(base, lang)
    d = Deck(t, spec["short_title"], base, spec.get("legend"))
    authors = config.normalize_authors(spec["author"])
    d.cover(
        title=spec["title"],
        subtitle=spec["subtitle"],
        category=spec["category"],
        meta=spec.get("meta", config.signature(authors)),  # 封面預設署名：姓名一行、單位一行；日期放文件屬性
        notes=spec.get("notes", ""),
        figure=spec.get("cover_figure"),
    )
    for page in slides_of(spec):
        match page["type"]:
            case "divider":
                d.divider(page["title"], page["sub"], page["ref"], page["notes"])
            case "closing":
                d.closing(page["title"], page["sub"], page["meta"], page["notes"])
            case _:
                d.slide(page["ref"], page["title"], page["blocks"], page["notes"], page["source"], page["lede"])
    props = d.prs.core_properties
    props.title = str(spec["title"]).replace("\n", "")
    props.author = config.author_names(authors)
    if date := spec.get("date"):  # 有日期就固定建立與修改時間，同一份規格每次建出同樣的文件屬性
        try:
            props.created = props.modified = datetime.fromisoformat(str(date))
        except ValueError:
            raise SpecError(f"date 須為 YYYY-MM-DD：{date!r}") from None
    return d


def build(spec: Mapping[str, Any], out: str | Path, base_dir: Path | None = None, theme: Theme | None = None) -> int:
    """產出並存檔，回傳頁數。"""
    d = render(spec, base_dir, theme)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    d.save(out)
    return d.n
