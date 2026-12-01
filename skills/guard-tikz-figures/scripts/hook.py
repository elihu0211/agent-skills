# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：檢查含 `tikzpicture` 的 `.qmd`／`.tex` 圖版面壓疊（支援 Claude Code、Cursor、Gemini CLI 與純 CLI）。

- PostToolUse（預設）：檢查被改動的單一檔案；加 `--static-on-edit` 時僅跑毫秒級靜態預檢（不啟動 TeX）。
- Stop（`--stop`）：依 git 列出工作樹改過且含 `tikzpicture` 的 `.qmd`／`.tex` 執行完整量測檢查。
`--` 之後的參數原樣交給 `check.py`（例如 `-- --mode latex --preamble tex/preamble.tex --max-width 16cm`）。
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hook_runtime as hr

HERE = Path(__file__).resolve().parent
RULES_DOC = HERE.parent / "references" / "rules.md"


def _has_tikz(path: Path) -> bool:
    if path.suffix.lower() not in (".qmd", ".tex") or not path.is_file():
        return False
    try:
        return "\\begin{tikzpicture}" in path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False


def _run_check(
    targets: list[Path],
    limit: int,
    timeout: int,
    extra: list[str],
    *,
    static_only: bool = False,
) -> tuple[int, dict, str]:
    uv = shutil.which("uv")
    if not uv:
        return 2, {}, "找不到 uv（https://docs.astral.sh/uv/）"
    cmd = [
        uv,
        "run",
        "--quiet",
        "--script",
        str(HERE / "check.py"),
        *map(str, targets),
        "--json",
        "--limit",
        str(limit),
        *(["--static-only"] if static_only else []),
        *extra,
    ]
    try:
        done = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return 2, {}, f"檢查超過 {timeout} 秒"
    try:
        report = json.loads(done.stdout.strip().splitlines()[-1]) if done.stdout.strip() else {}
        if not isinstance(report, dict):
            report = {}
    except ValueError:
        report = {}
    return done.returncode, report, done.stderr.strip()


def _handle(ctx: hr.HookContext, targets: list[Path], args: argparse.Namespace, extra: list[str], *, static_only: bool) -> int:
    if not targets:
        return hr.emit_pass(ctx)
    rc, report, stderr = _run_check(targets, args.limit, args.timeout, extra, static_only=static_only)
    if rc == 0:
        warnings = report.get("warnings") or []
        figs = report.get("figures", len(targets))
        warn_note = f"（警告：{'；'.join(warnings[:3])}）" if warnings else ""
        label = targets[0].name if len(targets) == 1 else f"{len(targets)} 份檔案"
        return hr.emit_pass(ctx, f"TikZ 圖版面守門：{label} 共 {figs} 張圖通過檢查{warn_note}。")
    if rc != 1 or not report.get("issues"):
        reason = report.get("error") or (stderr.splitlines() or ["check.py 沒有輸出"])[-1]
        return hr.emit_env(ctx, f"TikZ 圖版面守門沒有執行（不擋編輯）：{reason}")

    issues = report["issues"]
    total = len(issues) + int(report.get("omitted", 0))
    header_name = targets[0].name if len(targets) == 1 else f"{len(targets)} 份檔案"
    lines = [f"TikZ 圖版面守門：{header_name} 有 {total} 個壓疊或版面問題，改好再繼續。"]
    for i in issues:
        tag = f" {i['label']}" if i.get("label") else ""
        lines.append(f"- {Path(i['file']).name}:{i['line']}{tag} [{i['rule']}] {i['message']}")
    if report.get("omitted"):
        lines.append(f"- …另有 {report['omitted']} 個")
    lines.append(f"每種問題的修法：{RULES_DOC}")
    return hr.emit_fail(ctx, "\n".join(lines))


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    raw_argv = sys.argv[1:] if argv is None else argv
    own, extra = (
        (raw_argv[: raw_argv.index("--")], raw_argv[raw_argv.index("--") + 1 :])
        if "--" in raw_argv
        else (raw_argv, [])
    )
    ap = argparse.ArgumentParser(
        description="跨宿主 TikZ 圖版面守門 Hook（PostToolUse / Stop）：含 tikzpicture 時檢查該檔或工作樹改動檔。",
        epilog="`--` 之後的參數原樣交給 check.py。",
    )
    ap.add_argument("--stop", action="store_true", help="Stop 事件：依 git 檢查工作樹改過且含 tikzpicture 的 .qmd／.tex")
    ap.add_argument("--static-on-edit", action="store_true", help="PostToolUse 只跑毫秒級靜態規則，完整 TeX 編譯留給 Stop")
    ap.add_argument("--adapter", choices=hr.ADAPTERS, default="auto", help="宿主協議（預設 auto）")
    ap.add_argument("--limit", type=int, default=20, help="最多回饋幾個問題（預設 20）")
    ap.add_argument("--timeout", type=int, default=540, help="檢查時限秒數（預設 540）")
    ap.add_argument("--files", nargs="*", help="純 CLI 模式：直接指定檔案或目錄")
    args = ap.parse_args(own)

    event = "stop" if args.stop else "post_tool"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, f"TikZ 圖版面守門沒有執行（不擋編輯）：{ctx.stdin_error}")

    if args.stop:
        changed = hr.git_changed_files(ctx.project_root)
        if changed is None:
            return hr.emit_env(ctx, "TikZ 圖版面守門沒有執行（不擋編輯）：無法執行 git status")
        targets = [p for p in changed if _has_tikz(p)]
        return _handle(ctx, targets, args, extra, static_only=False)

    if args.files:
        targets = [Path(f) if Path(f).is_absolute() else ctx.work_dir / f for f in args.files]
        return _handle(ctx, [t for t in targets if _has_tikz(t)], args, extra, static_only=args.static_on_edit)

    if ctx.file_path is None or not _has_tikz(ctx.file_path):
        return hr.emit_pass(ctx)
    return _handle(ctx, [ctx.file_path], args, extra, static_only=args.static_on_edit)


if __name__ == "__main__":
    sys.exit(main())
