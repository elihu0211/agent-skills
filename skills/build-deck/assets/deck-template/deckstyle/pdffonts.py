"""匯出的 PDF 的字型後處理：內嵌字型瘦身、文字層改回漢字、檢查字型有沒有被換掉。

瘦身：把 PowerPoint 嵌入的 CFF 字型展開共用字形程式（subroutine），只留用到的字。

PowerPoint for Mac 把 OpenType（CFF）字型的子集嵌進 PDF 時，會連整套字型共用的字形程式一起帶上，而且每頁各嵌
一份：2026-12-01 實測一份 19 頁、用 Noto Sans CJK 的簡報匯出 13.4 MB，展開（desubroutinize）後 558 KB，
19 頁逐點相同。展開後每個子集只剩用到字形的輪廓；字形輪廓逐筆不變，畫面與原本相同。

PowerPoint for Windows 則把 TrueType 的中日韓字型整套嵌入（見 `cfffonts`），裁到只剩用到的字、字形編號不變。
其他字型原樣保留。單一字型解析失敗就保留原樣，不讓瘦身弄壞 PDF。

文字層：部首與相容表意文字和一般漢字共用字形，PowerPoint 匯出時常把字形對回部首（「一」記成康熙部首「⼀」），
畫面看不出來，搜尋與複製卻對不上。把字型的 ToUnicode 對應表改回漢字；簡報原稿本來就用到的那些字不動。
"""

from __future__ import annotations

import io
import logging
import re
import unicodedata
import zipfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import fontTools.subset.cff  # noqa: F401 — 註冊 CFFFontSet.desubroutinize
import pikepdf
from fontTools.cffLib import CFFFontSet
from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont
from lxml import etree
from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn

#: FontFile3 裡裝 CFF 的兩種子型別（CID 字型與一般 Type 1 形式）
CFF_SUBTYPES = ("/CIDFontType0C", "/Type1C")

log = logging.getLogger(__name__)

#: 部首補充、康熙部首與相容表意文字
_LOOKALIKE = re.compile("[\u2e80-\u2fdf\uf900-\ufaff]")
#: 部首補充區多半沒有相容分解，NFKC 換不回；兩字一組是「部首、同字形的漢字」（取自 Noto Sans CJK TC 的 cmap）
_PAIRS = (
    "⺂乛⺃乚⺅亻⺇𠘨⺉刂⺋㔾⺍𭕄⺏尣⺐尢⺒巳⺓幺⺔彑⺖忄⺘扌⺙攵⺞歺⺠民⺡氵⺣灬⺤爫⺦丬⺨犭"
    "⺩𤣩⺭礻⺮𥫗⺯糹⺰纟⺱罓⺹耂⺺肀⺽𦥑⺿艹⻂衤⻅见⻇𧢲⻈讠⻉贝⻊𧾷⻋车⻎辶⻐钅⻑長⻒镸⻓长"
    "⻔门⻕𨸏⻖阝⻙韦⻚页⻛风⻜飞⻞𩙿⻠饣⻡𩠐⻢马⻥鱼⻦鸟⻧卤⻨麦⻩黄⻪黾⻫斉⻬齐⻮齿⻰龙⻲亀"
)
_SUPPLEMENT = dict(zip(_PAIRS[::2], _PAIRS[1::2], strict=True))
_BF_BLOCK = re.compile(r"(beginbf(char|range))(.*?)(endbf\2)", re.DOTALL)
_BFCHAR = re.compile(r"(<[0-9A-Fa-f]+>\s*)<([0-9A-Fa-f]+)>")
_BFRANGE = re.compile(r"<([0-9A-Fa-f]+)>(\s*)<([0-9A-Fa-f]+)>(\s*)(<[0-9A-Fa-f]+>|\[[^\]]*\])")


_SUBSET_PREFIX = re.compile(r"^[A-Z]{6}\+")
_CJK = re.compile("[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]")
_LATIN = re.compile("[A-Za-z0-9]")
_SYMBOL_FACE = re.compile(r'<a:sym typeface="([^"+][^"]*)"')


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def embedded_families(pdf: Path) -> list[tuple[str, str]]:
    """PDF 各頁字型資源的（家族, 完整名稱）：去掉子集前綴，轉小寫英數；家族是 PostScript 名稱 `-` 之前的部分。"""
    out: set[tuple[str, str]] = set()
    with pikepdf.open(pdf) as doc:
        for page in doc.pages:
            for font in (page.obj.get("/Resources", {}).get("/Font") or {}).values():
                base = _SUBSET_PREFIX.sub("", str(font.get("/BaseFont", "/"))[1:])
                out.add((_norm(base.split("-")[0]), _norm(base)))
    return sorted(out)


def _theme_fonts(master: Any) -> dict[tuple[str, str], str]:
    """母片佈景主題的字型，鍵是引用名稱裡的（角色, 語系）：`+mj-lt` → ("mj", "lt")。"""
    root = etree.fromstring(master.part.part_related_by(RT.THEME).blob)
    out = {}
    for role, tag in (("mj", "majorFont"), ("mn", "minorFont")):
        for script, kind in (("lt", "latin"), ("ea", "ea")):
            found = root.find(f".//{qn('a:fontScheme')}/{qn(f'a:{tag}')}/{qn(f'a:{kind}')}")
            out[role, script] = "" if found is None else found.get("typeface", "")
    return out


def _placeholder(shapes: Any, match: Callable[[Any], bool]) -> Any | None:
    return next((p._element for p in shapes if match(p.element.ph)), None)


def _master_kind(ph_type: str) -> str:
    """版面與頁面 placeholder 的類型 → 母片上供它繼承的 placeholder 類型。"""
    if ph_type in ("title", "ctrTitle"):
        return "title"
    return ph_type if ph_type in ("dt", "ftr", "sldNum") else "body"


def _inherited_styles(slide: Any, shape: Any | None, defaults: Any | None) -> tuple[list[Any], str]:
    """`shape`（`p:sp`；表格儲存格傳 None）裡的字段沒指名字型時依序查的樣式（各含 `a:lvlNpPr`），以及都沒有時用的
    主題角色。placeholder：本身 → 版面 → 母片 placeholder → 母片文字樣式；其他文字：本身 → 形狀樣式的
    fontRef → 簡報預設文字樣式。"""
    own = [] if shape is None else shape.findall(f"{qn('p:txBody')}/{qn('a:lstStyle')}")
    ref = None if shape is None else shape.find(f"{qn('p:style')}/{qn('a:fontRef')}")
    role = "mj" if ref is not None and ref.get("idx") == "major" else "mn"
    ph = None if shape is None else shape.find(f"{qn('p:nvSpPr')}/{qn('p:nvPr')}/{qn('p:ph')}")
    if ph is None:
        fallback = [] if ref is not None or defaults is None else [defaults]
        return own + fallback, role
    layout = slide.slide_layout
    idx = int(ph.get("idx", "0"))
    on_layout = _placeholder(layout.placeholders, lambda other: other.idx == idx)
    ph_type = ph.get("type")
    if ph_type is None and on_layout is not None:
        ph_type = on_layout.find(f".//{qn('p:ph')}").get("type")
    kind = _master_kind(ph_type or "obj")
    master = layout.slide_master
    on_master = _placeholder(master.placeholders, lambda other: _master_kind(other.get("type", "obj")) == kind)
    styles = own
    if ref is None:
        for element in (on_layout, on_master):
            if element is not None:
                styles += element.findall(f"{qn('p:txBody')}/{qn('a:lstStyle')}")
        name = {"title": "titleStyle", "body": "bodyStyle"}.get(kind, "otherStyle")
        styles += master._element.findall(f"{qn('p:txStyles')}/{qn(f'p:{name}')}")
    return styles, "mj" if kind == "title" and ref is None else role


def _used_faces(pptx: Path) -> Iterator[tuple[str, str]]:
    """投影片上每個字段實際套用的字型：(語系 `latin`／`ea`, 名稱)；只回報字段裡真的有該語系字元的。"""
    prs = Presentation(str(pptx))
    defaults = prs.part._element.find(qn("p:defaultTextStyle"))
    for slide in prs.slides:
        theme = _theme_fonts(slide.slide_layout.slide_master)
        for run in slide._element.iter(qn("a:r"), qn("a:fld")):
            text = run.findtext(qn("a:t")) or ""
            kinds = [kind for kind, chars in (("latin", _LATIN), ("ea", _CJK)) if chars.search(text)]
            if not kinds:
                continue
            paragraph = run.getparent()
            assert paragraph is not None  # 字段一定在段落裡
            props = paragraph.find(qn("a:pPr"))
            level = 1 + int(props.get("lvl", "0") if props is not None else 0)
            shape = next(run.iterancestors(qn("p:sp")), None)
            styles, role = _inherited_styles(slide, shape, defaults)
            for kind in kinds:
                named = [run.find(f"{qn('a:rPr')}/{qn(f'a:{kind}')}")]
                named += [s.find(f"{qn(f'a:lvl{level}pPr')}/{qn('a:defRPr')}/{qn(f'a:{kind}')}") for s in styles]
                face = next(
                    (f.get("typeface", "") for f in named if f is not None),
                    f"+{role}-{'lt' if kind == 'latin' else 'ea'}",
                )
                if face.startswith("+"):
                    face = theme.get((face[1:3], face[4:]), "")
                if face:
                    yield kind, face


def deck_faces(pptx: Path) -> dict[str, str]:
    """簡報實際會用到的字型家族：投影片上每個字段套用的 latin（有英數字才算）與 ea（有中日韓字才算），含從版面、
    母片與佈景主題繼承的；加上投影片裡指名給符號的字型（見 `mathfont`）。傳回 {名稱: 用途}。"""
    faces = {face: "中日韓文字" if kind == "ea" else "英數字" for kind, face in _used_faces(pptx)}
    with zipfile.ZipFile(pptx) as z:
        slides = [z.read(n).decode("utf-8") for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
    return faces | {face: "數學符號" for xml in slides for face in _SYMBOL_FACE.findall(xml)}


def substituted(pptx: Path, pdf: Path, aliases: Mapping[str, str] | None = None) -> list[str]:
    """簡報用到卻沒有內嵌在 `pdf` 的品牌字型：匯出程式找不到字型時會悄悄換成別的（PowerPoint 換成 Arial 或系統黑體、
    LibreOffice 缺字就留空白），畫面照樣出得來，版面卻不是品牌的樣子。`aliases` 是匯出時改用的替身
    （見 `cfffonts`）。回傳缺的字型名稱（空表示都在）。"""
    have = embedded_families(pdf)
    missing = []
    for face in deck_faces(pptx):
        want = _norm((aliases or {}).get(face, face))
        if not any(fam == want or ("-" not in whole and whole.startswith(want)) for fam, whole in have):
            missing.append(face)
    return missing


def _ideographs(dst: str, keep: frozenset[str]) -> str:
    """ToUnicode 的一個目的字串（UTF-16BE 十六進位）→ 部首與相容字換成一般漢字；沒有要換的原樣傳回。"""
    text = bytes.fromhex(dst).decode("utf-16-be")
    new = "".join(
        c if c in keep or not _LOOKALIKE.match(c) else _SUPPLEMENT.get(c) or unicodedata.normalize("NFKC", c)
        for c in text
    )
    return dst if new == text else new.encode("utf-16-be").hex()


def unfold_cmap(cmap: str, keep: frozenset[str] = frozenset()) -> str:
    """ToUnicode 對應表裡指向部首與相容字的項目改指一般漢字；`keep` 裡的字不動。"""

    def ranged(entry: re.Match[str]) -> str:
        lo, gap1, hi, gap2, dst = entry.groups()
        head = f"<{lo}>{gap1}<{hi}>{gap2}"
        if dst.startswith("["):
            return head + re.sub(r"<([0-9A-Fa-f]+)>", lambda m: f"<{_ideographs(m[1], keep)}>", dst)
        # 單一起始值代表「依序加一」：範圍裡只要有一個要換，換完就不連續了，改寫成逐一列出
        start = dst[1:-1]
        run = [f"{int(start, 16) + i:0{len(start)}x}" for i in range(int(hi, 16) - int(lo, 16) + 1)]
        new = [_ideographs(value, keep) for value in run]
        if new == run:
            return entry[0]
        return head + (f"<{new[0]}>" if len(new) == 1 else "[" + " ".join(f"<{v}>" for v in new) + "]")

    def block(found: re.Match[str]) -> str:
        begin, kind, body, end = found.groups()
        if kind == "char":
            return begin + _BFCHAR.sub(lambda m: f"{m[1]}<{_ideographs(m[2], keep)}>", body) + end
        return begin + _BFRANGE.sub(ranged, body) + end

    return _BF_BLOCK.sub(block, cmap)


def restore_ideographs(pdf: Path, pptx: Path) -> int:
    """就地把 `pdf` 文字層裡的部首與相容字改回一般漢字；`pptx`（原稿）用到的不動。回傳改了幾份對應表。"""
    with zipfile.ZipFile(pptx) as z:
        source = "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml"))
    keep = frozenset(_LOOKALIKE.findall(source))
    changed = 0
    with pikepdf.open(pdf) as doc:
        for obj in doc.objects:
            if not isinstance(obj, pikepdf.Dictionary) or "/ToUnicode" not in obj:
                continue
            stream = obj["/ToUnicode"]
            old = stream.read_bytes().decode("latin-1")
            new = unfold_cmap(old, keep)
            if new != old:
                stream.write(new.encode("latin-1"))
                changed += 1
        if not changed:
            return 0
        tmp = pdf.with_name(pdf.stem + ".text" + pdf.suffix)
        doc.save(tmp, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    tmp.replace(pdf)
    return changed


@contextmanager
def _quiet_fonttools() -> Iterator[None]:
    """展開時 fontTools 的提示（如忽略 FontBBox）不是錯誤；只在瘦身期間壓到 ERROR，結束還原。"""
    logger = logging.getLogger("fontTools")
    level = logger.level
    logger.setLevel(logging.ERROR)
    try:
        yield
    finally:
        logger.setLevel(level)


def desubroutinized(data: bytes) -> bytes:
    """一份裸 CFF 字型 → 展開共用字形程式、丟掉程式表後的 CFF。"""
    owner = TTFont(recalcBBoxes=False)  # cffLib 編譯時要一個字型物件來讀設定，裸 CFF 沒有，給一個空的
    cff = CFFFontSet()
    cff.decompile(io.BytesIO(data), owner)
    cff.desubroutinize()
    out = io.BytesIO()
    cff.compile(out, owner)
    return out.getvalue()


def _used_codes(doc: pikepdf.Pdf) -> dict[tuple[int, int], set[int]] | None:
    """每個雙位元組（Identity-H）字型在全部內容串流裡用到的代碼，鍵是字型物件的編號。有串流讀不了就回 None。"""
    streams = [(page, page.obj.get("/Resources")) for page in doc.pages]
    streams += [
        (obj, obj.get("/Resources"))
        for obj in doc.objects
        if isinstance(obj, pikepdf.Stream) and (obj.get("/Subtype") == "/Form" or obj.get("/PatternType") == 1)
    ]
    used: dict[tuple[int, int], set[int]] = {}
    for stream, resources in streams:
        fonts = (resources or {}).get("/Font") or {}
        try:
            instructions = pikepdf.parse_content_stream(stream)
        except pikepdf.PdfError:
            return None
        current: set[int] | None = None
        for operands, operator in instructions:
            op = str(operator)
            if op == "Tf":
                font = fonts.get(str(operands[0]))
                if font is None:
                    return None
                current = used.setdefault(font.objgen, set()) if font.get("/Encoding") == "/Identity-H" else None
            elif current is not None and op in ("Tj", "TJ", "'", '"'):
                shown = operands[-1] if op != "TJ" else operands[0]
                for piece in shown if op == "TJ" else [shown]:
                    if isinstance(piece, pikepdf.String):
                        raw = bytes(piece)
                        current.update(int.from_bytes(raw[i : i + 2], "big") for i in range(0, len(raw), 2))
    return used


def subset_truetype(data: bytes, glyphs: set[int]) -> bytes:
    """TrueType 字型只留 `glyphs` 這些編號的字形，編號不變（PDF 的代碼就是字形編號）。"""
    font = TTFont(io.BytesIO(data))
    options = Options()
    options.retain_gids = True
    options.notdef_outline = True
    options.layout_features = []
    options.drop_tables += ["GSUB", "GPOS", "GDEF", "BASE"]
    subsetter = Subsetter(options)
    subsetter.populate(gids=sorted(g for g in glyphs | {0} if g < font["maxp"].numGlyphs))
    subsetter.subset(font)
    out = io.BytesIO()
    font.save(out)
    return out.getvalue()


def _shrink_truetype(doc: pikepdf.Pdf) -> bool:
    """PowerPoint 把 TrueType 的中日韓字型整套嵌進 PDF（一份簡報兩個粗細約 22 MB）：裁到只剩用到的字。"""
    used = _used_codes(doc)
    if used is None:
        return False
    wanted: dict[tuple[int, int], tuple[pikepdf.Object, set[int]]] = {}
    unsafe: set[tuple[int, int]] = set()
    for obj in doc.objects:
        if not isinstance(obj, pikepdf.Dictionary) or obj.get("/Type") != "/Font":
            continue
        # 同一份字型檔常同時給簡單字型（英數）與 Type0 用；簡單字型的代碼不是字形編號，這種字型檔整份保留
        if obj.get("/Subtype") == "/TrueType":
            stream = obj.get("/FontDescriptor", {}).get("/FontFile2")
            if stream is not None:
                unsafe.add(stream.objgen)
        if obj.get("/Subtype") != "/Type0":
            continue
        descendant = obj["/DescendantFonts"][0]
        stream = descendant.get("/FontDescriptor", {}).get("/FontFile2")
        if stream is None:
            continue
        if obj.get("/Encoding") != "/Identity-H":
            unsafe.add(stream.objgen)
            continue
        if descendant.get("/CIDToGIDMap", pikepdf.Name("/Identity")) != pikepdf.Name("/Identity"):
            unsafe.add(stream.objgen)
            continue
        wanted.setdefault(stream.objgen, (stream, set()))[1].update(used.get(obj.objgen, ()))
    changed = False
    for key, (stream, glyphs) in wanted.items():
        if key in unsafe:
            continue
        data = stream.read_bytes()
        try:
            new = subset_truetype(data, glyphs)
        except Exception as exc:  # noqa: BLE001 — 同 CFF：讀不了就保留原樣
            log.warning("內嵌的 TrueType 字型裁不了，保留原樣：%s", exc)
            continue
        if len(new) < len(data):
            stream.write(new)
            stream.Length1 = len(new)
            changed = True
    return changed


def compact(pdf: Path) -> tuple[int, int]:
    """就地瘦身 `pdf` 的內嵌 CFF 與 TrueType 字型；回傳 (原本位元組, 瘦身後位元組)。變小才寫回。"""
    before = pdf.stat().st_size
    changed = False
    with pikepdf.open(pdf) as doc, _quiet_fonttools():
        changed = _shrink_truetype(doc)
        for obj in doc.objects:
            if not isinstance(obj, pikepdf.Dictionary) or obj.get("/Type") != "/FontDescriptor":
                continue
            stream = obj.get("/FontFile3")
            if stream is None or stream.get("/Subtype") not in CFF_SUBTYPES:
                continue
            data = stream.read_bytes()
            try:
                new = desubroutinized(data)
            except Exception as exc:  # noqa: BLE001 — 單一字型讀不了就保留原樣，不讓瘦身弄壞 PDF
                log.warning("%s 的內嵌字型 %s 讀不了，保留原樣：%s", pdf.name, obj.get("/FontName"), exc)
                continue
            if len(new) < len(data):
                stream.write(new)
                changed = True
        if not changed:
            return before, before
        tmp = pdf.with_name(pdf.stem + ".compact" + pdf.suffix)
        doc.save(tmp, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    if tmp.stat().st_size < before:
        tmp.replace(pdf)
    else:
        tmp.unlink()
    return before, pdf.stat().st_size
