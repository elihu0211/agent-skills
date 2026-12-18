"""簡報品質檢查：零折行、白話命名與文字互壓，讀建好的 `.pptx`。

- `lint_wrap`：以字級與字元寬度估算每段文字，找出會折行、孤字或單行過長的段落。字寬估法見 `measure.py`，
  粗體多估 `bold_extra`；門檻（安全係數、孤字字數）取自設計參數 `design.yml` 的 `lint`。估算不取代轉 PDF 後的逐頁目視。
- `lint_names`：投影片與講稿備註不得出現讀者看不懂的代碼名稱（snake_case 識別字、檔名、路徑與端點，
  加上各簡報自己在規格 `lint.deny` 列出的倉庫與服務代號）。

- `lint_overlap`：同頁兩個形狀裡的字實際占的範圍（由字級、折行、對齊與錨點估出）互相重疊，或字比自己所在的形狀還高、壓到方框的框線；
  不依賴任何區塊的宣告，所以引擎或規格哪裡讓卡片與文字壓在一起、方框被壓到比字矮，都會在這裡被抓到。

三者都回傳違規的 dict 清單（空清單＝通過），由 CLI 與測試共用。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches

from . import design
from .measure import FIELDS, REFLOW, char_em

DEFAULT_PT = 18.0  # run 沒指定字級時的預設
_DEFAULT_MARGIN = Emu(91440)  # 文字框沒指定邊距時，PowerPoint 的預設 0.1 英吋
_INSETS = ("lIns", "rIns")  # bodyPr 的左、右內距屬性


@dataclass(frozen=True)
class _Inherited:
    """placeholder 沒在頁面上指定時，從版面與母片繼承的字級、粗細與左右內距。"""

    size: float = DEFAULT_PT
    bold: bool = False
    left: Emu = _DEFAULT_MARGIN
    right: Emu = _DEFAULT_MARGIN


def _inherited(slide: Any, shape: Any) -> _Inherited:
    """沿 頁面 → 版面 → 母片 查 placeholder 的樣式；不是 placeholder 就回傳預設。"""
    if not getattr(shape, "is_placeholder", False):
        return _Inherited()
    ph = shape.placeholder_format
    layout = slide.slide_layout
    chain = [
        p
        for src in (layout, layout.slide_master)
        for p in src.placeholders
        if p.placeholder_format.idx == ph.idx or p.placeholder_format.type == ph.type
    ]
    elems = [p._element for p in chain]
    is_title = ph.type in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE)
    style = layout.slide_master._element.xpath(f".//p:{'titleStyle' if is_title else 'bodyStyle'}/a:lvl1pPr/a:defRPr")
    defs = [d for e in elems for d in e.xpath(".//a:lstStyle/a:lvl1pPr/a:defRPr")] + style
    size = next((int(d.get("sz")) / 100 for d in defs if d.get("sz")), DEFAULT_PT)
    bold = next((d.get("b") == "1" for d in defs if d.get("b") is not None), False)
    bodies = [b for e in elems for b in e.xpath(".//a:bodyPr")[:1]]
    left, right = (next((Emu(int(v)) for b in bodies if (v := b.get(a)) is not None), _DEFAULT_MARGIN) for a in _INSETS)
    return _Inherited(size, bold, left, right)


_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _para_width_pt(par: Any, bold_extra: float, base: _Inherited) -> tuple[float, float]:
    """回傳（段落估算寬度 pt, 代表字級 pt）。run 沒指定字級與粗細時用繼承值。

    明確換行（`a:br`，或 run 文字裡的換行字元，如表格儲存格與文字框裡寫的 `\\n`）把段落切成幾行，各行分開估寬，
    取最寬的一行：換行前後兩行不是一行。
    """
    lines, size = [0.0], base.size
    for el in par._p:
        if el.tag == f"{_A}br":
            lines.append(0.0)
        elif el.tag == f"{_A}r":
            props = el.find(f"{_A}rPr")
            sz = props.get("sz") if props is not None else None
            size = int(sz) / 100 if sz else size
            b_attr = props.get("b") if props is not None else None
            bold = base.bold if b_attr is None else b_attr in ("1", "true")
            text = "".join(t.text or "" for t in el.findall(f"{_A}t"))
            for k, piece in enumerate(text.replace("\v", "\n").split("\n")):  # run 文字裡的換行字元也是換行
                if k:
                    lines.append(0.0)
                lines[-1] += sum(char_em(c) for c in piece) * size * (1 + bold_extra if bold else 1.0)
    return max(lines), size


def _frame_width_pt(shape: Any, frame: Any, base: _Inherited, box_pad: float = 0.0) -> float:
    """文字框的可用寬：框寬扣掉左右內距。內距讀 bodyPr 的屬性，沒寫就用繼承值；python-pptx 的 `margin_left`
    在沒寫時回傳 OOXML 預設的 0.1 吋，會蓋掉 placeholder 從版面與母片繼承的內距。
    圓角方框（卡片與標籤）置中時不寫內距，仍至少扣 `box_pad`（英吋），字才不會貼到框線。"""
    body = frame._bodyPr
    left, right = (
        Emu(int(v)) if (v := body.get(a)) is not None else d for a, d in zip(_INSETS, (base.left, base.right))
    )
    if shape._element.xpath("p:spPr/a:prstGeom[@prst='roundRect']"):
        left, right = max(left, Inches(box_pad)), max(right, Inches(box_pad))
    return Emu(shape.width - left - right).pt


def _leaves(shapes: Iterable[Any]) -> Iterator[Any]:
    """頁面上的每個形狀，群組拆開到最內層：群組裡的文字框也要檢查。

    回傳 Any：python-pptx 的型別標註把 BaseShape 當成沒有 text_frame 與 table。
    """
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _leaves(shape.shapes)
        else:
            yield shape


def _check_frame(
    no: int,
    label: str,
    frame: Any,
    avail_pt: float,
    slide_w_pt: float,
    left_pt: float,
    wraps: bool,
    cfg: design.Lint,
    safety: float,
    base: _Inherited = _Inherited(),
) -> Iterator[dict[str, Any]]:
    for par in frame.paragraphs:
        text = "".join(r.text for r in par.runs)
        if not text.strip():
            continue
        width, size = _para_width_pt(par, cfg.bold_extra, base)
        if wraps:
            limit = avail_pt * safety
            if width > limit:
                lines = int(width // avail_pt) + 1
                tail = width - (lines - 1) * avail_pt
                kind = "孤字" if lines >= 2 and tail <= cfg.orphan_chars * size else "折行"
                yield {
                    "slide": no,
                    "where": label,
                    "type": kind,
                    "text": text[:40],
                    "width_pt": round(width),
                    "limit_pt": round(limit),
                }
        else:
            # 不折行的單行框（標題、分類標籤）：超過框寬的 single-line 比例就會壓到版心外；不受安全係數影響
            limit = min(avail_pt * cfg.single_line, slide_w_pt - left_pt)
            if width > limit:
                yield {
                    "slide": no,
                    "where": label,
                    "type": "單行過長",
                    "text": text[:40],
                    "width_pt": round(width),
                    "limit_pt": round(limit),
                }


def lint_wrap(path: str | Path, safety: float | None = None) -> list[dict[str, Any]]:
    """找出會折行、孤字或單行過長的段落。`safety` 省略則用集中參數的值。"""
    cfg = design.load().lint
    safety = cfg.safety if safety is None else safety
    prs = Presentation(str(path))
    slide_w_pt = Emu(prs.slide_width or 0).pt
    out: list[dict[str, Any]] = []
    for no, slide in enumerate(prs.slides, 1):
        for shape in _leaves(slide.shapes):
            if shape.name == REFLOW:  # 本來就該自動折行的文字（參考文獻）
                continue
            if shape.has_text_frame:
                frame = shape.text_frame
                base = _inherited(slide, shape)
                out += _check_frame(
                    no,
                    shape.name,
                    frame,
                    _frame_width_pt(shape, frame, base, cfg.box_pad),
                    slide_w_pt,
                    Emu(shape.left or 0).pt,
                    frame.word_wrap is not False,
                    cfg,
                    safety,
                    base,
                )
            elif shape.has_table:
                for r, row in enumerate(shape.table.rows):
                    for c, cell in enumerate(row.cells):
                        width = Emu(shape.table.columns[c].width - cell.margin_left - cell.margin_right).pt
                        out += _check_frame(
                            no,
                            f"表格[{r},{c}]",
                            cell.text_frame,
                            width,
                            slide_w_pt,
                            0,
                            True,
                            cfg,
                            safety,
                        )
    return out


# ---- 白話命名 ----

IDENTIFIER = "識別字（snake_case）"
_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (IDENTIFIER, re.compile(r"(?<![A-Za-z0-9_])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![A-Za-z0-9_])")),
    ("檔案名", re.compile(r"(?<![A-Za-z0-9_-])[\w-]+\.(?:py|toml|ya?ml|sql|env|sh|json|md|ipynb)(?![A-Za-z0-9_])")),
    ("路徑或端點", re.compile(r"(?<![A-Za-z0-9_)）/])/[a-z][a-z0-9_-]*(?:/[A-Za-z0-9_{}.-]+)*")),
    # 口號與職場黑話：改寫成具體的工程與架構陳述（style.md〈去除生成感〉）
    ("口號用語", re.compile(r"賦能|全面升級|一站式|無縫接軌|降本增效|閉環|抓手|底層邏輯|顆粒度|組合拳")),
    # 口語與備忘語：只收幾乎不會誤判的詞（「比對到」「接著劑」「送主管機關備查」不在內），其餘靠 style.md〈書面用語〉目視
    (
        "口語與備忘語",
        re.compile(
            r"照舊|照規矩|弄[錯好丟]|搞[定懂清壞]|[看試查弄跑改]一下|再跑|跑一[次遍]|送來|拿來|接著的(?:動作|步驟|工作|事)"
            r"|還沒|還不能|要盯|盯著|順手|(?:先|才能)對到|供[^，。；\n]{0,6}備查"
        ),
    ),
    # 表情符號：U+1F000 以後的圖形符號，加上 BMP 裡預設以彩色顯示的幾個（✅❌✨❗⭐⚡⏰）；表格常用的 ✓ ✗ 不算
    (
        "表情符號",
        re.compile("[\U0001f000-\U0001faff\ufe0f\u2705\u274c\u274e\u2728\u2753\u2757\u2b50\u26a1\u23f0-\u23f3]"),
    ),
    # 範本或草稿留下的佔位與指示：投影片與講稿都不該有
    ("佔位文字", re.compile(r"換成實際|替換成|請填入|待補|(?i:\bTODO\b|\bTBD\b|lorem ipsum|placeholder)")),
    # 以下只查投影片（`SLIDE_ONLY`）：講稿是口語，「總而言之」「不是…而是…」「下一頁」在口頭說明裡是正常用法
    ("總結套語", re.compile(r"綜上所述|總而言之|總的來說|值得注意的是|不難看出")),
    ("否定對比", re.compile(r"(?:不是|並非|不只是?|不僅(?:僅)?是?)[^。！？\n]{1,40}?[，,；]\s*(?:而是|更是)")),
    # 投影片只寫答案：讀者的問題留在心裡，不寫成問句再自己回答
    # 全形問號，或接在中文後的半形問號（英文書目與網址裡的 ? 不算）
    ("問句", re.compile(r"？|(?<=[\u4e00-\u9fff])\?")),
    (
        "自問自答",
        re.compile(
            r"(?m)^[\s・•]*(?:怎麼看|怎麼辦|怎麼處理|怎麼做|為什麼|為何|如何|答案是|關鍵在於|重點是|原因很簡單|問題來了|你可能會問)"
        ),
    ),
    # 指著頁面本身說話：頁面的內容就是論述，不描述自己
    ("後設描述", re.compile(r"本頁|這一頁|此頁|下圖|上圖|如圖所示|如下所示|以下將|接下來將|本簡報|這份簡報")),
)

#: 只查投影片、不查講稿備註的規則
SLIDE_ONLY = frozenset({"口語與備忘語", "總結套語", "否定對比", "問句", "自問自答", "後設描述"})

#: 標籤式標題：註記、卡片與欄位的標題只是一個代替論點的分類詞（整行就是它），或標題以分類詞加冒號開頭
#: （「請求：」「三案比較：」）。表格儲存格與版面的佔位符（章節標籤、頁尾）不查；圖解的欄名、泳道與分層名稱
#: 本來就是分類詞，所以整行比對只收「已驗證」「選它的理由」這類只會出現在論述位置的詞。
_LABEL = re.compile(
    r"(?:已驗證|未驗證|最大來源|未計入|要留意|注意|重點|結論|說明|小結|總結|備註|優點|缺點"
    r"|選它的理由|要接受的代價|理由|代價)"
)
_LABEL_LINE = re.compile(rf"^{_LABEL.pattern}$")
_LABEL_PREFIX = re.compile(
    r"^(?:請求|結論|重點|說明|注意|小結|總結|背景|目的|目標|問題|方法|做法|現況|成效|比較|摘要|提醒|備註|建議|實測明細|三案比較)[：:]"
)

#: 每種違規的改法
ADVICE = {
    "口號用語": "改寫成具體陳述：做了什麼、在哪一層、量到什麼",
    "口語與備忘語": "改成精準、克制的書面語（照舊→維持原版、還沒→尚未），不改成艱澀文言；見 style.md〈書面用語〉",
    "表情符號": "刪掉；語義用 kind 的顏色與文字表達",
    "總結套語": "刪掉；投影片直接寫結論",
    "否定對比": "直接寫肯定句的結論，不先立一個說法再推翻",
    "粗體標頭條列": "同頁多段「粗體標籤：說明」改成表格（標籤一欄、說明一欄），或卡片的 title 與 body",
    "佔位文字": "換成實際內容；還沒有資料就先問，不留指示也不編造",
    "問句": "改寫成問題的答案：投影片只寫結論與證據，問句留給講稿",
    "自問自答": "刪掉問句式的標籤，直接寫答案（「怎麼看」→ 寫出讀圖得到的結論）",
    "後設描述": "刪掉描述頁面自己的話，直接寫內容的結論",
    "標籤式標題": "標題寫一句帶數字的短結論，不用分類詞當標題或加「X：」前綴",
}

#: 「粗體標籤：說明」的段落在同一頁出現幾段以上就標出（一段開頭的粗體導語不算）
BOLD_LEAD_MAX = 1


def scan_names(text: str, deny: Iterable[str] = (), allow: Iterable[str] = ()) -> list[tuple[str, str]]:
    """一段文字裡的（違規類型, 字串）。`deny` 以字界比對、區分大小寫；`allow` 放行誤報。"""
    hits: list[tuple[str, str]] = []
    for label, pat in _RULES:
        hits += [(label, m.group(0)) for m in pat.finditer(text)]
    for word in deny:
        pat = re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(word) + r"(?![A-Za-z0-9_-])")
        hits += [("倉庫或服務代號", m.group(0)) for m in pat.finditer(text)]
    allowed = set(allow)
    return [(label, hit) for label, hit in hits if hit not in allowed]


def _texts(prs: Any, notes: bool) -> Iterator[tuple[int, str, str]]:
    for no, slide in enumerate(prs.slides, 1):
        for shape in _leaves(slide.shapes):
            if shape.has_text_frame:
                yield no, FIELDS if shape.name == FIELDS else "投影片", shape.text_frame.text
            elif shape.has_table:
                for row in shape.table.rows:
                    for cell in row.cells:
                        yield no, "表格", cell.text_frame.text
        if notes and slide.has_notes_slide:
            yield no, "講稿備註", slide.notes_slide.notes_text_frame.text


def _bold_lead(par: Any) -> str | None:
    """段落是「粗體標籤：說明」就回傳標籤：開頭的粗體 run 以冒號收尾，後面接著非粗體的說明。"""
    runs = [r for r in par.runs if r.text]
    if runs and runs[0].text.strip() in ("", "・", "•", "‧", "-"):  # 條列符號自成一段 run
        runs = runs[1:]
    if len(runs) < 2 or not runs[0].font.bold or runs[1].font.bold:
        return None
    head, rest = runs[0].text.strip(), runs[1].text.lstrip()
    colon = ("：", ":")
    return head if (head.endswith(colon) or rest.startswith(colon)) and len(head) <= 16 else None


def _label_titles(prs: Any) -> Iterator[tuple[int, str]]:
    """標籤式標題：文字框裡整行只是分類詞的段落（佔位符不查），以及以「分類詞：」開頭的段落（含頁標題）。"""
    for no, slide in enumerate(prs.slides, 1):
        for shape in _leaves(slide.shapes):
            if not shape.has_text_frame:
                continue
            title = shape.is_placeholder and shape.placeholder_format.type in (
                PP_PLACEHOLDER.TITLE,
                PP_PLACEHOLDER.CENTER_TITLE,
            )
            if shape.is_placeholder and not title:
                continue
            for par in shape.text_frame.paragraphs:
                line = par.text.strip().lstrip("・•‧-").strip()
                if _LABEL_PREFIX.match(line) or (not title and _LABEL_LINE.match(line)):
                    yield no, line


def _bold_leads(prs: Any) -> Iterator[tuple[int, list[str]]]:
    """每頁「粗體標籤：說明」段落的標籤。"""
    for no, slide in enumerate(prs.slides, 1):
        frames = []
        for shape in _leaves(slide.shapes):
            if shape.has_text_frame:
                frames.append(shape.text_frame)
            elif shape.has_table:
                frames += [cell.text_frame for row in shape.table.rows for cell in row.cells]
        yield no, [h for tf in frames for par in tf.paragraphs if (h := _bold_lead(par))]


def lint_names(
    path: str | Path, deny: Iterable[str] = (), allow: Iterable[str] = (), notes: bool = True
) -> list[dict[str, Any]]:
    """投影片與講稿備註裡的代碼名稱與生成式套路（口號、口語與備忘語、表情符號、佔位文字、總結套語、否定對比、問句、自問自答、
    後設描述、粗體標頭條列、標籤式標題）。"""
    prs = Presentation(str(path))
    out: list[dict[str, Any]] = []
    seen: set[tuple[int, str, str]] = set()
    deny, allow = list(deny), list(allow)
    for no, where, text in _texts(prs, notes):
        for label, hit in scan_names(text, deny, allow):
            if (no, label, hit) in seen or (label in SLIDE_ONLY and where == "講稿備註"):
                continue
            if label == IDENTIFIER and where == FIELDS:  # 資料表與類別圖畫的就是表名與欄名
                continue
            seen.add((no, label, hit))
            out.append({"slide": no, "where": where, "type": label, "text": hit})
    for no, heads in _bold_leads(prs):
        if len(heads) > BOLD_LEAD_MAX:
            out.append({"slide": no, "where": "投影片", "type": "粗體標頭條列", "text": "、".join(heads)})
    for no, line in _label_titles(prs):
        out.append({"slide": no, "where": "投影片", "type": "標籤式標題", "text": line})
    return out


_OVERFLOW_TOL = 0.06  # 英吋：字高出自己的形狀超過它才算（行高估算的誤差不報）
_BORDER_TOL = 0.02  # 英吋：有框線的方框收得更緊，連同行距一起量；再多，字就壓在框線上
_OVERLAP_TOL = 0.02  # 英吋：兩段字的範圍互壓的寬與高都超過它才算（估算與四捨五入的誤差不報）
_EMU = 914400
_Box = tuple[float, float, float, float]  # (左, 上, 右, 下)，英吋


def _bordered(shape: Any) -> bool:
    """畫出框線的形狀：字碰到框線看得見，所以要量得比透明文字框嚴。"""
    return bool(shape._element.xpath("p:spPr/a:ln/a:solidFill"))


def _ink_box(shape: Any, base: _Inherited, cfg: design.Lint, line_em: float, *, spaced: bool = False) -> _Box | None:
    """文字框裡的字實際占的範圍（英吋）：由段落的字級、折行數、對齊與垂直錨點估出，不是形狀的外框。
    `spaced` 把段落的行距倍數也算進高度，量的是排版佔的高度。

    形狀大、字少的卡片只占中間一小塊，掛在卡片角上的徽章因此不算壓到卡片的字；真正的互壓是兩段字疊在一起。
    對齊與錨點沒寫在 XML 裡時照 OOXML 預設（靠左、靠上）；placeholder 的對齊與錨點來自版面，沒有就取整個框。
    """
    frame = shape.text_frame
    if not frame.text.strip() or None in (shape.left, shape.top, shape.width, shape.height):
        return None
    body = frame._bodyPr
    inset = {a: int(v) if (v := body.get(a)) is not None else None for a in ("lIns", "tIns", "rIns", "bIns")}
    left_in = (inset["lIns"] if inset["lIns"] is not None else base.left) / _EMU
    right_in = (inset["rIns"] if inset["rIns"] is not None else base.right) / _EMU
    top_in = (inset["tIns"] if inset["tIns"] is not None else 45720) / _EMU
    bot_in = (inset["bIns"] if inset["bIns"] is not None else 45720) / _EMU
    x0, y0 = shape.left / _EMU, shape.top / _EMU
    w, h = shape.width / _EMU, shape.height / _EMU
    avail_pt = max(1.0, (w - left_in - right_in) * 72)
    wraps = frame.word_wrap is not False
    heights: list[float] = []
    spans: list[tuple[float, float]] = []  # 各段 (起, 止)，英吋，相對於形狀左緣
    placeholder = getattr(shape, "is_placeholder", False)
    for par in frame.paragraphs:
        if not "".join(r.text for r in par.runs).strip():
            continue
        width_pt, size = _para_width_pt(par, cfg.bold_extra, base)
        breaks = 1 + sum(1 for el in par._p if el.tag == f"{_A}br")
        lines = max(breaks, int(width_pt // avail_pt) + 1 if wraps else breaks)
        gap = ((par.space_before or 0) + (par.space_after or 0)) / _EMU
        stretch = par.line_spacing if spaced and isinstance(par.line_spacing, float) else 1.0
        heights.append(lines * size * line_em * stretch / 72.0 + gap)
        shown = min(width_pt / 72.0, w - left_in - right_in) if wraps else width_pt / 72.0
        align = par.alignment
        if align is None and placeholder:
            spans.append((left_in, w - right_in))
            continue
        room = w - left_in - right_in
        if align in (PP_ALIGN.CENTER,):
            start = left_in + (room - shown) / 2
        elif align in (PP_ALIGN.RIGHT,):
            start = left_in + room - shown
        else:
            start = left_in
        spans.append((start, start + shown))
    if not heights:
        return None
    text_h = sum(heights)
    anchor = frame.vertical_anchor
    if anchor is None and placeholder:
        top = top_in
        text_h = h - top_in - bot_in
    elif anchor == MSO_ANCHOR.MIDDLE:
        top = top_in + (h - top_in - bot_in - text_h) / 2
    elif anchor == MSO_ANCHOR.BOTTOM:
        top = h - bot_in - text_h
    else:
        top = top_in
    return (
        x0 + min(a for a, _ in spans),
        y0 + top,
        x0 + max(b for _, b in spans),
        y0 + top + text_h,
    )


def lint_overlap(path: str | Path) -> list[dict[str, Any]]:
    """文字互壓與超出框：回傳違規的頁、文字與大小（英吋）。

    - 互壓（`文字互壓`）：同頁兩個形狀裡的字，實際占的範圍有重疊。
    - 超出框（`文字超出框`）：字的高度比自己所在的形狀還高，溢出上緣或下緣；方框被壓到比字矮就是這樣。

    量的是字（由字級、折行、對齊與錨點估出），不是形狀外框：色塊上的字、掛在卡片角上的徽章都不算互壓。
    不依賴任何區塊的宣告，任何來源的 `.pptx` 都能查；表格與圖表在各自的元件內排版，不在此檢查。
    """
    cfg = design.load().lint
    line_em = design.load().type.line_em
    prs = Presentation(str(path))
    out: list[dict[str, Any]] = []
    for no, slide in enumerate(prs.slides, start=1):
        inks: list[tuple[Any, _Box]] = []
        for shape in _leaves(slide.shapes):
            if not shape.has_text_frame:
                continue
            base, framed = _inherited(slide, shape), _bordered(shape)
            if box := _ink_box(shape, base, cfg, line_em):
                inks.append((shape, box))
                _, top, _, bottom = _ink_box(shape, base, cfg, line_em, spaced=framed) or box
                over = max(bottom - (shape.top + shape.height) / _EMU, shape.top / _EMU - top)  # 字高出上緣或下緣多少
                if over > (_BORDER_TOL if framed else _OVERFLOW_TOL) and not getattr(shape, "is_placeholder", False):
                    out.append(
                        {
                            "slide": no,
                            "where": f"「{_clip(shape.text_frame.text)}」",
                            "type": "文字超出框",
                            "overlap_in": [round(over, 2), 0.0],
                        }
                    )
        for i, (a, ba) in enumerate(inks):
            for b, bb in inks[i + 1 :]:
                w = min(ba[2], bb[2]) - max(ba[0], bb[0])
                h = min(ba[3], bb[3]) - max(ba[1], bb[1])
                if w > _OVERLAP_TOL and h > _OVERLAP_TOL:
                    out.append(
                        {
                            "slide": no,
                            "where": f"「{_clip(a.text_frame.text)}」與「{_clip(b.text_frame.text)}」",
                            "type": "文字互壓",
                            "overlap_in": [round(w, 2), round(h, 2)],
                        }
                    )
    return out


def _clip(text: str, n: int = 12) -> str:
    one = " ".join(text.split())
    return one if len(one) <= n else one[:n] + "…"


def format_wrap(issue: dict[str, Any]) -> str:
    return (
        f"第 {issue['slide']} 頁 {issue['where']}：{issue['type']}"
        f"（估 {issue['width_pt']}pt > 上限 {issue['limit_pt']}pt）「{issue['text']}」"
    )


def format_names(issue: dict[str, Any]) -> str:
    advice = ADVICE.get(issue["type"], "改成白話的功能名稱")
    return f"第 {issue['slide']} 頁 {issue['where']}：{issue['type']}「{issue['text']}」，{advice}"


def format_overlap(issue: dict[str, Any]) -> str:
    w, h = issue["overlap_in"]
    head = f"第 {issue['slide']} 頁 {issue['where']}：{issue['type']}"
    if issue["type"] == "文字超出框":
        return f"{head}（字比框高 {w} 吋），加高方框、縮短文字或減少同頁區塊"
    return f"{head}（重疊 {w}×{h} 吋），拉開區塊、縮短文字或減少同頁區塊"


def issue_lines(
    wrap: Iterable[dict[str, Any]], names: Iterable[dict[str, Any]], overlap: Iterable[dict[str, Any]] = ()
) -> list[str]:
    """三項檢查的違規，每處一行。"""
    return [*map(format_wrap, wrap), *map(format_names, names), *map(format_overlap, overlap)]


def summary_lines(
    wrap: Sequence[dict[str, Any]], names: Sequence[dict[str, Any]], overlap: Sequence[dict[str, Any]] = ()
) -> list[str]:
    """三項檢查各一行總結。"""
    return [
        "折行檢查：" + (f"違規 {len(wrap)} 處" if wrap else "未發現折行風險"),
        "白話與文風：" + (f"違規 {len(names)} 處" if names else "未發現代碼名稱與生成式套路"),
        "文字互壓與超出框：" + (f"違規 {len(overlap)} 處" if overlap else "未發現文字互壓與超出框"),
    ]
