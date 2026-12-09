"""一批路徑裡有對不到專案的、或分屬幾個專案時（hook 與 pre-push 的檔案清單常見），其餘的照樣要查到。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import DOCLINT, write

BAD = "中文後面用了半形逗號,這是違規。\n"


def project(root: Path, config: str = "") -> Path:
    """一個 Quarto 專案，docs/ 是有一處違規的文件庫。"""
    write(root / "_quarto.yml", "project:\n  type: default\n" + config)
    write(root / "docs" / "_metadata.yml", "doc-lint: {}\n")
    write(root / "docs" / "bad.md", BAD)
    return root


def doclint(cwd: Path, *args: str) -> tuple[int, list[dict], str]:
    r = subprocess.run(
        [sys.executable, str(DOCLINT), "--json", *args], cwd=cwd, capture_output=True, encoding="utf-8", check=False,
    )
    return r.returncode, json.loads(r.stdout), r.stderr


def messages(results: list[dict], key: str) -> str:
    return " ".join(f"{r['library']} {f['file']}" for r in results for f in r[key])


def blocked(results: list[dict]) -> str:
    return " ".join(r["blocked"] for r in results if r["blocked"])


@pytest.fixture
def mono(tmp_path: Path) -> Path:
    """Quarto 專案在子目錄 site/ 的 repo：根目錄的檔案不屬於任何專案。"""
    root = tmp_path.resolve()
    project(root / "site")
    write(root / "README.md", "# 說明\n")
    return root


def test_a_document_outside_every_project_does_not_stop_the_others(mono: Path):
    code, results, err = doclint(mono, "--only", "punctuation", "site/docs/bad.md", "README.md")

    assert code == 1, (results, err)
    assert "bad.md" in messages(results, "findings")
    assert "README.md" in err  # 略過要說出來


def test_only_outside_documents_in_a_repo_with_a_project_is_nothing_to_check(mono: Path):
    code, results, err = doclint(mono, "README.md")

    assert (code, results) == (0, []), err
    assert "README.md" in err


def test_a_document_where_there_is_no_project_at_all_is_still_a_path_error(tmp_path: Path):
    write(tmp_path / "a.qmd", BAD)

    code, results, _ = doclint(tmp_path, "a.qmd")

    assert code == 2 and "_quarto.yml" in blocked(results), results


@pytest.mark.parametrize("stray", ["refs.bib", "notes"])
def test_other_unresolvable_paths_are_reported_without_hiding_findings(mono: Path, stray: str):
    """專案外的書目檔可能被某個庫引用、目錄可能是打錯：不能略過，但也不能讓別的路徑沒查。"""
    write(mono / "refs.bib", "")
    write(mono / "notes" / "x.md", "x\n")

    code, results, _ = doclint(mono, "--only", "punctuation", "site/docs/bad.md", stray)

    assert code == 2
    assert "bad.md" in messages(results, "findings") and stray in blocked(results), results


def test_each_project_in_a_batch_is_checked(mono: Path):
    project(mono / "paper")

    code, results, err = doclint(mono, "--only", "punctuation", "site/docs/bad.md", "paper/docs/bad.md")

    assert code == 1, (results, err)
    assert sorted(r["library"] for r in results if r["findings"]) == ["paper/docs", "site/docs"]


def test_projects_do_not_share_their_own_check_modules(mono: Path):
    """兩個專案常有同名的檢查與輔助模組：各自載入各自的。"""
    for name in ("paper", "site"):
        project(mono / name, "doc-lint:\n  extra-checks: checks\n")
        write(mono / name / "checks" / "_shared.py", f"WHO = '{name}'\n")
        write(mono / name / "checks" / "who.py", (
            "from lint.finding import Finding, Result, label\n"
            "NAME, STAGE, HINT = 'who', 'source', ''\n"
            "def run(root, args=None):\n"
            "    import _shared\n"
            "    return Result(NAME, label(root), findings=[Finding(_shared.WHO)])\n"))

    code, results, err = doclint(mono, "--only", "who", "paper", "site")

    assert code == 1, (results, err)
    assert {r["library"]: r["findings"][0]["message"] for r in results} == {"paper/docs": "paper", "site/docs": "site"}


def test_a_check_that_only_one_project_has_can_still_be_selected(mono: Path):
    project(mono / "paper", "doc-lint:\n  extra-checks: checks\n")
    write(mono / "paper" / "checks" / "mine.py", (
        "from lint.finding import Result, label\n"
        "NAME, STAGE, HINT = 'mine', 'source', ''\n"
        "def run(root, args=None):\n"
        "    return Result(NAME, label(root))\n"))

    code, results, err = doclint(mono, "--only", "mine", "paper", "site")

    assert code == 0, (results, err)
    assert [r["check"] for r in results] == ["mine"]
    assert doclint(mono, "--only", "nobody", "paper", "site")[0] == 2


def test_a_broken_project_does_not_hide_the_findings_of_another(mono: Path):
    project(mono / "paper", "doc-lint:\n  extra-checks: nowhere\n")

    code, results, _ = doclint(mono, "--only", "punctuation", "site/docs/bad.md", "paper/docs/bad.md")

    assert code == 2
    assert "bad.md" in messages(results, "findings") and "nowhere" in blocked(results), results
