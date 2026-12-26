"""CFF 字型的 TrueType 替身：只挑沒有 TrueType 版的家族、轉出的字型外框與名稱正確、副本改指替身；內嵌字型裁字不改編號。"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pikepdf
import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

from deckstyle import cfffonts, pdffonts

FAMILY = "Test Sans CJK"
ORDER = [".notdef", "a", "b"]


def _triangle(pen: T2CharStringPen | TTGlyphPen) -> None:
    pen.moveTo((100, 0))
    pen.lineTo((500, 0))
    pen.lineTo((300, 700))
    pen.closePath()


def _font(path: Path, *, cff: bool, style: str = "Regular") -> Path:
    fb = FontBuilder(1000, isTTF=not cff)
    fb.setupGlyphOrder(ORDER)
    fb.setupCharacterMap({ord("a"): "a", ord("b"): "b"})
    if cff:
        charstrings = {}
        for name in ORDER:
            pen = T2CharStringPen(600, None)
            _triangle(pen)
            charstrings[name] = pen.getCharString()
        fb.setupCFF("TestSansCJK", {}, charstrings, {})
    else:
        glyphs = {}
        for name in ORDER:
            tt = TTGlyphPen(None)
            _triangle(tt)
            glyphs[name] = tt.glyph()
        fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics(dict.fromkeys(ORDER, (600, 100)))
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": FAMILY, "styleName": style})
    fb.setupOS2()
    fb.setupPost()
    fb.save(path)
    return path


def test_only_cff_only_families_need_a_twin(tmp_path: Path) -> None:
    regular = _font(tmp_path / "a.otf", cff=True)
    assert cfffonts.cff_sources({FAMILY}, [regular]) == {FAMILY: {"Regular": regular}}
    assert cfffonts.cff_sources({"Other"}, [regular]) == {}
    assert cfffonts.cff_sources({FAMILY}, [regular, _font(tmp_path / "b.ttf", cff=False)]) == {}


def test_to_truetype_renames_and_converts(tmp_path: Path) -> None:
    target = tmp_path / "twin.ttf"
    cfffonts.to_truetype(_font(tmp_path / "a.otf", cff=True, style="Bold"), target, FAMILY + " TT")
    font = TTFont(target)
    assert "glyf" in font and "CFF " not in font
    assert font["name"].getDebugName(1) == FAMILY + " TT"
    assert font["name"].getDebugName(6) == "TestSansCJKTT-Bold"
    assert font["glyf"]["a"].numberOfContours == 1


def test_retarget_rewrites_only_named_typefaces(tmp_path: Path) -> None:
    deck = tmp_path / "d.pptx"
    with zipfile.ZipFile(deck, "w") as z:
        z.writestr("ppt/theme/theme1.xml", f'<a:ea typeface="{FAMILY}"/><a:t>{FAMILY}</a:t>')
    cfffonts.retarget(deck, {FAMILY: FAMILY + " TT"})
    with zipfile.ZipFile(deck) as z:
        xml = z.read("ppt/theme/theme1.xml").decode()
    assert f'typeface="{FAMILY} TT"' in xml and f"<a:t>{FAMILY}</a:t>" in xml


def test_subset_truetype_keeps_glyph_ids(tmp_path: Path) -> None:
    data = _font(tmp_path / "a.ttf", cff=False).read_bytes()
    font = TTFont(io.BytesIO(pdffonts.subset_truetype(data, {2})))
    order = font.getGlyphOrder()
    assert len(order) == 3
    assert font["glyf"][order[2]].numberOfContours == 1
    assert font["glyf"][order[1]].numberOfContours == 0


def _pdf(path: Path, data: bytes, *, with_simple_font: bool) -> Path:
    """一頁 PDF：Type0 字型只畫代碼 2；`with_simple_font` 時同一份字型檔另有一個簡單字型。"""
    doc = pikepdf.new()
    doc.add_blank_page()
    file = doc.make_stream(data)
    descriptor = doc.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.FontDescriptor, FontFile2=file))
    cid = pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.CIDFontType2, FontDescriptor=descriptor)
    fonts = pikepdf.Dictionary(
        F1=doc.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Font,
                Subtype=pikepdf.Name.Type0,
                Encoding=pikepdf.Name("/Identity-H"),
                DescendantFonts=[doc.make_indirect(cid)],
            )
        )
    )
    if with_simple_font:
        fonts.F2 = doc.make_indirect(
            pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.TrueType, FontDescriptor=descriptor)
        )
    doc.pages[0].obj.Resources = pikepdf.Dictionary(Font=fonts)
    doc.pages[0].obj.Contents = doc.make_stream(b"BT /F1 12 Tf <0002> Tj ET")
    doc.save(path)
    return path


def _contours(pdf: Path) -> list[int]:
    with pikepdf.open(pdf) as doc:
        descriptor = doc.pages[0].obj.Resources.Font.F1.DescendantFonts[0].FontDescriptor
        font = TTFont(io.BytesIO(descriptor.FontFile2.read_bytes()))
    return [font["glyf"][name].numberOfContours for name in font.getGlyphOrder()]


@pytest.mark.parametrize(("with_simple_font", "kept"), [(False, [1, 0, 1]), (True, [1, 1, 1])])
def test_compact_keeps_fonts_shared_with_simple_fonts(tmp_path: Path, with_simple_font: bool, kept: list[int]) -> None:
    data = _font(tmp_path / "a.ttf", cff=False).read_bytes()
    pdf = _pdf(tmp_path / "a.pdf", data, with_simple_font=with_simple_font)
    pdffonts.compact(pdf)
    assert _contours(pdf) == kept
