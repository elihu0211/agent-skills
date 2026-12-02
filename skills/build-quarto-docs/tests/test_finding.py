"""共用部分：文件庫的找法、來源檔的範圍、產物位置、輸出格式，以及給專案自己的檢查用的入口 lint.finding。"""

from __future__ import annotations

from pathlib import Path, PurePath

import doclint
import pytest
from conftest import write
from lint import files, library, pdf, project
from lint.result import Finding, Result


def test_library_is_the_nearest_directory_with_metadata(repo: Path, lib: Path):
    doc = write(lib / "00-總覽" / "a.qmd", "x")
    other = write(repo / "demo" / "notes" / "b.qmd", "x")
    assert library.library_root(doc) == lib
    assert library.library_root(lib) == lib
    assert library.library_root(other) is None  # 往上到專案根都沒有宣告 doc-lint 的 _metadata.yml


def test_nested_metadata_makes_a_separate_library(repo: Path, lib: Path):
    sub = lib / "team"
    write(sub / "_metadata.yml", "author: x\n")
    assert library.library_root(write(sub / "a.qmd", "x")) == lib  # 沒宣告 doc-lint：只是共用設定
    library.library_root.cache_clear()
    write(sub / "_metadata.yml", "author: x\ndoc-lint:\n  skip: [mermaid]\n")
    assert library.library_root(write(sub / "b.qmd", "x")) == sub
    assert library.markdown_sources(lib) == []  # 外層庫走訪時不進另一個庫


def test_metadata_without_doc_lint_is_shared_settings_not_a_library(repo: Path, lib: Path):
    write(repo / "demo" / "_metadata.yml", "author: x\n")
    write(repo / "_metadata.yml", "author: y\n")
    stray = write(repo / "demo" / "notes" / "b.qmd", "x")
    assert library.library_root(stray) is None
    assert library.library_root(write(lib / "a.qmd", "x")) == lib
    assert library.libraries_in(repo / "demo") == [lib]


@pytest.mark.parametrize(
    ("rel", "marks", "expected"),
    [
        ("demo/docs/01-x/a.qmd", {"demo/docs"}, "demo/docs"),
        ("demo/docs/team/a.qmd", {"demo/docs", "demo/docs/team"}, "demo/docs/team"),
        ("demo/notes/a.qmd", {"."}, None),  # 專案根永遠不是文件庫
        ("demo/a.qmd", {"demo"}, "demo"),  # 宣告了就是，不論深度
    ],
)
def test_nearest_library_is_one_rule_for_disk_and_tracked_files(rel: str, marks: set[str], expected: str | None):
    """同一條規則，磁碟（檢查）與版控清單（repo-check）只差在「有沒有 _metadata.yml」由誰回答。"""
    marked = {PurePath(m) for m in marks}
    got = library.nearest_library(PurePath(rel), marked.__contains__)
    assert got == (PurePath(expected) if expected else None)


def test_read_text_blocks_on_invalid_utf8(tmp_path: Path):
    bad = tmp_path / "a.qmd"
    bad.write_bytes(b"ok \xe4\xb8")  # 被腰斬的中文字
    with pytest.raises(files.Blocked, match="非法 UTF-8"):
        files.read_text(bad)


def test_library_roots_dedupe_and_skip_missing_and_foreign(repo: Path, lib: Path):
    a = write(lib / "a.qmd", "x")
    b = write(lib / "sub" / "b.qmd", "x")
    foreign = write(repo / "demo" / "README.md", "x")
    paths = [a, b, foreign, lib / "gone.qmd"]
    assert library.library_roots(paths) == [lib]


def test_libraries_in_skips_virtualenvs_and_outputs(repo: Path, lib: Path):
    write(repo / "demo" / ".venv" / "x" / "_metadata.yml", "")
    write(repo / "demo" / "_output" / "y" / "_metadata.yml", "")
    assert library.libraries_in(repo / "demo") == [lib]


def test_sources_are_qmd_without_readme_agents_or_build_dirs(repo: Path, lib: Path):
    keep = write(lib / "01-x" / "01-01-a.qmd", "x")
    write(lib / "README.qmd", "x")
    write(lib / "AGENTS.qmd", "x")
    write(lib / "CHANGELOG.qmd", "x")
    write(lib / "references" / "orig.qmd", "x")
    write(lib / "_assets" / "tikz" / "fig.qmd", "x")
    write(lib / ".quarto" / "z.qmd", "x")
    write(lib / "notes.md", "x")
    assert library.sources(lib) == [keep]


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ("project:\n  output-dir: _output\n", "_output"),
        ("project:\n  output-dir: build/pdf\n", "build/pdf"),
        ("project:\n  render: ['*.qmd']\n", "."),  # 沒寫 output-dir：default 專案就地輸出
    ],
)
def test_output_dir_comes_from_quarto_yml(repo: Path, config: str, expected: str):
    write(repo / "_quarto.yml", config)
    assert project.output_dir(repo) == repo / expected


def test_pdf_mirrors_source_path_under_output(repo: Path, lib: Path):
    src = write(lib / "01-x" / "a.qmd", "x")
    assert pdf.pdf_for(src) == repo / "_output" / "demo" / "docs" / "01-x" / "a.pdf"
    assert project.output_dir(repo) / lib.relative_to(repo) == repo / "_output" / "demo" / "docs"


def test_emit_exit_codes_and_hint(capsys):
    ok = Result("c", "lib", summary="1 份")
    bad = Result("c", "lib2", findings=[Finding("壞", Path("x.qmd"), 3)])
    blocked = Result("c", "lib3", blocked="沒有 PDF")
    skipped = Result("c", "lib4", skipped="沒有工具")

    assert doclint.emit([ok, skipped], {"c": "HINT"}) == 0
    assert doclint.emit([ok, bad], {"c": "HINT"}) == 1
    assert doclint.emit([ok, bad, blocked], {"c": "HINT"}) == 2
    out = capsys.readouterr()
    assert "✓ c[lib]: 1 份" in out.out
    assert "⊘ c[lib4]: 沒有工具" in out.out
    assert "x.qmd:3 壞" in out.err
    assert "沒有 PDF" in out.err


def test_hint_only_for_content_findings(capsys):
    doclint.emit([Result("c", "lib", blocked="沒有 PDF")], {"c": "HINT-TEXT"})
    assert "HINT-TEXT" not in capsys.readouterr().err
    doclint.emit([Result("c", "lib", findings=[Finding("壞")])], {"c": "HINT-TEXT"})
    assert "HINT-TEXT" in capsys.readouterr().err


def test_the_names_project_checks_import_stay_in_lint_finding():
    """專案自己的檢查與 repo 守門腳本從 lint.finding 匯入這些名稱；搬動實作時入口不能跟著變。"""
    from lint import finding

    for name in (
        "Finding", "Result", "label", "read_text", "LIBRARY_MARK", "NON_CONTENT_DIRS", "declares_library",
        "is_entry", "nearest_library", "project_config", "sources", "markdown_sources", "frontmatter", "config",
        "pdf_for", "Blocked",
    ):
        assert hasattr(finding, name), name
