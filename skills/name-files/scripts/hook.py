#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨平台 opt-in hook：在新建檔案（PreToolUse）或 CLI 檢查可攜式檔名規範。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hook_runtime import (  # noqa: E402
    add_host_args,
    emit_deny,
    emit_fail,
    emit_pass,
    read_context,
    utf8_stdio,
)
from lint_names import check_path, load_config  # noqa: E402


def main() -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description="name-files 跨平台 opt-in hook（檔名可攜檢查）")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--guard", action="store_true", help="PreToolUse 守衛：攔截新建不合規檔名")
    mode.add_argument("--check", action="store_true", help="檢查指定檔案（不含既有白名單例外）")
    parser.add_argument("--strict-existing", action="store_true", help="連既有的檔案也一併攔截（預設僅擋新建檔案）")
    add_host_args(parser)
    args = parser.parse_args()

    event = "pre_tool" if args.guard or not args.check else "post_tool"
    ctx = read_context(adapter=args.adapter, event=event, cli_files=args.files)

    targets = [p.resolve() for p in ctx.files]
    if not targets:
        return emit_pass(ctx)

    cfg = load_config(ctx.project_root)
    issues = []
    for t in targets:
        # opt-in PreToolUse 預設只攔截「新建」檔案，避免阻擋修改歷史遺留檔案的日常工作
        if args.guard and not args.strict_existing and t.exists():
            continue
        issues.extend(check_path(t, ctx.project_root, cfg=cfg))

    if not issues:
        return emit_pass(ctx)

    msg = "檔名不符合可攜規範（小寫 ASCII kebab-case，無空白／版本字樣）：\n" + "\n".join(
        f"- {it['path']}: {it['message']}" for it in issues
    )
    if args.guard or event == "pre_tool":
        return emit_deny(ctx, msg)
    return emit_fail(ctx, msg)


if __name__ == "__main__":
    raise SystemExit(main())
