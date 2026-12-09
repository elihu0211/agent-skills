#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨平台 agent hook wrapper：在 Stop、pre-commit 或手動檢查時驗證文件索引、連結與 ADR 唯增性。

`--files` 的清單裡沒有文件目錄或索引時放行；有的話檢查整個文件目錄（斷鏈與索引要看全部）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc  # noqa: E402
import _hook_runtime as hr  # noqa: E402
import check_docs as cd  # noqa: E402

LIMIT = 30


def main() -> int:
    hr.utf8_stdio()
    parser = argparse.ArgumentParser(description="structure-docs 跨平台 hook wrapper")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stop", action="store_true", help="Stop hook：僅當工作樹有異動文件目錄／索引時執行檢查（預設）")
    mode.add_argument("--check", action="store_true", help="無條件執行文件檢查")
    hr.add_host_args(parser)
    parser.add_argument("--docs-dir", default=None, help="覆寫文件目錄")
    parser.add_argument("--index", default=None, help="覆寫索引檔路徑")
    args = parser.parse_args()

    event = "post_tool" if args.check or args.files is not None else "stop"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)

    try:
        layout = cd.resolve_layout(ctx.project_root, args.docs_dir, args.index)
        if args.files is not None and not args.check:
            if not any(layout.touches(p.resolve()) for p in ctx.files):
                return hr.emit_pass(ctx)
        elif event == "stop":
            changed = hr.git_changed_files(layout.root, include_deleted=True)
            if changed is not None and not any(layout.touches(p) for p in changed):
                return hr.emit_pass(ctx)
        findings, _ = cd.check_docs(layout)
    except dc.UsageError as e:
        return hr.emit_env(ctx, f"structure-docs 沒有檢查：{e}")

    if not findings:
        return hr.emit_pass(ctx)
    lines = [f"文件檢查發現 {len(findings)} 項問題（{layout.docs_rel}/）："]
    lines.extend(f"- {dc.format_finding(f)}" for f in findings[:LIMIT])
    if len(findings) > LIMIT:
        lines.append(f"…另有 {len(findings) - LIMIT} 筆")
    return hr.emit_fail(ctx, "\n".join(lines))


if __name__ == "__main__":
    raise SystemExit(main())
