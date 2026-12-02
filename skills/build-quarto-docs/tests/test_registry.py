"""檢查的登記一致：每個檢查模組的名稱與檔名相符、介面齊全；專案自己的檢查以同一套介面接上，壞掉的擋下。"""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest
from conftest import DOCLINT, SCRIPTS, run_check, write

MODULES = sorted(p.stem for p in (SCRIPTS / "lint" / "checks").glob("*.py") if p.stem != "__init__")


@pytest.mark.parametrize("stem", MODULES)
def test_name_matches_the_file_name_and_the_interface_is_complete(stem: str):
    module = importlib.import_module(f"lint.checks.{stem}")
    assert module.NAME == stem.replace("_", "-")
    assert module.STAGE in ("source", "pdf")
    assert getattr(module, "SCOPE", "library") in ("library", "project")
    assert module.HINT.strip() and callable(module.run)
    assert (module.__doc__ or "").strip(), "模組 docstring 的第一行是 --list 的說明"


def _project_with_extra(repo: Path, code: str) -> None:
    write(repo / "_quarto.yml", "project:\n  output-dir: _output\ndoc-lint:\n  extra-checks: tools/checks\n")
    write(repo / "tools" / "checks" / "local.py", code)


LOCAL = '''"""專案自己的檢查：每個庫都要有 README.md。"""
from lint.finding import Finding, Result, label

NAME = "local-readme"
STAGE = "source"
HINT = "  補上 README.md。"


def run(root, _args=None):
    res = Result(NAME, label(root))
    if not (root / "README.md").is_file():
        res.findings.append(Finding("缺 README.md", root))
    return res
'''


def test_project_checks_run_with_the_built_in_ones(repo: Path, lib: Path):
    _project_with_extra(repo, LOCAL)
    r = run_check(repo, "local-readme", str(lib))
    assert r.returncode == 1 and "缺 README.md" in r.stderr, r.stderr
    write(lib / "README.md", "# 說明\n")
    assert run_check(repo, "local-readme", str(lib)).returncode == 0


def test_project_checks_share_private_helper_modules(repo: Path, lib: Path):
    _project_with_extra(repo, LOCAL.replace("from lint.finding import", "from _shared import WANT\nfrom lint.finding import")
                        .replace('"README.md"', "WANT"))
    write(repo / "tools" / "checks" / "_shared.py", 'WANT = "NOTES.md"\n')  # 輔助模組：不是檢查，不缺 NAME 也不擋
    write(lib / "README.md", "# 說明\n")
    r = run_check(repo, "local-readme", str(lib))
    assert r.returncode == 1 and "缺 README.md" in r.stderr, r.stderr


def test_project_checks_may_define_dataclasses(repo: Path, lib: Path):
    code = LOCAL.replace(
        'NAME = "local-readme"',
        'from dataclasses import dataclass\n\n\n@dataclass(frozen=True)\nclass Rule:\n    name: str\n\n\nNAME = "local-readme"',
    )
    _project_with_extra(repo, "from __future__ import annotations\n" + code)
    assert run_check(repo, "local-readme", str(lib)).returncode == 1


def test_a_project_check_that_fails_to_import_is_blocked(repo: Path, lib: Path):
    _project_with_extra(repo, "import no_such_module_anywhere\n")
    r = run_check(repo, "links", str(lib))
    assert r.returncode == 2 and "載入專案檢查" in r.stderr, r.stderr


def test_project_scope_runs_once_for_the_whole_project(repo: Path, lib: Path):
    code = LOCAL.replace('STAGE = "source"', 'STAGE = "source"\nSCOPE = "project"')
    _project_with_extra(repo, code)
    write(repo / "README.md", "# 專案\n")
    r = run_check(repo, "local-readme", str(lib))
    assert r.returncode == 0 and "local-readme[.]" in r.stdout, r.stdout


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ('"""x"""\nNAME = "links"\nSTAGE = "source"\nHINT = "h"\ndef run(root, args=None): pass\n', "重複"),
        ('"""x"""\nNAME = "y"\nHINT = "h"\ndef run(root, args=None): pass\n', "缺 STAGE"),
        ('"""x"""\nNAME = "y"\nSTAGE = "later"\nHINT = "h"\ndef run(root, args=None): pass\n', "STAGE"),
    ],
)
def test_broken_project_checks_are_blocked(repo: Path, lib: Path, code: str, message: str):
    _project_with_extra(repo, code)
    r = run_check(repo, "links", str(lib))
    assert r.returncode == 2 and message in r.stderr, r.stderr


def test_a_check_that_crashes_is_blocked_not_a_content_failure(repo: Path, lib: Path):
    _project_with_extra(repo, LOCAL.replace("res = Result(NAME, label(root))", "raise KeyError('boom')"))
    r = run_check(repo, "local-readme", str(lib))
    assert r.returncode == 2 and "檢查本身出錯" in r.stderr, r.stderr


def test_unknown_skip_and_only_names_are_blocked(repo: Path, lib: Path):
    write(lib / "_metadata.yml", "doc-lint:\n  skip: [no-such-check]\n")
    r = run_check(repo, "links", str(lib))
    assert r.returncode == 2 and "no-such-check" in r.stderr
    r = run_check(repo, "no-such-check", str(lib))
    assert r.returncode == 2 and "--list" in r.stderr


def test_stage_selects_checks_and_json_lists_every_result(repo: Path, lib: Path):
    import subprocess
    import sys

    write(lib / "a.qmd", "---\ntitle: A\n---\n\n正文。\n")
    done = subprocess.run(
        [sys.executable, str(DOCLINT), "--json", str(lib)], cwd=repo, capture_output=True, encoding="utf-8", check=False
    )
    results = json.loads(done.stdout)
    names = {r["check"] for r in results}
    assert "links" in names and "layout" not in names  # 預設只跑來源層
    assert done.returncode == 0, done.stdout


def _doclint(repo: Path, *args: str):
    import subprocess
    import sys

    return subprocess.run([sys.executable, str(DOCLINT), *args], cwd=repo, capture_output=True, encoding="utf-8", check=False)


def test_only_a_pdf_check_runs_it_without_stage(repo: Path, lib: Path):
    """`--only layout` 沒給 --stage 時跑 layout，不是什麼都不跑還回 0。"""
    write(lib / "a.qmd", "---\ntitle: A\n---\n\n正文。\n")
    r = _doclint(repo, "--only", "layout", "--json", str(lib))
    assert [x["check"] for x in json.loads(r.stdout)] == ["layout"], r.stdout
    r = _doclint(repo, "--only", "layout", "--stage", "source", str(lib))
    assert r.returncode == 2 and "--stage source" in r.stderr, r.stderr


def test_early_failures_keep_the_json_result_shape(repo: Path, lib: Path):
    ok = json.loads(_doclint(repo, "--json", str(lib)).stdout)[0]
    r = _doclint(repo, "--json", "--only", "no-such-check", str(lib))
    (failed,) = json.loads(r.stdout)
    assert r.returncode == 2 and set(failed) == set(ok) and failed["blocked"], failed
