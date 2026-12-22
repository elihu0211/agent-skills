# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：編輯或收尾時以 `lint_notes.py` 檢查改過的筆記；支援的宿主見 `--adapter`。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr
import lint_notes

LIMIT = 30


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stop", action="store_true", help="收尾事件：檢查工作樹改過的 .md 筆記")
    lint_notes.add_check_args(ap)
    hr.add_host_args(ap)
    args = ap.parse_args(argv)

    ctx = hr.read_context(adapter=args.adapter, event="stop" if args.stop else "post_tool", cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)
    paths = hr.git_changed_files(ctx.project_root) if args.stop else ctx.files
    if paths is None:
        return hr.emit_env(ctx, "無法執行 git status，略過筆記排版檢查")

    notes = []
    for path in paths:
        name = path.relative_to(ctx.project_root) if path.is_relative_to(ctx.project_root) else path
        if path.suffix.lower() == ".md" and path.is_file() and not lint_notes.is_skipped(name.parts):
            notes.append((path, name.as_posix()))
    try:
        findings = lint_notes.check_files(notes, lint_notes.checks_from(args))
    except dc.UsageError as exc:
        return hr.emit_env(ctx, str(exc))
    if findings:
        shown = [f"- {dc.format_finding(f)}" for f in findings[:LIMIT]]
        rest = [f"…另有 {len(findings) - LIMIT} 筆"] if len(findings) > LIMIT else []
        return hr.emit_fail(ctx, "\n".join([f"筆記排版檢查發現 {len(findings)} 個問題：", *shown, *rest]))
    return hr.emit_pass(ctx, f"筆記排版檢查通過：{len(notes)} 篇。" if notes else None)


if __name__ == "__main__":
    raise SystemExit(main())
