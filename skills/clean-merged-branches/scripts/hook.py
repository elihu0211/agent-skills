#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨平台 agent hook wrapper：登記 worktree PID 租約與攔截未經稽核的強刪指令。"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hook_runtime import ADAPTERS, HookContext, emit_deny, emit_pass, read_context, utf8_stdio  # noqa: E402


def _git_common_dir(cwd: Path) -> Path | None:
    try:
        res = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if res.returncode != 0:
        return None
    raw = (res.stdout or "").strip()
    if not raw:
        return None
    p = Path(raw)
    return p if p.is_absolute() else (cwd / p).resolve()


def _current_branch(cwd: Path) -> str:
    try:
        res = subprocess.run(
            ["git", "-C", str(cwd), "symbolic-ref", "--short", "-q", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (res.stdout or "").strip()


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def _lease_id(pid: int, wt: Path) -> str:
    h = hashlib.sha1(f"{pid}:{os.path.realpath(wt)}".encode()).hexdigest()[:12]
    return f"lease-{pid}-{h}.json"


def _prune_dead_leases(lease_dir: Path) -> None:
    for p in glob.glob(str(lease_dir / "*.json")):
        try:
            data = json.loads(Path(p).read_text(encoding="utf-8"))
            pid = int(data.get("pid") or 0)
            if not _pid_alive(pid):
                Path(p).unlink(missing_ok=True)
        except Exception:
            continue


def _handle_session_start(ctx: HookContext, pid_override: int | None) -> int:
    cwd = Path(ctx.work_dir or ctx.project_root or ".").resolve()
    common = _git_common_dir(cwd)
    if common is None:
        return emit_pass(ctx)
    lease_dir = common / "agent-leases"
    lease_dir.mkdir(parents=True, exist_ok=True)
    _prune_dead_leases(lease_dir)

    pid = pid_override if pid_override is not None else os.getppid()
    wt_real = Path(os.path.realpath(cwd))
    payload = {
        "pid": pid,
        "worktree": str(wt_real),
        "branch": _current_branch(wt_real),
        "harness": ctx.adapter,
        "started_at": int(time.time()),
    }
    lease_file = lease_dir / _lease_id(pid, wt_real)
    tmp_file = lease_dir / f".{lease_file.name}.tmp"
    tmp_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_file.replace(lease_file)
    return emit_pass(ctx)


def _handle_session_end(ctx: HookContext, pid_override: int | None) -> int:
    cwd = Path(ctx.work_dir or ctx.project_root or ".").resolve()
    common = _git_common_dir(cwd)
    if common is None:
        return emit_pass(ctx)
    lease_dir = common / "agent-leases"
    if not lease_dir.is_dir():
        return emit_pass(ctx)
    pid = pid_override if pid_override is not None else os.getppid()
    wt_real = Path(os.path.realpath(cwd))
    (lease_dir / _lease_id(pid, wt_real)).unlink(missing_ok=True)
    _prune_dead_leases(lease_dir)
    return emit_pass(ctx)


_GIT_OPT_WITH_ARG = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix"}


def _split_segments(cmd: str) -> list[list[str]]:
    """將 shell 指令依 ; / && / || / | / 換行拆為詞串列；失敗時盡力拆解。"""
    try:
        tokens = shlex.split(cmd, comments=True, posix=True)
    except ValueError:
        tokens = re.split(r"\s+", cmd.strip())
    # 再按鏈接符號分段（注意 shlex 未 split 黏在一起的 &&/;/| 時先做正規化）
    segments: list[list[str]] = []
    cur: list[str] = []
    for tok in tokens:
        if tok in {";", "&&", "||", "|", "&"}:
            if cur:
                segments.append(cur)
                cur = []
            continue
        cur.append(tok)
    if cur:
        segments.append(cur)
    return segments


def _has_short_flag(tokens: list[str], char: str) -> bool:
    for t in tokens:
        if t == "--":
            break
        if t.startswith("-") and not t.startswith("--") and char in t[1:]:
            return True
    return False


def _detect_dangerous_command(cmd: str) -> str | None:
    if not cmd.strip():
        return None
    # 若正在執行 audit.sh 產生的 plan.sh（內含 runtime guard），放行。
    normalized = re.sub(r"([;&|]+)", r" \1 ", cmd)
    for seg in _split_segments(normalized):
        if not seg:
            continue
        # 略過前導環境變數與 env
        idx = 0
        while idx < len(seg) and (seg[idx] == "env" or ("=" in seg[idx] and not seg[idx].startswith("-"))):
            idx += 1
        if idx >= len(seg):
            continue
        exe = Path(seg[idx]).name
        rest = seg[idx + 1 :]
        if exe == "bash" and rest and Path(rest[0]).name == "plan.sh":
            continue
        if exe == "plan.sh":
            continue

        if exe == "git":
            i = 0
            while i < len(rest):
                t = rest[i]
                if t in _GIT_OPT_WITH_ARG:
                    i += 2
                    continue
                if any(t.startswith(p + "=") for p in _GIT_OPT_WITH_ARG):
                    i += 1
                    continue
                if t.startswith("-"):
                    i += 1
                    continue
                break
            sub = rest[i:]
            if not sub:
                continue
            sc = sub[0]
            args = sub[1:]
            if sc == "branch":
                if _has_short_flag(args, "D") or (
                    ("--delete" in args or _has_short_flag(args, "d"))
                    and ("--force" in args or _has_short_flag(args, "f"))
                ):
                    return (
                        "禁止直接執行 `git branch -D`：請先執行 `scripts/audit.sh` 驗證貢獻已進主幹，"
                        "並透過產生的 `plan.sh`（含 tip 與佔用守衛）安全刪除。"
                    )
            elif sc == "worktree" and len(args) >= 2 and args[0] == "remove":
                wargs = args[1:]
                if "--force" in wargs or _has_short_flag(wargs, "f"):
                    return (
                        "禁止執行 `git worktree remove --force`：未提交變更與佔用偵測會被繞過；"
                        "請走 `scripts/audit.sh` 產生的 `plan.sh`。"
                    )
            elif sc == "push":
                if "--delete" in args or _has_short_flag(args, "d"):
                    return (
                        "禁止以 `git push --delete` 刪除遠端分支：這會觸發無關的 pre-push hook。"
                        "請改用 `gh api` 或 `glab api`（見 `scripts/forge-*.sh`）。"
                    )
        elif exe == "wt" and rest and rest[0] == "remove":
            wargs = rest[1:]
            if "--force" in wargs or _has_short_flag(wargs, "f"):
                return (
                    "禁止執行 `wt remove --force`：會跳過未提交變更與活躍 session 守衛；"
                    "請走 `scripts/audit.sh` 產生的 `plan.sh`。"
                )
    return None


def main() -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(
        description="clean-merged-branches 跨平台 hook wrapper（PID 租約與強刪指令守衛）",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--session-start", action="store_true", help="登記當前 worktree 的 agent PID 租約")
    mode.add_argument("--session-end", action="store_true", help="移除當前 worktree 的 agent PID 租約")
    mode.add_argument("--guard", action="store_true", help="PreToolUse 守衛：攔截未經稽核的強刪分支／worktree 指令")
    parser.add_argument("--adapter", choices=ADAPTERS, default="auto", help="hook 協定介面（預設 auto）")
    parser.add_argument("--pid", type=int, default=None, help="覆寫租約 PID（預設為父行程 PID，主要供測試用）")
    parser.add_argument("--command", default=None, help="直接指定待檢查的 shell 指令（不讀 stdin 時用）")
    args = parser.parse_args()

    if args.session_start:
        ctx = read_context(adapter=args.adapter, event="session_start")
        return _handle_session_start(ctx, args.pid)
    if args.session_end:
        ctx = read_context(adapter=args.adapter, event="session_end")
        return _handle_session_end(ctx, args.pid)

    # 預設模式或 --guard
    ctx = read_context(
        adapter=args.adapter,
        event="pre_tool",
        read_stdin=(args.command is None),
    )
    cmd = (args.command if args.command is not None else ctx.command) or ""
    reason = _detect_dangerous_command(cmd)
    if reason:
        return emit_deny(ctx, reason)
    return emit_pass(ctx)


if __name__ == "__main__":
    raise SystemExit(main())
