"""容差：預設值來自 assets/tolerances.yml，專案檔覆寫個別的鍵，命令列最優先；寫錯就停，不默默用預設。"""

from __future__ import annotations

import re
import shutil

import pytest
from conftest import FIXTURES, SCRIPTS, run_json
from tikz_guard.settings import PROJECT_FILE, tolerances
from tikz_guard.toolchain import EnvError


@pytest.fixture
def project(tmp_path):
    """git 工作樹裡的一份文件：draft／final 兩框只隔 0.5pt 的那組 fixture。"""
    (tmp_path / ".git").mkdir()
    docs = tmp_path / "docs"
    docs.mkdir()
    for name in ("rules.tex", "styles.tex"):
        shutil.copy(FIXTURES / name, docs / name)
    return tmp_path


def gaps(capsys, project, *argv) -> int:
    _, report = run_json(capsys, project / "docs" / "rules.tex", "--from-pdf", FIXTURES / "rules.pdf", *argv)
    return sum("間距只有" in i["message"] for i in report["issues"])


def test_project_file_overrides_and_command_line_wins(capsys, project):
    assert gaps(capsys, project) == 1
    (project / PROJECT_FILE).write_text("min-gap: 0.2pt\n", encoding="utf-8")
    assert gaps(capsys, project) == 0
    assert gaps(capsys, project, "--min-gap", "2pt") == 1


def test_only_named_keys_change(project):
    (project / PROJECT_FILE).write_text("max-width: 10cm\nlabel-node-area: 5\n", encoding="utf-8")
    ours, base = vars(tolerances(project / "docs" / "rules.tex")), vars(tolerances())
    assert {k for k in base if ours[k] != base[k]} == {"max_width", "label_node_area"}
    assert str(ours["max_width"]) == "10cm"


def test_lookup_stops_at_the_worktree_root(project, tmp_path):
    inner = tmp_path / "vendor"
    (inner / ".git").mkdir(parents=True)
    (tmp_path / PROJECT_FILE).write_text("min-gap: 9pt\n", encoding="utf-8")
    assert str(tolerances(inner / "a.tex").min_gap) == str(tolerances().min_gap)


@pytest.mark.parametrize("text, hint", [
    ("min-gpa: 3pt", "min-gpa"),
    ("min-gap: wide", "看不懂長度"),
    ("tip-cover: 3pt", "數字"),
    ("tip-cover: -1", "數字"),
    ("- min-gap", "鍵: 值"),
])
def test_bad_project_file_is_an_environment_error(capsys, project, text, hint):
    (project / PROJECT_FILE).write_text(text + "\n", encoding="utf-8")
    with pytest.raises(EnvError, match=hint):
        tolerances(project / "docs" / "rules.tex")
    rc, report = run_json(capsys, project / "docs" / "rules.tex", "--static-only")
    assert rc == 2 and hint in report["error"]


def test_every_tolerance_is_used_and_documented():
    code = "".join((SCRIPTS / "tikz_guard" / f"{m}.py").read_text(encoding="utf-8") for m in ("rules", "scene"))
    doc = (SCRIPTS.parent / "references" / "rules.md").read_text(encoding="utf-8")
    keys = set(vars(tolerances()))
    assert set(re.findall(r"\btol\.(\w+)", code)) == keys
    assert {k for k in keys if f"`{k.replace('_', '-')}`" not in doc} == set()
