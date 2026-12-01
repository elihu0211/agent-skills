#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨平台 PreToolUse hook：攔截 git add .、--no-verify、預設主幹直接推／提交與未加引號 heredoc。"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hook_runtime import ADAPTERS, emit_deny, emit_pass, read_context, utf8_stdio  # noqa: E402

_GIT_OPT_WITH_ARG = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix"}


def _default_branch(cwd: Path) -> str | None:
    try:
        r = subprocess.run(
            ["git", "-C", str(cwd), "symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip().removeprefix("origin/")
    except (OSError, subprocess.TimeoutExpired):
        return None
    return None


def _current_branch(cwd: Path) -> str | None:
    try:
        r = subprocess.run(
            ["git", "-C", str(cwd), "branch", "--show-current"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r.returncode == 0:
            return r.stdout.strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None
    return None


def _allow_direct_push(project_root: Path) -> bool:
    cfg = project_root / ".agents" / "open-pull-request.json"
    if cfg.is_file():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("direct_push") is True:
                return True
        except Exception:
            pass
    return os.environ.get("PR_ALLOW_DIRECT_PUSH") == "1"


def _split_segments(cmd: str) -> list[list[str]]:
    normalized = re.sub(r"([;&|]+)", r" \1 ", cmd)
    try:
        tokens = shlex.split(normalized, comments=True, posix=True)
    except ValueError:
        tokens = normalized.split()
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


def _detect_violation(cmd: str, cwd: Path, project_root: Path) -> str | None:
    if not cmd.strip():
        return None

    # 檢查 gh pr create / glab mr create 是否使用了未加引號的 heredoc（例如 <<EOF 或 << EOF）
    if re.search(r"\b(gh\s+pr\s+create|glab\s+mr\s+create)\b", cmd):
        if re.search(r"<<-?\s*[A-Za-z_][A-Za-z0-9_]*\b", cmd):
            return (
                "PR／MR 內文禁用未加引號的 heredoc（例如 `<<EOF`），反引號與 `$` 會被 shell 展開；"
                "請改用單引號 `<<'EOF'` 或 `--body-file`／`--description-file`。"
            )

    allow_no_verify = os.environ.get("ALLOW_NO_VERIFY") == "1"
    allow_direct = _allow_direct_push(project_root)

    for seg in _split_segments(cmd):
        idx = 0
        while idx < len(seg) and (seg[idx] == "env" or ("=" in seg[idx] and not seg[idx].startswith("-"))):
            idx += 1
        if idx >= len(seg):
            continue
        if Path(seg[idx]).name != "git":
            continue
        rest = seg[idx + 1 :]
        i = 0
        git_cwd = cwd
        while i < len(rest):
            t = rest[i]
            if t == "-C" and i + 1 < len(rest):
                git_cwd = (cwd / rest[i + 1]).resolve()
                i += 2
                continue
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

        if sc == "add":
            if "." in args or "-A" in args or "--all" in args or _has_short_flag(args, "A"):
                return "禁用 `git add .`／`-A`／`--all`，請依明確檔名 add 以免誤將 `.env` 或憑證帶入。"

        if sc in {"commit", "push"} and not allow_no_verify:
            if "--no-verify" in args or (sc == "commit" and _has_short_flag(args, "n")):
                return "禁用 `--no-verify`／`commit -n` 繞過 hook：請先修復 pre-commit／pre-push 問題後再提交。"

        if sc in {"commit", "push"} and not allow_direct:
            def_br = _default_branch(git_cwd)
            cur_br = _current_branch(git_cwd)
            protected = {b for b in (def_br, "main", "master") if b}
            if sc == "commit" and cur_br in protected:
                return f"目前位於保護分支 `{cur_br}`：請先 `git switch -c <type/desc>` 再提交（或設定 `.agents/open-pull-request.json`）。"
            if sc == "push":
                target_refs = [a for a in args if not a.startswith("-")]
                push_target_hit = any(
                    any(ref == b or ref.endswith(f":{b}") or ref.endswith(f":{b}") for b in protected)
                    for ref in target_refs
                )
                if push_target_hit or (cur_br in protected and not any(":" in r for r in target_refs)):
                    return f"禁止直接 push 到預設主幹 `{def_br or cur_br}`：請改推功能分支並開 PR／MR。"

    return None


def main() -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description="open-pull-request 跨平台 PreToolUse hook")
    parser.add_argument("--guard", action="store_true", help="檢查 shell 指令是否違反提交／PR 規範")
    parser.add_argument("--adapter", choices=ADAPTERS, default="auto", help="hook 協定介面（預設 auto）")
    parser.add_argument("--command", default=None, help="直接指定 shell 指令（不讀 stdin 時用）")
    args = parser.parse_args()

    ctx = read_context(adapter=args.adapter, event="pre_tool", read_stdin=(args.command is None))
    cmd = args.command if args.command is not None else ctx.command
    reason = _detect_violation(cmd or "", ctx.work_dir, ctx.project_root)
    if reason:
        return emit_deny(ctx, reason)
    return emit_pass(ctx)


if __name__ == "__main__":
    raise SystemExit(main())
