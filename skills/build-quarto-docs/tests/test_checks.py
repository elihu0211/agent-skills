"""各支檢查：各一組好檔與壞檔，以 hook 呼叫的方式（腳本加檔案）跑，驗結束碼與訊息。"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from conftest import run_script, write
from lint.checks import float_adjacency as check_float_adjacency
from lint.checks import layout as check_layout

GOOD = "---\ntitle: 別篇\ntype: spec\n---\n\n## 1. 本篇界定的事\n\n本篇說明一件事，見 [別篇](02-b.qmd)。\n"
#: 不需要任何宣告就會在每個庫上跑的來源層檢查。
SOURCE_CHECKS = (
    "check_links.py",
    "check_forbidden_chars.py",
    "check_punctuation.py",
    "check_section_numbering.py",
    "check_table_columns.py",
    "check_table_template.py",
    "check_tikz_layout.py",
    "check_mermaid.py",
)


def lint(repo: Path, script: str, doc: Path, *args: str):
    return run_script(repo, script, *args, str(doc.relative_to(repo)))


def declare(lib: Path, text: str) -> None:
    """改寫文件庫的 `_metadata.yml`：庫的守門設定都在這裡，不在 hook。沒寫 doc-lint 的補上空宣告（仍是文件庫）。"""
    write(lib / "_metadata.yml", text if "doc-lint" in text else text + "doc-lint: {}\n")


def test_a_clean_document_passes_the_source_checks(repo: Path, lib: Path):
    write(lib / "02-b.qmd", GOOD)
    doc = write(lib / "01-a.qmd", GOOD)
    for script in SOURCE_CHECKS:
        r = lint(repo, script, doc)
        assert r.returncode == 0, (script, r.stderr)
    declare(lib, "doc-lint:\n  types: [spec, reference]\n")
    assert lint(repo, "check_doc_type.py", doc).returncode == 0


@pytest.mark.parametrize(
    ("script", "bad", "message"),
    [
        ("check_links.py", "見 [不存在](missing-file.qmd)。\n", "死連結"),
        ("check_forbidden_chars.py", "步驟 ① 先做。\n", "禁用字元"),
        ("check_punctuation.py", "中文,半形逗號。\n", "半形"),
        ("check_section_numbering.py", "## 3. 跳號\n", "缺少"),
        ("check_table_columns.py", "\\begin{tabular}{p{3cm}}a\\end{tabular}\n", "p{固定寬度}"),
        ("check_table_template.py", "\\begin{tabularx}{\\linewidth}{X}a\\\\\\end{tabularx}\n", "無 \\caption"),
        ("check_tikz_layout.py", "\\begin{tikzpicture}[x]\n\\node at (1,2) {a};\n\\end{tikzpicture}\n", "絕對座標"),
        (
            "check_mermaid.py",
            "```mermaid\nflowchart LR\n    subgraph 現場\n        A --> B\n    end\n```\n",
            "fill:transparent",
        ),
    ],
)
def test_each_source_check_fails_on_its_violation(repo: Path, lib: Path, script: str, bad: str, message: str):
    doc = write(lib / "01-a.qmd", GOOD + "\n" + bad)
    r = lint(repo, script, doc)
    assert r.returncode == 1, r.stdout
    assert message in r.stderr
    assert "01-a.qmd" in r.stderr


def test_a_check_reads_the_whole_library_not_just_the_passed_file(repo: Path, lib: Path):
    write(lib / "01-a.qmd", GOOD)
    bad = write(lib / "02-b.qmd", GOOD + "\n步驟 ② 先做。\n")
    # 只傳一份好檔，仍會整庫檢查而報出另一份的違規
    r = lint(repo, "check_forbidden_chars.py", lib / "01-a.qmd")
    assert r.returncode == 1
    assert bad.name in r.stderr


def test_files_outside_any_library_are_not_checked(repo: Path):
    stray = write(repo / "demo" / "notes" / "x.qmd", "步驟 ① 先做。\n")
    r = lint(repo, "check_forbidden_chars.py", stray)
    assert r.returncode == 0
    assert "不屬於任何文件庫" in r.stdout


def test_doc_type_rejects_unknown_and_missing_type(repo: Path, lib: Path):
    declare(lib, "doc-lint:\n  types: [spec, reference]\n")
    write(lib / "01-a.qmd", GOOD.replace("type: spec", "type: blog"))
    r = run_script(repo, "check_doc_type.py", str(lib))
    assert r.returncode == 1
    assert "未知的 type" in r.stderr

    write(lib / "01-a.qmd", "---\ntitle: x\n---\n\n## 1. a\n")
    r = run_script(repo, "check_doc_type.py", str(lib))
    assert "缺少 type" in r.stderr


def test_doc_type_paper_needs_citations_and_numbered_sections(repo: Path, lib: Path):
    declare(lib, "doc-lint:\n  types: [paper, spec]\n  paper-type: paper\n")
    write(lib / "01-a.qmd", GOOD.replace("type: spec", "type: paper"))
    r = run_script(repo, "check_doc_type.py", str(lib))
    assert r.returncode == 1
    assert "文獻引用僅" in r.stderr
    cited = GOOD.replace("type: spec", "type: paper") + "\n見 [@a; @b; @c]。\n"
    write(lib / "01-a.qmd", cited)
    r = run_script(repo, "check_doc_type.py", str(lib))
    assert r.returncode == 0, r.stderr


def test_citations_need_keys_in_the_bibliography(repo: Path, lib: Path):
    declare(lib, "bibliography: references.bib\n")
    write(lib / "references.bib", "@article{known,\n  title={x},\n}\n")
    doc = write(lib / "01-a.qmd", GOOD + "\n已知 [@known]，未知 [@unknown]。\n")
    r = lint(repo, "check_citations.py", doc)
    assert r.returncode == 1
    assert "unknown" in r.stderr

    write(lib / "01-a.qmd", GOOD + "\n已知 [@known]。\n")
    assert lint(repo, "check_citations.py", doc).returncode == 0


def test_citations_without_a_bibliography_file_is_blocked_not_a_content_failure(repo: Path, lib: Path):
    declare(lib, "bibliography: references.bib\n")
    doc = write(lib / "01-a.qmd", GOOD)
    r = lint(repo, "check_citations.py", doc)
    assert r.returncode == 2


# ---- 守門範圍由庫自己決定 ----


def test_checks_whose_premise_is_missing_skip_themselves(repo: Path, lib: Path):
    """沒有 bibliography、沒宣告文體詞彙、不是 xelatex：該庫沒有這些檢查要守的東西，略過而不是失敗。"""
    doc = write(lib / "01-a.qmd", "---\ntitle: x\n---\n\n沒有 type，也沒有書目 [@nowhere]。\n")
    for script in ("check_citations.py", "check_doc_type.py", "check_layout.py", "check_float_adjacency.py"):
        r = lint(repo, script, doc)
        assert r.returncode == 0, (script, r.stderr)
        assert "⊘" in r.stdout, script


def test_a_new_library_is_covered_without_any_registration(repo: Path):
    """範本：新目錄放一個 _metadata.yml，通用檢查就套用，不需動 hook。"""
    fresh = repo / "demo" / "notes"
    write(fresh / "_metadata.yml", "doc-lint: {}  # 新庫只要宣告\n")
    doc = write(fresh / "a.qmd", "中文,半形逗號。\n")
    r = lint(repo, "check_punctuation.py", doc)
    assert r.returncode == 1
    assert "半形" in r.stderr


def test_a_library_can_skip_a_check_it_declares_inapplicable(repo: Path, lib: Path):
    doc = write(lib / "01-a.qmd", "中文,半形逗號。\n")
    assert lint(repo, "check_punctuation.py", doc).returncode == 1
    declare(lib, "doc-lint:\n  skip: [punctuation]  # 理由寫這裡\n")
    r = lint(repo, "check_punctuation.py", doc)
    assert r.returncode == 0
    assert "宣告略過" in r.stdout


@pytest.mark.parametrize(
    "bad",
    [
        "doc-lint:\n  chekcs: [links]\n",  # 鍵拼錯：寧可擋下，不讓檢查悄悄少跑
        "doc-lint:\n  skip: [no-such-check]\n",
        "doc-lint:\n  types: [a]\n  paper-type: b\n",
        "doc-lint:\n  types: a, b\n",
        "doc-lint:\n  types: [a]\ndoc-lint:\n  types: [b]\n",  # 重複的鍵：Quarto 也讀不了
        "bibliography: [a.bib, b.bib]\n",
    ],
)
def test_a_misspelled_library_config_is_blocked_not_ignored(repo: Path, lib: Path, bad: str):
    declare(lib, bad)
    doc = write(lib / "01-a.qmd", GOOD)
    r = lint(repo, "check_links.py", doc)
    assert r.returncode == 2
    assert "設定有誤" in r.stderr or "重複的鍵" in r.stderr  # 重複的鍵在找庫時就擋下


def test_a_markdown_only_library_is_checked_for_links_and_punctuation(repo: Path):
    docs = repo / "demo" / "plain"
    write(docs / "_metadata.yml", "doc-lint: {}  # 純 Markdown 文件庫\n")
    write(docs / "README.md", "索引見 [甲](a.md)。\n")
    bad = write(docs / "a.md", "中文,半形逗號，見 [乙](missing.md)。\n")
    r = lint(repo, "check_punctuation.py", bad)
    assert r.returncode == 1
    assert "a.md" in r.stderr
    assert lint(repo, "check_links.py", bad).returncode == 1


def test_markdown_code_is_literal_and_qmd_code_fences_are_skipped(repo: Path):
    """.md 與 .qmd 的程式圍欄與行內程式碼都不當正文標點；僅保留 .qmd 的 raw LaTeX 圍欄（```{=latex}）。"""
    docs = repo / "demo" / "plain"
    write(docs / "_metadata.yml", "doc-lint: {}  # 純 Markdown 文件庫\n")
    code = "說明\n\n```mermaid\n未上工 --> 工作中: 掃卡\n```\n\n呼叫 `judge(烘乾分鐘, 重量)` 即可。\n"
    assert lint(repo, "check_punctuation.py", write(docs / "a.md", code)).returncode == 0
    assert lint(repo, "check_punctuation.py", write(docs / "b.qmd", code)).returncode == 0
    raw_tex = "```{=latex}\n\\caption{中文,測試}\n```\n"
    assert lint(repo, "check_punctuation.py", write(docs / "c.qmd", raw_tex)).returncode == 1


def test_links_ignore_file_declared_by_the_project(repo: Path, lib: Path):
    write(lib / "02-b.qmd", GOOD)
    doc = write(lib / "01-a.qmd", GOOD + "\n見 [舊文](retired/old.qmd)。\n")
    assert lint(repo, "check_links.py", doc).returncode == 1
    write(repo / "_quarto.yml", "project:\n  output-dir: _output\ndoc-lint:\n  link-ignore: tools/link-ignore.txt\n")
    assert lint(repo, "check_links.py", doc).returncode == 2  # 宣告了卻找不到清單：設定錯，不是內容違規
    write(repo / "tools" / "link-ignore.txt", "# 已退役\nretired/\n")
    assert lint(repo, "check_links.py", doc).returncode == 0


def test_links_check_link_text_and_section_of_the_target(repo: Path, lib: Path):
    write(lib / "02-b.qmd", '---\ntitle: "01-02-乙篇"\ntype: spec\n---\n\n## 1. 乙\n')
    doc = write(lib / "01-a.qmd", GOOD.replace("[別篇](02-b.qmd)", "[錯的名稱](02-b.qmd) §5"))
    r = lint(repo, "check_links.py", doc)
    assert r.returncode == 1
    assert "與目標標題" in r.stderr
    assert "無此節" in r.stderr


@pytest.mark.parametrize("script", SOURCE_CHECKS)
def test_an_unreadable_file_blocks_every_source_check(repo: Path, lib: Path, script: str):
    """非法 UTF-8：不默默替換字元而放行，也不報成內容違規。"""
    write(lib / "02-b.qmd", GOOD)
    bad = lib / "01-a.qmd"
    bad.write_bytes(b"\xff\xfe" + GOOD.encode())
    r = lint(repo, script, bad)
    assert r.returncode == 2, (script, r.stdout, r.stderr)
    assert "非法 UTF-8" in r.stderr


def test_outside_a_quarto_project_is_blocked(tmp_path: Path):
    doc = write(tmp_path / "demo" / "docs" / "a.qmd", "x")
    r = run_script(tmp_path, "check_links.py", str(doc))
    assert r.returncode == 2
    assert "_quarto.yml" in r.stderr


# ---- 產物層 ----


def test_product_checks_are_blocked_until_the_pdf_exists(repo: Path, lib: Path):
    if shutil.which("pdftotext") is None:
        pytest.skip("無 pdftotext")
    doc = write(lib / "01-a.qmd", GOOD)
    declare(lib, "format:\n  pdf:\n    pdf-engine: xelatex\n")
    for script in ("check_layout.py", "check_float_adjacency.py"):
        r = lint(repo, script, doc)
        assert r.returncode == 2, (script, r.stdout)
        assert "render" in r.stderr


def test_layout_detects_crushed_columns_and_off_page_text():
    crushed = "正文\n" + "\n".join(["欄", "被", "壓", "扁", "了"]) + "\n正文\n"
    assert check_layout._crushed(Path("x.pdf"), crushed)
    assert not check_layout._crushed(Path("x.pdf"), "一行很長的正常中文句子，不會被判成壓扁。\n" * 6)

    bbox = (
        '<page width="595.00" height="842.00">\n'
        '<word xMin="1" yMin="1" xMax="600.0" yMax="20.0">跑出去</word>\n'
        '<word xMin="1" yMin="1" xMax="100.0" yMax="900.0">掉下去</word>\n'
        "</page>"
    )
    msgs = " ".join(f.message for f in check_layout._offpage(Path("x.pdf"), bbox))
    assert "跑出去" in msgs
    assert "掉下去" in msgs


def test_float_adjacency_fingerprints_ignore_latex_noise():
    assert check_float_adjacency._plain(r"\textbf{甲}與\texttt{EMS\_P\_46} [乙](u.qmd)") == "甲與EMS_P_46乙"
    text = (
        "## 1. 標題\n\n導入段落在這裡。\n\n"
        "\\begin{table}\n\\caption{表的標題文字很長很長}\\label{tbl:x}\n\\end{table}\n"
    )
    ((line, label, cap, leads),) = check_float_adjacency._floats(text)
    assert (line, label) == (5, "tbl:x")
    assert cap == "表的標題文字很長很長"
    assert leads


def test_mermaid_checks_theme_colors_and_sequence_rect(repo: Path, lib: Path):
    good = write(
        lib / "01-good.md",
        "# 圖\n\n```mermaid\n---\nconfig:\n  look: neo\n---\nflowchart LR\n"
        '    subgraph S1["接入"]\n        A --> B\n    end\n'
        "    style S1 fill:transparent,stroke:#2563EB,stroke-width:1.5px\n```\n",
    )
    assert lint(repo, "check_mermaid.py", good).returncode == 0

    bad = write(
        lib / "02-bad.md",
        "# 壞圖\n\n```mermaid\n%%{init: {'theme': 'base'}}%%\nsequenceDiagram\n"
        "    rect rgb(248, 250, 252)\n        A->>B: 呼叫\n    end\n```\n",
    )
    r = lint(repo, "check_mermaid.py", bad)
    assert r.returncode == 1
    assert "init" in r.stderr
    assert "rect rgb" in r.stderr
