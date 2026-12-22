#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""agent hook：依 session 登記 worktree 佔用租約，並攔截未經稽核的強刪分支、worktree 與遠端分支指令。

租約以宿主給的 session 識別（`HookContext.session_id`）為鍵，寫在 `<git-common-dir>/agent-leases/`：session 開始時寫入，
每次經過守衛的 shell 指令前更新檔案時間（心跳），session 結束時刪除；超過 `LEASE_TTL_SECS` 沒有心跳就算過期，
`audit.py` 不再把它當成佔用。宿主沒給 session 識別時不寫租約。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hook_runtime import HookContext, add_host_args, emit_deny, emit_pass, read_context, utf8_stdio  # noqa: E402
from _git_forge import git_aliases  # noqa: E402
from _shell_cmd import PUSH_VALUES, commands, has_option, split_options  # noqa: E402
from gitcmd import git_common_dir, git_out  # noqa: E402
from occupancy import LEASE_DIR, threshold  # noqa: E402

_BRANCH_LONG_VALUES = ("--set-upstream-to", "--sort", "--format", "--contains", "--no-contains", "--points-at")
_WT_GLOBAL_WITH_VALUE = {"-C", "--config", "--config-set"}

DENY_BRANCH = (
    "禁止直接強制刪除分支（`git branch -D`、`--delete --force`、`git update-ref -d refs/heads/…`／`--stdin`、"
    "`wt remove -D`）：先跑稽核 `uv run scripts/audit.py` 確認貢獻已進主幹，再執行它產生的 `plan.sh`"
    "（含 tip 與佔用守衛）。"
)
DENY_WORKTREE = (
    "禁止強制移除 worktree（`git worktree remove --force`、`wt remove --force`）：會略過未提交變更與佔用守衛；"
    "請走稽核產生的 `plan.sh`。"
)
DENY_PUSH = (
    "禁止用 push 刪除遠端分支（`git push --delete`、`git push <遠端> :<分支>`、`--prune`、`--mirror`）："
    "會跑本機 pre-push hook，它檢查的是目前的工作樹，與要刪的分支無關。"
    "本技能只清本機分支與 worktree；遠端分支請在平台上刪（PR 合併時刪除來源分支，或平台的 API）。"
)


# ---- 租約 -------------------------------------------------------------------


def _lease_target(ctx: HookContext) -> tuple[Path, Path] | None:
    """(租約目錄, worktree 根)；不在 git repo 內時回傳 None。"""
    top = git_out(ctx.work_dir, "rev-parse", "--show-toplevel")
    common = git_common_dir(ctx.work_dir) if top else None
    if common is None:
        return None
    return common / LEASE_DIR, Path(os.path.realpath(top))


def _session_key(session_id: str) -> str:
    return hashlib.sha1(session_id.encode()).hexdigest()[:16]


def _prune_expired(lease_dir: Path) -> None:
    cutoff = time.time() - threshold("LEASE_TTL_SECS")
    for f in lease_dir.glob("*.json"):
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink()
        except OSError:
            continue


def heartbeat(ctx: HookContext) -> None:
    """寫入或更新這個 session 在目前 worktree 的租約。"""
    if not ctx.session_id:
        return
    target = _lease_target(ctx)
    if target is None:
        return
    lease_dir, worktree = target
    name = f"{_session_key(ctx.session_id)}-{hashlib.sha1(str(worktree).encode()).hexdigest()[:12]}.json"
    lease = lease_dir / name
    try:
        if lease.is_file():
            os.utime(lease)
            return
        lease_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "session_id": ctx.session_id,
            "worktree": str(worktree),
            "branch": git_out(worktree, "symbolic-ref", "--short", "-q", "HEAD"),
            "harness": ctx.adapter,
            "started_at": int(time.time()),
        }
        tmp = lease_dir / f".{name}.tmp"
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(lease)
    except OSError:
        return  # 租約寫不進去不該擋下 agent 的指令


def release(ctx: HookContext) -> None:
    """刪掉這個 session 在本 repo 所有 worktree 的租約，順手清掉過期的。"""
    target = _lease_target(ctx)
    if target is None or not target[0].is_dir():
        return
    lease_dir = target[0]
    if ctx.session_id:
        for f in lease_dir.glob(f"{_session_key(ctx.session_id)}-*.json"):
            f.unlink(missing_ok=True)
    _prune_expired(lease_dir)


# ---- 守衛 -------------------------------------------------------------------


def _check_git(sub: str, args: list[str]) -> str | None:
    if sub == "branch":
        opts, _ = split_options(args, short_values="u", long_values=_BRANCH_LONG_VALUES)
        if has_option(opts, "-D") or (has_option(opts, "-d", "--delete") and has_option(opts, "-f", "--force")):
            return DENY_BRANCH
    elif sub == "update-ref":
        opts, operands = split_options(args, short_values="m")
        # --stdin 要刪哪些 ref 在標準輸入裡，看不到
        if has_option(opts, "--stdin") or (has_option(opts, "-d") and operands[:1] and operands[0].startswith("refs/heads/")):
            return DENY_BRANCH
    elif sub == "worktree" and args[:1] == ["remove"]:
        opts, _ = split_options(args[1:])
        if has_option(opts, "-f", "--force"):
            return DENY_WORKTREE
    elif sub == "push":
        opts, operands = split_options(args, **PUSH_VALUES)
        if has_option(opts, "-d", "--delete", "--prune", "--mirror"):
            return DENY_PUSH
        if any(r.removeprefix("+").startswith(":") and len(r.removeprefix("+")) > 1 for r in operands[1:]):
            return DENY_PUSH
    return None


def _check_wt(args: list[str]) -> str | None:
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in _WT_GLOBAL_WITH_VALUE else 1
    if args[i : i + 1] != ["remove"]:
        return None
    names = {n for n, _ in split_options(args[i + 1 :])[0]}
    if names & {"-D", "--force-delete"}:
        return DENY_BRANCH
    if names & {"-f", "--force"}:
        return DENY_WORKTREE
    return None


def detect_dangerous_command(cmd: str, cwd: Path) -> str | None:
    aliases = git_aliases(cwd) if "git" in cmd else {}
    for c in commands(cmd, aliases=aliases):
        if c.program == "git" and c.args:
            reason = _check_git(c.args[0], list(c.args[1:]))
        elif c.program == "wt":
            reason = _check_wt(list(c.args))
        else:
            reason = None
        if reason:
            return reason
    return None


def main() -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--session-start", action="store_true", help="SessionStart：登記目前 worktree 的租約")
    mode.add_argument("--session-end", action="store_true", help="SessionEnd：刪除這個 session 的租約")
    mode.add_argument("--guard", action="store_true", help="PreToolUse（shell 指令）：攔截強刪指令並更新租約心跳")
    add_host_args(parser, files=False, command=True)
    args = parser.parse_args()

    if args.session_start:
        ctx = read_context(adapter=args.adapter, event="session_start")
        heartbeat(ctx)
        target = _lease_target(ctx)
        if target and target[0].is_dir():
            _prune_expired(target[0])
        return emit_pass(ctx)
    if args.session_end:
        ctx = read_context(adapter=args.adapter, event="session_end")
        release(ctx)
        return emit_pass(ctx)

    ctx = read_context(adapter=args.adapter, event="pre_tool", cli_command=args.command)
    heartbeat(ctx)
    reason = detect_dangerous_command(ctx.command or "", ctx.work_dir)
    return emit_deny(ctx, reason) if reason else emit_pass(ctx)


if __name__ == "__main__":
    raise SystemExit(main())
