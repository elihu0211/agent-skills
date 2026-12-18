# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：編輯或收尾時檢查 `.md`／`.qmd` 內的 Mermaid 圖表是否符合深／淺色主題切換規範。

預設零外部依賴、純離線執行（`--check-pele` 另需 Node），支援 Claude Code、Grok Build（原 Cursor）、Gemini CLI、Antigravity CLI 與純 CLI（`--adapter`）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr
import _mermaid_lint as ml
import pele

LIMIT = 30


def _check_paths(ctx: hr.HookContext, paths: list[Path], *, require_frontmatter: bool, check_pele: str | None) -> int:
    issues: list[ml.Issue] = []
    docs = blocks_seen = 0
    obsidian_blocks: list[tuple[str, int, str]] = []
    for path in paths:
        if path.suffix.lower() not in ml.DOC_SUFFIXES or not path.is_file():
            continue
        try:
            blocks = ml.extract_blocks(path)
        except (OSError, UnicodeDecodeError) as e:
            return hr.emit_env(ctx, f"讀取 {path.name} 失敗：{e}")
        if not blocks:
            continue
        docs += 1
        blocks_seen += len(blocks)
        rel = str(path.relative_to(ctx.project_root)) if path.is_relative_to(ctx.project_root) else str(path)
        for start_line, block in blocks:
            issues.extend(ml.lint_block(rel, start_line, block, require_frontmatter=require_frontmatter))
        # Obsidian 只畫 .md，也不收 `.` 開頭目錄裡的檔案
        if path.suffix.lower() == ".md" and not any(part.startswith(".") for part in Path(rel).parts[:-1]):
            obsidian_blocks.extend((rel, start_line, block) for start_line, block in blocks)

    if not docs:
        return hr.emit_pass(ctx)
    if check_pele:
        try:
            issues.extend(pele.check(check_pele, obsidian_blocks))
        except dc.UsageError as e:
            return hr.emit_env(ctx, str(e))
    if issues:
        lines = [f"Mermaid 守門發現 {len(issues)} 個問題："]
        lines.extend(f"- {dc.format_finding(i)}" for i in issues[:LIMIT])
        if len(issues) > LIMIT:
            lines.append(f"…另有 {len(issues) - LIMIT} 筆")
        return hr.emit_fail(ctx, "\n".join(lines))
    return hr.emit_pass(ctx, f"Mermaid 檢查通過：{docs} 份文件共 {blocks_seen} 個區塊符合深／淺色切換規範。")


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    ap = argparse.ArgumentParser(description="跨宿主 Mermaid 圖表檢查 Hook（PostToolUse / Stop）")
    ap.add_argument("--stop", action="store_true", help="Stop 事件：檢查工作樹改過的 .md／.qmd")
    ap.add_argument(
        "--require-frontmatter",
        action="store_true",
        help="預設外觀為 neo 的圖表類型須在 config: 下寫明 look: neo",
    )
    ap.add_argument("--check-pele", metavar="版本|JS", help=pele.HELP)
    hr.add_host_args(ap)
    args = ap.parse_args(argv)

    event = "stop" if args.stop else "post_tool"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)

    if args.stop:
        changed = hr.git_changed_files(ctx.project_root)
        if changed is None:
            return hr.emit_env(ctx, "Mermaid hook 無法執行 git status，略過收尾檢查")
        return _check_paths(ctx, changed, require_frontmatter=args.require_frontmatter, check_pele=args.check_pele)

    return _check_paths(ctx, list(ctx.files), require_frontmatter=args.require_frontmatter, check_pele=args.check_pele)


if __name__ == "__main__":
    raise SystemExit(main())
