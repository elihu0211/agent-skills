"""PDF 內嵌字型瘦身：把 PowerPoint 嵌入的 CFF 字型展開共用字形程式（subroutine），只留用到的字。

PowerPoint for Mac 把 OpenType（CFF）字型的子集嵌進 PDF 時，會連整套字型共用的字形程式一起帶上，而且每頁各嵌
一份：2026-12-01 實測一份 19 頁、用 Noto Sans CJK 的簡報匯出 13.4 MB，展開（desubroutinize）後 558 KB，
19 頁逐點相同。展開後每個子集只剩用到字形的輪廓；字形輪廓逐筆不變，畫面與原本相同。

只處理 `FontFile3` 的 CFF 字型；TrueType 或其他字型原樣保留。單一字型解析失敗就保留原樣，不讓瘦身弄壞 PDF。
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import fontTools.subset.cff  # noqa: F401 — 註冊 CFFFontSet.desubroutinize
import pikepdf
from fontTools.cffLib import CFFFontSet
from fontTools.ttLib import TTFont

#: FontFile3 裡裝 CFF 的兩種子型別（CID 字型與一般 Type 1 形式）
CFF_SUBTYPES = ("/CIDFontType0C", "/Type1C")

log = logging.getLogger(__name__)


_SUBSET_PREFIX = re.compile(r"^[A-Z]{6}\+")
_CJK = re.compile("[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]")
_LATIN = re.compile("[A-Za-z0-9]")
_THEME_FACE = re.compile(r'<a:(latin|ea) typeface="([^"+][^"]*)"')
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


def deck_faces(pptx: Path) -> dict[str, str]:
    """簡報實際會用到的字型家族：佈景主題的英數 latin 與中日韓 ea（有中日韓字才要求 ea，有英數字才要求 latin），
    加上投影片裡指名給符號的字型（見 `mathfont`）。傳回 {名稱: 用途}。"""
    with zipfile.ZipFile(pptx) as z:
        theme = z.read("ppt/theme/theme1.xml").decode("utf-8")
        slides = [z.read(n).decode("utf-8") for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
    text = "".join("".join(re.findall(r"<a:t>([^<]*)</a:t>", xml)) for xml in slides)
    need = {"latin": bool(_LATIN.search(text)), "ea": bool(_CJK.search(text))}
    faces = {
        face: "中日韓文字" if kind == "ea" else "英數字"
        for kind, face in _THEME_FACE.findall(theme)
        if need[kind] and face
    }
    return faces | {face: "數學符號" for xml in slides for face in _SYMBOL_FACE.findall(xml)}


def substituted(pptx: Path, pdf: Path) -> list[str]:
    """簡報用到卻沒有內嵌在 `pdf` 的品牌字型：匯出程式找不到字型時會悄悄換成別的（PowerPoint 換成 Arial 或系統黑體、
    LibreOffice 缺字就留空白），畫面照樣出得來，版面卻不是品牌的樣子。回傳缺的字型名稱（空表示都在）。"""
    have = embedded_families(pdf)
    missing = []
    for face in deck_faces(pptx):
        want = _norm(face)
        if not any(fam == want or ("-" not in whole and whole.startswith(want)) for fam, whole in have):
            missing.append(face)
    return missing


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


def compact(pdf: Path) -> tuple[int, int]:
    """就地瘦身 `pdf` 的內嵌 CFF 字型；回傳 (原本位元組, 瘦身後位元組)。變小才寫回。"""
    before = pdf.stat().st_size
    changed = False
    with pikepdf.open(pdf) as doc, _quiet_fonttools():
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
