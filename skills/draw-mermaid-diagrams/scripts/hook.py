# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：編輯或收尾時檢查 `.md`／`.qmd` 內的 Mermaid 圖表是否符合深／淺色主題切換規範。

預設零外部依賴、純離線執行（`--check-pele` 另需 Node）；宿主差異由 `_hook_runtime` 處理。
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr
import _mermaid_lint as ml
import pele
from lint_mermaid import NO_EFFECT_HELP, Doc, add_layout_args, check_docs

LIMIT = 30


def _in_obsidian_vault(path: Path) -> bool:
    return any((parent / ".obsidian").is_dir() for parent in path.resolve().parents)


def _engine(path: Path, rel: str, *, check_pele: str | None, mmdc: bool) -> str | None:
    """量版面要用讀者看到的引擎；沒有就不量，不拿別的引擎的高寬擋人。"""
    if path.suffix.lower() == ".md" and (check_pele or _in_obsidian_vault(path)):
        # Obsidian 不收 `.` 開頭目錄裡的檔案
        hidden = any(part.startswith(".") for part in Path(rel).parts[:-1])
        return "pele" if check_pele and not hidden else None
    return "mmdc" if mmdc else None


def _check_paths(
    ctx: hr.HookContext, paths: list[Path], *, check_pele: str | None, check_layout: bool, column_px: int | None
) -> int:
    mmdc = check_layout and bool(shutil.which("mmdc"))
    docs: list[Doc] = []
    for path in paths:
        if path.suffix.lower() not in ml.DOC_SUFFIXES or not path.is_file():
            continue
        try:
            blocks = ml.extract_blocks(path)
        except (OSError, UnicodeDecodeError) as e:
            return hr.emit_env(ctx, f"讀取 {path.name} 失敗：{e}")
        if blocks:
            rel = str(path.relative_to(ctx.project_root)) if path.is_relative_to(ctx.project_root) else str(path)
            docs.append(Doc(rel, blocks, _engine(path, rel, check_pele=check_pele, mmdc=mmdc)))
    if not docs:
        return hr.emit_pass(ctx)
    try:
        issues = check_docs(docs, pele_spec=check_pele, layout=check_layout, column_px=column_px)
    except dc.UsageError as e:
        return hr.emit_env(ctx, str(e))
    # mmdc 跑不起來多半是環境問題，不能因此擋下每次編輯：只收它量出的版面結果
    issues = [i for i in issues if not i.rule.startswith("mmdc-")]
    if issues:
        lines = [f"Mermaid 守門發現 {len(issues)} 個問題："]
        lines.extend(f"- {dc.format_finding(i)}" for i in issues[:LIMIT])
        if len(issues) > LIMIT:
            lines.append(f"…另有 {len(issues) - LIMIT} 筆")
        return hr.emit_fail(ctx, "\n".join(lines))
    blocks_seen = sum(len(d.blocks) for d in docs)
    return hr.emit_pass(ctx, f"Mermaid 檢查通過：{len(docs)} 份文件共 {blocks_seen} 個區塊符合深／淺色切換規範。")


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    ap = argparse.ArgumentParser(description="跨宿主 Mermaid 圖表檢查 Hook（PostToolUse / Stop）")
    ap.add_argument("--stop", action="store_true", help="Stop 事件：檢查工作樹改過的 .md／.qmd")
    add_layout_args(ap, note="；沒有 mmdc 就略過")
    ap.add_argument("--check-pele", metavar="版本|JS", help=pele.HELP)
    ap.add_argument("--require-frontmatter", action="store_true", help=NO_EFFECT_HELP)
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
    paths = changed if args.stop else list(ctx.files)
    return _check_paths(ctx, paths, check_pele=args.check_pele, check_layout=args.check_layout, column_px=args.column_px)


if __name__ == "__main__":
    raise SystemExit(main())
