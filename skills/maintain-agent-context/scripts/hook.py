#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨平台 PreToolUse hook：攔截誤建 CLAUDE.md / .cursorrules 與修改 skills-lock.json 鎖定副本。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hook_runtime import add_host_args, emit_deny, emit_pass, read_context, utf8_stdio  # noqa: E402
from guard import check_target  # noqa: E402


def main() -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description="maintain-agent-context 跨平台 PreToolUse 守衛")
    parser.add_argument("--guard", action="store_true", help="檢查即將寫入／編輯的目標檔案是否違規")
    add_host_args(parser)
    args = parser.parse_args()

    ctx = read_context(adapter=args.adapter, event="pre_tool", cli_files=args.files)
    targets = [p.resolve() for p in ctx.files]
    if not targets:
        return emit_pass(ctx)

    issues = []
    for t in targets:
        issues.extend(check_target(t, ctx.project_root))

    if issues:
        msg = "\n".join(f"- {it['message']}" for it in issues)
        return emit_deny(ctx, msg)
    return emit_pass(ctx)


if __name__ == "__main__":
    raise SystemExit(main())
