"""邊界情況：每支測試釘住一個容易誤報或漏報的寫法。

巢狀文件庫、上層繼承的 Quarto 設定、程式碼圍欄裡的示範、Quarto 的交叉引用與 {mermaid} 區塊等。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import DOCLINT, bbox_doc, bbox_page, fake_pdftotext, run_check, write
from lint import library, pdf, project, quarto_facts, settings
from lint.checks import float_adjacency, layout

GOOD = "---\ntitle: x\ntype: spec\n---\n\n## 1. 本篇界定的事\n\n本篇說明一件事。\n"


def lint(repo: Path, check: str, *paths: Path):
    return run_check(repo, check, *(str(p.relative_to(repo)) for p in paths))


def declare(lib: Path, text: str) -> None:
    write(lib / "_metadata.yml", text if "doc-lint" in text else text + "doc-lint: {}\n")


# ---- 文件庫的範圍與設定 ----


def test_doc_lint_is_ordinary_yaml_but_must_be_a_mapping(repo: Path, lib: Path):
    doc = write(lib / "01-a.qmd", "中文,半形。\n")
    declare(lib, "doc-lint: {skip: [punctuation]}\n")
    assert lint(repo, "punctuation", doc).returncode == 0  # 單行對映就是 YAML，照讀
    declare(lib, "doc-lint: [punctuation]\n")
    r = lint(repo, "punctuation", doc)
    assert r.returncode == 2 and "對照表" in r.stderr


def test_a_mistyped_path_is_blocked_not_reported_as_outside_every_library(repo: Path, lib: Path):
    write(lib / "01-a.qmd", GOOD)
    r = run_check(repo, "punctuation", "demo/dosc/01-a.qmd")
    assert r.returncode == 2
    assert "路徑不存在" in r.stderr


def test_a_course_directory_checks_every_library_under_it(repo: Path, lib: Path):
    write(lib / "01-a.qmd", "中文,半形。\n")
    r = run_check(repo, "punctuation", "demo")
    assert r.returncode == 1
    assert "01-a.qmd" in r.stderr


def test_a_nested_library_keeps_its_own_skip(repo: Path, lib: Path):
    inner = lib / "appendix"
    declare(inner, "doc-lint:\n  skip: [punctuation]\n")
    write(inner / "x.qmd", "中文,半形。\n")
    outer = write(lib / "01-a.qmd", GOOD)
    assert lint(repo, "punctuation", outer).returncode == 0  # 外層庫不走進有自己設定的子庫
    r = lint(repo, "punctuation", inner / "x.qmd")
    assert r.returncode == 0
    assert "宣告略過" in r.stdout


def test_metadata_without_doc_lint_is_not_a_library(repo: Path):
    """範本這類目錄也帶 _metadata.yml，但沒宣告 doc-lint 就不是文件庫：它的連結相對的是複製後的位置。"""
    template = repo / "tools" / "template"
    write(template / "_metadata.yml", "course-code: '__CODE__'\n")
    r = lint(repo, "links", write(template / "README.md", "規範見 [AGENTS.md](../AGENTS.md)。\n"))
    assert r.returncode == 0
    assert "不屬於任何文件庫" in r.stdout


def test_quarto_settings_are_inherited_from_the_course(repo: Path, lib: Path):
    declare(repo / "demo", "format:\n  pdf:\n    pdf-engine: xelatex\nbibliography: refs.bib\n")
    write(repo / "demo" / "refs.bib", "@book{kelsen1991,\n  title = {x}\n}\n")
    declare(lib, "format:\n  pdf:\n    documentclass: article\n")
    cfg = settings.config(lib)
    assert cfg.pdf_engine == "xelatex"
    assert cfg.bibliography == ((repo / "demo" / "refs.bib").resolve(),)
    r = lint(repo, "citations", write(lib / "01-a.qmd", GOOD + "\n見 [@kelsen1991]。\n"))
    assert r.returncode == 0, r.stderr


def test_an_unset_pdf_engine_is_quartos_default_lualatex(repo: Path, lib: Path):
    """沒寫 pdf-engine 時 Quarto 用 lualatex：PDF 檢查要照跑，不能當成「不是 LaTeX」而略過。"""
    assert settings.config(lib).pdf_engine == "lualatex"  # 庫的 format 是 pdf
    r = lint(repo, "layout", write(lib / "01-a.qmd", GOOD))
    assert r.returncode in (0, 2) and "⊘" not in r.stdout, r.stdout + r.stderr


@pytest.mark.parametrize(("course", "library"), [("format: typst\n", "doc-lint: {}\n"), ("", "format: html\ndoc-lint: {}\n")])
def test_the_nearest_format_list_decides_whether_pdf_checks_apply(repo: Path, lib: Path, course: str, library: str):
    """專案寫了 format: pdf，近的一層改成 typst 或 html：Quarto 只編近的那一層的格式，不是 LaTeX PDF。"""
    write(repo / "_quarto.yml", "project:\n  output-dir: _output\nformat:\n  pdf:\n    pdf-engine: xelatex\n")
    if course:
        declare(repo / "demo", course)
    write(lib / "_metadata.yml", library)
    assert settings.config(lib).pdf_engine is None


def test_library_keys_in_quarto_yml_need_root_library(repo: Path, lib: Path):
    """`skip` 寫在 _quarto.yml 不會默默把專案根變成文件庫：沒寫 root-library: true 就擋下並說明。"""
    write(lib / "01-a.qmd", GOOD)
    write(repo / "_quarto.yml", "project:\n  output-dir: _output\ndoc-lint:\n  skip: [mermaid]\n")
    r = run_check(repo, "links", ".")
    assert r.returncode == 2 and "root-library" in r.stderr, r.stderr
    write(repo / "_quarto.yml", "project:\n  output-dir: _output\ndoc-lint:\n  root-library: true\n  skip: [mermaid]\n")
    project.project_config.cache_clear()
    assert library.library_root(repo / "README.md") == repo
    assert settings.config(repo).skip == {"mermaid"}


def test_thresholds_are_read_from_a_metadata_yaml_library(repo: Path, lib: Path):
    """庫的設定檔叫 _metadata.yaml 也是庫，它的門檻覆寫一樣要生效。"""
    from lint import thresholds

    (lib / "_metadata.yml").unlink()
    write(lib / "_metadata.yaml", "doc-lint:\n  thresholds:\n    doc-type:\n      min-citations: 7\n")
    assert thresholds.of(lib, "doc-type")["min-citations"] == 7


def test_numbers_on_the_project_root_is_blocked_not_a_traceback(repo: Path):
    r = run_check(repo, "numbers", ".")
    assert r.returncode == 2
    assert "Traceback" not in r.stderr


# ---- 連結（links）----


def test_a_markdown_link_resolves_against_its_own_directory_only(repo: Path, lib: Path):
    write(lib / "glossary.md", "# 名詞\n")
    page = write(lib / "guide" / "howto.md", "見 [術語](glossary.md)。\n")  # 檔案在上一層，不在 guide/
    r = lint(repo, "links", page)
    assert r.returncode == 1
    assert "glossary.md" in r.stderr


def test_a_year_after_a_section_reference_is_not_a_section(repo: Path, lib: Path):
    write(lib / "02-b.qmd", '---\ntitle: "00-02-乙篇"\n---\n\n## 1. 甲\n\n## 2. 乙\n\n## 3. 丙\n')
    doc = write(lib / "01-a.qmd", GOOD + "\n見 [乙篇](02-b.qmd) §3，2026 年。\n")
    assert lint(repo, "links", doc).returncode == 0


def test_links_in_code_are_examples_not_links(repo: Path, lib: Path):
    page = write(
        lib / "a.md",
        "# 寫法\n\n行內寫成 `[標題](missing.md)`。\n\n```markdown\n[範例](missing.md)\n```\n",
    )
    assert lint(repo, "links", page).returncode == 0


def test_links_to_any_file_type_must_exist(repo: Path, lib: Path):
    write(lib / "data.ttl", "")
    page = write(lib / "a.md", "# 檔案\n\n見 [本體](data.ttl) 與 ![圖](assets/missing.png)。\n")
    r = lint(repo, "links", page)
    assert r.returncode == 1
    assert "missing.png" in r.stderr
    assert "data.ttl" not in r.stderr


# ---- 標點（punctuation）----


def test_fences_pair_by_marker_and_length(repo: Path, lib: Path):
    page = write(
        lib / "a.md",
        "# 圍欄\n\n````markdown\n```mermaid\n工作中: 掃卡\n```\n````\n\n```text\n~~~\n狀態: 未翻轉\n```\n",
    )
    assert lint(repo, "punctuation", page).returncode == 0


# ---- 章節（section-numbering）----


def test_anchors_with_classes_and_attributes_are_anchors(repo: Path, lib: Path):
    doc = write(
        lib / "01-a.qmd",
        GOOD + '\n## 2. 結尾 {#sec-end .unnumbered}\n\n![圖](x.png){#fig-flow width="80%"}\n\n'
        "見 \\cref{sec-end} 與 \\ref{fig-flow}。\n",
    )
    assert lint(repo, "section-numbering", doc).returncode == 0


def test_labels_inside_raw_latex_are_anchors(repo: Path, lib: Path):
    """表格與圖常整段寫成 raw LaTeX，\\label 在圍欄裡、\\cref 在正文；程式圍欄裡的 \\label 則不算錨點。"""
    raw = "```{=latex}\n\\begin{table}\\caption{範圍}\\label{tbl:scope}\\end{table}\n```\n"
    doc = write(lib / "01-a.qmd", GOOD + "\n範圍如\\cref{tbl:scope}。\n\n" + raw)
    assert lint(repo, "section-numbering", doc).returncode == 0
    code = "```{python}\nprint(r'\\label{tbl:fake}')\n```\n"
    doc = write(lib / "01-a.qmd", GOOD + "\n見\\cref{tbl:fake}。\n\n" + code)
    r = lint(repo, "section-numbering", doc)
    assert r.returncode == 1 and "tbl:fake" in r.stderr


def test_quarto_cross_references_need_an_anchor(repo: Path, lib: Path):
    """@sec-x 找不到錨點時 Quarto 只印出 ?@sec-x，不會失敗；錨點寫在標題、區塊屬性或程式碼區塊的 label 都算。"""
    body = (
        GOOD + "\n## 2. 結尾 {#sec-end}\n\n::: {.callout-note #nte-tip}\n提示\n:::\n\n"
        "```{python}\n#| label: fig-plot\nplot()\n```\n\n```{.python #lst-code}\nx = 1\n```\n\n"
        "見 @sec-end、@nte-tip、@fig-plot 與 @lst-code。\n"
    )
    doc = write(lib / "01-a.qmd", body)
    assert lint(repo, "section-numbering", doc).returncode == 0, lint(repo, "section-numbering", doc).stderr
    write(lib / "01-a.qmd", body + "\n另見 @sec-nowhere，寫法是 `@sec-demo`。\n")
    r = lint(repo, "section-numbering", doc)
    assert r.returncode == 1 and "sec-nowhere" in r.stderr and "sec-demo" not in r.stderr


def test_custom_cross_reference_types_are_not_citations(repo: Path, lib: Path):
    """crossref.custom 自訂的型別（專案、庫或文件宣告）和內建的一樣：要有錨點，也不是書目鍵。"""
    write(repo / "_quarto.yml", "project:\n  output-dir: _output\nbibliography: refs.bib\n"
                                "crossref:\n  custom:\n    - kind: float\n      reference-prefix: 影片\n      key: vid\n")
    write(repo / "refs.bib", "@book{key,\n title={x}\n}\n")
    front = "---\ntitle: x\ncrossref:\n  custom:\n    - {kind: float, reference-prefix: 訪談, key: itv}\n---\n\n"
    body = front + "::: {#vid-demo}\n影片\n:::\n\n::: {#itv-one}\n訪談\n:::\n\n見 @vid-demo 與 @itv-one，依據 [@key]。\n"
    doc = write(lib / "01-a.qmd", body)
    for check in ("citations", "section-numbering"):
        assert lint(repo, check, doc).returncode == 0, lint(repo, check, doc).stderr
    write(lib / "01-a.qmd", body + "\n另見 @vid-nowhere。\n")
    r = lint(repo, "section-numbering", doc)
    assert r.returncode == 1 and "vid-nowhere" in r.stderr
    assert lint(repo, "citations", doc).returncode == 0


def test_fragments_use_the_settings_of_the_document_that_includes_them(repo: Path, lib: Path):
    """片段照主檔的 frontmatter 編譯：主檔自訂的型別與書目在片段裡都有效；另一份 include 它的主檔沒宣告就照報。"""
    write(lib / "own.bib", "@book{own,\n title={x}\n}\n")
    write(lib / "_parts" / "_p.qmd", "見 @itv-one，依據 [@own]。\n")
    front = "---\ntitle: x\nbibliography: own.bib\ncrossref:\n  custom:\n    - {kind: float, reference-prefix: 訪談, key: itv}\n---\n\n"
    body = "::: {#itv-one}\n訪談\n:::\n\n{{< include _parts/_p.qmd >}}\n"
    main = write(lib / "01-a.qmd", front + body)
    for check in ("citations", "section-numbering"):
        assert lint(repo, check, main).returncode == 0, lint(repo, check, main).stderr
    write(lib / "02-b.qmd", body)
    r = lint(repo, "citations", main)
    assert r.returncode == 1 and "_p.qmd" in r.stderr and "itv-one, own" in r.stderr


def test_anchors_are_shared_within_one_rendered_document(repo: Path, lib: Path):
    """include 進來的片段與主檔印在同一份 PDF：彼此的錨點引用得到；沒 include 它的文件引用不到。"""
    write(lib / "_parts" / "_fig.qmd", "\\begin{figure}\\caption{圖}\\label{fig:x}\\end{figure}\n\n見 \\cref{sec:main}。\n")
    main = write(lib / "main.qmd", "## 1. 主 \\label{sec:main}\n\n{{< include _parts/_fig.qmd >}}\n\n見 \\cref{fig:x}。\n")
    assert lint(repo, "section-numbering", main).returncode == 0, lint(repo, "section-numbering", main).stderr
    other = write(lib / "other.qmd", "見 \\cref{fig:x}。\n")
    r = lint(repo, "section-numbering", other)
    assert r.returncode == 1 and "other.qmd" in r.stderr and "main.qmd" not in r.stderr


def test_headings_inside_code_chunks_are_comments(repo: Path, lib: Path):
    doc = write(lib / "01-a.qmd", GOOD + "\n```{python}\n## 1. 這是註解\nx = 1\n```\n\n## 2. 乙\n")
    assert lint(repo, "section-numbering", doc).returncode == 0


def test_a_section_after_a_link_to_another_document_is_not_self_reference(repo: Path, lib: Path):
    write(lib / "spec.md", "# 規格\n")
    doc = write(lib / "01-a.qmd", GOOD + "\n見 [規格](spec.md) §5.2 與 [乙](02-b.qmd#sec-x) §1.1。\n")
    write(lib / "02-b.qmd", "## 1. 甲 {#sec-x}\n\n### 1.1 子\n")
    assert lint(repo, "section-numbering", doc).returncode == 0


def test_sections_out_of_order_are_flagged(repo: Path, lib: Path):
    doc = write(lib / "01-a.qmd", "## 1. 甲\n\n## 3. 丙\n\n## 2. 乙\n")
    r = lint(repo, "section-numbering", doc)
    assert r.returncode == 1
    assert "順序" in r.stderr


# ---- include 的路徑：Quarto 一律從主檔所在目錄算，寫在片段裡的也一樣；開頭是 / 的從專案根算 ----


def test_an_include_in_a_fragment_resolves_from_the_document(repo: Path, lib: Path):
    main = write(lib / "a.qmd", "{{< include _parts/_q.qmd >}}\n")
    leaf = write(lib / "_parts" / "_r.qmd", "內文。\n")
    part = write(lib / "_parts" / "_q.qmd", "{{< include _parts/_r.qmd >}}\n")
    r = lint(repo, "links", main)
    assert r.returncode == 0, r.stderr
    assert library.documents(lib) == {main: {main, part, leaf}}

    write(part, "{{< include _r.qmd >}}\n")  # 片段旁邊有這個檔，但 Quarto 找的是主檔旁邊
    r = lint(repo, "links", main)
    assert r.returncode == 1
    assert "_q.qmd:1" in r.stderr and "死連結：_r.qmd" in r.stderr and "a.qmd" in r.stderr
    assert library.documents(lib) == {main: {main, part}}


def test_every_level_of_nested_includes_resolves_from_the_document(repo: Path, lib: Path):
    """主檔與片段在不同目錄，中間還隔著一份 `.md` 片段。"""
    leaf = write(lib / "_shared" / "_leaf.qmd", "內文。\n")
    middle = write(lib / "_shared" / "_middle.md", "{{< include ../_shared/_leaf.qmd >}}\n")
    top = write(lib / "_shared" / "_top.qmd", "{{< include ../_shared/_middle.md >}}\n")
    main = write(lib / "guide" / "a.qmd", "{{< include ../_shared/_top.qmd >}}\n")
    r = lint(repo, "links", main)
    assert r.returncode == 0, r.stderr
    assert library.documents(lib) == {main: {main, top, middle, leaf}}
    assert library.printed_in(lib) == {main: [main], top: [main], leaf: [main]}

    write(middle, "{{< include _leaf.qmd >}}\n")
    r = lint(repo, "links", main)
    assert r.returncode == 1 and "_middle.md:1" in r.stderr and "guide/a.qmd" in r.stderr


def test_a_fragment_shared_by_two_directories_must_resolve_in_both(repo: Path, lib: Path):
    """同一片段在兩個目錄的主檔裡，同一個相對路徑指到不同的檔案；缺一個就只有那份主檔編不過。"""
    part = write(lib / "_parts" / "_q.qmd", "{{< include _near.qmd >}}\n")
    one = write(lib / "one" / "a.qmd", "{{< include ../_parts/_q.qmd >}}\n")
    two = write(lib / "two" / "b.qmd", "{{< include ../_parts/_q.qmd >}}\n")
    near_one = write(lib / "one" / "_near.qmd", "甲。\n")
    near_two = write(lib / "two" / "_near.qmd", "乙。\n")
    r = lint(repo, "links", part)
    assert r.returncode == 0, r.stderr
    assert library.documents(lib) == {one: {one, part, near_one}, two: {two, part, near_two}}

    near_two.unlink()
    r = lint(repo, "links", part)
    assert r.returncode == 1 and "_q.qmd:1" in r.stderr
    assert "two/b.qmd" in r.stderr and "one/a.qmd" not in r.stderr


def test_a_leading_slash_in_a_fragment_starts_at_the_project_root(repo: Path, lib: Path):
    leaf = write(lib / "_parts" / "_r.qmd", "內文。\n")
    part = write(lib / "_parts" / "_q.qmd", "{{< include /demo/docs/_parts/_r.qmd >}}\n")
    one = write(lib / "a.qmd", "{{< include _parts/_q.qmd >}}\n")
    two = write(lib / "sub" / "b.qmd", "{{< include /demo/docs/_parts/_q.qmd >}}\n")
    r = lint(repo, "links", one)
    assert r.returncode == 0, r.stderr
    assert library.documents(lib) == {one: {one, part, leaf}, two: {two, part, leaf}}

    write(part, "{{< include /_parts/_r.qmd >}}\n")
    r = lint(repo, "links", one)
    assert r.returncode == 1 and "死連結：/_parts/_r.qmd" in r.stderr


def test_a_document_included_elsewhere_must_resolve_in_both_places(repo: Path, lib: Path):
    """會單獨編譯的文件也可以被別份 include：它的 include 在自己的目錄與那份主檔的目錄都要找得到。"""
    write(lib / "sub" / "_near.qmd", "內文。\n")
    inner = write(lib / "sub" / "b.qmd", "{{< include _near.qmd >}}\n")
    assert lint(repo, "links", inner).returncode == 0
    write(lib / "a.qmd", "{{< include sub/b.qmd >}}\n")
    r = lint(repo, "links", inner)
    assert r.returncode == 1 and "b.qmd:1" in r.stderr and "a.qmd" in r.stderr


def test_a_fragment_nobody_includes_resolves_from_its_own_directory(repo: Path, lib: Path):
    """沒有主檔就不知道 Quarto 會從哪裡算：照它自己被編譯的情形，從自己的目錄算，並在訊息裡說明。"""
    write(lib / "_parts" / "_r.qmd", "內文。\n")
    part = write(lib / "_parts" / "_q.qmd", "{{< include _r.qmd >}}\n")
    r = lint(repo, "links", part)
    assert r.returncode == 0, r.stderr
    write(part, "{{< include _parts/_r.qmd >}}\n")
    r = lint(repo, "links", part)
    assert r.returncode == 1 and "本庫沒有文件 include" in r.stderr


def test_nested_fragments_use_the_settings_and_anchors_of_the_document(repo: Path, lib: Path):
    """第二層片段也印在主檔裡：主檔的書目、自訂型別與錨點都算數。"""
    write(lib / "own.bib", "@book{own,\n title={x}\n}\n")
    write(lib / "_parts" / "_r.qmd", "見 @itv-one 與 \\cref{sec:main}，依據 [@own]。\n")
    write(lib / "_parts" / "_q.qmd", "{{< include _parts/_r.qmd >}}\n")
    front = "---\ntitle: x\nbibliography: own.bib\ncrossref:\n  custom:\n    - {kind: float, reference-prefix: 訪談, key: itv}\n---\n\n"
    body = "## 1. 主 \\label{sec:main}\n\n::: {#itv-one}\n訪談\n:::\n\n{{< include _parts/_q.qmd >}}\n"
    main = write(lib / "a.qmd", front + body)
    for check in ("citations", "section-numbering"):
        r = lint(repo, check, main)
        assert r.returncode == 0, r.stderr


# ---- 哪些 include 會展開、片段裡的連結從哪裡算（以 Quarto 1.11.9 實際編譯核對，2026-12-22）----


@pytest.mark.parametrize("link", ["[x]({})", "![圖]({})", "\\href{{{}}}{{x}}", "```{{=latex}}\n\\href{{{}}}{{x}}\n```"])
def test_a_link_in_a_fragment_resolves_from_the_document(repo: Path, lib: Path, link: str):
    """Quarto 把片段原樣併進主檔：片段旁邊的檔案要從主檔的目錄寫起，只寫檔名就是死連結。"""
    write(lib / "main.txt", "")
    write(lib / "_parts" / "near.txt", "")
    main = write(lib / "a.qmd", "{{< include _parts/_q.qmd >}}\n")
    part = write(lib / "_parts" / "_q.qmd", f"{link.format('main.txt')}\n\n{link.format('_parts/near.txt')}\n")
    r = lint(repo, "links", main)
    assert r.returncode == 0, r.stderr

    write(part, link.format("near.txt") + "\n")
    r = lint(repo, "links", main)
    assert r.returncode == 1
    assert "死連結：near.txt" in r.stderr and "_q.qmd" in r.stderr and "a.qmd" in r.stderr


def test_a_link_in_a_shared_fragment_must_resolve_in_every_document(repo: Path, lib: Path):
    part = write(lib / "_parts" / "_q.qmd", "見 [資料](data.txt)。\n")
    for name in ("one", "two"):
        write(lib / name / "a.qmd", "{{< include ../_parts/_q.qmd >}}\n")
    write(lib / "one" / "data.txt", "")
    r = lint(repo, "links", part)
    assert r.returncode == 1 and "two/a.qmd" in r.stderr and "one/a.qmd" not in r.stderr

    write(part, "見 [資料](/demo/docs/one/data.txt)。\n")  # 開頭是 / 的從專案根算，哪份主檔都一樣
    assert lint(repo, "links", part).returncode == 0


def test_a_leading_slash_in_href_is_not_the_project_root(repo: Path, lib: Path):
    """raw LaTeX 的路徑 Quarto 不改寫：`/` 開頭在 PDF 裡就是檔案系統的絕對路徑。"""
    write(lib / "data.txt", "")
    doc = write(lib / "a.qmd", "\\href{/demo/docs/data.txt}{x}\n")
    r = lint(repo, "links", doc)
    assert r.returncode == 1 and "死連結：/demo/docs/data.txt" in r.stderr and "絕對路徑" in r.stderr


def test_link_text_and_sections_in_a_fragment_follow_the_document(repo: Path, lib: Path):
    """同名檔案在主檔旁與片段旁各有一份：標題與 §N 要拿讀者點得到的那一份比。"""
    write(lib / "b.qmd", "---\ntitle: 甲篇\n---\n\n## 1. 一\n\n## 2. 二\n")
    write(lib / "_parts" / "b.qmd", "---\ntitle: 乙篇\n---\n\n## 1. 一\n")
    write(lib / "a.qmd", "{{< include _parts/_q.qmd >}}\n")
    part = write(lib / "_parts" / "_q.qmd", "見 [甲篇](b.qmd) §2。\n")
    for check in ("links", "section-numbering"):
        r = lint(repo, check, part)
        assert r.returncode == 0, r.stderr

    write(part, "見 [乙篇](b.qmd) §3。\n")
    r = lint(repo, "links", part)
    assert r.returncode == 1 and "與目標標題「甲篇」不符" in r.stderr and "§3" in r.stderr
    r = lint(repo, "section-numbering", part)
    assert r.returncode == 1 and "§3" in r.stderr


@pytest.mark.parametrize("fence", ["```", "~~~", "```{.markdown}", "```{.markdown shortcodes=false}"])
def test_an_include_on_its_own_line_in_a_fence_is_expanded(repo: Path, lib: Path, fence: str):
    part = write(lib / "_parts" / "_q.qmd", "內文。\n")
    close = fence[:3]
    main = write(lib / "a.qmd", f"{fence}\n{{{{< include _parts/_q.qmd >}}}}\n{close}\n")
    assert lint(repo, "links", main).returncode == 0
    assert library.documents(lib) == {main: {main, part}}

    part.unlink()
    r = lint(repo, "links", main)
    assert r.returncode == 1 and "a.qmd:2" in r.stderr and "死連結：_parts/_q.qmd" in r.stderr


def test_only_the_document_can_switch_shortcodes_off(repo: Path, lib: Path):
    """`{shortcodes=false}` 的圍欄只在主檔裡有效；寫在片段裡的照樣展開。"""
    shown = "```{shortcodes=false}\n{{< include missing.qmd >}}\n```\n"
    main = write(lib / "a.qmd", shown + "\n````\n" + shown + "````\n")
    r = lint(repo, "links", main)
    assert r.returncode == 0, r.stderr
    write(main, "{{< include _parts/_q.qmd >}}\n")
    part = write(lib / "_parts" / "_q.qmd", shown)
    r = lint(repo, "links", part)
    assert r.returncode == 1 and "_q.qmd:2" in r.stderr


@pytest.mark.parametrize("text", [
    "寫法是 `{{< include missing.qmd >}}`。\n",
    "```\n{{{< include missing.qmd >}}}\n```\n",
    "寫法是 {{{< include missing.qmd >}}}。\n",
    "```\n前文 {{< include missing.qmd >}}\n```\n",
    "<!-- {{< include missing.qmd >}} -->\n",
    "```{=latex}\n% {{< include missing.qmd >}}\n```\n",
    "寫法是 ``{{< include missing.qmd >}}`` 或 `` {{< include missing.qmd >}} ``。\n",
])
def test_includes_that_print_as_written_on_purpose_are_not_references(repo: Path, lib: Path, text: str):
    doc = write(lib / "a.qmd", text)
    r = lint(repo, "links", doc)
    assert r.returncode == 0, r.stderr


def test_an_include_inside_a_multiline_comment_is_still_expanded(repo: Path, lib: Path):
    doc = write(lib / "a.qmd", "<!--\n{{< include missing.qmd >}}\n-->\n")
    r = lint(repo, "links", doc)
    assert r.returncode == 1 and "a.qmd:2" in r.stderr


@pytest.mark.parametrize("name", ["README.md", "CLAUDE.md", "CLAUDE.local.md", "AGENTS.local.md", "a.llms.md", "notes.md"])
def test_fences_in_markdown_nobody_includes_are_examples(repo: Path, lib: Path, name: str):
    """說明檔 Quarto 不編譯，其他 `.md` 看專案的 `project.render`：沒有文件 include 它，圍欄裡的就當示範。"""
    page = write(lib / name, "```\n{{< include missing.qmd >}}\n```\n")
    r = lint(repo, "links", page)
    assert r.returncode == 0, r.stderr
    write(page, "{{< include missing.qmd >}}\n")
    assert lint(repo, "links", page).returncode == 1

    write(page, "```\n{{< include missing.qmd >}}\n```\n")
    write(lib / "a.qmd", f"{{{{< include {name} >}}}}\n")  # 印進文件就會展開
    r = lint(repo, "links", page)
    assert r.returncode == 1 and f"{name}:2" in r.stderr


@pytest.mark.parametrize(("name", "entry"), [
    ("README.qmd", True), ("CLAUDE.md", True), ("CLAUDE.local.md", True), ("AGENTS.local.md", True),
    ("a.llms.md", True), ("a.llms.qmd", False), ("notes.md", False),
    ("claude.qmd", False), ("CLAUDE.local.qmd", False), ("AGENTS.local.qmd", False),
])
def test_entry_files_follow_the_ones_quarto_skips(name: str, entry: bool):
    assert library.is_entry(Path(name)) is entry


def test_a_document_named_claude_is_still_checked(repo: Path, lib: Path):
    """Quarto 只略過 CLAUDE.md；`claude.qmd` 照樣編譯，是庫的來源。"""
    doc = write(lib / "claude.qmd", "## 1. 一\n\n## 3. 三\n\n見 @fig-none。\n")
    assert library.sources(lib) == [doc]
    r = lint(repo, "section-numbering", doc)
    assert r.returncode == 1 and "§2" in r.stderr and "fig-none" in r.stderr


@pytest.mark.parametrize("text", [
    "見 {{< include _parts/_q.qmd >}}。\n",
    "{{< include _parts/_q.qmd >}} <!-- 第一章 -->\n",
    "- {{< include _parts/_q.qmd >}}\n",
    "> {{< include _parts/_q.qmd >}}\n",
    "{{<include _parts/_q.qmd>}}\n",
    "{{<  include _parts/_q.qmd >}}\n",
    "```{=latex}\n前文 {{< include _parts/_q.qmd >}}\n```\n",
    "```{=latex}\n``甲'' {{< include _parts/_q.qmd >}} ``乙''\n```\n",  # LaTeX 的引號不是行內程式碼
])
def test_an_include_quarto_does_not_expand_is_flagged(repo: Path, lib: Path, text: str):
    """目標存在也一樣：Quarto 把短代碼原文印進文件（或編不過），片段的內容不會出現。"""
    write(lib / "_parts" / "_q.qmd", "內文。\n")
    main = write(lib / "a.qmd", text)
    r = lint(repo, "links", main)
    assert r.returncode == 1 and "不會展開" in r.stderr and "a.qmd:" in r.stderr
    assert library.documents(lib) == {main: {main}}


@pytest.mark.parametrize(("text", "lost"), [
    ("{{< include _q.qmd >}}{{< include missing.qmd >}}\n", "{{< include missing.qmd >}}"),
    ("{{< include _q.qmd >}} 重要結論 {{< pagebreak >}}\n", "重要結論 {{< pagebreak >}}"),
    ("```\n{{< include _q.qmd >}} 結論 {{< pagebreak >}}\n```\n", "結論 {{< pagebreak >}}"),
])
def test_text_after_an_include_on_the_same_line_is_lost(repo: Path, lib: Path, text: str, lost: str):
    """行尾是另一個短代碼時，Quarto 照樣展開 include，但把它後面的字與短代碼全丟掉，沒有警告。"""
    part = write(lib / "_q.qmd", "內文。\n")
    main = write(lib / "a.qmd", text)
    r = lint(repo, "links", main)
    assert r.returncode == 1 and "丟掉" in r.stderr and lost in r.stderr
    assert library.documents(lib) == {main: {main, part}}


def test_includes_that_loop_back_are_flagged(repo: Path, lib: Path):
    part = write(lib / "_x.qmd", "{{< include _y.qmd >}}\n")
    write(lib / "_y.qmd", "內文。\n")
    main = write(lib / "a.qmd", "{{< include _x.qmd >}}\n\n{{< include _y.qmd >}}\n")  # 同一片段用兩次不是迴圈
    assert lint(repo, "links", main).returncode == 0
    for back in ("_x.qmd", "_y.qmd", "a.qmd"):  # 繞回上一層、自己、主檔
        write(lib / "_y.qmd", f"{{{{< include {back} >}}}}\n")
        r = lint(repo, "links", part)
        assert r.returncode == 1 and "_y.qmd:1" in r.stderr and "繞回自己" in r.stderr, back


def test_a_data_uri_or_an_overlong_path_does_not_stop_the_check(repo: Path, lib: Path):
    """Python 3.11–3.13 的 Path.exists() 遇到過長的檔名會丟 OSError，整支檢查就看不到別的死連結。"""
    doc = write(lib / "a.qmd", f"![圖](data:image/png;base64,{'A' * 5000})\n")
    r = lint(repo, "links", doc)
    assert r.returncode == 0, r.stderr
    write(doc, f"![圖]({'a' * 5000}.png)\n\n[x]({'b' * 5000}.qmd)\n\n[y](missing.txt)\n")
    r = lint(repo, "links", doc)
    assert r.returncode == 1 and "missing.txt" in r.stderr


@pytest.mark.parametrize("name", ["_q.qmd", "_有 空白.qmd"])
@pytest.mark.parametrize("quote", ['"', "'"])
def test_an_include_path_may_be_quoted(repo: Path, lib: Path, quote: str, name: str):
    part = write(lib / "_parts" / name, "內文。\n")
    main = write(lib / "a.qmd", f"{{{{< include {quote}_parts/{name}{quote} >}}}}\n")
    r = lint(repo, "links", main)
    assert r.returncode == 0, r.stderr
    assert library.documents(lib) == {main: {main, part}}

    part.unlink()
    r = lint(repo, "links", main)
    assert r.returncode == 1 and f"死連結：_parts/{name}" in r.stderr


def test_an_include_target_has_no_anchor(repo: Path, lib: Path):
    """Quarto 把 `#` 之後也當成檔名，找不到就編不過。"""
    write(lib / "_parts" / "_q.qmd", "內文。\n")
    main = write(lib / "a.qmd", "{{< include _parts/_q.qmd#sec-x >}}\n")
    assert lint(repo, "links", main).returncode == 1


# ---- 表格（table-columns、table-template）----


@pytest.mark.parametrize("spec", ["{p{.3\\linewidth}l}", "{m{3cm}l}", "{lb{2cm}}"])
def test_every_fixed_width_column_is_flagged(repo: Path, lib: Path, spec: str):
    doc = write(lib / "01-a.qmd", GOOD + f"\n\\begin{{tabular}}{spec}a & b\\\\\\end{{tabular}}\n")
    r = lint(repo, "table-columns", doc)
    assert r.returncode == 1
    assert "p{固定寬度}" in r.stderr


def test_a_plain_tabular_with_a_position_argument_is_checked(repo: Path, lib: Path):
    cell = "很長的儲存格文字" * 4
    doc = write(lib / "01-a.qmd", GOOD + f"\n\\begin{{tabular}}[t]{{ll}}{cell} & b\\\\\\end{{tabular}}\n")
    r = lint(repo, "table-columns", doc)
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
    r = lint(repo, "table-columns", doc)
    assert r.returncode == 1 and "l/c/r 欄" in r.stderr, r.stderr


def test_rotated_headers_count_as_one_line_not_their_length(repo: Path, lib: Path):
    rot = "\\rotatebox{90}{\\texttt{system\\_administrator}\\,}"
    doc = write(lib / "01-a.qmd", _xtable(f"說明 & {rot} & {rot} & {rot}", "x & 是 & 否 & 是"))
    assert lint(repo, "table-columns", doc).returncode == 0


def test_stacked_lines_in_a_box_count_their_longest_line(repo: Path, lib: Path):
    stacked = "\\parbox{3cm}{\\texttt{e39ed6d22e}\\newline\\texttt{d4ef292041}\\newline\\texttt{b9bb71d043}}"
    doc = write(lib / "01-a.qmd", _xtable("說明 & 提交 & 日期 & 代號", f"x & {stacked} & 09-10 & R1"))
    assert lint(repo, "table-columns", doc).returncode == 0  # 每行十幾字，不是 30


def test_a_smaller_table_font_leaves_more_room(repo: Path, lib: Path):
    cells = "x & 二十四顯示寬的長說明文字 & 十二寬的字樣 & 十二寬的字樣"  # 24＋12＋12＝48：正文字級超過 44
    assert lint(repo, "table-columns", write(lib / "01-a.qmd", _xtable("說明 & 甲 & 乙 & 丙", cells))).returncode == 1
    small = write(lib / "01-a.qmd", _xtable("說明 & 甲 & 乙 & 丙", cells, before="{\\footnotesize\n"))
    assert lint(repo, "table-columns", small).returncode == 0  # 0.8 倍：38


def test_a_caption_with_a_short_title_is_a_caption(repo: Path, lib: Path):
    doc = write(
        lib / "01-a.qmd",
        GOOD + "\n\\begin{table}\n\\caption[短]{長標題}\\label{tbl:a}\n"
        "\\begin{tabularx}{\\linewidth}{X}a\\\\\\end{tabularx}\n\\end{table}\n",
    )
    assert lint(repo, "table-template", doc).returncode == 0


def test_a_long_table_does_not_borrow_the_caption_of_the_float_before_it(repo: Path, lib: Path):
    doc = write(
        lib / "01-a.qmd",
        GOOD + "\n\\begin{table}\n\\caption{前一張}\\label{tbl:a}\n"
        "\\begin{tabularx}{\\linewidth}{X}a\\\\\\end{tabularx}\n\\end{table}\n\n"
        "\\begin{xltabular}{\\linewidth}{X}\na\\\\\\endhead\n\\endlastfoot\n\\end{xltabular}\n",
    )
    r = lint(repo, "table-template", doc)
    assert r.returncode == 1
    assert "無 \\caption" in r.stderr


# ---- 字元與 TikZ（forbidden-chars、tikz-layout）----


@pytest.mark.parametrize("char", ["⑨", "⑩", "⑳", "㉑"])
def test_every_circled_number_is_forbidden(repo: Path, lib: Path, char: str):
    r = lint(repo, "forbidden-chars", write(lib / "01-a.qmd", GOOD + f"\n步驟 {char} 先做。\n"))
    assert r.returncode == 1


def test_a_decimal_absolute_coordinate_is_flagged(repo: Path, lib: Path):
    tikz = "\\begin{tikzpicture}[diagram/layout]\n\\node at (.5,1) {a};\n\\end{tikzpicture}\n"
    r = lint(repo, "tikz-layout", write(lib / "01-a.qmd", GOOD + "\n" + tikz))
    assert r.returncode == 1
    assert "絕對座標" in r.stderr


def test_nested_brackets_in_tikz_options_do_not_hide_the_layout(repo: Path, lib: Path):
    tikz = "\\begin{tikzpicture}[>={Stealth[round]}, diagram/layout]\n\\node (a) {a};\n\\end{tikzpicture}\n"
    assert lint(repo, "tikz-layout", write(lib / "01-a.qmd", GOOD + "\n" + tikz)).returncode == 0


# ---- 文體（doc-type）----


@pytest.mark.parametrize(
    "line",
    ["type: 'spec'", "type: spec  # 規格書", 'type: "design-note"'],
)
def test_type_values_are_read_like_yaml(repo: Path, lib: Path, line: str):
    declare(lib, "doc-lint:\n  types: [spec, design-note]\n")
    doc = write(lib / "01-a.qmd", f"---\ntitle: x\n{line}\n---\n\n## 1. 甲\n")
    assert lint(repo, "doc-type", doc).returncode == 0


def test_type_is_read_from_the_frontmatter_only(repo: Path, lib: Path):
    declare(lib, "doc-lint:\n  types: [spec]\n")
    doc = write(lib / "01-a.qmd", "---\ntitle: x\n---\n\n```yaml\ntype: spec\n```\n")
    r = lint(repo, "doc-type", doc)
    assert r.returncode == 1
    assert "缺少 type" in r.stderr


def test_month_and_year_dates_are_not_citations(repo: Path, lib: Path):
    declare(lib, "doc-lint:\n  types: [paper]\n  paper-type: paper\n")
    doc = write(
        lib / "01-a.qmd",
        "---\ntitle: x\ntype: paper\n---\n\n## 1. 甲\n\n資料取自 May 2025、June 2025 與 July 2025。\n",
    )
    r = lint(repo, "doc-type", doc)
    assert r.returncode == 1
    assert "文獻引用僅 0 處" in r.stderr


# ---- 文獻（citations）----


@pytest.fixture
def bib(lib: Path) -> Path:
    declare(lib, "bibliography: refs.bib\n")
    return write(lib / "refs.bib", "@book{kelsen1991,\n  title = {x}\n}\n")


def test_quarto_cross_references_and_code_are_not_citations(repo: Path, lib: Path, bib: Path):
    doc = write(lib / "01-a.qmd", GOOD + "\n見 [@fig-a; @fig-b] 與 [@kelsen1991]；寫法是 `[@key]`。\n")
    assert lint(repo, "citations", doc).returncode == 0, lint(repo, "citations", doc).stderr


def test_a_narrative_citation_must_be_in_the_bibliography(repo: Path, lib: Path, bib: Path):
    doc = write(lib / "01-a.qmd", GOOD + "\n@nosuchkey 指出，寄信到 a@b.com 不算引用。\n")
    r = lint(repo, "citations", doc)
    assert r.returncode == 1
    assert "nosuchkey" in r.stderr
    assert "b.com" not in r.stderr


def test_handwritten_citation_lines_count_code_blocks(repo: Path, lib: Path, bib: Path):
    doc = write(lib / "01-a.qmd", "```python\nx = 1\ny = 2\nz = 3\n```\n\n見（Kelsen, 1991）。\n")
    r = lint(repo, "citations", doc)
    assert r.returncode == 1
    assert "01-a.qmd:7" in r.stderr


def test_every_bibliography_level_and_list_entry_counts(repo: Path, lib: Path):
    """Quarto 把專案、各層與文件的 bibliography 串起來，清單裡的每一份都算；不能只認一份或報設定有誤。"""
    write(repo / "_quarto.yml", "project:\n  output-dir: _output\nbibliography: root.bib\n")
    write(repo / "root.bib", "@book{rootkey,\n  title = {x}\n}\n")
    declare(lib, "bibliography: [a.bib, b.bib]\n")
    write(lib / "a.bib", "@book{akey,\n  title = {x}\n}\n")
    write(lib / "b.bib", "@book{bkey,\n  title = {x}\n}\n")
    write(lib / "own.bib", "@book{ownkey,\n  title = {x}\n}\n")
    doc = write(lib / "01-a.qmd", "---\ntitle: x\nbibliography: own.bib\n---\n\n見 [@rootkey; @akey; @bkey; @ownkey]。\n")
    assert lint(repo, "citations", doc).returncode == 0, lint(repo, "citations", doc).stderr
    other = write(lib / "02-b.qmd", "---\ntitle: y\n---\n\n見 [@ownkey]。\n")  # 別份文件的書目不算
    r = lint(repo, "citations", other)
    assert r.returncode == 1 and "02-b.qmd" in r.stderr and "ownkey" in r.stderr


def test_a_document_bibliography_alone_is_checked(repo: Path, lib: Path):
    write(lib / "own.bib", "@book{ownkey,\n  title = {x}\n}\n")
    doc = write(lib / "01-a.qmd", "---\ntitle: x\nbibliography: own.bib\n---\n\n見 [@ownkey] 與 [@nokey]。\n")
    r = lint(repo, "citations", doc)
    assert r.returncode == 1 and "nokey" in r.stderr


@pytest.mark.parametrize("ref", ["@thm-main", "@lem-a", "@nte-x", "@alg-sort"])
def test_every_quarto_cross_reference_type_is_not_a_citation(repo: Path, lib: Path, bib: Path, ref: str):
    doc = write(lib / "01-a.qmd", GOOD + f"\n見 {ref} 與 [@kelsen1991]。\n")
    assert lint(repo, "citations", doc).returncode == 0, lint(repo, "citations", doc).stderr


def test_arxiv_ids_are_read_with_quotes_and_versions(repo: Path, lib: Path):
    declare(lib, "bibliography: refs.bib\n")
    write(lib / "refs.bib", '@misc{a,\n  eprint = "2301.12345"\n}\n@misc{b,\n  eprint = {2302.00001v2}\n}\n')
    doc = write(lib / "01-a.qmd", GOOD + "\n見 [@a]（arXiv:2301.12345）與 [@b]（arXiv:2302.00001v2）。\n")
    assert lint(repo, "citations", doc).returncode == 0


# ---- Mermaid（mermaid）----


def test_quarto_mermaid_cells_are_checked(repo: Path, lib: Path):
    doc = write(
        lib / "01-a.qmd", GOOD + "\n```{mermaid}\n%%{initialize: {'theme': 'base'}}%%\nflowchart LR\n  A --> B\n```\n"
    )
    r = lint(repo, "mermaid", doc)
    assert r.returncode == 1
    assert "init" in r.stderr


def test_a_class_definition_for_several_classes_is_checked(repo: Path, lib: Path):
    page = write(lib / "a.md", "# 圖\n\n```mermaid\nflowchart LR\n  A --> B\n  classDef a,b fill:#f00\n```\n")
    r = lint(repo, "mermaid", page)
    assert r.returncode == 1
    assert "fill:#f00" in r.stderr


def test_a_mermaid_example_inside_another_fence_is_not_a_diagram(repo: Path, lib: Path):
    page = write(
        lib / "a.md",
        "# 反例\n\n````markdown\n```mermaid\nflowchart LR\n  subgraph S1\n    A\n  end\n```\n````\n",
    )
    assert lint(repo, "mermaid", page).returncode == 0


# ---- 產物層（layout、float_adjacency）----


def test_layout_checks_only_the_pdfs_of_current_sources(repo: Path, lib: Path, monkeypatch: pytest.MonkeyPatch):
    declare(lib, "format:\n  pdf:\n    pdf-engine: xelatex\n")
    src = write(lib / "01-a.qmd", GOOD)
    built, orphan = pdf.pdf_for(src), project.output_dir(repo) / lib.relative_to(repo) / "old.pdf"
    for p in (built, orphan):
        write(p, "")
        os.utime(p, (src.stat().st_mtime + 10,) * 2)
    off_page = bbox_doc(bbox_page((99.0, 5.0, "舊"), width=10, height=10))
    monkeypatch.setattr(pdf, "locate", lambda _name: "/usr/bin/pdftotext")
    monkeypatch.setattr(layout, "_pdftotext", lambda *args: off_page if str(orphan) in args else fake_pdftotext(*args))
    monkeypatch.setattr(layout, "_rotated_pages", lambda *_args: {})
    res = layout.run(lib)
    assert not res.blocked
    assert res.findings == []  # 只有 old.pdf 印到紙外，但它沒有來源


def test_inside_quarto_post_render_only_the_rendered_pdfs_are_checked(repo: Path, lib: Path, monkeypatch):
    """只編了一份文件時，別份還沒有 PDF 不是這次的問題：post-render 只驗 Quarto 這次編出的 PDF。"""
    declare(lib, "format:\n  pdf:\n    pdf-engine: xelatex\n")
    done = write(lib / "01-a.qmd", GOOD)
    write(lib / "02-b.qmd", GOOD)  # 還沒編
    built = write(pdf.pdf_for(done), "")
    os.utime(built, (done.stat().st_mtime + 10,) * 2)
    monkeypatch.setattr(pdf, "locate", lambda _name: "/usr/bin/pdftotext")
    monkeypatch.setattr(layout, "_pdftotext", fake_pdftotext)
    monkeypatch.setattr(layout, "_rotated_pages", lambda *_args: {})
    assert layout.run(lib).blocked  # 不是 Quarto 呼叫的：整庫都要有 PDF
    monkeypatch.setenv(quarto_facts.RENDERED_FILES_ENV, str(built.relative_to(repo)) + "\n_output/other/x.html")
    res = layout.run(lib)
    assert not res.blocked and res.summary.startswith("1 份"), res
    monkeypatch.setenv(quarto_facts.RENDERED_FILES_ENV, "_output/other/x.pdf")
    assert layout.run(lib).skipped


def test_a_float_without_a_label_does_not_borrow_the_next_label():
    text = (
        "導入。\n\n\\begin{figure}\n\\caption{沒有 label 的圖}\n\\end{figure}\n\n"
        "再導入。\n\n\\begin{figure}\n\\caption{第二張圖的標題}\\label{fig:second}\n\\end{figure}\n"
    )
    labels = [label for _, label, _, _ in float_adjacency._floats(text)]
    assert labels == ["fig:second"]


# ---- 產物層遇到 include 片段：Quarto 不單獨編譯 `_` 開頭的檔案，要到把它印出來的那份 PDF 去驗 ----


def _report(lib: Path, monkeypatch: pytest.MonkeyPatch, main: str, **fragments: str) -> tuple[Path, list[Path]]:
    """一份主檔加 _chapters/ 裡的片段；pdftotext 換成假的。回傳主檔與各片段。"""
    declare(lib, "format:\n  pdf:\n    pdf-engine: xelatex\n")
    report = write(lib / "report.qmd", main)
    parts = [write(lib / "_chapters" / f"{name}.qmd", body) for name, body in fragments.items()]
    monkeypatch.setattr(pdf, "locate", lambda _name: "/usr/bin/pdftotext")
    monkeypatch.setattr(layout, "_pdftotext", fake_pdftotext)
    monkeypatch.setattr(layout, "_rotated_pages", lambda *_args: {})
    monkeypatch.setattr(float_adjacency, "_pages", lambda *_args: [])  # CI 沒有 poppler
    return report, parts


def _built(doc: Path, newer_than: list[Path]) -> Path:
    built = write(pdf.pdf_for(doc), "")
    stamp = max(p.stat().st_mtime for p in newer_than) + 10
    os.utime(built, (stamp, stamp))
    return built


INCLUDE_A = "{{< include _chapters/a.qmd >}}\n"


def test_layout_checks_fragments_through_the_document_that_includes_them(repo: Path, lib: Path, monkeypatch):
    report, parts = _report(lib, monkeypatch, INCLUDE_A, a=GOOD)
    built = _built(report, [report, *parts])
    seen: list[str] = []
    monkeypatch.setattr(layout, "_pdftotext", lambda *args: seen.extend(args) or fake_pdftotext(*args))

    res = layout.run(lib)

    assert not res.blocked, res.blocked
    assert res.summary.startswith("1 份")
    assert str(built) in seen and not any("_chapters" in s for s in seen)


def test_a_fragment_newer_than_the_document_pdf_is_stale(repo: Path, lib: Path, monkeypatch):
    report, (part,) = _report(lib, monkeypatch, INCLUDE_A, a=GOOD)
    built = _built(report, [report, part])
    os.utime(part, (built.stat().st_mtime + 10,) * 2)

    for module in (layout, float_adjacency):
        res = module.run(lib)
        assert res.blocked and "舊於原始碼" in res.blocked and "a.qmd" in res.blocked, res.blocked


def test_nested_includes_resolve_to_the_rendered_document(repo: Path, lib: Path, monkeypatch):
    report, parts = _report(lib, monkeypatch, INCLUDE_A, a="{{< include _chapters/b.qmd >}}\n", b=GOOD)
    _built(report, [report, *parts])

    assert not layout.run(lib).blocked
    assert not float_adjacency.run(lib).blocked


def test_a_fragment_nobody_includes_cannot_be_verified(repo: Path, lib: Path, monkeypatch):
    # 三個大括號與行內程式碼裡的 include 是示範，沒單獨成行的不會展開，都不算引用
    shown = "```\n{{{< include _chapters/a.qmd >}}}\n```\n`{{< include _chapters/a.qmd >}}` 與 {{< include _chapters/a.qmd >}}。\n"
    report, parts = _report(lib, monkeypatch, shown, a=GOOD)
    _built(report, [report, *parts])

    for module in (layout, float_adjacency):
        res = module.run(lib)
        assert res.blocked and "沒有任何文件 include" in res.blocked and "a.qmd" in res.blocked, res.blocked


def test_float_adjacency_reads_the_pages_of_the_including_document(repo: Path, lib: Path, monkeypatch):
    chapter = (
        "這一段是導入圖表的說明文字內容。\n\n"
        "\\begin{figure}\n\\caption{遠離導入段落的那張圖}\\label{fig:far}\n\\end{figure}\n"
    )
    report, parts = _report(lib, monkeypatch, INCLUDE_A, a=chapter)
    built = _built(report, [report, *parts])
    pages = [None, "這一段是導入圖表的說明文字內容。", "別的內容", "遠離導入段落的那張圖"]
    asked: list[Path] = []
    monkeypatch.setattr(float_adjacency, "_pages", lambda _exe, p: asked.append(p) or pages)

    res = float_adjacency.run(lib)

    assert asked == [built]
    assert [f.message.split(" ")[0] for f in res.findings] == ["fig:far"]
    assert res.findings[0].file == parts[0]


def test_float_pages_come_from_the_pdf_not_the_printed_page_numbers_in_aux(repo: Path, lib: Path, monkeypatch):
    """`.aux` 記的是印出來的頁碼：封面與目次之後從 1 重新起算，和 PDF 的第幾頁混用會量錯頁差。"""
    chapter = "這一段是導入圖表的說明文字內容。\n\n\\begin{figure}\n\\caption{遠離導入段落的那張圖}\\label{fig:far}\n\\end{figure}\n"
    report, parts = _report(lib, monkeypatch, INCLUDE_A, a=chapter)
    _built(report, [report, *parts])
    write(report.with_suffix(".aux"), "\\newlabel{fig:far}{{1}{1}{遠離導入段落的那張圖}{figure.1}{}}\n")  # 印出的第 1 頁
    pages = [None, None, "這一段是導入圖表的說明文字內容。", "別的內容", "遠離導入段落的那張圖"]
    monkeypatch.setattr(float_adjacency, "_pages", lambda *_args: pages)

    res = float_adjacency.run(lib)

    assert [f.message.split(" ")[0] for f in res.findings] == ["fig:far"], res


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


def test_a_visible_nested_project_is_checked_as_its_own_project(repo: Path, lib: Path):
    other = vendored_project(repo, "examples/other")
    good = write(lib / "a.md", "中文後面用全形，沒有違規。\n")

    r = lint_from(repo, good, other / "docs" / "bad.md")

    assert r.returncode == 1, r.stderr
    assert "bad.md" in r.stderr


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
    assert library.library_root(doc) == repo.resolve()
    res = brand_source.run(repo)
    assert len(res.findings) == 1 and "brand-source" in res.check
