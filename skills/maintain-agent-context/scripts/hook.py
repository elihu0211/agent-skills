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
from _hook_runtime import ADAPTERS, emit_deny, emit_pass, read_context, utf8_stdio  # noqa: E402
from guard import check_target  # noqa: E402


def main() -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description="maintain-agent-context 跨平台 PreToolUse 守衛")
    parser.add_argument("--guard", action="store_true", help="檢查即將寫入／編輯的目標檔案是否違規")
    parser.add_argument("--adapter", choices=ADAPTERS, default="auto", help="hook 協定介面（預設 auto）")
    parser.add_argument("--files", nargs="*", default=None, help="直接指定檔案路徑（plain 模式／測試用）")
    args = parser.parse_args()

    ctx = read_context(adapter=args.adapter, event="pre_tool", cli_files=args.files)
    targets: list[Path] = []
    if args.files:
        for f in args.files:
            p = Path(f)
            targets.append(p if p.is_absolute() else (ctx.work_dir / p).resolve())
    elif ctx.file_path is not None:
        targets.append(ctx.file_path)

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
