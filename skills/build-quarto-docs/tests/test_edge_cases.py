"""邊界情況：每支測試釘住一個曾經誤報或漏報的寫法，修好之後不再退回去。

這些都不是現有文件會碰到的情況（所以守門一直全綠），而是新寫法、真實資料或新課程才會踩到的：
巢狀文件庫、上層繼承的 Quarto 設定、程式碼圍欄裡的示範、Quarto 的交叉引用與 {mermaid} 區塊等。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import DOCLINT, run_script, write
from lint import finding
from lint.checks import float_adjacency as check_float_adjacency
from lint.checks import layout as check_layout

GOOD = "---\ntitle: x\ntype: spec\n---\n\n## 1. 本篇界定的事\n\n本篇說明一件事。\n"


def lint(repo: Path, script: str, *paths: Path):
    return run_script(repo, script, *(str(p.relative_to(repo)) for p in paths))


def declare(lib: Path, text: str) -> None:
    write(lib / "_metadata.yml", text if "doc-lint" in text else text + "doc-lint: {}\n")


# ---- 文件庫的範圍與設定（finding.py）----


def test_doc_lint_is_ordinary_yaml_but_must_be_a_mapping(repo: Path, lib: Path):
    doc = write(lib / "01-a.qmd", "中文,半形。\n")
    declare(lib, "doc-lint: {skip: [punctuation]}\n")
    assert lint(repo, "check_punctuation.py", doc).returncode == 0  # 單行對映就是 YAML，照讀
    declare(lib, "doc-lint: [punctuation]\n")
    r = lint(repo, "check_punctuation.py", doc)
    assert r.returncode == 2 and "對照表" in r.stderr


def test_a_mistyped_path_is_blocked_not_reported_as_outside_every_library(repo: Path, lib: Path):
    write(lib / "01-a.qmd", GOOD)
    r = run_script(repo, "check_punctuation.py", "demo/dosc/01-a.qmd")
    assert r.returncode == 2
    assert "路徑不存在" in r.stderr


def test_a_course_directory_checks_every_library_under_it(repo: Path, lib: Path):
    write(lib / "01-a.qmd", "中文,半形。\n")
    r = run_script(repo, "check_punctuation.py", "demo")
    assert r.returncode == 1
    assert "01-a.qmd" in r.stderr


def test_a_nested_library_keeps_its_own_skip(repo: Path, lib: Path):
    inner = lib / "appendix"
    declare(inner, "doc-lint:\n  skip: [punctuation]\n")
    write(inner / "x.qmd", "中文,半形。\n")
    outer = write(lib / "01-a.qmd", GOOD)
    assert lint(repo, "check_punctuation.py", outer).returncode == 0  # 外層庫不走進有自己設定的子庫
    r = lint(repo, "check_punctuation.py", inner / "x.qmd")
    assert r.returncode == 0
    assert "宣告略過" in r.stdout


def test_metadata_without_doc_lint_is_not_a_library(repo: Path):
    """範本這類目錄也帶 _metadata.yml，但沒宣告 doc-lint 就不是文件庫：它的連結相對的是複製後的位置。"""
    template = repo / "tools" / "template"
    write(template / "_metadata.yml", "course-code: '__CODE__'\n")
    r = lint(repo, "check_links.py", write(template / "README.md", "規範見 [AGENTS.md](../AGENTS.md)。\n"))
    assert r.returncode == 0
    assert "不屬於任何文件庫" in r.stdout


def test_quarto_settings_are_inherited_from_the_course(repo: Path, lib: Path):
    declare(repo / "demo", "format:\n  pdf:\n    pdf-engine: xelatex\nbibliography: refs.bib\n")
    write(repo / "demo" / "refs.bib", "@book{kelsen1991,\n  title = {x}\n}\n")
    declare(lib, "format:\n  pdf:\n    documentclass: article\n")
    cfg = finding.config(lib)
    assert cfg.xelatex
    assert (lib / cfg.bibliography).resolve() == (repo / "demo" / "refs.bib").resolve()
    r = lint(repo, "check_citations.py", write(lib / "01-a.qmd", GOOD + "\n見 [@kelsen1991]。\n"))
    assert r.returncode == 0, r.stderr


def test_numbers_on_the_project_root_is_blocked_not_a_traceback(repo: Path):
    r = run_script(repo, "check_numbers.py", ".")
    assert r.returncode == 2
    assert "Traceback" not in r.stderr


# ---- 連結（check_links）----


def test_a_markdown_link_resolves_against_its_own_directory_only(repo: Path, lib: Path):
    write(lib / "glossary.md", "# 名詞\n")
    page = write(lib / "guide" / "howto.md", "見 [術語](glossary.md)。\n")  # 檔案在上一層，不在 guide/
    r = lint(repo, "check_links.py", page)
    assert r.returncode == 1
    assert "glossary.md" in r.stderr


def test_a_year_after_a_section_reference_is_not_a_section(repo: Path, lib: Path):
    write(lib / "02-b.qmd", '---\ntitle: "00-02-乙篇"\n---\n\n## 1. 甲\n\n## 2. 乙\n\n## 3. 丙\n')
    doc = write(lib / "01-a.qmd", GOOD + "\n見 [乙篇](02-b.qmd) §3，2026 年。\n")
    assert lint(repo, "check_links.py", doc).returncode == 0


def test_links_in_code_are_examples_not_links(repo: Path, lib: Path):
    page = write(
        lib / "a.md",
        "# 寫法\n\n行內寫成 `[標題](missing.md)`。\n\n```markdown\n[範例](missing.md)\n```\n",
    )
    assert lint(repo, "check_links.py", page).returncode == 0


def test_links_to_any_file_type_must_exist(repo: Path, lib: Path):
    write(lib / "data.ttl", "")
    page = write(lib / "a.md", "# 檔案\n\n見 [本體](data.ttl) 與 ![圖](assets/missing.png)。\n")
    r = lint(repo, "check_links.py", page)
    assert r.returncode == 1
    assert "missing.png" in r.stderr
    assert "data.ttl" not in r.stderr


# ---- 標點（check_punctuation）----


def test_fences_pair_by_marker_and_length(repo: Path, lib: Path):
    page = write(
        lib / "a.md",
        "# 圍欄\n\n````markdown\n```mermaid\n工作中: 掃卡\n```\n````\n\n```text\n~~~\n狀態: 未翻轉\n```\n",
    )
    assert lint(repo, "check_punctuation.py", page).returncode == 0


# ---- 章節（check_section_numbering）----


def test_anchors_with_classes_and_attributes_are_anchors(repo: Path, lib: Path):
    doc = write(
        lib / "01-a.qmd",
        GOOD + '\n## 2. 結尾 {#sec-end .unnumbered}\n\n![圖](x.png){#fig-flow width="80%"}\n\n'
        "見 \\cref{sec-end} 與 \\ref{fig-flow}。\n",
    )
    assert lint(repo, "check_section_numbering.py", doc).returncode == 0


def test_labels_inside_raw_latex_are_anchors(repo: Path, lib: Path):
    """表格與圖常整段寫成 raw LaTeX，\\label 在圍欄裡、\\cref 在正文；程式圍欄裡的 \\label 則不算錨點。"""
    raw = "```{=latex}\n\\begin{table}\\caption{範圍}\\label{tbl:scope}\\end{table}\n```\n"
    doc = write(lib / "01-a.qmd", GOOD + "\n範圍如\\cref{tbl:scope}。\n\n" + raw)
    assert lint(repo, "check_section_numbering.py", doc).returncode == 0
    code = "```{python}\nprint(r'\\label{tbl:fake}')\n```\n"
    doc = write(lib / "01-a.qmd", GOOD + "\n見\\cref{tbl:fake}。\n\n" + code)
    r = lint(repo, "check_section_numbering.py", doc)
    assert r.returncode == 1 and "tbl:fake" in r.stderr


def test_headings_inside_code_chunks_are_comments(repo: Path, lib: Path):
    doc = write(lib / "01-a.qmd", GOOD + "\n```{python}\n## 1. 這是註解\nx = 1\n```\n\n## 2. 乙\n")
    assert lint(repo, "check_section_numbering.py", doc).returncode == 0


def test_a_section_after_a_link_to_another_document_is_not_self_reference(repo: Path, lib: Path):
    write(lib / "spec.md", "# 規格\n")
    doc = write(lib / "01-a.qmd", GOOD + "\n見 [規格](spec.md) §5.2 與 [乙](02-b.qmd#sec-x) §1.1。\n")
    write(lib / "02-b.qmd", "## 1. 甲 {#sec-x}\n\n### 1.1 子\n")
    assert lint(repo, "check_section_numbering.py", doc).returncode == 0


def test_sections_out_of_order_are_flagged(repo: Path, lib: Path):
    doc = write(lib / "01-a.qmd", "## 1. 甲\n\n## 3. 丙\n\n## 2. 乙\n")
    r = lint(repo, "check_section_numbering.py", doc)
    assert r.returncode == 1
    assert "順序" in r.stderr


# ---- 表格（check_table_columns、check_table_template）----


@pytest.mark.parametrize("spec", ["{p{.3\\linewidth}l}", "{m{3cm}l}", "{lb{2cm}}"])
def test_every_fixed_width_column_is_flagged(repo: Path, lib: Path, spec: str):
    doc = write(lib / "01-a.qmd", GOOD + f"\n\\begin{{tabular}}{spec}a & b\\\\\\end{{tabular}}\n")
    r = lint(repo, "check_table_columns.py", doc)
    assert r.returncode == 1
    assert "p{固定寬度}" in r.stderr


def test_a_plain_tabular_with_a_position_argument_is_checked(repo: Path, lib: Path):
    cell = "很長的儲存格文字" * 4
    doc = write(lib / "01-a.qmd", GOOD + f"\n\\begin{{tabular}}[t]{{ll}}{cell} & b\\\\\\end{{tabular}}\n")
    r = lint(repo, "check_table_columns.py", doc)
    assert r.returncode == 1
    assert "純 tabular" in r.stderr


def _xtable(head: str, row: str, before: str = "") -> str:
    return (
        GOOD + f"\n{before}\\begin{{tabularx}}{{\\linewidth}}{{X l l l}}\n"
        f"{head}\\\\\n\\midrule\n{row}\\\\\n\\end{{tabularx}}\n"
    )


def test_wide_bare_columns_squeeze_the_x_column(repo: Path, lib: Path):
    wide = "很長的不換行說明文字" * 3  # 一欄 60 顯示寬
    doc = write(lib / "01-a.qmd", _xtable("說明 & 甲 & 乙 & 丙", f"x & {wide} & 短 & 短"))
    r = lint(repo, "check_table_columns.py", doc)
    assert r.returncode == 1 and "l/c/r 欄" in r.stderr, r.stderr


def test_rotated_headers_count_as_one_line_not_their_length(repo: Path, lib: Path):
    rot = "\\rotatebox{90}{\\texttt{system\\_administrator}\\,}"
    doc = write(lib / "01-a.qmd", _xtable(f"說明 & {rot} & {rot} & {rot}", "x & 是 & 否 & 是"))
    assert lint(repo, "check_table_columns.py", doc).returncode == 0


def test_stacked_lines_in_a_cell_count_their_longest_line(repo: Path, lib: Path):
    stacked = "\\texttt{e39ed6d22e}\\newline\\texttt{d4ef292041}\\newline\\texttt{b9bb71d043}"
    doc = write(lib / "01-a.qmd", _xtable("說明 & 提交 & 日期 & 代號", f"x & {stacked} & 09-10 & R1"))
    assert lint(repo, "check_table_columns.py", doc).returncode == 0  # 每行 10 字，不是 30


def test_a_smaller_table_font_leaves_more_room(repo: Path, lib: Path):
    cells = "x & 二十四顯示寬的長說明文字 & 十二寬的字樣 & 十二寬的字樣"  # 24＋12＋12＝48：正文字級超過 44
    assert lint(repo, "check_table_columns.py", write(lib / "01-a.qmd", _xtable("說明 & 甲 & 乙 & 丙", cells))).returncode == 1
    small = write(lib / "01-a.qmd", _xtable("說明 & 甲 & 乙 & 丙", cells, before="{\\footnotesize\n"))
    assert lint(repo, "check_table_columns.py", small).returncode == 0  # 0.8 倍：38


def test_a_caption_with_a_short_title_is_a_caption(repo: Path, lib: Path):
    doc = write(
        lib / "01-a.qmd",
        GOOD + "\n\\begin{table}\n\\caption[短]{長標題}\\label{tbl:a}\n"
        "\\begin{tabularx}{\\linewidth}{X}a\\\\\\end{tabularx}\n\\end{table}\n",
    )
    assert lint(repo, "check_table_template.py", doc).returncode == 0


def test_a_long_table_does_not_borrow_the_caption_of_the_float_before_it(repo: Path, lib: Path):
    doc = write(
        lib / "01-a.qmd",
        GOOD + "\n\\begin{table}\n\\caption{前一張}\\label{tbl:a}\n"
        "\\begin{tabularx}{\\linewidth}{X}a\\\\\\end{tabularx}\n\\end{table}\n\n"
        "\\begin{xltabular}{\\linewidth}{X}\na\\\\\\endhead\n\\endlastfoot\n\\end{xltabular}\n",
    )
    r = lint(repo, "check_table_template.py", doc)
    assert r.returncode == 1
    assert "無 \\caption" in r.stderr


# ---- 字元與 TikZ（check_forbidden_chars、check_tikz_layout）----


@pytest.mark.parametrize("char", ["⑨", "⑩", "⑳", "㉑"])
def test_every_circled_number_is_forbidden(repo: Path, lib: Path, char: str):
    r = lint(repo, "check_forbidden_chars.py", write(lib / "01-a.qmd", GOOD + f"\n步驟 {char} 先做。\n"))
    assert r.returncode == 1


def test_a_decimal_absolute_coordinate_is_flagged(repo: Path, lib: Path):
    tikz = "\\begin{tikzpicture}[diagram/layout]\n\\node at (.5,1) {a};\n\\end{tikzpicture}\n"
    r = lint(repo, "check_tikz_layout.py", write(lib / "01-a.qmd", GOOD + "\n" + tikz))
    assert r.returncode == 1
    assert "絕對座標" in r.stderr


def test_nested_brackets_in_tikz_options_do_not_hide_the_layout(repo: Path, lib: Path):
    tikz = "\\begin{tikzpicture}[>={Stealth[round]}, diagram/layout]\n\\node (a) {a};\n\\end{tikzpicture}\n"
    assert lint(repo, "check_tikz_layout.py", write(lib / "01-a.qmd", GOOD + "\n" + tikz)).returncode == 0


# ---- 文體（check_doc_type）----


@pytest.mark.parametrize(
    "line",
    ["type: 'spec'", "type: spec  # 規格書", 'type: "design-note"'],
)
def test_type_values_are_read_like_yaml(repo: Path, lib: Path, line: str):
    declare(lib, "doc-lint:\n  types: [spec, design-note]\n")
    doc = write(lib / "01-a.qmd", f"---\ntitle: x\n{line}\n---\n\n## 1. 甲\n")
    assert lint(repo, "check_doc_type.py", doc).returncode == 0


def test_type_is_read_from_the_frontmatter_only(repo: Path, lib: Path):
    declare(lib, "doc-lint:\n  types: [spec]\n")
    doc = write(lib / "01-a.qmd", "---\ntitle: x\n---\n\n```yaml\ntype: spec\n```\n")
    r = lint(repo, "check_doc_type.py", doc)
    assert r.returncode == 1
    assert "缺少 type" in r.stderr


def test_month_and_year_dates_are_not_citations(repo: Path, lib: Path):
    declare(lib, "doc-lint:\n  types: [paper]\n  paper-type: paper\n")
    doc = write(
        lib / "01-a.qmd",
        "---\ntitle: x\ntype: paper\n---\n\n## 1. 甲\n\n資料取自 May 2025、June 2025 與 July 2025。\n",
    )
    r = lint(repo, "check_doc_type.py", doc)
    assert r.returncode == 1
    assert "文獻引用僅 0 處" in r.stderr


# ---- 文獻（check_citations）----


@pytest.fixture
def bib(lib: Path) -> Path:
    declare(lib, "bibliography: refs.bib\n")
    return write(lib / "refs.bib", "@book{kelsen1991,\n  title = {x}\n}\n")


def test_quarto_cross_references_and_code_are_not_citations(repo: Path, lib: Path, bib: Path):
    doc = write(lib / "01-a.qmd", GOOD + "\n見 [@fig-a; @fig-b] 與 [@kelsen1991]；寫法是 `[@key]`。\n")
    assert lint(repo, "check_citations.py", doc).returncode == 0, lint(repo, "check_citations.py", doc).stderr


def test_a_narrative_citation_must_be_in_the_bibliography(repo: Path, lib: Path, bib: Path):
    doc = write(lib / "01-a.qmd", GOOD + "\n@nosuchkey 指出，寄信到 a@b.com 不算引用。\n")
    r = lint(repo, "check_citations.py", doc)
    assert r.returncode == 1
    assert "nosuchkey" in r.stderr
    assert "b.com" not in r.stderr


def test_handwritten_citation_lines_count_code_blocks(repo: Path, lib: Path, bib: Path):
    doc = write(lib / "01-a.qmd", "```python\nx = 1\ny = 2\nz = 3\n```\n\n見（Kelsen, 1991）。\n")
    r = lint(repo, "check_citations.py", doc)
    assert r.returncode == 1
    assert "01-a.qmd:7" in r.stderr


def test_arxiv_ids_are_read_with_quotes_and_versions(repo: Path, lib: Path):
    declare(lib, "bibliography: refs.bib\n")
    write(lib / "refs.bib", '@misc{a,\n  eprint = "2301.12345"\n}\n@misc{b,\n  eprint = {2302.00001v2}\n}\n')
    doc = write(lib / "01-a.qmd", GOOD + "\n見 [@a]（arXiv:2301.12345）與 [@b]（arXiv:2302.00001v2）。\n")
    assert lint(repo, "check_citations.py", doc).returncode == 0


# ---- Mermaid（check_mermaid）----


def test_quarto_mermaid_cells_are_checked(repo: Path, lib: Path):
    doc = write(
        lib / "01-a.qmd", GOOD + "\n```{mermaid}\n%%{initialize: {'theme': 'base'}}%%\nflowchart LR\n  A --> B\n```\n"
    )
    r = lint(repo, "check_mermaid.py", doc)
    assert r.returncode == 1
    assert "init" in r.stderr


def test_a_class_definition_for_several_classes_is_checked(repo: Path, lib: Path):
    page = write(lib / "a.md", "# 圖\n\n```mermaid\nflowchart LR\n  A --> B\n  classDef a,b fill:#f00\n```\n")
    r = lint(repo, "check_mermaid.py", page)
    assert r.returncode == 1
    assert "fill:#f00" in r.stderr


def test_a_mermaid_example_inside_another_fence_is_not_a_diagram(repo: Path, lib: Path):
    page = write(
        lib / "a.md",
        "# 反例\n\n````markdown\n```mermaid\nflowchart LR\n  subgraph S1\n    A\n  end\n```\n````\n",
    )
    assert lint(repo, "check_mermaid.py", page).returncode == 0


# ---- 產物層（check_layout、check_float_adjacency）----


def test_layout_checks_only_the_pdfs_of_current_sources(repo: Path, lib: Path, monkeypatch: pytest.MonkeyPatch):
    declare(lib, "format:\n  pdf:\n    pdf-engine: xelatex\n")
    src = write(lib / "01-a.qmd", GOOD)
    pdf, orphan = finding.pdf_for(src), finding.output_dir(repo) / lib.relative_to(repo) / "old.pdf"
    for p in (pdf, orphan):
        write(p, "")
        os.utime(p, (src.stat().st_mtime + 10,) * 2)
    off_page = '<page width="10" height="10">\n<word xMin="1" yMin="1" xMax="99" yMax="5">舊</word>\n</page>'
    monkeypatch.setattr(finding, "find_tool", lambda _name: "/usr/bin/pdftotext")
    monkeypatch.setattr(check_layout, "_pdftotext", lambda *args: off_page if str(orphan) in args else "")
    res = check_layout.run(lib)
    assert not res.blocked
    assert res.findings == []  # 只有 old.pdf 印到紙外，但它沒有來源


def test_a_float_without_a_label_does_not_borrow_the_next_label():
    text = (
        "導入。\n\n\\begin{figure}\n\\caption{沒有 label 的圖}\n\\end{figure}\n\n"
        "再導入。\n\n\\begin{figure}\n\\caption{第二張圖的標題}\\label{fig:second}\n\\end{figure}\n"
    )
    labels = [label for _, label, _, _ in check_float_adjacency._floats(text)]
    assert labels == ["fig:second"]


# ---- 產物層遇到 include 片段：Quarto 不單獨編譯 `_` 開頭的檔案，要到把它印出來的那份 PDF 去驗 ----


def _report(lib: Path, monkeypatch: pytest.MonkeyPatch, main: str, **fragments: str) -> tuple[Path, list[Path]]:
    """一份主檔加 _chapters/ 裡的片段；pdftotext 換成假的。回傳主檔與各片段。"""
    declare(lib, "format:\n  pdf:\n    pdf-engine: xelatex\n")
    report = write(lib / "report.qmd", main)
    parts = [write(lib / "_chapters" / f"{name}.qmd", body) for name, body in fragments.items()]
    monkeypatch.setattr(finding, "find_tool", lambda _name: "/usr/bin/pdftotext")
    monkeypatch.setattr(check_layout, "_pdftotext", lambda *_args: "")
    monkeypatch.setattr(check_float_adjacency, "_pages", lambda *_args: [])  # CI 沒有 poppler
    return report, parts


def _built(doc: Path, newer_than: list[Path]) -> Path:
    pdf = write(finding.pdf_for(doc), "")
    stamp = max(p.stat().st_mtime for p in newer_than) + 10
    os.utime(pdf, (stamp, stamp))
    return pdf


INCLUDE_A = "{{< include _chapters/a.qmd >}}\n"


def test_layout_checks_fragments_through_the_document_that_includes_them(repo: Path, lib: Path, monkeypatch):
    report, parts = _report(lib, monkeypatch, INCLUDE_A, a=GOOD)
    pdf = _built(report, [report, *parts])
    seen: list[str] = []
    monkeypatch.setattr(check_layout, "_pdftotext", lambda *args: seen.extend(args) or "")

    res = check_layout.run(lib)

    assert not res.blocked, res.blocked
    assert res.summary.startswith("1 份")
    assert str(pdf) in seen and not any("_chapters" in s for s in seen)


def test_a_fragment_newer_than_the_document_pdf_is_stale(repo: Path, lib: Path, monkeypatch):
    report, (part,) = _report(lib, monkeypatch, INCLUDE_A, a=GOOD)
    pdf = _built(report, [report, part])
    os.utime(part, (pdf.stat().st_mtime + 10,) * 2)

    for module in (check_layout, check_float_adjacency):
        res = module.run(lib)
        assert res.blocked and "舊於原始碼" in res.blocked and "a.qmd" in res.blocked, res.blocked


def test_nested_includes_resolve_to_the_rendered_document(repo: Path, lib: Path, monkeypatch):
    report, parts = _report(lib, monkeypatch, INCLUDE_A, a="{{< include b.qmd >}}\n", b=GOOD)
    _built(report, [report, *parts])

    assert not check_layout.run(lib).blocked
    assert not check_float_adjacency.run(lib).blocked


def test_a_fragment_nobody_includes_cannot_be_verified(repo: Path, lib: Path, monkeypatch):
    # 寫在程式碼區塊與行內程式碼裡的 include 是示範，不算引用
    shown = "```\n{{< include _chapters/a.qmd >}}\n```\n寫法是 `{{< include _chapters/a.qmd >}}`。\n"
    report, parts = _report(lib, monkeypatch, shown, a=GOOD)
    _built(report, [report, *parts])

    for module in (check_layout, check_float_adjacency):
        res = module.run(lib)
        assert res.blocked and "沒有任何文件 include" in res.blocked and "a.qmd" in res.blocked, res.blocked


def test_float_adjacency_reads_the_pages_of_the_including_document(repo: Path, lib: Path, monkeypatch):
    chapter = (
        "這一段是導入圖表的說明文字內容。\n\n"
        "\\begin{figure}\n\\caption{遠離導入段落的那張圖}\\label{fig:far}\n\\end{figure}\n"
    )
    report, parts = _report(lib, monkeypatch, INCLUDE_A, a=chapter)
    pdf = _built(report, [report, *parts])
    pages = [None, "這一段是導入圖表的說明文字內容。", "別的內容", "遠離導入段落的那張圖"]
    asked: list[Path] = []
    monkeypatch.setattr(check_float_adjacency, "_pages", lambda _exe, p: asked.append(p) or pages)

    res = check_float_adjacency.run(lib)

    assert asked == [pdf]
    assert [f.message.split(" ")[0] for f in res.findings] == ["fig:far"]
    assert res.findings[0].file == parts[0]


# ---- 收在隱藏或非內容目錄裡的另一個 Quarto 專案 ----
# 走訪目錄本來就不進這些目錄；pre-commit 之類直接給檔名時要一致，不能把它當成第二個專案。


def vendored_project(repo: Path, folder: str) -> Path:
    """在 repo 底下放一個自帶 `_quarto.yml` 與違規文件庫的專案（如技能附的範本）。"""
    root = repo / folder
    write(root / "_quarto.yml", "project:\n  type: default\n")
    write(root / "_brand.yml", "color: {}\n")
    write(root / "docs" / "_metadata.yml", "doc-lint: {}\n")
    write(root / "docs" / "bad.md", "中文後面用了半形逗號,這是違規。\n")
    return root


def lint_from(cwd: Path, *args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(DOCLINT), "--only", "punctuation", *map(str, args)],
        cwd=cwd, capture_output=True, encoding="utf-8", check=False,
    )


@pytest.mark.parametrize("folder", [".vendor/skill/template", "assets/template"])
def test_files_of_a_vendored_project_are_not_a_second_project(repo: Path, lib: Path, folder: str):
    vendored = vendored_project(repo, folder)
    good = write(lib / "a.md", "中文後面用全形，沒有違規。\n")

    r = lint_from(repo, good, vendored / "_quarto.yml", vendored / "docs" / "bad.md")

    assert r.returncode == 0, r.stderr
    assert "分屬不同" not in r.stderr
    assert "略過 2 個路徑" in r.stderr  # 略過要說出來，不能靜靜吞掉


def test_only_vendored_paths_means_nothing_to_check(repo: Path):
    vendored = vendored_project(repo, ".vendor/skill/template")

    r = lint_from(repo, vendored / "_brand.yml", vendored / "docs" / "bad.md")

    assert r.returncode == 0, r.stderr
    assert "沒有要檢查的" in r.stdout


def test_only_vendored_paths_keeps_json_output_parseable(repo: Path):
    vendored = vendored_project(repo, ".vendor/skill/template")

    r = lint_from(repo, "--json", vendored / "docs" / "bad.md")

    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == []


def test_running_inside_a_vendored_project_still_checks_it(repo: Path):
    vendored = vendored_project(repo, ".vendor/skill/template")

    r = lint_from(vendored, "docs/bad.md")

    assert r.returncode == 1, r.stderr


def test_a_worktree_under_a_hidden_dir_is_checked_when_it_is_the_current_project(repo: Path):
    """worktree 常放在 `.claude/worktrees/`：在裡面工作時它就是目前專案，不能因為上層有專案就整個略過。"""
    worktree = vendored_project(repo, ".claude/worktrees/topic")

    r = lint_from(worktree, worktree / "docs" / "bad.md")

    assert r.returncode == 1, r.stderr


def test_a_visible_nested_project_is_still_rejected(repo: Path, lib: Path):
    other = vendored_project(repo, "examples/other")
    good = write(lib / "a.md", "中文後面用全形，沒有違規。\n")

    r = lint_from(repo, good, other / "docs" / "bad.md")

    assert r.returncode == 2
    assert "分屬不同的 Quarto 專案" in r.stderr


def test_plain_files_in_non_content_dirs_still_reach_their_library(repo: Path, lib: Path):
    """只略過「另一個專案」：庫裡非內容目錄的一般檔案（如圖範本）改了，仍要檢查所屬的庫。"""
    write(lib / "bad.md", "中文後面用了半形逗號,這是違規。\n")
    template = write(lib / "_assets" / "figure.md", "範本\n")

    r = lint_from(repo, template)

    assert r.returncode == 1, r.stderr


def test_brand_source_and_root_library_support(tmp_path: Path):
    """單層根目錄專案（root-library: true）與 brand-source 檢查可一起運作。"""
    from lint.checks import brand_source

    repo = tmp_path / "single"
    write(
        repo / "_quarto.yml",
        "project:\n  type: default\ndoc-lint:\n  root-library: true\n  types: [spec]\n",
    )
    write(repo / "_brand.yml", 'color:\n  palette:\n    ink: "#111111"\n')
    doc = write(repo / "a.qmd", "---\ntitle: A\ntype: spec\n---\n\n\\definecolor{x}{HTML}{111111}\n")
    assert finding.library_root(doc) == repo.resolve()
    res = brand_source.run(repo)
    assert len(res.findings) == 1 and "brand-source" in res.check
