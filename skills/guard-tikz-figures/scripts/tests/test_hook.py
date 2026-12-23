"""hook.py：不相干的檔放行、壞輸入與環境問題只警告（結束碼 0＋systemMessage）、有壓疊時以 2 擋下並附修法文件。"""

from __future__ import annotations

import json
import subprocess
import sys

from conftest import FIXTURES, SCRIPTS, needs_tex
from test_cli import STATIC_BAD

HOOK = SCRIPTS / "hook.py"


def hook(path, *args, stdin: str | None = None) -> subprocess.CompletedProcess:
    payload = stdin if stdin is not None else json.dumps(
        {"tool_name": "Edit", "tool_input": {"file_path": str(path)}, "cwd": str(SCRIPTS.parent)})
    return subprocess.run([sys.executable, str(HOOK), *args], input=payload, capture_output=True, text=True,
                          encoding="utf-8", check=False)


def test_unrelated_files_pass_silently(tmp_path):
    plain = tmp_path / "plain.qmd"
    plain.write_text("---\ntitle: x\n---\n\n沒有圖\n", encoding="utf-8")
    for path in (HOOK, plain):
        done = hook(path)
        assert done.returncode == 0 and not done.stdout.strip()


def test_bad_stdin_warns_without_blocking():
    done = hook(None, stdin="not json")
    assert done.returncode == 0 and "systemMessage" in done.stdout


def test_missing_tex_warns_without_blocking():
    done = hook(FIXTURES / "clean.tex", "--", "--mode", "latex", "--engine", "/nonexistent/xelatex", "--no-cache")
    assert done.returncode == 0 and "找不到" in json.loads(done.stdout)["systemMessage"]


def test_static_on_edit_blocks_static_rules(tmp_path):
    src = tmp_path / "static_bad.qmd"
    src.write_text(STATIC_BAD, encoding="utf-8")
    done = hook(src, "--static-on-edit")
    assert done.returncode == 2 and "abs-coord" in done.stderr


@needs_tex
def test_overlaps_block_with_fix_guide():
    done = hook(FIXTURES / "rules.tex", "--limit", "3", "--", "--mode", "latex", "--no-cache")
    assert done.returncode == 2 and "[node-overlap]" in done.stderr and "references/rules.md" in done.stderr.replace("\\", "/")
