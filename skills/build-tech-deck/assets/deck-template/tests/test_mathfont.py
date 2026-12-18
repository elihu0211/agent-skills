"""邏輯符號指定數學字型：切成獨立字段、指名同一套字型，文字與其他格式不變；匯出檢查跟著指名要求內嵌。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.util import Inches, Pt

from deckstyle import mathfont, pdffonts

FORMULA = "甲類 ⊑ ∀hasPart.(¬∃hasState.停用)"


def _deck(text: str) -> Any:
    prs = Presentation()
    box = prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_textbox(0, 0, Inches(8), Inches(1))
    run = box.text_frame.paragraphs[0].add_run()
    run.text = text
    run.font.size = Pt(14)
    run.font.bold = True
    return prs


def _runs(prs: Any) -> list[tuple[str, str | None, bool | None, Any]]:
    """（文字, 指名的符號字型, 粗體, 字級）。"""
    out = []
    for run in prs.slides[0].shapes[0].text_frame.paragraphs[0].runs:
        sym = run.font._element.find("{http://schemas.openxmlformats.org/drawingml/2006/main}sym")
        out.append((run.text, None if sym is None else sym.get("typeface"), run.font.bold, run.font.size))
    return out


def test_symbols_get_their_own_runs_in_one_face() -> None:
    prs = _deck(FORMULA)
    mathfont.apply(prs, "Cambria Math")
    runs = _runs(prs)
    assert "".join(text for text, *_ in runs) == FORMULA
    assert [text for text, face, *_ in runs if face] == ["⊑", "∀", "¬∃"]
    assert {face for _, face, *_ in runs if face} == {"Cambria Math"}
    assert all(bold and size == Pt(14) for _, _, bold, size in runs)


def test_applying_twice_changes_nothing() -> None:
    prs = _deck(FORMULA)
    mathfont.apply(prs, "Cambria Math")
    once = _runs(prs)
    mathfont.apply(prs, "Cambria Math")
    assert _runs(prs) == once


def test_text_without_symbols_is_left_alone() -> None:
    """箭頭與比較符號品牌字型本來就有，不換。"""
    prs = _deck("營收 → 2026 ≤ 100")
    mathfont.apply(prs, "Cambria Math")
    assert _runs(prs) == [("營收 → 2026 ≤ 100", None, True, Pt(14))]


def test_a_declared_math_font_replaces_the_default() -> None:
    assert mathfont.face_of(("Noto Sans", "STIX Two Math")) == "STIX Two Math"
    assert mathfont.face_of(("Noto Sans", "Noto Sans CJK TC")) == mathfont.DEFAULT_FACE


def test_the_export_check_asks_for_the_named_symbol_face(tmp_path: Path) -> None:
    prs = _deck(FORMULA)
    mathfont.apply(prs, "Cambria Math")
    prs.save(tmp_path / "a.pptx")
    assert pdffonts.deck_faces(tmp_path / "a.pptx")["Cambria Math"] == "數學符號"
