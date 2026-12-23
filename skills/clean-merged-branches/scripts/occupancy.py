"""一棵 worktree 此刻有沒有人在用。判定只寫在這裡：稽核報表與 plan.sh（經 `audit.py --busy`）都用它。"""

from __future__ import annotations

import json
import os
import shutil
import time
from functools import cached_property
from pathlib import Path

from gitcmd import git, git_common_dir, git_out, run

LEASE_DIR = "agent-leases"  # 在 <git-common-dir> 之下；hook.py 寫、這裡讀
#: 門檻秒數的預設值，可用同名環境變數覆寫
THRESHOLDS = {"ACTIVE_WINDOW_SECS": 1800, "STALE_MARKER_SECS": 21600, "LEASE_TTL_SECS": 21600}
#: worktrunk 的指令名。Windows 上的 `wt` 預設是 Windows Terminal，worktrunk 另裝成 `git-wt`
WORKTRUNK_NAMES = ("git-wt", "wt") if os.name == "nt" else ("wt",)
WT_RUNNING = "🤖"  # wt 的 agent 執行中標記


def threshold(name: str) -> int:
    raw = os.environ.get(name)
    try:
        return int(raw) if raw else THRESHOLDS[name]
    except ValueError:
        raise SystemExit(f"{name} 必須是整數：{raw}") from None


def worktrunk() -> str | None:
    """worktrunk 的執行檔路徑；沒裝時回傳 None。Windows Terminal 的 `wt` 不算。"""
    for name in WORKTRUNK_NAMES:
        found = shutil.which(name)
        if found and "WindowsApps" not in Path(found).parts:
            return found
    return None


class Occupancy:
    """沒有任何單一訊號可靠，五個一起看（各自抓得到什麼見 references/traps.md）。

    每個訊號用到才算（`lsof +D` 在大目錄很慢），`reason()` 取第一個成立的理由。
    """

    def __init__(self, path: Path, now: float | None = None) -> None:
        self.path = path
        self.now = time.time() if now is None else now

    @cached_property
    def exists(self) -> bool:
        return self.path.is_dir()

    @cached_property
    def inside(self) -> bool:
        here = os.path.realpath(os.getcwd())
        root = os.path.realpath(self.path)
        return here == root or here.startswith(root.rstrip(os.sep) + os.sep)

    @cached_property
    def dirty(self) -> int:
        """未提交（含未追蹤）的項目數；git status 失敗時是 -1。

        旗標蓋過使用者設定：`status.showUntrackedFiles=no` 會讓未追蹤檔看起來不存在。
        """
        if not self.exists:
            return -1
        r = git(self.path, "status", "--porcelain=v1", "--untracked-files=normal", "--ignore-submodules=none")
        return len([ln for ln in r.stdout.splitlines() if ln.strip()]) if r.returncode == 0 else -1

    @cached_property
    def ignored(self) -> list[str]:
        """被 git 忽略的檔案與目錄。不算佔用，但移除 worktree 時 git 不會擋、會一併刪掉（如 `.env`）。"""
        if not self.exists:
            return []
        r = git(self.path, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory")
        return [p for p in r.stdout.split("\0") if p] if r.returncode == 0 else []

    @cached_property
    def holders(self) -> str:
        if not self.exists or shutil.which("lsof") is None:
            return ""
        r = run(["lsof", "+D", str(self.path)], cwd=self.path.parent)
        procs = {f"{cols[0]}/{cols[1]}" for line in r.stdout.splitlines()[1:] if len(cols := line.split()) >= 2}
        return ",".join(sorted(procs))

    @cached_property
    def lease(self) -> str:
        common = git_common_dir(self.path) if self.exists else None
        leases = common / LEASE_DIR if common else None
        if leases is None or not leases.is_dir():
            return ""
        target = os.path.realpath(self.path)
        for f in sorted(leases.glob("*.json")):
            try:
                age = int(self.now - f.stat().st_mtime)
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict) or age > threshold("LEASE_TTL_SECS"):
                continue
            if os.path.realpath(str(data.get("worktree") or "")) == target:
                session = str(data.get("session_id") or "")[:8]
                return f"agent 租約（{data.get('harness') or 'agent'} session {session}，{age}s 前活動）"
        return ""

    @cached_property
    def branch(self) -> str:
        return git_out(self.path, "symbolic-ref", "--short", "-q", "HEAD") if self.exists else ""

    @cached_property
    def marker(self) -> tuple[str, int | None]:
        """(wt 標記, 設定後經過秒數)；沒有 wt 或分支時是 ("", None)。"""
        if not self.branch or (wt := worktrunk()) is None:
            return "", None
        r = run([wt, "config", "state", "marker", "get", "--branch", self.branch, "--format", "json"], cwd=self.path)
        try:
            data = json.loads(r.stdout) if r.returncode == 0 else {}
        except ValueError:
            data = {}
        if not isinstance(data, dict) or not data.get("marker"):
            return "", None
        set_at = data.get("set_at")
        return str(data["marker"]), int(self.now - set_at) if isinstance(set_at, int | float) else None

    @cached_property
    def reflog_age(self) -> int:
        raw = git_out(self.path, "rev-parse", "--git-path", "logs/HEAD") if self.exists else ""
        try:
            mtime = (self.path / raw).stat().st_mtime if raw else 0.0
        except OSError:
            mtime = 0.0
        return int(self.now - mtime)

    def reason(self) -> str | None:
        """此刻不要動這棵樹的理由；沒有佔用訊號時回傳 None。"""
        active, stale = threshold("ACTIVE_WINDOW_SECS"), threshold("STALE_MARKER_SECS")
        if not self.exists:
            return "路徑已不存在"
        if self.inside:
            return "目前 shell 就在這棵樹裡"
        if self.dirty < 0:
            return "git status 失敗，無法確認有沒有未提交變更"
        if self.dirty:
            return f"有 {self.dirty} 個未提交變更"
        if self.holders:
            return f"行程佔用 {self.holders}"
        if self.lease:
            return self.lease
        symbol, age = self.marker
        # 標記在 SessionEnd 才清，session 被 Ctrl+C 或砍掉就永遠留著；超過門檻視為殘留，往下看 reflog
        if symbol == WT_RUNNING and age is not None and age <= stale:
            if age > active:
                return f"wt 標記 {symbol} {age}s 前更新（未達 {stale}s 殘留門檻，可能仍有 session）"
            return f"wt 標記 {symbol}（agent 執行中，{age}s 前更新）"
        if self.reflog_age < active:
            return f"reflog {self.reflog_age}s 前才動過"
        return None
