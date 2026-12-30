"""向 git 與 GitHub 查分支規則：遠端、預設分支、受保護分支、branch ruleset、git 別名（只用標準函式庫）。

預設分支不用名稱猜：問遠端（`git ls-remote --symref`）或讀本機記錄的 `refs/remotes/<遠端>/HEAD`，兩者都沒有就回 None，
由呼叫端請使用者指定。

由 repo 的 `scripts/sync.py` 複製成需要它的技能的 `scripts/_git_forge.py`；技能執行期只匯入自己目錄內的副本，不匯入 repo 根。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: 除了預設分支，另外視為受保護的分支名；環境變數 PROTECTED_BRANCHES_RE 整條取代
DEFAULT_PROTECTED_RE = r"^(main|master|develop|staging|release(/.*|-.*)?)$"
GH_MISSING = "找不到 gh：先安裝 GitHub CLI（https://cli.github.com），再執行 gh auth login"


@dataclass(frozen=True)
class RemoteBranch:
    remote: str
    name: str

    @property
    def ref(self) -> str:
        """完整的 ref：同名的 tag 或本機分支不會蓋過它。"""
        return f"refs/remotes/{self.remote}/{self.name}"

    def __str__(self) -> str:
        return f"{self.remote}/{self.name}"


def run(
    cmd: list[str], *, cwd: Path, timeout: float | None = None, errors: str = "replace", env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """不接 stdin、不跳出認證提示：沒有終端機時直接失敗，不等輸入。逾時或跑不起來以結束碼 124、127 表示。"""
    try:
        return subprocess.run(
            cmd, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
            errors=errors, timeout=timeout, env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})},
            check=False,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", f"{cmd[0]} 超過 {timeout} 秒沒有回應")
    except OSError as e:
        return subprocess.CompletedProcess(cmd, 127, "", f"無法執行 {cmd[0]}：{e}")


def _git(repo: Path, *args: str, timeout: float | None = None) -> str:
    done = run(["git", *args], cwd=repo, timeout=timeout)
    return done.stdout.strip() if done.returncode == 0 else ""


def default_remote(repo: Path) -> str | None:
    """`origin`；沒有它但只有一個遠端時就是那一個；其餘無法判斷，回傳 None。"""
    remotes = _git(repo, "remote").splitlines()
    if "origin" in remotes:
        return "origin"
    return remotes[0] if len(remotes) == 1 else None


def default_branch(repo: Path, *, override: str | None = None, ask_remote: bool = False) -> RemoteBranch | None:
    """遠端的預設分支；查不到時回傳 None。

    `override` 可寫成 `分支` 或 `遠端/分支`。`ask_remote` 會連網，答案以遠端現況為準；
    本機的 `refs/remotes/<遠端>/HEAD` 只在 clone 時（或缺少它的那次 fetch）寫下，遠端改了預設分支不會跟著更新。
    """
    if override:
        name = override.removeprefix("refs/").removeprefix("remotes/")
        head, slash, rest = name.partition("/")
        if slash and head in _git(repo, "remote").splitlines():
            return RemoteBranch(head, rest)
        remote = default_remote(repo)
        return RemoteBranch(remote, name) if remote else None
    remote = default_remote(repo)
    if remote is None:
        return None
    if ask_remote and (m := re.match(r"ref: refs/heads/(\S+)\tHEAD", _git(repo, "ls-remote", "--symref", remote, "HEAD"))):
        return RemoteBranch(remote, m.group(1))
    prefix = f"refs/remotes/{remote}/"
    ref = _git(repo, "symbolic-ref", "--quiet", f"{prefix}HEAD")
    return RemoteBranch(remote, ref.removeprefix(prefix)) if ref.startswith(prefix) else None


def protected_pattern() -> re.Pattern[str]:
    """受保護分支名的規則；PROTECTED_BRANCHES_RE 寫錯時丟出 ValueError，不退回預設值。"""
    raw = os.environ.get("PROTECTED_BRANCHES_RE") or DEFAULT_PROTECTED_RE
    try:
        return re.compile(raw)
    except re.error as e:
        raise ValueError(f"PROTECTED_BRANCHES_RE 不是合法的正規表示式（{e}）：{raw}") from None


def git_aliases(repo: Path) -> dict[str, str]:
    """這個 repo 看得到的 git 別名：`alias.<名稱>` 與 `alias.<名稱>.command` 兩種寫法。"""
    done = run(["git", "config", "-z", "--get-regexp", r"^alias\."], cwd=repo, timeout=5)
    rows = [row.partition("\n") for row in done.stdout.split("\0") if row] if done.returncode == 0 else []
    return {key.removeprefix("alias.").removesuffix(".command"): value for key, _, value in rows}


def gh(repo: Path, *args: str, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    if (program := shutil.which("gh")) is None:
        return subprocess.CompletedProcess(["gh", *args], 127, "", GH_MISSING)
    return run([program, *args], cwd=repo, timeout=timeout)


def first_error(done: subprocess.CompletedProcess[str]) -> str:
    return next((ln for ln in done.stderr.splitlines() if ln.strip()), f"結束碼 {done.returncode}").strip()


def github_problem(repo: Path, *, timeout: float = 60) -> str | None:
    """不能用 gh 操作這個 repo 的理由；可以時回傳 None。由 gh 判斷遠端是不是 GitHub（含 GHE），不自己猜主機名。"""
    done = gh(repo, "repo", "view", "--json", "url", timeout=timeout)
    if done.returncode == 0:
        return None
    return GH_MISSING if done.stderr == GH_MISSING else f"gh 查不到這個 repo（本技能只支援 GitHub）：{first_error(done)}"


def gh_api(repo: Path, path: str, *, timeout: float = 60) -> Any | None:
    """`gh api` 的 JSON 結果（`{owner}/{repo}` 由 gh 代入）；失敗或不是 JSON 時回傳 None。"""
    done = gh(repo, "api", path, timeout=timeout)
    try:
        return json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        return None


def branch_rules(repo: Path, branch: str, *, timeout: float = 60) -> list[dict[str, Any]] | None:
    """套用在這個分支上的 ruleset 規則；查不到（沒登入、不是 GitHub、方案不開放）時回傳 None。"""
    # https://docs.github.com/en/rest/repos/rules#get-rules-for-a-branch（只回傳啟用中的規則，每頁上限 100）
    path = f"repos/{{owner}}/{{repo}}/rules/branches/{urllib.parse.quote(branch, safe='')}?per_page=100"
    data = gh_api(repo, path, timeout=timeout)
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else None
