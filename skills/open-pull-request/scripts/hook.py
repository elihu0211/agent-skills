#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""PreToolUse 守衛：擋下整批加入、`--no-verify`、直接提交或推上受保護分支，以及 PR 內文的未加引號 heredoc。

受保護分支＝`origin/HEAD` 指向的預設分支，加上符合 `PROTECTED_BRANCHES_RE`（預設 `^(main|master|develop|staging|release(/.*|-.*)?)$`）的分支。
repo 允許直接推主幹時，在 `.agents/open-pull-request.json` 寫 `{"direct_push": true}` 或設 `PR_ALLOW_DIRECT_PUSH=1`；
確定要跳過 git hook 時設 `ALLOW_NO_VERIFY=1`。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hook_runtime import add_host_args, emit_deny, emit_pass, read_context, utf8_stdio  # noqa: E402
from _shell_cmd import Command, commands, has_option, split_options  # noqa: E402

DEFAULT_PROTECTED_RE = r"^(main|master|develop|staging|release(/.*|-.*)?)$"

# 各子指令裡，值可以寫成下一個參數的選項；其餘選項不吃值
_COMMIT_SHORT_VALUES = "mFCct"
_COMMIT_SHORT_ATTACHED = "uS"  # `-u[模式]`、`-S[keyid]`：叢集剩下的字是值，不是旗標
_COMMIT_LONG_VALUES = (
    "--message", "--file", "--reuse-message", "--reedit-message", "--template", "--author",
    "--date", "--fixup", "--squash", "--trailer", "--cleanup", "--pathspec-from-file",
)
_PUSH_SHORT_VALUES = "o"
_PUSH_LONG_VALUES = ("--repo", "--push-option", "--receive-pack", "--exec")
_ADD_LONG_VALUES = ("--chmod", "--pathspec-from-file")
# 一次帶進整棵樹的 pathspec：去掉 `:/`、`:(top)` 後，每一段路徑都只是 `.`、`..`、`*`、`**` 或空的
_TOP_MAGIC = re.compile(r"^(:/|:\(top[^)]*\))")
_WHOLE_TREE_PARTS = frozenset({"", ".", "..", "*", "**"})
_BULK_REASON = "，請依明確檔名 add，以免誤將 `.env` 或憑證帶入。"
# `git switch -c x && … && git commit`：建立分支的寫法，以及夾在中間不會換分支的子指令
_CREATE_FLAGS = {"switch": ("-c", "-C", "--create", "--force-create"), "checkout": ("-b", "-B")}
_CREATE_EXTRAS = frozenset({"-q", "--quiet", "--no-track"})
_KEEPS_BRANCH = frozenset({"add", "stage", "rm", "mv", "status", "diff", "log", "show", "commit"})


def _git(cwd: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _allow_direct_push(project_root: Path) -> bool:
    cfg = project_root / ".agents" / "open-pull-request.json"
    if cfg.is_file():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict) and data.get("direct_push") is True:
            return True
    return os.environ.get("PR_ALLOW_DIRECT_PUSH") == "1"


def _is_protected(branch: str | None, repo: Path) -> bool:
    if not branch:
        return False
    default = _git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if default and branch == default.removeprefix("origin/"):
        return True
    return bool(re.search(os.environ.get("PROTECTED_BRANCHES_RE") or DEFAULT_PROTECTED_RE, branch))


def _push_destination(refspec: str, current: str | None) -> str | None:
    """refspec 會更新的遠端分支名（已去掉 `refs/heads/`）；目的地不是分支時回傳 None。"""
    src, colon, dst = refspec.removeprefix("+").partition(":")
    if not colon:
        dst = current if src in {"HEAD", "@"} else src
    if not dst:
        return None
    if dst.startswith("refs/"):
        return dst.removeprefix("refs/heads/") if dst.startswith("refs/heads/") else None
    return dst.removeprefix("heads/")  # git 把 `heads/x` 解成 `refs/heads/x`


def _commit_options(args: list[str]) -> list[tuple[str, str | None]]:
    opts, _ = split_options(
        args, short_values=_COMMIT_SHORT_VALUES, long_values=_COMMIT_LONG_VALUES, short_attached=_COMMIT_SHORT_ATTACHED
    )
    return opts


def _is_whole_tree(pathspec: str) -> bool:
    return all(part in _WHOLE_TREE_PARTS for part in _TOP_MAGIC.sub("", pathspec).split("/"))


def _check_add(args: list[str]) -> str | None:
    opts, paths = split_options(args, long_values=_ADD_LONG_VALUES)
    bulk = has_option(opts, "-A", "--all", "--no-ignore-removal", "-u", "--update")
    if bulk or any(p and _is_whole_tree(p) for p in paths):
        return "禁用 `git add .`／`-A`／`-u`／`:/` 這類整批加入" + _BULK_REASON
    return None


def _check_commit_all(args: list[str]) -> str | None:
    if has_option(_commit_options(args), "-a", "--all"):
        return "禁用 `git commit -a`／`--all`（等於 `git add -u` 整批加入）" + _BULK_REASON
    return None


def _check_no_verify(sub: str, args: list[str]) -> str | None:
    if sub == "commit":
        opts = _commit_options(args)
        skip = ("-n", "--no-verify")
    else:
        opts, _ = split_options(args, short_values=_PUSH_SHORT_VALUES, long_values=_PUSH_LONG_VALUES)
        skip = ("--no-verify",)  # push 的 -n 是 --dry-run
    if has_option(opts, *skip):
        return "禁用 `--no-verify`／`commit -n` 繞過 git hook：請先修好 pre-commit／pre-push 回報的問題再提交。"
    return None


def _check_push(args: list[str], current: str | None, repo: Path) -> str | None:
    opts, operands = split_options(args, short_values=_PUSH_SHORT_VALUES, long_values=_PUSH_LONG_VALUES)
    refspecs = operands[1:]  # 第一個運算元是遠端
    # `:` 是 matching refspec：兩邊同名的分支全部推上去
    if has_option(opts, "--all", "--branches", "--mirror") or any(r.removeprefix("+") == ":" for r in refspecs):
        return "禁止 `git push --all`／`--mirror`／`:`：會一併推上受保護分支，請只推功能分支並開 PR。"
    if refspecs:
        targets = [_push_destination(r, current) for r in refspecs]
    elif has_option(opts, "--tags"):
        return None  # 沒有 refspec 時 --tags 只推標籤
    else:
        targets = [current]
    for dst in targets:
        if dst and ("*" in dst or _is_protected(dst, repo)):
            return f"禁止直接 push 到受保護分支 `{dst}`：請推功能分支並開 PR。"
    return None


def _created_branch(c: Command) -> str | None:
    """`git switch -c 名稱 [起點]`／`checkout -b` 建立並切過去的分支；不是這種寫法時回傳 None。"""
    flags = _CREATE_FLAGS.get(c.args[0])
    rest = [a for a in c.args[1:] if a not in _CREATE_EXTRAS]
    if not flags or len(rest) not in (2, 3) or rest[0] not in flags or any(a.startswith("-") for a in rest[1:]):
        return None
    return None if any(ch in rest[1] for ch in "$`*?[{") else rest[1]


def _branch_at_commit(commit: Command, cmds: list[Command]) -> str | None:
    """這個 commit 只要執行就一定落在的新分支；無法確定時回傳 None。

    往前沿 `&&` 找建立分支的指令：它失敗時 commit 不會執行。中間只容許不會換分支的 git 子指令。
    """
    # 展開出來的 switch／checkout（如 `-m "$(git switch main)"`）執行順序看不準
    if not commit.plain or any(
        c.program == "git" and c.args[:1] in (("switch",), ("checkout",)) and not c.plain for c in cmds
    ):
        return None
    for prev in reversed(commit.after):
        if prev is None or not prev.plain or prev.cwd != commit.cwd:
            return None
        if branch := _created_branch(prev):
            return branch
        if prev.args[0] not in _KEEPS_BRANCH:
            return None
    return None


def detect_violation(cmd: str, cwd: Path, project_root: Path) -> str | None:
    cmds = commands(cmd)
    is_pr_create = any(c.program == "gh" and c.args[:2] == ("pr", "create") for c in cmds)
    if is_pr_create and any(c.unquoted_heredoc for c in cmds):
        return (
            "PR 內文禁用未加引號的 heredoc（例如 `<<EOF`），反引號與 `$` 會被 shell 展開；"
            "請改用單引號 `<<'EOF'` 或 `--body-file`。"
        )

    allow_no_verify = os.environ.get("ALLOW_NO_VERIFY") == "1"
    allow_direct = _allow_direct_push(project_root)
    for c in cmds:
        if c.program != "git" or not c.args:
            continue
        sub, args = c.args[0], list(c.args[1:])
        if sub in {"add", "stage"} and (reason := _check_add(args)):
            return reason
        if sub == "commit" and (reason := _check_commit_all(args)):
            return reason
        if sub not in {"commit", "push"}:
            continue
        if not allow_no_verify and (reason := _check_no_verify(sub, args)):
            return reason
        if allow_direct:
            continue
        repo = (cwd / c.cwd).resolve() if c.cwd else cwd
        current = _git(repo, "branch", "--show-current") or None
        if sub == "commit":
            branch = _branch_at_commit(c, cmds) or current
            if _is_protected(branch, repo):
                return (
                    f"目前位於受保護分支 `{branch}`：請先 `git switch -c <type/desc>` 再提交，"
                    "同一行時用 `&&` 串接（repo 允許直接提交時，在 `.agents/open-pull-request.json` 設定 `direct_push: true`）。"
                )
        if sub == "push" and (reason := _check_push(args, current, repo)):
            return reason
    return None


def main() -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    # 與 clean-merged-branches 的 hook 一致：模式明寫在指令上，舊接線也照常運作
    parser.add_argument("--guard", action="store_true", required=True, help="PreToolUse 守衛（目前唯一的模式，必填）")
    add_host_args(parser, files=False, command=True)
    args = parser.parse_args()

    ctx = read_context(adapter=args.adapter, event="pre_tool", cli_command=args.command)
    reason = detect_violation(ctx.command or "", ctx.work_dir, ctx.project_root)
    return emit_deny(ctx, reason) if reason else emit_pass(ctx)


if __name__ == "__main__":
    raise SystemExit(main())
