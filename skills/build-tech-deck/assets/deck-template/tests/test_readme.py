"""根 README 的簡報與專論說明：同一份模板，路徑從這個倉庫的設定填。"""

from __future__ import annotations

from pathlib import Path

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
    assert "專論與簡報都鏡射到倉庫根 `_output/`" in text
    assert "`project.render` 是 `docs/**/*.qmd`" in text
    assert "uv run deckstyle build docs/slides/s0 --pdf" in text
    assert "`_output/docs/slides/s0/s0-brief.pptx`" in text
    assert "plan.pptx` 與同名 `.pdf`。\n\n```bash\nuv run deckstyle build docs/slides/s0 --pdf" in text


def test_render_without_a_deck_tells_you_to_create_one(repo: Path) -> None:
    write(repo / "_quarto.yml", QUARTO)
    text = readme.render(repo)
    assert "uv run deckstyle new slides/<名稱>" in text
    assert "產出在 `_output/slides/<名稱>/<名稱>.pptx`" in text


def test_render_says_to_set_output_dir_until_it_is_official(repo: Path) -> None:
    write(repo / "_quarto.yml", "project:\n  type: default\n")
    text = readme.render(repo)
    assert "設 `output-dir: _output` 後" in text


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

    edited = original.replace("s0-brief.pptx", "手改.pptx")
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
