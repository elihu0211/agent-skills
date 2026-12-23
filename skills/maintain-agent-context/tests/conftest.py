"""測試共用：git 設定、環境變數與 gh 都和這台機器隔離；不連網。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True

_CLEARED = (
    "CLAUDE_PROJECT_DIR", "CURSOR_PROJECT_DIR", "GEMINI_PROJECT_DIR", "CURSOR_VERSION", "GEMINI_CLI", "ALLOW_CLAUDE_MD",
)  # fmt: skip


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, f"git {' '.join(args)}：{r.stderr}"
    return r.stdout.strip()


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path.resolve()


@pytest.fixture(autouse=True)
def isolated(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _CLEARED:
        monkeypatch.delenv(name, raising=False)
    # 執行者的全域 ignore 可能含 .claude/；預設分支刻意不叫 main，程式不能靠猜名稱
    ignore = write(root / "etc" / "ignore", "")
    config = write(
        root / "etc" / "gitconfig",
        f"[init]\n\tdefaultBranch = trunk\n[user]\n\tname = t\n\temail = t@example.com\n"
        f"[core]\n\texcludesFile = {ignore.as_posix()}\n[maintenance]\n\tauto = false\n",
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    (root / "bin").mkdir()
    monkeypatch.setenv("PATH", f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}")
