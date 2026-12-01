#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨平台 agent hook wrapper：在 Stop 或手動檢查時驗證文件索引、連結與 ADR 唯增性。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hook_runtime import (  # noqa: E402
    ADAPTERS,
    emit_fail,
    emit_pass,
    git_changed_files,
    read_context,
    utf8_stdio,
)
from check_docs import check_docs, load_config  # noqa: E402


def main() -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description="structure-docs 跨平台 hook wrapper")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stop", action="store_true", help="Stop hook：僅當工作樹有異動 docs 目錄／索引時執行檢查")
    mode.add_argument("--check", action="store_true", help="無條件執行文件檢查")
    parser.add_argument("--adapter", choices=ADAPTERS, default="auto", help="hook 協定介面（預設 auto）")
    parser.add_argument("--docs-dir", default=None, help="覆寫文件目錄")
    parser.add_argument("--index", default=None, help="覆寫索引檔路徑")
    args = parser.parse_args()

    event = "stop" if args.stop or not args.check else "post_tool"
    ctx = read_context(adapter=args.adapter, event=event)
    root = ctx.project_root
    cfg = load_config(root)
    docs_rel = args.docs_dir or str(cfg.get("docs_dir") or "docs")
    docs_root = (root / docs_rel).resolve()
    index_rel = args.index or str(cfg.get("index_file") or f"{docs_rel.rstrip('/')}/README.md")
    index_path = (root / index_rel).resolve()

    if event == "stop":
        if ctx.stop_hook_active:
            return emit_pass(ctx)
        changed = git_changed_files(root)
        if changed is not None:
            touched_docs = any(
                p == index_path or p == docs_root or p.is_relative_to(docs_root)
                for p in changed
            )
            if not touched_docs:
                return emit_pass(ctx)

    findings, truncated, _ = check_docs(
        root,
        docs_dir_arg=args.docs_dir,
        index_arg=args.index,
        limit=30,
    )
    if not findings and truncated == 0:
        return emit_pass(ctx)

    lines = [f"文件檢查發現 {len(findings) + truncated} 項問題（{docs_rel}/）："]
    lines.extend(f"- {f['message']}" for f in findings)
    if truncated:
        lines.append(f"... 另有 {truncated} 筆未顯示")
    return emit_fail(ctx, "\n".join(lines))


if __name__ == "__main__":
    raise SystemExit(main())
