"""文字量測：估一段文字的寬度、會折成幾行、佔多高，引擎配置區塊高度與 lint 共用同一套估法。

寬度以字元估：全形 1.0 em、半形 0.55 em、空白 0.3 em（比實際字形略寬的保守值）。行高＝字級 × PowerPoint 的單倍行高
（`design.yml` 的 `type.line-em`，來源見該檔）× 段落的行距倍數。估算只用來配置高度與找出會折行的段落，不取代轉 PDF 後的逐頁目視。
"""

from __future__ import annotations

import unicodedata
from typing import TYPE_CHECKING

from .spec import SpecError

if TYPE_CHECKING:
    from .theme import Theme

# 允許自動折行的文字框名稱：區塊把這種框命名成它，`lint_wrap` 就不把其中的折行當違規（如參考文獻的長書目）。
REFLOW = "可折行文字"
#: 欄位清單的文字框名稱：表名與欄名本來就是識別字，白話命名檢查不標出
FIELDS = "欄位清單"


def char_em(ch: str) -> float:
    """一個字元的寬（em）。"""
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 1.0
    return 0.3 if ch == " " else 0.55


def text_em(text: str) -> float:
    """一行文字的寬（em）。"""
    return sum(char_em(c) for c in text)


def _tokens(line: str) -> list[str]:
    """斷行單位：英文與數字以詞為單位（連同緊貼的半形標點），全形字逐字，空白各自一個。"""
    out: list[str] = []
    word = ""
    for ch in line:
        if ch == " " or char_em(ch) == 1.0:
            if word:
                out.append(word)
                word = ""
            out.append(ch)
        else:
            word += ch
    if word:
        out.append(word)
    return out


def wrap_count(text: str, size: float, width_in: float, first_in: float | None = None) -> int:
    """`text` 在可用寬 `width_in` 英吋裡折成幾行（貪婪法）。

    明確換行各起一行；`first_in` 是每段首行的可用寬（懸掛縮排時首行比續行寬）。單一詞比整行還寬時照字寬硬切。
    """
    em_in = size / 72.0
    total = 0
    for para in text.split("\n"):
        lines, cur, avail = 1, 0.0, (first_in if first_in is not None else width_in)
        for tok in _tokens(para):
            w = text_em(tok) * em_in
            if tok == " ":
                cur += w if cur else 0.0  # 行首的空白不佔寬
                continue
            if cur and cur + w > avail:
                lines += 1
                cur, avail = 0.0, width_in
            while w > avail:  # 超長的詞（網址、DOI）硬切
                lines += 1
                w -= avail
                avail = width_in
            cur += w
        total += lines
    return total


def line_height(size: float, line_em: float, spacing: float) -> float:
    """一行文字的高（英吋）：字級 × 字型單倍行高 × 行距倍數。"""
    return size * line_em * spacing / 72.0


class FitError(SpecError):
    """一段文字放不進它的空位（是 `SpecError`：建置時與規格錯誤同樣停下）。訊息固定寫出：哪一處、文字、實際寬、空位、怎麼改。"""


def text_width_in(text: str, size: float) -> float:
    """一行文字（不含換行）在字級 `size` pt 的估寬（英吋），與 `wrap_count` 同一套估法。"""
    return text_em(text) * size / 72.0


def text_line_h(t: Theme, size: float) -> float:
    """內文一行的高（英吋）：行距倍數取 `design.yml` 的 `type.line-spacing`，與 `draw.text_box` 的預設相同。"""
    return line_height(size, t.type.line_em, t.type.line_spacing)


def one_line_w(t: Theme, text: str, size: float, bold: bool = False) -> float:
    """一行字不折行需要的框寬（英吋）：照零折行檢查的估寬、粗體加寬與安全係數（`design.yml` 的 `lint`）算。"""
    return text_width_in(text, size * (1 + t.lint.bold_extra) if bold else size) / t.lint.safety


def require_fit(text: str, size: float, avail_in: float, what: str, *, width_in: float | None = None) -> float:
    """`text` 一行放得進 `avail_in` 英吋就回傳它的寬，放不下丟 `FitError`。

    預設用 `text_width_in` 估寬；自己畫圖的程式（如 matplotlib）有實際字型量出來的寬就由 `width_in` 帶入，
    判斷與訊息仍在這裡，各簡報不必各寫一份。縮短文字，不要縮小字級。
    """
    width = text_width_in(text, size) if width_in is None else width_in
    if width > avail_in:
        raise FitError(f"{what}「{text}」寬 {width:.2f} 吋，空位只有 {avail_in:.2f} 吋；縮短這句，不要把字縮小。")
    return width
