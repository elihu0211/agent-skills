# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：編輯或收尾時檢查 `.canvas` 畫布是否出現結構錯誤或幾何壓疊。

零外部相依、純離線執行；宿主差異由 `_hook_runtime` 處理。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr
import check as canvas_check

LIMIT = 30


def _check_paths(ctx: hr.HookContext, paths: list[Path], *, check_files: bool, geometry: canvas_check.Geometry) -> int:
    checks: list[canvas_check.CanvasCheck] = []
    for path in paths:
        if path.suffix.lower() != canvas_check.CANVAS_SUFFIX or not path.is_file():
            continue
        rel = str(path.relative_to(ctx.project_root)) if path.is_relative_to(ctx.project_root) else str(path)
        checks.append(canvas_check.check_canvas_file(path, display_path=rel, check_files=check_files, geometry=geometry))

    if not checks:
        return hr.emit_pass(ctx)
    issues = [finding for c in checks for finding in c.findings]
    notes = [f"提示：{c.note}" for c in checks if c.note]
    if issues:
        lines = [f"Obsidian Canvas 版面守門發現 {len(issues)} 個問題："]
        lines.extend(f"- {dc.format_finding(i)}" for i in issues[:LIMIT])
        if len(issues) > LIMIT:
            lines.append(f"…另有 {len(issues) - LIMIT} 筆")
        return hr.emit_fail(ctx, "\n".join(lines + notes))
    nodes, edges = sum(c.nodes for c in checks), sum(c.edges for c in checks)
    passed = f"Obsidian Canvas 檢查通過：{len(checks)} 份畫布（{nodes} 節點、{edges} 連線）無結構與壓疊問題。"
    return hr.emit_pass(ctx, "\n".join([passed, *notes]))


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    ap = argparse.ArgumentParser(description="跨宿主 Obsidian Canvas 版面檢查 Hook（PostToolUse / Stop）")
    ap.add_argument("--stop", action="store_true", help="Stop 事件：檢查工作樹改過的 .canvas")
    ap.add_argument("--no-file-check", action="store_true", help="略過 missing-file 檢查")
    canvas_check.add_geometry_args(ap)
    hr.add_host_args(ap)
    args = ap.parse_args(argv)

    event = "stop" if args.stop else "post_tool"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)

    if args.stop:
        changed = hr.git_changed_files(ctx.project_root)
        if changed is None:
            return hr.emit_env(ctx, "Canvas hook 無法執行 git status，略過收尾檢查")
    try:
        geometry = canvas_check.geometry_from(args)
    except dc.UsageError as e:
        return hr.emit_env(ctx, str(e))
    paths = changed if args.stop else list(ctx.files)
    return _check_paths(ctx, paths, check_files=not args.no_file_check, geometry=geometry)


if __name__ == "__main__":
    raise SystemExit(main())
