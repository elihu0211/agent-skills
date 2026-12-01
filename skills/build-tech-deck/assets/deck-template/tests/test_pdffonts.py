"""PDF 內嵌字型瘦身：CFF 子集展開共用字形程式後輪廓逐筆不變、沒用到的程式被丟掉；沒有 CFF 的 PDF 不動。

字型用 fontTools 現場造：一個字形呼叫一段全域字形程式，另掛一批沒人用的程式，模擬 PowerPoint for Mac
把整套共用程式跟著子集一起嵌入的情形。PDF 用 pikepdf 現場組，不依賴 PowerPoint。
"""

from __future__ import annotations

import io
from pathlib import Path

import pikepdf
import pytest
from fontTools.cffLib import CFFFontSet
from fontTools.fontBuilder import FontBuilder
from fontTools.misc.psCharStrings import T2CharString
from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTFont

from deckstyle import pdffonts

GSUBR_BIAS = 107  # 全域程式少於 1240 段時，callgsubr 的索引偏移


def _cff(unused_subrs: int = 50) -> bytes:
    """裸 CFF：字形 a 經 callgsubr 畫一個方框；另掛 `unused_subrs` 段沒人呼叫的長程式。"""
    fb = FontBuilder(1000, isTTF=False)
    fb.setupGlyphOrder([".notdef", "a"])
    fb.setupCharacterMap({ord("a"): "a"})
    box = T2CharString(program=[-GSUBR_BIAS, "callgsubr", "endchar"])
    fb.setupCFF("Probe-Regular", {"FullName": "Probe"}, {".notdef": T2CharString(program=["endchar"]), "a": box}, {})
    fb.setupHorizontalMetrics({".notdef": (500, 0), "a": (500, 0)})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupOS2()
    fb.setupPost()
    gsubrs = fb.font["CFF "].cff.GlobalSubrs
    gsubrs.append(T2CharString(program=[100, 100, "rmoveto", 200, 0, 0, 200, -200, 0, "rlineto", "return"]))
    for i in range(unused_subrs):
        gsubrs.append(T2CharString(program=[*([i, i + 1, "rlineto"] * 40), "return"]))
    buf = io.BytesIO()
    fb.save(buf)
    return TTFont(io.BytesIO(buf.getvalue())).getTableData("CFF ")


def _parse(data: bytes) -> CFFFontSet:
    cff = CFFFontSet()
    cff.decompile(io.BytesIO(data), TTFont(recalcBBoxes=False))
    return cff


def _outlines(data: bytes) -> list[tuple[str, tuple[object, ...]]]:
    pen = RecordingPen()
    _parse(data)[0].CharStrings["a"].draw(pen)
    return pen.value


def _pdf(path: Path, font: bytes | None) -> Path:
    """一頁的 PDF；給了 `font` 就把它當 Type1C 嵌進頁面資源。"""
    doc = pikepdf.new()
    page = doc.add_blank_page()
    if font is not None:
        descriptor = doc.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.FontDescriptor,
                FontName=pikepdf.Name("/Probe-Regular"),
                FontFile3=doc.make_stream(font, Subtype=pikepdf.Name.Type1C),
            )
        )
        page.Resources = pikepdf.Dictionary(
            Font=pikepdf.Dictionary(
                F1=pikepdf.Dictionary(
                    Type=pikepdf.Name.Font,
                    Subtype=pikepdf.Name.Type1,
                    BaseFont=pikepdf.Name("/Probe-Regular"),
                    FontDescriptor=descriptor,
                )
            )
        )
    doc.save(path)
    return path


def _embedded(path: Path) -> bytes:
    with pikepdf.open(path) as doc:
        return bytes(doc.pages[0].Resources.Font.F1.FontDescriptor.FontFile3.read_bytes())


def test_desubroutinized_keeps_outlines_and_drops_unused_programs() -> None:
    data = _cff()
    new = pdffonts.desubroutinized(data)
    assert _outlines(new) == _outlines(data)
    assert len(_parse(new).GlobalSubrs) == 0
    assert len(new) < len(data) / 5


def test_embedded_cff_is_rewritten_smaller_and_still_parses(tmp_path: Path) -> None:
    data = _cff()
    pdf = _pdf(tmp_path / "deck.pdf", data)
    before, after = pdffonts.compact(pdf)
    assert after < before
    assert pdf.stat().st_size == after
    embedded = _embedded(pdf)
    assert _outlines(embedded) == _outlines(data)
    assert len(_parse(embedded).GlobalSubrs) == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["deck.pdf"]  # 中繼檔不留


def test_pdf_without_cff_fonts_is_left_byte_for_byte(tmp_path: Path) -> None:
    pdf = _pdf(tmp_path / "plain.pdf", None)
    original = pdf.read_bytes()
    assert pdffonts.compact(pdf) == (len(original), len(original))
    assert pdf.read_bytes() == original


def test_unreadable_font_is_kept_as_is_and_named(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    pdf = _pdf(tmp_path / "broken.pdf", b"not a cff font")
    pdffonts.compact(pdf)
    assert _embedded(pdf) == b"not a cff font"
    assert "Probe-Regular" in caplog.text
