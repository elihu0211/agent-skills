#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""執行 shell 指令前的守衛：擋下整批加入、`--no-verify`、直接提交或推上受保護分支，以及 PR 內文的未加引號 heredoc。

受保護分支＝各遠端的預設分支（本機記錄的 `refs/remotes/<遠端>/HEAD`，守衛不連網），加上符合 `PROTECTED_BRANCHES_RE`
的分支（預設值見 `_git_forge.py` 的 `DEFAULT_PROTECTED_RE`）。repo 允許直接推主幹時，在 `.agents/open-pull-request.json`
寫 `{"direct_push": true}` 或設 `PR_ALLOW_DIRECT_PUSH=1`；確定要跳過 git hook 時設 `ALLOW_NO_VERIFY=1`。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hook_runtime import add_host_args, emit_deny, emit_pass, read_context  # noqa: E402
from _git_forge import git_aliases, protected_pattern  # noqa: E402
from _shell_cmd import PUSH_VALUES, Command, commands, has_option, split_options  # noqa: E402

CONFIG = Path(".agents/open-pull-request.json")
_DIRECT_PUSH_HINT = f'repo 的規範本來就允許直接提交與推送時，由使用者在 `{CONFIG.as_posix()}` 寫 `{{"direct_push": true}}`。'

# 值可以寫成下一個參數的選項；其餘選項不吃值（2026-12-22 以 git 2.56.1 的 `git commit -h`、`git add -h` 核對）
_COMMIT_VALUES = {
    "short_values": "mFCctU",
    "short_attached": "uS",  # `-u[模式]`、`-S[keyid]`：叢集剩下的字是值，不是旗標
    "long_values": (
        "--message", "--file", "--reuse-message", "--reedit-message", "--template", "--author", "--date", "--fixup",
        "--squash", "--trailer", "--cleanup", "--pathspec-from-file", "--unified", "--inter-hunk-context",
    ),
}  # fmt: skip
_ADD_VALUES = {"short_values": "U", "long_values": ("--chmod", "--pathspec-from-file", "--unified", "--inter-hunk-context")}
# 一次帶進整棵樹的 pathspec：去掉 `:/`、`:(top)` 後，每一段路徑都只是 `.`、`..`、`*`、`**` 或空的
_TOP_MAGIC = re.compile(r"^(:/|:\(top[^)]*\))")
_WHOLE_TREE_PARTS = frozenset({"", ".", "..", "*", "**"})
_EXCLUDE_MAGIC = re.compile(r"^:([!^]|\([^)]*\bexclude\b)")  # 只給排除樣式時，git 加入其餘全部
_BULK_REASON = "，請依明確檔名 add，以免誤將 `.env` 或憑證帶入。"
# `git switch -c x && … && git commit`：建立分支的寫法，以及夾在中間不會換分支的子指令
_CREATE_FLAGS = {"switch": ("-c", "-C", "--create", "--force-create"), "checkout": ("-b", "-B")}
_CREATE_EXTRAS = frozenset({"-q", "--quiet", "--no-track"})
_KEEPS_BRANCH = frozenset({"add", "stage", "rm", "mv", "status", "diff", "log", "show", "commit"})


def _git(cwd: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, encoding="utf-8", errors="replace", timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _has_direct_push(root: Path) -> bool:
    try:
        data = json.loads((root / CONFIG).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("direct_push") is True


def _allow_direct_push(repo: Path, project_root: Path) -> bool:
    """目前專案宣告了才放行；指令指到別的 repo（`git -C`、`cd`）時，那個 repo 也要宣告。"""
    if os.environ.get("PR_ALLOW_DIRECT_PUSH") == "1":
        return True
    if not _has_direct_push(project_root):
        return False
    common = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    if _git(repo, *common) == _git(project_root, *common):
        return True
    top = _git(repo, "rev-parse", "--show-toplevel")
    return bool(top) and _has_direct_push(Path(top))


def _is_protected(branch: str | None, repo: Path) -> bool:
    if not branch:
        return False
    if protected_pattern().search(branch):
        return True
    # 不用 for-each-ref：遠端把預設分支改名、本機 prune 之後 HEAD 會懸空，它會略過
    remotes = {"origin", *(_git(repo, "remote") or "").splitlines()}
    return any(_git(repo, "symbolic-ref", "--quiet", f"refs/remotes/{r}/HEAD") == f"refs/remotes/{r}/{branch}" for r in remotes)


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
    return split_options(args, **_COMMIT_VALUES)[0]


def _is_whole_tree(pathspec: str) -> bool:
    return all(part in _WHOLE_TREE_PARTS for part in _TOP_MAGIC.sub("", pathspec).split("/"))


def _check_add(args: list[str]) -> str | None:
    opts, paths = split_options(args, **_ADD_VALUES)
    bulk = has_option(opts, "-A", "--all", "--no-ignore-removal", "-u", "--update")
    only_excludes = bool(paths) and all(_EXCLUDE_MAGIC.match(p) for p in paths)
    if bulk or only_excludes or any(p and _is_whole_tree(p) for p in paths):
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
        opts, _ = split_options(args, **PUSH_VALUES)
        skip = ("--no-verify",)  # push 的 -n 是 --dry-run
    if has_option(opts, *skip):
        return "禁用 `--no-verify`／`commit -n` 繞過 git hook：請先修好 pre-commit／pre-push 回報的問題再提交。"
    return None


def _check_push(args: list[str], current: str | None, repo: Path) -> str | None:
    opts, operands = split_options(args, **PUSH_VALUES)
    refspecs = operands[1:]  # 第一個運算元是遠端
    # `:` 是 matching refspec：兩邊同名的分支全部推上去
    if has_option(opts, "--all", "--branches", "--mirror") or any(r.removeprefix("+") == ":" for r in refspecs):
        return "禁止 `git push --all`／`--mirror`／`:`：會一併推上受保護分支，請只推功能分支並開 PR。" + _DIRECT_PUSH_HINT
    if refspecs:
        targets = [_push_destination(r, current) for r in refspecs]
    elif has_option(opts, "--tags"):
        return None  # 沒有 refspec 時 --tags 只推標籤
    else:
        # 功能分支設了 push.default=upstream 之類時，裸推的目的地可能是主幹
        targets = [current, _git(repo, "for-each-ref", "--format=%(push:lstrip=3)", f"refs/heads/{current}")]
    for dst in targets:
        if dst and ("*" in dst or _is_protected(dst, repo)):
            return f"禁止直接 push 到受保護分支 `{dst}`：請推功能分支並開 PR。" + _DIRECT_PUSH_HINT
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


def _directories(cmds: list[Command], cwd: Path) -> Iterator[tuple[Command, list[Path]]]:
    """每個指令可能在哪些目錄執行：目前目錄，加上前面 `cd` 到的字面目錄。

    `cd` 有沒有成功、是不是在子 shell 裡都看不準，所以兩邊都算，任一邊違規就擋。
    """
    dirs = [cwd]
    for c in cmds:
        if c.program.lower() in {"cd", "chdir", "pushd", "set-location", "push-location", "sl"}:
            target = next((a for a in c.args if not a.startswith("-")), None)
            if target and not set(target) & set("$`"):
                dirs += [d for base in dirs if (d := base / os.path.expanduser(target)) not in dirs and d.is_dir()]
        yield c, [d / c.cwd if c.cwd else d for d in dirs]


def _check_branch(c: Command, cmds: list[Command], repo: Path, project_root: Path) -> str | None:
    """在 repo 執行這個 commit／push，會不會動到受保護分支。"""
    if _allow_direct_push(repo, project_root):
        return None
    current = _git(repo, "branch", "--show-current") or None
    if c.args[0] == "push":
        return _check_push(list(c.args[1:]), current, repo)
    branch = _branch_at_commit(c, cmds) or current
    if not _is_protected(branch, repo):
        return None
    return f"目前位於受保護分支 `{branch}`：請先 `git switch -c <type/desc>` 再提交，同一行時用 `&&` 串接。" + _DIRECT_PUSH_HINT


def detect_violation(cmd: str, cwd: Path, project_root: Path) -> str | None:
    cmds = commands(cmd, aliases=git_aliases(cwd) if "git" in cmd else {})
    is_pr_create = any(c.program == "gh" and c.args[:2] == ("pr", "create") for c in cmds)
    if is_pr_create and any(c.unquoted_heredoc for c in cmds):
        return (
            "PR 內文禁用未加引號的 heredoc（例如 `<<EOF`），反引號與 `$` 會被 shell 展開；"
            "請改用單引號 `<<'EOF'` 或 `--body-file`。"
        )

    allow_no_verify = os.environ.get("ALLOW_NO_VERIFY") == "1"
    for c, dirs in _directories(cmds, cwd):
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
        try:
            for repo in dirs:
                if reason := _check_branch(c, cmds, repo, project_root):
                    return reason
        except ValueError as e:  # 規則寫錯時不能當成沒有規則
            return str(e)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--guard", action="store_true", required=True, help="執行指令前的守衛（唯一的模式，必填）")
    add_host_args(parser, files=False, command=True)
    args = parser.parse_args()

    ctx = read_context(adapter=args.adapter, event="pre_tool", cli_command=args.command)
    reason = detect_violation(ctx.command or "", ctx.work_dir, ctx.project_root)
    return emit_deny(ctx, reason) if reason else emit_pass(ctx)


if __name__ == "__main__":
    raise SystemExit(main())
