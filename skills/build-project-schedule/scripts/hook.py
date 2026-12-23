#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：時程規格一改就驗證；收尾時確認 Excel 與 Markdown 沒有過期。

- PostToolUse（預設）：`schedulestyle validate` 被編輯的規格，過期事項當補充脈絡交給 agent。
- Stop（`--stop`）：`schedulestyle build --check` git 裡改過的規格；改過 `.xlsx`／`.md` 時連同目錄的規格一起查，
  直接改產物也擋得到。
- plain（`--adapter plain --files 規格…`）：pre-commit 與命令列用，行為同 Stop。

規格看內容判定：最上層同時有 `milestones:` 與 `tasks:` 的 YAML。本技能目錄、點開頭的目錄與 `node_modules` 不查。
優先用專案依賴的 `schedulestyle`（`uv run --frozen`），找不到時以 `--isolated` 使用本技能附的引擎。
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hook_runtime as hr

SPEC_KEYS = (re.compile(r"(?m)^milestones\s*:"), re.compile(r"(?m)^tasks\s*:"))
SKILL_DIR = Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "assets" / "schedule-template"
YAML_SUFFIXES = (".yml", ".yaml")
OUTPUT_SUFFIXES = (".xlsx", ".md")
# uv 自己的失敗（解析、下載、鎖定檔）和規格沒過同樣以 1 結束，靠訊息開頭分辨
UV_ERROR = re.compile(r"(?m)^(error:|\s*×)")
LIMIT = 40


def is_project_spec(path: Path, root: Path) -> bool:
    if path.suffix.lower() not in YAML_SUFFIXES or not path.is_file():
        return False
    resolved, top = path.resolve(), root.resolve()
    if resolved.is_relative_to(SKILL_DIR):
        return False
    parts = resolved.relative_to(top).parts if resolved.is_relative_to(top) else ()
    if any(part.startswith(".") or part == "node_modules" for part in parts):
        return False
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return all(key.search(text) for key in SPEC_KEYS)


def project_of(spec: Path, root: Path) -> Path | None:
    """依賴 schedulestyle 的專案目錄；沒有就回 None（改用內建引擎）。"""
    for d in [spec.parent, *spec.parent.parents]:
        py = d / "pyproject.toml"
        try:
            if py.is_file() and "schedulestyle" in py.read_text(encoding="utf-8"):
                return d
        except (OSError, UnicodeDecodeError):
            pass
        if d == root:
            break
    return None


def check(spec: Path, root: Path, command: list[str], timeout: float) -> tuple[str, str]:
    """跑一次引擎。回傳 (狀態, 訊息)：ok／fail／env。"""
    proj = project_of(spec, root)
    if proj and not (proj / "uv.lock").is_file():
        return "env", f"{proj} 沒有 uv.lock，時程 hook 沒有檢查 {spec.name}：在該目錄執行 uv lock 後再試"
    cmd = ["uv", "run", "--quiet", "--frozen" if proj else "--isolated", "--project", str(proj or ENGINE)]
    try:
        r = subprocess.run(
            [*cmd, "schedulestyle", *command, str(spec.resolve())],
            check=False,
            cwd=proj or spec.parent,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(1.0, timeout),
        )
    except FileNotFoundError:
        return "env", "找不到 uv，時程 hook 沒有檢查"
    except subprocess.TimeoutExpired:
        return "env", f"時程檢查超過 {timeout:.0f} 秒，沒有檢查完：{spec.name}"

    lines = [line for line in r.stderr.splitlines() if line.strip()]
    message = "\n".join(lines[:LIMIT]) + (f"\n…另有 {len(lines) - LIMIT} 行" if len(lines) > LIMIT else "")
    if r.returncode == 0:
        return "ok", message
    if r.returncode == 1 and not UV_ERROR.search(r.stderr):
        return "fail", message
    return "env", message or f"schedulestyle 結束碼 {r.returncode}"


def stop_targets(ctx: hr.HookContext) -> list[Path]:
    changed = hr.git_changed_files(ctx.project_root) or []
    candidates = [p for p in changed if p.suffix.lower() in YAML_SUFFIXES]
    for folder in sorted({p.parent for p in changed if p.suffix.lower() in OUTPUT_SUFFIXES}):
        candidates += sorted(p for p in folder.glob("*") if p.suffix.lower() in YAML_SUFFIXES)
    return [p for p in dict.fromkeys(candidates) if is_project_spec(p, ctx.project_root)]


def run(ctx: hr.HookContext, specs: list[Path], command: list[str], timeout: float) -> int:
    failures, warnings, notes = [], [], []
    deadline = time.monotonic() + timeout
    for spec in specs:
        status, message = check(spec, ctx.project_root, command, deadline - time.monotonic())
        if status == "fail":
            failures.append(f"時程規格 {spec} 沒過：\n{message}")
        elif status == "env":
            warnings.append(message)
        else:
            notes.append(f"時程規格 {spec.name} 通過" + (f"\n{message}" if message else ""))
    if failures:
        return hr.emit_fail(ctx, "\n\n".join(failures))
    if warnings:
        return hr.emit_env(ctx, "；".join(warnings))
    return hr.emit_pass(ctx, "\n".join(notes) or None)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="時程規格的跨宿主 hook")
    hr.add_host_args(ap)
    ap.add_argument("--stop", action="store_true", help="收尾檢查：改過的規格與產物是否一致")
    ap.add_argument("--timeout", type=float, default=240.0, help="整體秒數上限（預設 240）")
    args = ap.parse_args(argv)

    ctx = hr.read_context(adapter=args.adapter, event="stop" if args.stop else "post_tool", cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)
    if ctx.event == "stop":
        return run(ctx, stop_targets(ctx), ["build", "--check"], args.timeout)
    specs = [p for p in ctx.files if is_project_spec(p, ctx.project_root)]
    command = ["build", "--check"] if ctx.adapter == "plain" else ["validate"]
    return run(ctx, specs, command, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
