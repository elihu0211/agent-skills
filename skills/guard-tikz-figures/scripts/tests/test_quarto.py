"""quarto 模式：專案設定提供前置；跑完專案裡不能多出任何檔案。"""

from __future__ import annotations

import shutil

import pytest
from conftest import FIXTURES, needs_quarto, run_json
from tikz_guard import context, quarto
from tikz_guard.source import find_sources

QUARTO_YML = """\
project:
  type: default
  output-dir: _site
format:
  pdf:
    include-in-header:
      - text: |
          \\usepackage{tikz}
          \\usetikzlibrary{arrows.meta,positioning}
"""


@needs_quarto
def test_quarto_mode_uses_project_preamble_and_leaves_no_files(capsys, tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "_quarto.yml").write_text(QUARTO_YML, encoding="utf-8")
    shutil.copy(FIXTURES / "doc.qmd", tmp_path / "docs" / "doc.qmd")
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
    _, report = run_json(capsys, tmp_path / "docs" / "doc.qmd", "--no-cache")
    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before
    assert report["figures"] == 2 and [(i["line"], i["rule"]) for i in report["issues"]] == [(13, "edge-through-node")]


@needs_quarto
def test_fragments_in_underscore_directories_use_the_project_preamble(capsys, monkeypatch, tmp_path):
    """章節放在 `_chapters/`、由主文件 include：Quarto 對 `_` 開頭目錄裡的檔案不套專案設定，探針要放在外面。"""
    monkeypatch.setattr(context, "_PROBES", {})  # 別的測試用同一份設定取過前置，不沿用
    chapters = tmp_path / "report" / "_chapters"
    chapters.mkdir(parents=True)
    (tmp_path / "_quarto.yml").write_text(QUARTO_YML, encoding="utf-8")
    shutil.copy(FIXTURES / "doc.qmd", chapters / "01-intro.qmd")
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
    _, report = run_json(capsys, chapters / "01-intro.qmd", "--no-cache")
    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before
    assert [(i["line"], i["rule"]) for i in report["issues"]] == [(13, "edge-through-node")]


@pytest.mark.parametrize(
    ("folder", "expected"),
    [("docs", "docs"), ("report/_chapters", "report"), ("_parts/a/b", "."), ("report/.draft/x", "report"), (".", ".")],
)
def test_the_probe_sits_in_the_nearest_directory_quarto_treats_as_project_content(tmp_path, folder, expected):
    (tmp_path / folder).mkdir(parents=True, exist_ok=True)
    assert quarto.probe_dir(tmp_path / folder / "a.qmd", tmp_path) == tmp_path / expected


def test_directory_scan_covers_fragments_but_not_outputs(tmp_path):
    """`_chapters/` 的 .qmd 是來源；Quarto 的輸出、快取與外掛不是，底線目錄裡的 .tex 要直接指定才查。"""
    sources = ["a.qmd", "b.tex", "_chapters/b.qmd", "book/_parts/x/c.qmd", "book/_d.qmd"]
    others = ["_site/a.qmd", "_output/a.tex", "_book/a.qmd", "_extensions/x/template.qmd", "_pdf/c.tex",
              "_assets/figures/a.tex", ".quarto/a.tex", "a_files/a.tex", "node_modules/a.tex"]
    for name in sources + others:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\\begin{tikzpicture}\\end{tikzpicture}\n", encoding="utf-8")
    assert {p.relative_to(tmp_path).as_posix() for p in find_sources([tmp_path])} == set(sources)
    assert find_sources([tmp_path / "_assets"]) == [tmp_path / "_assets" / "figures" / "a.tex"]
