"""quarto 模式：專案設定提供前置；跑完專案裡不能多出任何檔案。"""

from __future__ import annotations

import shutil

from conftest import FIXTURES, needs_quarto, run_json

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
