"""文字量測：字寬、折行行數與行高的估法。"""

from __future__ import annotations

import pytest

from deckstyle.measure import FitError, char_em, line_height, require_fit, text_em, text_width_in, wrap_count
from deckstyle.spec import SpecError


def test_char_widths() -> None:
    assert (char_em("中"), char_em("Ａ"), char_em("a"), char_em(" ")) == (1.0, 1.0, 0.55, 0.3)
    assert text_em("中a ") == pytest.approx(1.85)


def test_cjk_wraps_at_any_character() -> None:
    # 72 pt 的字一個 1 吋寬：10 個全形字在 4 吋寬裡折成 3 行
    assert wrap_count("一" * 10, 72, 4.0) == 3


def test_english_wraps_between_words() -> None:
    # 每個 "abcd" 寬 4 × 0.55 = 2.2 吋：兩個詞放不進 4 吋，各占一行
    assert wrap_count("abcd abcd", 72, 4.0) == 2
    assert wrap_count("abcd abcd", 72, 5.0) == 1


def test_explicit_line_breaks_each_start_a_line() -> None:
    assert wrap_count("甲\n乙\n丙", 12, 5.0) == 3


@pytest.mark.parametrize("width", [0.0, -0.2])
def test_no_width_left_stops_instead_of_wrapping_forever(width: float) -> None:
    with pytest.raises(SpecError, match="「說明」沒有可用的寬度"):
        wrap_count("說明", 12, width)


def test_first_line_can_be_wider_for_a_hanging_indent() -> None:
    # 首行 6 吋放得下 6 字，續行 2 吋：8 字 → 首行 6 字、續行 2 字
    assert wrap_count("一" * 8, 72, 2.0, first_in=6.0) == 2
    assert wrap_count("一" * 8, 72, 2.0) == 4


def test_overlong_word_is_split() -> None:
    assert wrap_count("a" * 20, 72, 5.5) == 2  # 20 × 0.55 = 11 吋


def test_line_height() -> None:
    assert line_height(72, 1.4, 1.0) == pytest.approx(1.4)


def test_text_width_in_matches_the_estimate() -> None:
    assert text_width_in("中a ", 72) == pytest.approx(1.85)


def test_require_fit_returns_width_when_it_fits() -> None:
    assert require_fit("一二三", 72, 3.0, "標題") == pytest.approx(3.0)
    assert require_fit("一二三", 72, 3.0, "標題", width_in=2.0) == 2.0  # 呼叫端自己量到的寬


def test_require_fit_names_text_width_and_room() -> None:
    with pytest.raises(FitError) as err:
        require_fit("一二三", 72, 2.0, "回測說明")
    msg = str(err.value)
    assert "回測說明「一二三」" in msg and "3.00" in msg and "2.00" in msg and "縮短" in msg
    with pytest.raises(FitError):
        require_fit("短", 12, 1.0, "圖", width_in=1.02)  # 實量比空位寬就停
