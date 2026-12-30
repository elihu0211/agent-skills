"""根 README 的簡報與專論說明：同一份模板，路徑從這個倉庫的設定填。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import write

from deckstyle import cli, readme

QUARTO = """
project:
  type: default
  output-dir: _output
  render:
    - docs/**/*.qmd
author:
  - name: 作者甲
    affiliation: 範例單位
"""


def _project(root: Path, *, quarto: str = QUARTO) -> Path:
    write(root / "_quarto.yml", quarto)
    write(root / "docs/slides/s0/deck.yml", "output-file: s0-brief\n")
    write(root / "docs/slides/plan/deck.yml", "output-file: plan\n")
    return root


def test_render_fills_this_repos_paths(repo: Path) -> None:
    _project(repo)
    text = readme.render(repo)
    assert text.startswith("## 簡報與專論\n")
    assert "產出在 `_output/`" in text
    assert "`quarto render` 渲染 `docs/**/*.qmd`" in text
    assert (
        "```bash\nquarto render\nuv run deckstyle build docs/slides/plan --pdf\nuv run deckstyle build docs/slides/s0 --pdf\n```"
        in text
    )


def test_render_without_a_deck_tells_you_to_create_one(repo: Path) -> None:
    write(repo / "_quarto.yml", QUARTO)
    text = readme.render(repo)
    assert "uv run deckstyle new slides/<名稱>" in text
    assert "產出在 `_output/`" in text


def test_render_says_to_set_output_dir_until_it_is_official(repo: Path) -> None:
    write(repo / "_quarto.yml", "project:\n  type: default\n")
    write(repo / "docs/guide.qmd", "# 指南\n")
    text = readme.render(repo)
    assert "`quarto render` 渲染" in text
    assert "先在 `_quarto.yml` 設 `output-dir: _output`" in text


def test_write_is_idempotent_and_check_rejects_hand_edits(repo: Path, capsys) -> None:
    _project(repo)
    write(repo / "README.md", "# 專案\n\n既有說明。\n")
    assert cli.main(["readme", str(repo), "--check"]) == 1
    assert cli.main(["readme", str(repo), "--write"]) == 0
    assert "_output/" in (repo / ".gitignore").read_text(encoding="utf-8")
    original = (repo / "README.md").read_text(encoding="utf-8")
    assert original.startswith("# 專案\n\n既有說明。\n")
    assert readme.BEGIN in original and readme.END in original
    assert cli.main(["readme", str(repo), "--write"]) == 0
    assert (repo / "README.md").read_text(encoding="utf-8") == original
    assert cli.main(["readme", str(repo), "--check"]) == 0

    edited = original.replace("docs/slides/s0", "docs/slides/手改")
    (repo / "README.md").write_text(edited, encoding="utf-8")
    assert cli.main(["readme", str(repo), "--check"]) == 1
    assert "不一致" in capsys.readouterr().err
    assert cli.main(["readme", str(repo), "--write"]) == 0
    assert (repo / "README.md").read_text(encoding="utf-8") == original


def test_check_fails_when_output_dir_is_not_the_official_one(repo: Path, capsys) -> None:
    _project(repo, quarto="project:\n  type: default\n  output-dir: build\n")
    assert cli.main(["readme", str(repo), "--write"]) == 0
    assert cli.main(["readme", str(repo), "--check"]) == 1
    assert "要設為 _output" in capsys.readouterr().err


def test_write_keeps_text_after_the_marker(repo: Path) -> None:
    _project(repo)
    write(repo / "README.md", f"開頭\n\n{readme.BEGIN}\n舊\n{readme.END}\n\n結尾\n")
    assert cli.main(["readme", str(repo), "--write"]) == 0
    text = (repo / "README.md").read_text(encoding="utf-8")
    assert text.startswith("開頭\n\n")
    assert text.endswith("\n結尾\n")
    assert "舊" not in text


SUBPROJECT = """
[project]
name = "talks"
version = "0"
requires-python = ">=3.11"
dependencies = ["deckstyle"]

[tool.uv.sources]
deckstyle = { path = "../vendor/deckstyle", editable = true }
"""


def test_render_runs_deckstyle_in_the_subproject_that_declares_it(repo: Path) -> None:
    write(repo / "_quarto.yml", QUARTO)
    write(repo / "slides/pyproject.toml", SUBPROJECT)
    write(repo / "slides/talk/deck.yml", "output-file: talk\n")
    text = readme.render(repo)
    assert "uv run --project slides deckstyle build slides/talk --pdf" in text
    assert "\nuv run deckstyle" not in text


def test_render_uses_plain_uv_run_when_the_root_declares_deckstyle(repo: Path) -> None:
    write(repo / "_quarto.yml", QUARTO)
    write(repo / "pyproject.toml", '[project]\nname = "docs"\nversion = "0"\ndependencies = ["DeckStyle>=0.1"]\n')
    write(repo / "slides/talk/deck.yml", "output-file: talk\n")
    write(
        repo / "other/pyproject.toml", '[project]\nname = "other"\nversion = "0"\ndependencies = ["deckstyle-extra"]\n'
    )
    text = readme.render(repo)
    assert "\nuv run deckstyle build slides/talk --pdf\n" in text
    assert "--project" not in text


def test_each_deck_uses_its_nearest_deckstyle_project(repo: Path) -> None:
    write(repo / "_quarto.yml", QUARTO)
    write(repo / "pyproject.toml", '[project]\nname = "docs"\nversion = "0"\ndependencies = ["deckstyle"]\n')
    write(repo / "courses/pyproject.toml", SUBPROJECT)
    write(repo / "courses/intro/deck.yml", "output-file: intro\n")
    write(repo / "slides/talk/deck.yml", "output-file: talk\n")
    assert readme.commands(readme.collect(repo))[1:] == [
        "uv run --project courses deckstyle build courses/intro --pdf",
        "uv run deckstyle build slides/talk --pdf",
    ]


def test_render_without_a_deck_uses_the_only_deckstyle_project(repo: Path) -> None:
    write(repo / "_quarto.yml", QUARTO)
    write(repo / "slides/pyproject.toml", SUBPROJECT)
    text = readme.render(repo)
    assert "uv run --project slides deckstyle new slides/<名稱>" in text


def test_render_command_declared_in_quarto_replaces_quarto_render(repo: Path) -> None:
    write(repo / "_quarto.yml", QUARTO + "deckstyle:\n  render-command: ./scripts/build render\n")
    write(repo / "slides/talk/deck.yml", "output-file: talk\n")
    text = readme.render(repo)
    assert "```bash\n./scripts/build render\nuv run deckstyle build slides/talk --pdf\n```" in text
    assert "`./scripts/build render` 渲染 `docs/**/*.qmd`" in text
    assert "quarto render" not in text


def test_render_command_must_be_one_line(repo: Path, capsys) -> None:
    write(repo / "_quarto.yml", QUARTO + "deckstyle:\n  render-command: [make, docs]\n")
    assert cli.main(["readme", str(repo)]) == 2
    assert "deckstyle.render-command" in capsys.readouterr().err


def test_facts_are_mentioned_only_when_a_deck_declares_them(repo: Path) -> None:
    _project(repo)
    assert "facts" not in readme.render(repo)
    write(repo / "docs/slides/plan/deck.yml", "facts: values.py:values\noutput-file: plan\ntitle: 共 {count} 筆\n")
    text = readme.render(repo)
    assert "`deck.yml` 的 `facts`" in text
    assert "facts.py" not in text


def test_without_quarto_yml_the_section_asks_for_no_quarto(repo: Path, capsys) -> None:
    write(repo / "slides/talk/deck.yml", "output-file: talk\n")
    assert cli.main(["readme", str(repo), "--write"]) == 0
    text = (repo / "README.md").read_text(encoding="utf-8")
    for absent in ("quarto render", "Quarto", "XeLaTeX", "_quarto.yml", "project.render"):
        assert absent not in text, absent
    assert "```bash\nuv run deckstyle build slides/talk --pdf\n```" in text
    assert "產出在各簡報目錄的 `_output/`" in text
    assert "_output/" in (repo / ".gitignore").read_text(encoding="utf-8")
    assert cli.main(["readme", str(repo), "--check"]) == 0
    capsys.readouterr()
    assert cli.main(["readme", str(repo), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["render_command"] is None


def test_quarto_yml_without_documents_is_a_deck_only_repo(repo: Path) -> None:
    """`_quarto.yml` 只供作者與輸出位置：不要求 Quarto，產出位置照 `output-dir` 寫專案根的 `_output/`。"""
    write(repo / "_quarto.yml", "project:\n  output-dir: _output\nauthor:\n  - name: 作者甲\n")
    write(repo / "deck/deck.yml", "output-file: talk\n")
    assert cli.main(["readme", str(repo), "--write"]) == 0
    text = (repo / "README.md").read_text(encoding="utf-8")
    for absent in ("quarto render", "Quarto", "XeLaTeX", "_quarto.yml", "project.render", "各簡報目錄"):
        assert absent not in text, absent
    assert "```bash\nuv run deckstyle build deck --pdf\n```" in text
    assert "產出在 `_output/`" in text
    assert cli.main(["readme", str(repo), "--check"]) == 0


@pytest.mark.parametrize(
    "quarto",
    [
        "project:\n  type: book\nbook:\n  chapters: [index.md, ch1.md]\n",
        "project:\n  type: default\nformat: pdf\n",
    ],
)
def test_quarto_documents_written_in_md_still_count(repo: Path, quarto: str) -> None:
    write(repo / "_quarto.yml", quarto)
    write(repo / "index.md", "# 前言\n")
    facts = readme.collect(repo)
    assert facts.has_quarto and facts.render_command == "quarto render"
