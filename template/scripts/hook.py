#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook 範本：把實際檢查邏輯接到 `_hook_runtime` 與 `host-hook.json`。

建立技能或本地檢查時：
1. 把本檔複製為 `scripts/hook.py`，並把 `lib/hook_runtime.py` 與 `lib/hook_runtime.toml`
   一併複製為同目錄的 `_hook_runtime.py` 與 `_hook_runtime.toml`（本 repo 之後由 `uv run scripts/sync.py` 同步）。
2. 時限只在 `host-hook.json` 的 `timeout_seconds` 宣告；執行外部命令用 `hr.run_uv(..., timeout=hr.budget())`。
3. 依需求實作 `check_files`：回傳要交給 agent 修正的錯誤清單；執行環境失敗時改用 `hr.emit_env`。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hook_runtime as hr

SUFFIXES = (".md",)


def check_files(files: list[Path], *, timeout: float) -> tuple[list[str], str | None]:
    """檢查目標檔案，回傳（違規訊息清單, 環境錯誤訊息）。"""
    del timeout  # 呼叫 hr.run_uv(..., timeout=timeout) 時使用
    issues: list[str] = []
    for path in files:
        if not path.is_file():
            continue
        # 換成實際檢查邏輯；違規加入 issues，環境錯誤直接回傳 ([], "原因")。
    return issues, None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="跨宿主檢查 Hook（編輯後／收尾）")
    ap.add_argument("--stop", action="store_true", help="收尾檢查：掃描 git 工作樹裡改過的檔案")
    ap.add_argument("--timeout", type=float, help=f"上限秒數（預設照宣告的時限；直接執行時 {hr.DIRECT_LIMIT}）")
    hr.add_host_args(ap)
    args = ap.parse_args(argv)

    ctx = hr.read_context(adapter=args.adapter, event="stop" if args.stop else "post_tool", cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)

    if ctx.event == "stop":
        changed = hr.git_changed_files(ctx.project_root)
        if changed is None:
            return hr.emit_env(ctx, "無法執行 git status，略過收尾檢查")
        targets = [p for p in changed if p.suffix.lower() in SUFFIXES]
    else:
        targets = [p for p in ctx.files if p.suffix.lower() in SUFFIXES]

    if not targets:
        return hr.emit_pass(ctx)

    issues, env_error = check_files(targets, timeout=hr.budget(args.timeout))
    if issues:
        return hr.emit_fail(ctx, "\n".join(issues))
    if env_error:
        return hr.emit_env(ctx, env_error)
    return hr.emit_pass(ctx)


if __name__ == "__main__":
    raise SystemExit(main())
