"""稽核用的 git 呼叫。直接執行 git、不經 shell：別名、`echo` 的跳脫展開與地區設定都影響不到結果。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import _git_forge


class GitError(Exception):
    """判定要用的 git 指令失敗。不能當成「沒有差異」：空輸出會讓分支判成 SAFE。"""


def run(cmd: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    # surrogateescape：非 UTF-8 檔名原樣傳回 git，pathspec 才對得上
    return _git_forge.run(cmd, cwd=cwd, errors="surrogateescape", env={"LC_ALL": "C"})


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return run(["git", *args], cwd=repo)


def git_out(repo: Path, *args: str) -> str:
    """去掉頭尾空白的輸出；失敗時是空字串。"""
    r = git(repo, *args)
    return r.stdout.strip() if r.returncode == 0 else ""


def git_must(repo: Path, *args: str) -> str:
    r = git(repo, *args)
    if r.returncode != 0:
        command = next((a for a in args if not a.startswith("-")), "")
        raise GitError(f"git {command} 失敗：{_git_forge.first_error(r)}")
    return r.stdout


def git_common_dir(path: Path) -> Path | None:
    raw = git_out(path, "rev-parse", "--git-common-dir")
    return (path / raw).resolve() if raw else None
