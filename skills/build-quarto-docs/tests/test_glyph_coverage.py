"""字型缺字：每個字元照 xeCJK 的分類交給品牌的英數或中文字型，字型沒有就報出位置與印出來的樣子。

字型檔用 fontTools 現場造（只收指定的字元），平台資料指向暫存目錄，不依賴測試機器裝了什麼。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import write
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from lint import tools
from lint.checks import glyph_coverage

ASCII = "".join(chr(c) for c in range(0x20, 0x7F))
#: 這份測試的文字用到的 CJK 字元：中文字型都收，缺字只會出在刻意挑的符號上
HAN = "".join(sorted({c for c in Path(__file__).read_text(encoding="utf-8") if glyph_coverage.is_cjk(ord(c))}))
BRAND = """typography:
  base: "Probe Sans, Probe CJK"
  headings: "Probe Head, Probe CJK"
  monospace: "Probe Mono"
"""


def _font(path: Path, family: str, chars: str) -> None:
    names = [".notdef", *(f"u{ord(c):04X}" for c in sorted(set(chars)))]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({ord(c): f"u{ord(c):04X}" for c in set(chars)})
    fb.setupGlyf({name: TTGlyphPen(None).glyph() for name in names})
    fb.setupHorizontalMetrics({name: (500, 0) for name in names})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": family, "styleName": "Regular"})
    fb.setupOS2()
    fb.setupPost()
    path.parent.mkdir(parents=True, exist_ok=True)
    fb.save(str(path))


@pytest.fixture
def fonts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """這台「機器」的字型：英數字型有 ASCII、箭頭、s 與組合用尖音符；中文字型另有上標負號（xeCJK 不交給它）。"""
    folder = tmp_path / "machine-fonts"
    _font(folder / "sans.ttf", "Probe Sans", ASCII + "→ś")
    _font(folder / "head.ttf", "Probe Head", ASCII)
    _font(folder / "mono.ttf", "Probe Mono", ASCII)
    _font(folder / "cjk.ttf", "Probe CJK", ASCII + HAN + "⁻")
    table = {"tools": {}, "fonts": {tools.system(): [str(folder)]}, "font_install": {}}
    monkeypatch.setattr(tools, "platforms", lambda: table)
    return folder


def _check(repo: Path, lib: Path, text: str, brand: str = BRAND):
    write(repo / "_brand.yml", brand)
    write(lib / "01-a.qmd", text)
    return glyph_coverage.run(lib)


def _lines(result) -> dict[int, str]:
    return {f.line: f.message for f in result.findings}


def test_characters_go_to_the_font_xecjk_hands_them_to(repo: Path, lib: Path, fonts: Path):
    """上標負號不屬於 CJK，交給英數字型：中文字型有也沒用。破折號與中文標點屬 CJK，中文字型有就好。"""
    r = _check(repo, lib, "---\ntitle: 測試\n---\n\n中文，EL⁻。\n\n中文—中文。\n")
    assert _lines(r) == {5: "缺字：「⁻」U+207B 不在正文的英數字型 Probe Sans（印不出來）"}


def test_a_composed_letter_the_font_can_only_build_from_parts_is_reported(repo: Path, lib: Path, fonts: Path):
    r = _check(repo, lib, "Wiśniewski 中文。\n")
    assert "（會拆成字母加附加符號，重音位置跑掉）" in _lines(r)[1]


def test_math_comments_and_diagrams_are_not_typeset_in_the_text_font(repo: Path, lib: Path, fonts: Path):
    text = (
        "中文 $x⁻$ 與 $$y⁻$$。\n\n<!-- 註解⁻ -->\n\n```mermaid\nflowchart LR\n  a[⁻] --> b\n```\n\n"
        "```{=latex}\n% 註解⁻\n\\(z⁻\\)\n```\n"
    )
    r = _check(repo, lib, text)
    assert r.findings == [], _lines(r)


def test_code_and_headings_use_their_own_fonts(repo: Path, lib: Path, fonts: Path):
    """箭頭在正文的英數字型裡，在等寬與標題字型裡沒有。程式碼儲存格的選項列不會印出。"""
    text = "## 標題 →\n\n正文 → 與 `a → b`。\n\n```python\n#| label: →\nx = 1  # →\n```\n"
    lines = _lines(_check(repo, lib, text))
    assert set(lines) == {1, 3, 7}
    assert "標題的英數字型 Probe Head" in lines[1]
    assert "程式碼的英數字型 Probe Mono" in lines[3] and "程式碼的英數字型 Probe Mono" in lines[7]


def test_raw_latex_is_typeset_as_text(repo: Path, lib: Path, fonts: Path):
    r = _check(repo, lib, "```{=latex}\n\\textbf{EL⁻}\n```\n")
    assert set(_lines(r)) == {2}


def test_printed_bibliography_fields_are_checked_after_latex_macros_become_unicode(
    repo: Path, lib: Path, fonts: Path
):
    """citeproc 把 {\\L}、{\\'s} 轉成 Ł、ś 再交給 XeLaTeX；不印的欄位（annote）不算。"""
    write(lib / "_metadata.yml", "format: pdf\ndoc-lint: {}\nbibliography: refs.bib\n")
    write(
        lib / "refs.bib",
        "@article{k,\n  author = {Wi{\\'s}niewski, D. and {\\L}awrynowicz, A.},\n"
        "  title  = {Plain title},\n  annote = {筆記 EL⁻}\n}\n",
    )
    r = _check(repo, lib, "中文 [@k]。\n")
    found = {(f.file.name, f.line): f.message for f in r.findings}
    assert set(found) == {("refs.bib", 2)}
    assert "「ś」" in found["refs.bib", 2] and "「Ł」U+0141" in found["refs.bib", 2]


@pytest.mark.parametrize(
    ("macro", "char"),
    [("{\\L}", "Ł"), ("{\\'s}", "ś"), ("{\\v{S}}", "Š"), ("\\c{c}", "ç"), ('M\\"u', "ü"), ("\\'{\\i}", "í"), ("{\\ss}", "ß")],
)
def test_latex_accent_macros_become_the_unicode_citeproc_prints(macro: str, char: str):
    assert char in glyph_coverage.latex_to_unicode(macro)


@pytest.mark.parametrize(
    ("char", "cjk"),
    [("中", True), ("，", True), ("—", True), ("·", True), ("“", True), ("⁻", False), ("A", False), ("→", False)],
)
def test_xecjk_classes(char: str, cjk: bool):
    assert glyph_coverage.is_cjk(ord(char)) is cjk


def test_without_a_brand_the_check_is_skipped(repo: Path, lib: Path, fonts: Path):
    write(lib / "01-a.qmd", "EL⁻\n")
    r = glyph_coverage.run(lib)
    assert r.skipped and not r.findings


def test_a_brand_font_missing_on_this_machine_skips_instead_of_guessing(repo: Path, lib: Path, fonts: Path):
    (fonts / "mono.ttf").unlink()
    r = _check(repo, lib, "EL⁻\n")
    assert r.skipped and "Probe Mono" in r.skipped and not r.findings
