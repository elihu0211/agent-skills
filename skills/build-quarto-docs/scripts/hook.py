# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：編輯或收尾時對修改的 Quarto 文件庫執行 `doclint.py --stage source --json`。

支援 Claude Code、Cursor、Gemini CLI 與純 CLI（`--adapter auto|claude|cursor|gemini|plain`）。
產物層（`--stage pdf`）建議改掛在 Quarto 原生 `project.post-render`（完全與 AI 宿主無關）。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hook_runtime as hr

DOCLINT = Path(__file__).resolve().parent / "doclint.py"
WATCH_SUFFIXES = frozenset({".qmd", ".md", ".bib"})
WATCH_NAMES = frozenset({"_quarto.yml", "_quarto.yaml", "_metadata.yml", "_metadata.yaml", "_brand.yml", "_brand.yaml"})
LIMIT = 30


def _is_doc_target(path: Path) -> bool:
    return path.is_file() and (path.suffix.lower() in WATCH_SUFFIXES or path.name in WATCH_NAMES)


def _run_doclint(targets: list[Path], cwd: Path, timeout: float) -> tuple[int, list[dict], str]:
    cmd = ["uv", "run", "--quiet", str(DOCLINT), "--stage", "source", "--json", *map(str, targets)]
    try:
        r = subprocess.run(
            cmd,
            cwd=cwd,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError:
        return 2, [], "找不到 uv，build-quarto-docs hook 沒有檢查"
    except subprocess.TimeoutExpired:
        return 2, [], f"doclint 執行超過 {timeout:.0f} 秒逾時"

    try:
        data = json.loads(r.stdout.strip() or "[]")
        results = data if isinstance(data, list) else []
    except ValueError:
        results = []
    return r.returncode, results, r.stderr.strip()


def _format_issues(results: list[dict]) -> str:
    lines: list[str] = []
    for res in results:
        if res.get("blocked"):
            lines.append(f"■ [{res.get('check')}] {res.get('blocked')}")
            continue
        for f in res.get("findings", []):
            loc = f"{f['file']}:{f['line']}" if f.get("file") and f.get("line") else (f.get("file") or "")
            lines.append(f"- [{res.get('check')}] {loc} {f.get('message', '')}".strip())
    if len(lines) > LIMIT:
        lines = [*lines[:LIMIT], f"…另有 {len(lines) - LIMIT} 筆"]
    return "\n".join(lines)


def _handle(ctx: hr.HookContext, targets: list[Path], timeout: float) -> int:
    if not targets:
        return hr.emit_pass(ctx)
    code, results, stderr = _run_doclint(targets, ctx.project_root, timeout)
    if code == 0:
        return hr.emit_pass(ctx, f"doclint 來源層檢查通過（{len(targets)} 份目標）。")
    if code == 1:
        msg = _format_issues(results) or stderr or "doclint 回報違規"
        return hr.emit_fail(ctx, f"Quarto 文件來源層檢查未通過：\n{msg}")
    # exit 2（例如不在任何 Quarto 專案內、找不到 _quarto.yml）不擋一般編輯
    msg = _format_issues(results) or stderr or "doclint 無法執行"
    return hr.emit_env(ctx, msg)


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    ap = argparse.ArgumentParser(description="跨宿主 Quarto 文件來源層 Hook（PostToolUse / Stop）")
    ap.add_argument("--stop", action="store_true", help="Stop 事件：檢查工作樹改動過的庫")
    ap.add_argument("--adapter", choices=hr.ADAPTERS, default="auto", help="宿主協議（預設 auto）")
    ap.add_argument("--timeout", type=float, default=60, help="doclint 上限秒數")
    ap.add_argument("--files", nargs="*", help="純 CLI 模式：直接指定檔案或目錄")
    args = ap.parse_args(argv)

    event = "stop" if args.stop else "post_tool"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)

    if args.stop:
        changed = hr.git_changed_files(ctx.project_root)
        if changed is None:
            return hr.emit_env(ctx, "build-quarto-docs hook 無法執行 git status，略過收尾檢查")
        targets = [p for p in changed if _is_doc_target(p)]
        return _handle(ctx, targets, args.timeout)

    if args.files:
        targets = [Path(f) if Path(f).is_absolute() else ctx.work_dir / f for f in args.files]
        return _handle(ctx, [t for t in targets if t.exists()], args.timeout)

    if ctx.file_path is None or not _is_doc_target(ctx.file_path):
        return hr.emit_pass(ctx)
    return _handle(ctx, [ctx.file_path], args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
