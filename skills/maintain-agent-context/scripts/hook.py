#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""PreToolUse hook：寫入或編輯檔案前，以 guard.py 擋下會讓 AGENTS.md 失效的指示檔與 skills-lock.json 鎖定的技能副本。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hook_runtime import add_host_args, emit_deny, emit_env, emit_pass, read_context, utf8_stdio  # noqa: E402
from guard import ConfigError, check_target  # noqa: E402


def main() -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    # 與 clean-merged-branches 的 hook 一致：模式明寫在指令上，舊接線也照常運作
    parser.add_argument("--guard", action="store_true", required=True, help="PreToolUse 守衛（目前唯一的模式，必填）")
    add_host_args(parser)
    args = parser.parse_args()

    ctx = read_context(adapter=args.adapter, event="pre_tool", cli_files=args.files)
    if ctx.stdin_error:
        return emit_env(ctx, ctx.stdin_error)
    # content 只有整檔寫入工具（如 Write）才有；一次寫多個檔時無從對應，各檔改看磁碟上的現況
    content = ctx.content if len(ctx.files) == 1 else None
    try:
        issues = [it for f in ctx.files for it in check_target(f, ctx.project_root, content)]
    except ConfigError as e:
        return emit_env(ctx, str(e))
    if issues:
        return emit_deny(ctx, "\n".join(f"- {it['message']}" for it in issues))
    return emit_pass(ctx)


if __name__ == "__main__":
    raise SystemExit(main())
