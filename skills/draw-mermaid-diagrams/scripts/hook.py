# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：編輯或收尾時檢查 `.md`／`.qmd` 內的 Mermaid 圖表是否符合深／淺色主題切換規範。

零外部依賴、毫秒級純離線執行，支援 Claude Code、Cursor、Gemini CLI 與純 CLI（`--adapter`）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hook_runtime as hr
import _mermaid_lint as ml

LIMIT = 30


def _is_doc_with_mermaid(path: Path) -> bool:
    if path.suffix.lower() not in ml.DOC_SUFFIXES or not path.is_file():
        return False
    try:
        return bool(ml.extract_blocks(path))
    except (OSError, UnicodeDecodeError):
        return False


def _check_paths(ctx: hr.HookContext, paths: list[Path], *, require_frontmatter: bool) -> int:
    targets = [p for p in paths if _is_doc_with_mermaid(p)]
    if not targets:
        return hr.emit_pass(ctx)

    issues: list[ml.Issue] = []
    block_count = 0
    for path in targets:
        try:
            blocks = ml.extract_blocks(path)
        except (OSError, UnicodeDecodeError) as e:
            return hr.emit_env(ctx, f"讀取 {path.name} 失敗：{e}")
        block_count += len(blocks)
        rel = str(path.relative_to(ctx.project_root)) if path.is_relative_to(ctx.project_root) else str(path)
        for start_line, block in blocks:
            issues.extend(ml.lint_block(rel, start_line, block, require_frontmatter=require_frontmatter))

    if issues:
        lines = [f"Mermaid 深／淺色守門發現 {len(issues)} 個問題："]
        for i in issues[:LIMIT]:
            lines.append(f"- {i.file}:{i.line} [{i.rule}] {i.message}")
        if len(issues) > LIMIT:
            lines.append(f"…另有 {len(issues) - LIMIT} 筆")
        return hr.emit_fail(ctx, "\n".join(lines))

    return hr.emit_pass(ctx, f"Mermaid 檢查通過：{len(targets)} 份文件共 {block_count} 個區塊符合深／淺色切換規範。")


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    ap = argparse.ArgumentParser(description="跨宿主 Mermaid 圖表檢查 Hook（PostToolUse / Stop）")
    ap.add_argument("--stop", action="store_true", help="Stop 事件：檢查工作樹改過的 .md／.qmd")
    ap.add_argument("--require-frontmatter", action="store_true", help="要求每個區塊皆宣告 look: neo YAML frontmatter")
    ap.add_argument("--adapter", choices=hr.ADAPTERS, default="auto", help="宿主協議（預設 auto）")
    ap.add_argument("--files", nargs="*", help="純 CLI 模式：直接指定檔案")
    args = ap.parse_args(argv)

    event = "stop" if args.stop else "post_tool"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)

    if args.stop:
        changed = hr.git_changed_files(ctx.project_root)
        if changed is None:
            return hr.emit_env(ctx, "Mermaid hook 無法執行 git status，略過收尾檢查")
        return _check_paths(ctx, changed, require_frontmatter=args.require_frontmatter)

    if args.files:
        paths = [Path(f) if Path(f).is_absolute() else ctx.work_dir / f for f in args.files]
        return _check_paths(ctx, paths, require_frontmatter=args.require_frontmatter)

    if ctx.file_path is None:
        return hr.emit_pass(ctx)
    return _check_paths(ctx, [ctx.file_path], require_frontmatter=args.require_frontmatter)


if __name__ == "__main__":
    raise SystemExit(main())
