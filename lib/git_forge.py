"""GitHub／GitLab 遠端解析與預設主幹偵測（只用標準函式庫）。

由 repo 的 `scripts/sync.py` 複製成 `clean-merged-branches` 與 `open-pull-request` 的
`scripts/_git_forge.py`；技能執行期只匯入自己目錄內的副本，不匯入 repo 根。
"""

from __future__ import annotations

import re
import subprocess
import urllib.parse
from collections.abc import Callable
from pathlib import Path

DEFAULT_BRANCH_CANDIDATES = ("main", "master", "trunk", "develop")
_SCP_HOST_RE = re.compile(r"^(?:[^@/]+@)?([A-Za-z0-9.-]+):")


def _default_git_runner(repo: Path, args: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def parse_remote(url: str, *, default_github_host: str = "") -> tuple[str, str]:
    """origin URL → (平台, 主機)。主機名含 github／gitlab 就認得（涵蓋 GHE 與自架 GitLab）；
    本機路徑沒有主機時看整個 URL。認不出平台時回傳空字串。
    """
    u = url.strip()
    if "://" in u:
        host = urllib.parse.urlparse(u).hostname or ""
    else:
        m = _SCP_HOST_RE.match(u)
        host = m.group(1) if m else ""
    probe = (host or u).lower()
    if "github" in probe:
        return "github", host or default_github_host
    if "gitlab" in probe:
        return "gitlab", host
    return "", host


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
