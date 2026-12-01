#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：分層圖規格驗證與 PNG 同步守門（支援 Claude Code、Cursor、Gemini CLI 與純 CLI）。

- PostToolUse（預設）：預設執行純 CPU 規格與溢字／版面檢查（`draw.py --check --json`），避免編輯中途頻繁開瀏覽器寫檔；
  加上 `--render-on-edit` 則立即重畫 PNG。
- Stop（`--stop`）：依 git 列出工作樹改過的規格，以 `draw.py --check --verify-png --json` 驗版面與 PNG 是否最新；
  品牌檔（`_brand.yml`／`_brand.yaml` 含新增、修改或刪除）一變就驗整個專案。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hook_runtime as hr

SPEC = re.compile(r"(?m)^bands\s*:")
BRAND_NAMES = ("_brand.yml", "_brand.yaml")
DRAW = Path(__file__).resolve().parent / "draw.py"
LIMIT = 30


def is_diagram(path: Path) -> bool:
    if path.suffix.lower() not in (".yml", ".yaml") or not path.is_file():
        return False
    try:
        return bool(SPEC.search(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError):
        return False


def draw(args: list[str], timeout: float) -> tuple[int, list[dict], str]:
    """跑 draw.py --json；回傳（結束碼, 每份規格結果, 其餘輸出）。"""
    try:
        r = subprocess.run(
            ["uv", "run", "--quiet", str(DRAW), *args, "--json"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError:
        return 2, [], "找不到 uv，分層圖 hook 沒有檢查"
    except subprocess.TimeoutExpired:
        return 2, [], f"分層圖檢查超過 {timeout:.0f} 秒，hook 沒有檢查完"

    results: list[dict] = []
    rest: list[str] = []
    for line in r.stdout.splitlines():
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                results.append(obj)
            else:
                rest.append(line)
        except ValueError:
            rest.append(line)
    return r.returncode, results, "\n".join([*rest, r.stderr.strip()]).strip()


def _issues(results: list[dict], root: Path) -> str:
    lines: list[str] = []
    for res in results:
        if res.get("ok"):
            continue
        spec = Path(res.get("spec", ""))
        name = spec.relative_to(root) if spec.is_absolute() and spec.is_relative_to(root) else spec
        lines.append(f"■ {name}")
        for issue in res.get("issues", []):
            if isinstance(issue, dict):
                lines.append(
                    f"  - [{issue.get('rule', '?')}] {issue.get('where', '')}：{issue.get('message', '')}"
                )
            else:
                lines.append(f"  - {issue}")
    if len(lines) > LIMIT:
        lines = [*lines[:LIMIT], f"…另有 {len(lines) - LIMIT} 行"]
    return "\n".join(lines)


def post_tool_use(ctx: hr.HookContext, timeout: float, *, render_on_edit: bool) -> int:
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)
    if ctx.file_path is None:
        return hr.emit_pass(ctx)
    spec = ctx.file_path
    if not is_diagram(spec):
        return hr.emit_pass(ctx)

    cmd_args = [str(spec)] if render_on_edit else ["--check", str(spec)]
    code, results, rest = draw(cmd_args, timeout)
    has_fail = any(not r.get("ok") for r in results)
    if code == 2 and not has_fail:
        return hr.emit_env(ctx, rest or f"分層圖 hook 的執行環境有問題，沒有檢查 {spec.name}")
    if code != 0 or has_fail:
        return hr.emit_fail(
            ctx,
            f"分層圖規格 {spec} 沒過版面守門：\n{_issues(results, ctx.project_root) or rest}",
        )

    res = results[0] if results else {}
    size = res.get("size")
    shown = f"（{size[0]}×{size[1]}）" if isinstance(size, list) and len(size) == 2 else ""
    if render_on_edit:
        msg = f"分層圖 {spec.name} 已重畫成 {res.get('output') or spec.with_suffix('.png')}{shown}，規格、文字寬度與版面守門都通過。"
    else:
        msg = f"分層圖 {spec.name} 規格、文字寬度與版面守門通過{shown}（收尾或執行 draw.py 時會輸出 PNG）。"
    return hr.emit_pass(ctx, msg)


def stop(ctx: hr.HookContext, timeout: float) -> int:
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)
    changed = hr.git_changed_files(ctx.project_root, include_deleted=True)
    if changed is None:
        return hr.emit_env(ctx, "分層圖 hook 無法執行 git status，略過收尾檢查")

    targets = (
        [ctx.project_root]
        if any(p.name in BRAND_NAMES for p in changed)
        else [p for p in changed if is_diagram(p)]
    )
    if not targets:
        return hr.emit_pass(ctx)

    code, results, rest = draw(["--check", "--verify-png", *map(str, targets)], timeout)
    has_fail = any(not r.get("ok") for r in results)
    if has_fail:
        msg = _issues(results, ctx.project_root) or rest
        return hr.emit_fail(
            ctx,
            f"改過的分層圖規格（或品牌）沒過版面守門或 PNG 不是最新，重畫（draw.py <規格或目錄>）修好再結束：\n{msg}",
        )
    if code == 2:
        return hr.emit_env(ctx, rest or "分層圖 hook 的執行環境有問題，收尾前沒有檢查")
    if code != 0:
        return hr.emit_fail(ctx, rest or "分層圖收尾檢查失敗")
    return hr.emit_pass(ctx)


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    ap = argparse.ArgumentParser(description="跨宿主分層圖 Hook（PostToolUse / Stop）")
    ap.add_argument("--stop", action="store_true", help="Stop 事件：檢查工作樹裡改過、還沒提交的規格與 PNG 新鮮度")
    ap.add_argument(
        "--render-on-edit",
        action="store_true",
        help="編輯後立即呼叫瀏覽器重畫 PNG（預設 PostToolUse 只跑純 CPU --check）",
    )
    ap.add_argument("--adapter", choices=hr.ADAPTERS, default="auto", help="宿主協議（預設 auto）")
    ap.add_argument("--timeout", type=float, default=240, help="draw.py 上限秒數（應小於宿主 hook timeout）")
    ap.add_argument("--files", nargs="*", help="純 CLI 模式：直接指定要檢查的規格檔")
    args = ap.parse_args(argv)

    event = "stop" if args.stop else "post_tool"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    return stop(ctx, args.timeout) if args.stop else post_tool_use(ctx, args.timeout, render_on_edit=args.render_on_edit)


if __name__ == "__main__":
    raise SystemExit(main())
