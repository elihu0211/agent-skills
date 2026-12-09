#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""跨宿主 Hook：分層圖規格驗證與 PNG 同步守門（支援 Claude Code、Grok Build（原 Cursor）、Gemini CLI、Antigravity CLI 與純 CLI）。

- PostToolUse（預設）：預設執行純 CPU 規格與溢字／版面檢查（`draw.py --check --json`），避免編輯中途頻繁開瀏覽器寫檔；
  加上 `--render-on-edit` 則立即重畫 PNG。
- Stop（`--stop`）：依 git 列出工作樹改過的規格，以及 PNG 被改或刪掉的同名規格，以 `draw.py --check --verify-png --json` 驗版面與 PNG 是否最新；
  品牌檔（`_brand.yml`／`_brand.yaml` 含新增、修改或刪除）一變就驗整個專案。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hook_runtime as hr
import specs

BRAND_NAMES = ("_brand.yml", "_brand.yaml")
DRAW = Path(__file__).resolve().parent / "draw.py"
LIMIT = 30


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


def _split(results: list[dict]) -> tuple[list[dict], str]:
    """沒過守門的規格，以及執行環境問題（draw.py --json 以 {spec, ok: false, error} 回報，例如讀不到檔、截圖失敗）。"""
    failed = [r for r in results if not r.get("ok") and "error" not in r]
    errors = "\n".join(f"{r.get('spec', '')}：{r['error']}" for r in results if "error" in r)
    return failed, errors


def _issues(failed: list[dict], root: Path) -> str:
    lines: list[str] = []
    for res in failed:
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


def changed_specs(changed: list[Path]) -> list[Path]:
    """改過的規格，加上 PNG 被改或刪掉、同名規格還在的那幾份。"""
    paths = list(changed)
    for png in changed:
        if png.suffix.lower() == ".png":
            paths += [png.with_suffix(suffix) for suffix in specs.SUFFIXES]
    return [p for p in dict.fromkeys(paths) if specs.is_spec(p)]


def post_tool_use(ctx: hr.HookContext, timeout: float, *, render_on_edit: bool) -> int:
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)
    edited = [p for p in ctx.files if specs.is_spec(p)]
    if not edited:
        return hr.emit_pass(ctx)

    names = "、".join(s.name for s in edited)
    code, results, rest = draw([*([] if render_on_edit else ["--check"]), *map(str, edited)], timeout)
    failed, errors = _split(results)
    if failed or (code == 1 and not errors):
        return hr.emit_fail(ctx, f"分層圖規格 {names} 沒過版面守門：\n{_issues(failed, ctx.project_root) or rest}")
    if code != 0:
        return hr.emit_env(ctx, errors or rest or f"分層圖 hook 的執行環境有問題，沒有檢查 {names}")

    if render_on_edit:
        outputs = "、".join(str(r.get("output")) for r in results if r.get("output")) or "PNG"
        msg = f"分層圖 {names} 已重畫成 {outputs}，規格、文字寬度與版面守門都通過。"
    else:
        msg = f"分層圖 {names} 規格、文字寬度與版面守門通過（收尾或執行 draw.py 時會輸出 PNG）。"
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
        else changed_specs(changed)
    )
    if not targets:
        return hr.emit_pass(ctx)

    code, results, rest = draw(["--check", "--verify-png", *map(str, targets)], timeout)
    failed, errors = _split(results)
    if failed or (code == 1 and not errors):
        msg = _issues(failed, ctx.project_root) or rest
        return hr.emit_fail(
            ctx,
            f"改過的分層圖規格（或品牌）沒過版面守門或 PNG 不是最新，重畫（draw.py <規格或目錄>）修好再結束：\n{msg}",
        )
    if code != 0:
        return hr.emit_env(ctx, errors or rest or "分層圖 hook 的執行環境有問題，收尾前沒有檢查")
    return hr.emit_pass(ctx)


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    ap = argparse.ArgumentParser(description="跨宿主分層圖 Hook（PostToolUse / Stop）")
    ap.add_argument("--stop", action="store_true", help="Stop 事件：檢查工作樹裡改過、還沒提交的規格與 PNG（含只刪 PNG）")
    ap.add_argument(
        "--render-on-edit",
        action="store_true",
        help="編輯後立即呼叫瀏覽器重畫 PNG（預設 PostToolUse 只跑純 CPU --check）",
    )
    ap.add_argument("--timeout", type=float, default=240, help="draw.py 上限秒數（應小於宿主 hook timeout）")
    hr.add_host_args(ap)
    args = ap.parse_args(argv)

    event = "stop" if args.stop else "post_tool"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    return stop(ctx, args.timeout) if args.stop else post_tool_use(ctx, args.timeout, render_on_edit=args.render_on_edit)


if __name__ == "__main__":
    raise SystemExit(main())
