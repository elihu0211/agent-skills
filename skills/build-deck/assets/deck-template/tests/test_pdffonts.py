"""PDF 內嵌字型瘦身：CFF 子集展開共用字形程式後輪廓逐筆不變、沒用到的程式被丟掉；沒有 CFF 的 PDF 不動。

字型用 fontTools 現場造：一個字形呼叫一段全域字形程式，另掛一批沒人用的程式，模擬 PowerPoint for Mac
把整套共用程式跟著子集一起嵌入的情形。PDF 用 pikepdf 現場組，不依賴 PowerPoint。
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pikepdf
import pytest
from fontTools.cffLib import CFFFontSet
from fontTools.fontBuilder import FontBuilder
from fontTools.misc.psCharStrings import T2CharString
from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTFont
from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn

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


# ---- 品牌字型有沒有真的內嵌 ----


def _pdf_with_fonts(path: Path, *base_fonts: str) -> Path:
    """只含字型資源名稱的 PDF（不帶字形資料）：夠驗證「內嵌了哪些家族」。"""
    pdf = pikepdf.Pdf.new()
    page = pdf.add_blank_page()
    fonts = {
        f"/F{i}": pikepdf.Dictionary(Type=pikepdf.Name.Font, BaseFont=pikepdf.Name("/" + name))
        for i, name in enumerate(base_fonts)
    }
    page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(fonts))
    pdf.save(path)
    return path


def _deck(path: Path, text: str, *, ea: str = "", latin: str = "Calibri") -> Path:
    """用 python-pptx 的預設佈景主題建一頁簡報，再把主題字型改成指定的。"""
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    box = slide.shapes.add_textbox(0, 0, 100, 100)
    box.text_frame.text = text
    prs.save(path)
    out = path.with_name(path.stem + "-themed.pptx")
    with zipfile.ZipFile(path) as zi, zipfile.ZipFile(out, "w") as zo:
        for item in zi.infolist():
            data = zi.read(item.filename)
            if item.filename == "ppt/theme/theme1.xml":
                text_xml = data.decode("utf-8")
                for kind, face in (("latin", latin), ("ea", ea)):
                    text_xml = text_xml.replace(f'<a:{kind} typeface="Calibri Light"', f'<a:{kind} typeface="{face}"')
                    text_xml = text_xml.replace(f'<a:{kind} typeface="Calibri"', f'<a:{kind} typeface="{face}"')
                    text_xml = text_xml.replace(f'<a:{kind} typeface=""', f'<a:{kind} typeface="{face}"')
                data = text_xml.encode("utf-8")
            zo.writestr(item, data)
    return out


def test_families_are_read_without_subset_prefix_or_weight(tmp_path: Path) -> None:
    pdf = _pdf_with_fonts(tmp_path / "a.pdf", "ABCDEF+NotoSansCJKtc-Bold", "GHIJKL+NotoSans-Regular", "ArialMT")
    assert pdffonts.embedded_families(pdf) == [
        ("arialmt", "arialmt"),
        ("notosans", "notosansregular"),
        ("notosanscjktc", "notosanscjktcbold"),
    ]


def test_deck_faces_only_ask_for_fonts_the_text_needs(tmp_path: Path) -> None:
    """全是英數字的簡報不會有中日韓字，要求 ea 字型會誤報。"""
    only_latin = _deck(tmp_path / "a.pptx", "Revenue 2026", ea="Noto Sans CJK TC", latin="Noto Sans")
    assert pdffonts.deck_faces(only_latin) == {"Noto Sans": "英數字"}
    mixed = _deck(tmp_path / "b.pptx", "營收 2026", ea="Noto Sans CJK TC", latin="Noto Sans")
    assert pdffonts.deck_faces(mixed) == {"Noto Sans": "英數字", "Noto Sans CJK TC": "中日韓文字"}


def test_a_deck_whose_brand_fonts_are_embedded_passes(tmp_path: Path) -> None:
    deck = _deck(tmp_path / "a.pptx", "營收 2026", ea="Noto Sans CJK TC", latin="Noto Sans")
    pdf = _pdf_with_fonts(
        tmp_path / "a.pdf", "AAAAAA+NotoSans-Regular", "BBBBBB+NotoSansCJKtc-Bold", "CambriaMath", "ArialMT"
    )
    assert pdffonts.substituted(deck, pdf) == []  # 數學符號與少數字元另用別的字型，不算被換掉


def _two_face_deck(tmp_path: Path, title: str, body: str, *, head_face: str | None = None) -> Path:
    """標題與內文用不同的主題字型：標題是版面的 placeholder（字型從母片繼承），內文是一般文字框。
    `head_face` 改在版面的標題 placeholder 指名字型。"""
    prs = Presentation()
    layout = prs.slide_layouts[5]  # 只有標題
    if head_face:
        style = layout.placeholders[0]._element.find(f"{qn('p:txBody')}/{qn('a:lstStyle')}")
        style.append(
            parse_xml(f'<a:lvl1pPr {nsdecls("a")}><a:defRPr><a:latin typeface="{head_face}"/></a:defRPr></a:lvl1pPr>')
        )
    slide = prs.slides.add_slide(layout)
    slide.shapes.title.text = title
    slide.shapes.add_textbox(0, 0, 100, 100).text_frame.text = body
    theme = prs.slide_master.part.part_related_by(RT.THEME)
    xml = theme.blob.decode("utf-8")
    for tag, latin, ea in (("majorFont", "Head Sans", "Head CJK"), ("minorFont", "Body Serif", "Body CJK")):
        start, end = xml.index(f"<a:{tag}>"), xml.index(f"</a:{tag}>")
        part = re.sub(r"<a:latin [^>]*/>", f'<a:latin typeface="{latin}"/>', xml[start:end])
        xml = xml[:start] + re.sub(r"<a:ea [^>]*/>", f'<a:ea typeface="{ea}"/>', part) + xml[end:]
    theme._blob = xml.encode("utf-8")
    path = tmp_path / "two-face.pptx"
    prs.save(path)
    return path


def test_each_text_only_asks_for_the_face_it_inherits(tmp_path: Path) -> None:
    """標題只有中文、英數字都在內文時，標題的英數字型沒有任何字用到，PDF 不嵌它不算被換掉。"""
    deck = _two_face_deck(tmp_path, "中文標題", "abc 123 內文")
    assert pdffonts.deck_faces(deck) == {"Head CJK": "中日韓文字", "Body Serif": "英數字", "Body CJK": "中日韓文字"}
    pdf = _pdf_with_fonts(tmp_path / "a.pdf", "HeadCJK-Bold", "BodySerif-Regular", "BodyCJK-Regular")
    assert pdffonts.substituted(deck, pdf) == []


def test_a_missing_heading_font_is_still_reported_when_the_title_uses_it(tmp_path: Path) -> None:
    deck = _two_face_deck(tmp_path, "Title 1", "abc")
    pdf = _pdf_with_fonts(tmp_path / "a.pdf", "ArialMT", "BodySerif-Regular")
    assert pdffonts.substituted(deck, pdf) == ["Head Sans"]


def test_a_face_named_on_the_layout_replaces_the_theme_face(tmp_path: Path) -> None:
    deck = _two_face_deck(tmp_path, "Title 1", "abc", head_face="Layout Face")
    assert pdffonts.deck_faces(deck) == {"Layout Face": "英數字", "Body Serif": "英數字"}


def test_a_substituted_cjk_font_is_reported_by_name(tmp_path: Path) -> None:
    """PowerPoint 找不到字型時換成系統字型照樣出得來；缺的是哪一個要說清楚。"""
    deck = _deck(tmp_path / "a.pptx", "營收 2026", ea="Noto Sans CJK TC", latin="Noto Sans")
    pdf = _pdf_with_fonts(tmp_path / "a.pdf", "AAAAAA+NotoSans-Regular", "BBBBBB+STHeitiTC-Light", "ArialMT")
    assert pdffonts.substituted(deck, pdf) == ["Noto Sans CJK TC"]


def test_a_font_name_without_a_hyphen_still_matches(tmp_path: Path) -> None:
    """有些字型的 PostScript 名稱不帶連字號（如 MicrosoftJhengHeiRegular）：以家族名開頭就算。"""
    deck = _deck(tmp_path / "a.pptx", "營收", ea="Microsoft JhengHei", latin="Segoe UI")
    pdf = _pdf_with_fonts(tmp_path / "a.pdf", "AAAAAA+MicrosoftJhengHeiRegular", "BBBBBB+SegoeUI")
    assert pdffonts.substituted(deck, pdf) == []


def _cmap(body: str) -> str:
    return f"begincmap\n1 begincodespacerange\n<0000><FFFF>\nendcodespacerange\n{body}\nendcmap\n"


def test_radicals_in_the_text_layer_become_ideographs() -> None:
    """康熙部首與相容字改回漢字；一般字元與符號不動。"""
    cmap = _cmap(
        "2 beginbfchar\n<0001> <2F00>\n<0002> <2227>\nendbfchar\n1 beginbfrange\n<0003><0003><2f64>\nendbfrange"
    )
    assert pdffonts.unfold_cmap(cmap) == _cmap(
        "2 beginbfchar\n<0001> <4e00>\n<0002> <2227>\nendbfchar\n1 beginbfrange\n<0003><0003><7528>\nendbfrange"
    )


def test_supplement_radicals_without_a_decomposition_are_mapped_too() -> None:
    """「民」「長」和部首補充區的字共用字形，Unicode 正規化換不回。"""
    cmap = _cmap("2 beginbfchar\n<0001> <2EA0>\n<0002> <2ED1>\nendbfchar")
    assert pdffonts.unfold_cmap(cmap) == _cmap("2 beginbfchar\n<0001> <6c11>\n<0002> <9577>\nendbfchar")


def test_a_counting_range_is_spelled_out_when_any_member_changes() -> None:
    cmap = _cmap("2 beginbfrange\n<0010><0011><2F00>\n<0020><0021>[<2F08> <0041>]\nendbfrange")
    assert pdffonts.unfold_cmap(cmap) == _cmap(
        "2 beginbfrange\n<0010><0011>[<4e00> <4e28>]\n<0020><0021>[<4eba> <0041>]\nendbfrange"
    )


def test_characters_the_deck_itself_uses_are_kept(tmp_path: Path) -> None:
    """講部首的簡報，原稿寫的就是部首字。"""
    cmap = _cmap("2 beginbfchar\n<0001> <2F00>\n<0002> <2F08>\nendbfchar")
    deck = _deck(tmp_path / "a.pptx", "部首 ⼀", ea="Noto Sans CJK TC", latin="Noto Sans")
    doc = pikepdf.new()
    page = doc.add_blank_page(page_size=(100, 100))
    font = pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type0, ToUnicode=doc.make_stream(cmap.encode())
    )
    page.obj.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=doc.make_indirect(font)))
    doc.save(tmp_path / "a.pdf")
    assert pdffonts.restore_ideographs(tmp_path / "a.pdf", deck) == 1
    with pikepdf.open(tmp_path / "a.pdf") as out:
        text = out.pages[0].obj.Resources.Font.F1.ToUnicode.read_bytes().decode()
    assert "<0001> <2F00>" in text and "<0002> <4eba>" in text
