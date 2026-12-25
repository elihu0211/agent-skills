"""中文斷行與置中換行：斷點落在詞界與標點、行寬均衡，換行寫成段內換行。"""

from __future__ import annotations

import pytest
from pptx import Presentation
from pptx.oxml.ns import qn
from pptx.util import Inches

from deckstyle.draw import card
from deckstyle.linebreak import balance
from deckstyle.theme import Theme

_SIZE = 72.0  # 1 em＝1 吋，可用寬直接寫成字數


@pytest.mark.parametrize(
    ("text", "width", "lines"),
    [
        ("查無設備對照", 5, "查無設備\n對照"),
        ("紀錄缺漏或時序錯誤", 7, "紀錄缺漏\n或時序錯誤"),
        ("檢核與推論關卡", 4, "檢核與\n推論關卡"),
        ("超出規格放行 103 組", 8, "超出規格\n放行 103 組"),
        ("扣留前量測 102 組", 7, "扣留前量測\n102 組"),
        ("維持未結案，條件未齊", 8, "維持未結案，\n條件未齊"),
        ("第一次推論（第 1 步）", 9, "第一次推論\n（第 1 步）"),
        ("受影響批號的定義", 7, "受影響\n批號的定義"),
        ("物料審查委員會", 5, "物料審查\n委員會"),
    ],
)
def test_break_at_phrase_boundaries(text: str, width: float, lines: str) -> None:
    assert balance(text, _SIZE, width) == lines


def test_fitting_text_and_explicit_breaks_are_kept() -> None:
    assert balance("結束早於開始", _SIZE, 6) == "結束早於開始"
    assert balance("復機驗證\n記入 CMMS", _SIZE, 6) == "復機驗證\n記入 CMMS"


def test_text_without_a_good_boundary_is_left_for_the_caller() -> None:
    """切不出詞界就原樣回傳：由呼叫端改字級或停下，不從詞中間硬切、不讓一個字自成一行。"""
    assert balance("abcdefghij", _SIZE, 2) == "abcdefghij"
    assert balance("好字", _SIZE, 1) == "好字"


def test_newline_becomes_a_paragraph_line_break() -> None:
    """run 文字裡留著換行字元時，LibreOffice 只把最後一行置中。"""
    slide = Presentation().slides.add_slide(Presentation().slide_layouts[6])
    box = card(Theme.load(), slide, Inches(0), 0, 3, 2, "gray", "查無設備\n**對照**", "103 組\n不採用", tfs=14, bfs=12)
    paragraphs = box.text_frame.paragraphs
    assert not any("\n" in (t.text or "") for t in box.text_frame._txBody.iter(qn("a:t")))
    assert len(paragraphs[0]._p.findall(qn("a:br"))) == 1
    assert [p.text for p in paragraphs] == ["查無設備\v對照", "103 組", "不採用"]
