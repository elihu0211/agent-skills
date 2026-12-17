# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：編輯或收尾時檢查知識庫 Markdown 筆記是否出現粗體星號破版、表格斷裂與標題跳階。

零外部相依、純離線執行，支援 Claude Code、Grok Build（原 Cursor）、Gemini CLI、Antigravity CLI 與純 CLI（`--adapter`）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr
import lint_notes

LIMIT = 30
SKIP_PARTS = {".git", ".obsidian", ".agents", "node_modules", "_assets", "_templates"}


def _check_paths(
    ctx: hr.HookContext,
    paths: list[Path],
    *,
    check_architecture: bool,
    check_content: bool,
    check_commands: bool,
) -> int:
    issues: list[dc.Finding] = []
    notes_seen = 0
    for path in paths:
        if path.suffix.lower() != ".md" or not path.is_file():
            continue
        rel_obj = path.relative_to(ctx.project_root) if path.is_relative_to(ctx.project_root) else path
        if any(part in SKIP_PARTS for part in rel_obj.parts):
            continue
        notes_seen += 1
        issues.extend(
            lint_notes.check_markdown_file(
                path,
                display_path=rel_obj.as_posix(),
                check_architecture=check_architecture,
                check_content=check_content,
                check_commands=check_commands,
            )
        )

    if not notes_seen:
        return hr.emit_pass(ctx)
    if issues:
        lines = [f"知識筆記排版與結構守門發現 {len(issues)} 個問題："]
        lines.extend(f"- {dc.format_finding(i)}" for i in issues[:LIMIT])
        if len(issues) > LIMIT:
            lines.append(f"…另有 {len(issues) - LIMIT} 筆")
        return hr.emit_fail(ctx, "\n".join(lines))
    return hr.emit_pass(ctx, f"知識筆記排版與結構檢查通過：{notes_seen} 篇無破版符號與階層異常。")


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    ap = argparse.ArgumentParser(description="跨宿主知識筆記排版、分層與架構檢查 Hook（PostToolUse / Stop）")
    ap.add_argument("--stop", action="store_true", help="Stop 事件：檢查工作樹改過的 .md 筆記")
    ap.add_argument("--check-architecture", action="store_true", help="同時檢查 Mermaid 圖表結論句與 look: neo")
    ap.add_argument("--check-content", action="store_true", help="同時檢查工作日誌流水帳措辭")
    ap.add_argument("--check-commands", action="store_true", help="同時檢查指令區塊內的 `#` 註解")
    hr.add_host_args(ap)
    args = ap.parse_args(argv)

    event = "stop" if args.stop else "post_tool"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)

    if args.stop:
        changed = hr.git_changed_files(ctx.project_root)
        if changed is None:
            return hr.emit_env(ctx, "Knowledge book hook 無法執行 git status，略過收尾檢查")
        return _check_paths(
            ctx,
            changed,
            check_architecture=args.check_architecture,
            check_content=args.check_content,
            check_commands=args.check_commands,
        )

    return _check_paths(
        ctx,
        list(ctx.files),
        check_architecture=args.check_architecture,
        check_content=args.check_content,
        check_commands=args.check_commands,
    )


if __name__ == "__main__":
    raise SystemExit(main())
