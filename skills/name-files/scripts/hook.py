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
import _doc_checker as dc  # noqa: E402
import _hook_runtime as hr  # noqa: E402
from lint_names import check_path, load_rules  # noqa: E402


def main() -> int:
    hr.utf8_stdio()
    parser = argparse.ArgumentParser(description="name-files 跨平台 opt-in hook（檔名可攜檢查）")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--guard", action="store_true", help="PreToolUse 守衛：攔截新建的不合規檔名")
    mode.add_argument("--check", action="store_true", help="編輯後檢查（PostToolUse）：新舊檔案都查，白名單與專案設定照常套用")
    parser.add_argument("--strict-existing", action="store_true", help="--guard 也攔截已存在的檔案（預設只擋新建；給 --files 時一律開啟）")
    hr.add_host_args(parser)
    args = parser.parse_args()

    is_guard = not args.check
    event = "post_tool" if args.check else "pre_tool"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)

    # opt-in 守衛預設只攔新建檔案，不打斷修改歷史遺留檔名的日常工作。
    # --files 是 pre-commit 與命令列給的清單，檔案本來就存在，略過等於全部放行
    strict_existing = args.strict_existing or args.files is not None
    targets = [p.resolve() for p in ctx.files if not (is_guard and not strict_existing and p.exists())]
    if not targets:
        return hr.emit_pass(ctx)
    try:
        rules = load_rules(ctx.project_root)
    except dc.UsageError as e:
        return hr.emit_env(ctx, f"name-files 沒有檢查：{e}")

    listings: dict[Path, list[str]] = {}
    issues = {(f.rule, f.file): f for t in targets for f in check_path(t, ctx.project_root, rules, listings)}
    if not issues:
        return hr.emit_pass(ctx)
    msg = "檔名不符合可攜規範（小寫 ASCII kebab-case、無空白與版本字樣、符合 Windows 命名限制）：\n" + "\n".join(
        f"- {dc.format_finding(f)}" for f in issues.values()
    )
    return hr.emit_deny(ctx, msg) if event == "pre_tool" else hr.emit_fail(ctx, msg)


if __name__ == "__main__":
    raise SystemExit(main())
