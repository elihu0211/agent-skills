"""檢查門檻：預設在 thresholds.yml，專案與文件庫可在 doc-lint.thresholds 覆寫（近者優先），寫錯就停下。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from conftest import SCRIPTS, run_script, write

from lint import thresholds

PAPER = "---\ntitle: 論文\ntype: paper\n---\n\n## 1. 前言\n\n依 [@a] 所述。\n"
BIB = "@article{a, title={T}, author={A}, journal={J}, year={2020}}\n"


def _paper_library(repo: Path, lib: Path, extra: str = "") -> Path:
    write(lib / "_metadata.yml", "bibliography: refs.bib\ndoc-lint:\n  types: [paper]\n  paper-type: paper\n" + extra)
    write(lib / "refs.bib", BIB)
    return write(lib / "01-a.qmd", PAPER)


def test_every_default_threshold_is_read_by_its_check():
    for check, keys in thresholds.defaults().items():
        source = (SCRIPTS / "lint" / "checks" / f"{check.replace('-', '_')}.py").read_text(encoding="utf-8")
        for key in keys:
            assert re.search(rf"[\"']{re.escape(key)}[\"']", source), f"{check}.{key} 沒有被 {check} 讀取"


def test_defaults_apply_without_any_override(repo: Path, lib: Path):
    doc = _paper_library(repo, lib)
    r = run_script(repo, "check_doc_type.py", str(doc))
    assert r.returncode == 1 and "至少 3" in r.stderr, r.stderr


def test_project_override_changes_the_threshold(repo: Path, lib: Path):
    doc = _paper_library(repo, lib)
    write(repo / "_quarto.yml", "project:\n  output-dir: _output\ndoc-lint:\n  thresholds:\n    doc-type:\n      min-citations: 1\n")
    assert run_script(repo, "check_doc_type.py", str(doc)).returncode == 0


def test_library_override_wins_over_the_project(repo: Path, lib: Path):
    doc = _paper_library(repo, lib, "  thresholds:\n    doc-type:\n      min-citations: 5\n")
    write(repo / "_quarto.yml", "project:\n  output-dir: _output\ndoc-lint:\n  thresholds:\n    doc-type:\n      min-citations: 1\n")
    r = run_script(repo, "check_doc_type.py", str(doc))
    assert r.returncode == 1 and "至少 5" in r.stderr, r.stderr


def test_nested_maps_merge_key_by_key(repo: Path, lib: Path):
    write(lib / "_metadata.yml", "doc-lint:\n  thresholds:\n    table-columns:\n      font-size-ratio:\n        small: 1.0\n")
    ratios = thresholds.of(lib, "table-columns")["font-size-ratio"]
    assert ratios == {"scriptsize": 0.7, "footnotesize": 0.8, "small": 1.0}


@pytest.mark.parametrize(
    ("block", "message"),
    [
        ("    no-such-check:\n      x: 1\n", "沒有這些檢查"),
        ("    doc-type:\n      min-cites: 1\n", "沒有這些門檻"),
        ("    doc-type:\n      min-citations: many\n", "要是 int"),
        ("    table-columns:\n      font-size-ratio: 0.8\n", "要是對照表"),
    ],
)
def test_a_mistyped_override_is_blocked_not_ignored(repo: Path, lib: Path, block: str, message: str):
    doc = _paper_library(repo, lib, "  thresholds:\n" + block)
    check = "check_table_columns.py" if "table-columns" in block else "check_doc_type.py"
    r = run_script(repo, check, str(doc))
    assert r.returncode == 2 and message in r.stderr, r.stderr
