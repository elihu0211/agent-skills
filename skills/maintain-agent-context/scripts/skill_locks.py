"""以 path 依賴引用到技能目錄的 uv.lock：找出來、檢查過期、重鎖。"""

from __future__ import annotations

import subprocess
import tomllib
from pathlib import Path

from _hook_runtime import uv
from skill_layout import SKILLS_DIR
from update_tree import git


def skill_locks(tree: Path, subdir: Path) -> list[Path]:
    """以 path 依賴引用到技能目錄（含經連結指進去）的 uv.lock。"""
    skills = (tree / subdir / SKILLS_DIR).resolve()
    found: list[Path] = []
    for name in git(tree, "ls-files", "-z", "--", ":(glob)**/uv.lock").split("\0"):
        if not name:
            continue
        lock = tree / name
        try:
            packages = tomllib.loads(lock.read_text(encoding="utf-8")).get("package", [])
        except (OSError, ValueError):
            continue
        sources = (package.get("source", {}) for package in packages)
        paths = (source.get("editable") or source.get("directory") for source in sources)
        if any(path and (lock.parent / path).resolve().is_relative_to(skills) for path in paths):
            found.append(lock)
    return found


def uv_lock(lock: Path, *options: str, quiet: bool = False) -> int:
    command = [uv(), "lock", "--project", str(lock.parent), *options]
    return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=quiet, check=False).returncode


def stale_locks(tree: Path, subdir: Path) -> list[Path]:
    return [lock for lock in skill_locks(tree, subdir) if uv_lock(lock, "--check", quiet=True)]


def relock(tree: Path, subdir: Path) -> int:
    """讓過期的技能衍生鎖定檔跟上；回傳第一個失敗的 uv 結束碼。"""
    for lock in stale_locks(tree, subdir):
        print(f"技能的相依變了，重新鎖定：{lock.relative_to(tree).as_posix()}")
        if code := uv_lock(lock):
            return code
    return 0


def relock_here(root: Path, check: bool) -> int:
    """目前這個 checkout 的重鎖：給自己跑 skills update 的腳本與 CI；check 只列出、不改檔。"""
    tree = Path(git(root, "rev-parse", "--show-toplevel").strip()).resolve()
    subdir = root.relative_to(tree)
    if not check:
        return 1 if relock(tree, subdir) else 0
    stale = stale_locks(tree, subdir)
    for lock in stale:
        print(lock.relative_to(tree).as_posix())
    return 1 if stale else 0
