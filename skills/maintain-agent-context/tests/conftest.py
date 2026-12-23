"""測試共用：git 設定、環境變數與 gh 都和這台機器隔離；不連網。"""

from __future__ import annotations

import os
import shutil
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

# PATH 上的 bash 在 Windows 可能是 WSL 的、或根本沒有；用 Git 附的那一支
GIT_ROOT = next((p for p in Path(shutil.which("git")).parents if (p / "usr" / "bin").is_dir()), None)
BASH = str(GIT_ROOT / "bin" / "bash.exe") if os.name == "nt" else "bash"


#: `.cmd` 收到的參數重新逐一加引號再交給 bash：MSYS 對沒加引號的參數做 glob 與大括號展開
#: （`{owner}` 會掉大括號，`.[]` 會讓它當掉）
_QUOTED = '''import subprocess, sys
def quoted(arg):
    line = subprocess.list2cmdline([arg])
    return line if line.startswith('"') else '"' + line + "\\\\" * (len(line) - len(line.rstrip("\\\\"))) + '"'
sys.exit(subprocess.run(" ".join(map(quoted, sys.argv[1:]))).returncode)
'''


def executable(path: Path, script: str) -> None:
    """寫一支假的 bash 程式。Windows 不認 shebang，另外放一支 `.cmd` 交給 bash 跑。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(script, encoding="utf-8", newline="\n")
    path.chmod(0o755)
    if os.name == "nt":
        launcher = path.with_name("_quoted.py")
        launcher.write_text(_QUOTED, encoding="utf-8")
        shim = f'@"{sys.executable}" "{launcher}" "{BASH}" "{path}" %*\n'
        path.with_name(f"{path.name}.cmd").write_text(shim, encoding="utf-8")


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, encoding="utf-8")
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
    # Git for Windows 預設不建軟連結，測試的 repo 要建得出來
    symlinks = "\tsymlinks = true\n" if os.name == "nt" else ""
    config = write(
        root / "etc" / "gitconfig",
        f"[init]\n\tdefaultBranch = trunk\n[user]\n\tname = t\n\temail = t@example.com\n"
        f"[core]\n\texcludesFile = {ignore.as_posix()}\n{symlinks}[maintenance]\n\tauto = false\n",
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    (root / "bin").mkdir()
    path = [str(root / "bin"), os.environ["PATH"]]
    if os.name == "nt":
        path.insert(1, str(GIT_ROOT / "bin"))
    monkeypatch.setenv("PATH", os.pathsep.join(path))
