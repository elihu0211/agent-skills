"""預設遠端主幹偵測（只用標準函式庫）。

由 repo 的 `scripts/sync.py` 複製成 `clean-merged-branches` 與 `open-pull-request` 的
`scripts/_git_forge.py`；技能執行期只匯入自己目錄內的副本，不匯入 repo 根。
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path

DEFAULT_BRANCH_CANDIDATES = ("main", "master", "trunk", "develop")


def _default_git_runner(repo: Path, args: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def detect_default_ref(
    repo: Path,
    *,
    override: str | None = None,
    git_runner: Callable[[Path, tuple[str, ...]], subprocess.CompletedProcess[str]] | None = None,
) -> str | None:
    """偵測預設遠端追蹤參照（如 `origin/main`）；找不到時回傳 None。"""
    if override:
        return override if "/" in override else f"origin/{override}"
    run_git = git_runner or _default_git_runner

    sym = run_git(repo, ("symbolic-ref", "--short", "refs/remotes/origin/HEAD"))
    ref = sym.stdout.strip() if sym.returncode == 0 else ""
    if ref and run_git(repo, ("rev-parse", "--verify", "--quiet", ref)).returncode == 0:
        return ref

    for cand in DEFAULT_BRANCH_CANDIDATES:
        candidate = f"origin/{cand}"
        if run_git(repo, ("rev-parse", "--verify", "--quiet", candidate)).returncode == 0:
            return candidate
    return None
