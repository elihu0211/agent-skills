#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 hook：寫入前擋下會讓 AGENTS.md 失效的指示檔與鎖定的技能副本，收尾時檢查逐技能軟連結與沒收拾的技能更新。

- PreToolUse（`--guard`）：以 guard.py 的 `check_target` 檢查要寫入或編輯的檔案。
- Stop（`--stop`）：以 `check_skill_links` 檢查磁碟上的逐技能軟連結。連結要等技能寫好才建得出來，所以不在寫入前
  把關；每次收尾都看整個專案（只掃 `.agents/skills/` 與 `.claude/skills/`，很快），技能在同一輪已提交也抓得到。
  同時以 `find_update_residue` 看主工作目錄有沒有未提交的技能更新；這項只提醒使用者、不要求 agent 續跑。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hook_runtime import (  # noqa: E402
    HookContext,
    add_host_args,
    emit_deny,
    emit_env,
    emit_fail,
    emit_pass,
    read_context,
    utf8_stdio,
)
from guard import ConfigError, check_skill_links, check_target, find_update_residue  # noqa: E402


def _residue_note(paths: list[str]) -> str:
    script = Path(__file__).resolve().with_name("update_skills.py")
    return (
        f"主工作目錄有 {len(paths)} 個未提交的技能更新檔（如 `{paths[0]}`）；同一批更新由別處併入後會無法快轉。"
        f"在專案根執行 `uv run \"{script}\" finish`（只丟掉和遠端相同的改動）；還沒併入的更新改走 `start`。"
    )


def _stop(ctx: HookContext) -> int:
    try:
        issues = check_skill_links(ctx.project_root)
        residue = find_update_residue(ctx.project_root)
    except ConfigError as e:
        return emit_env(ctx, str(e))
    note = _residue_note(residue) if residue else None
    if issues:
        lines = ["`.claude/skills/` 的逐技能軟連結不符規則（Claude Code 只從這裡找技能）："]
        lines += [f"- {it['message']}" for it in issues]
        lines += [note] if note else []
        return emit_fail(ctx, "\n".join(lines))
    if note and ctx.adapter != "plain":
        return emit_env(ctx, note)  # 可能是使用者自己跑的，只提醒、不要 agent 續跑
    return emit_pass(ctx, note)


def main() -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    # 與 clean-merged-branches 的 hook 一致：模式明寫在指令上
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--guard", action="store_true", help="PreToolUse 守衛：檢查要寫入或編輯的檔案")
    mode.add_argument("--stop", action="store_true", help="Stop 事件：檢查 .claude/skills/ 的逐技能軟連結")
    add_host_args(parser)
    args = parser.parse_args()

    ctx = read_context(adapter=args.adapter, event="stop" if args.stop else "pre_tool", cli_files=args.files)
    if ctx.stdin_error:
        return emit_env(ctx, ctx.stdin_error)
    if args.stop:
        return _stop(ctx)
    # content 只有整檔寫入工具（如 Write）才有；一次寫多個檔時無從對應，各檔改看磁碟上的現況
    content = ctx.content if len(ctx.files) == 1 else None
    try:
        issues = [it for f in ctx.files for it in check_target(f, ctx.project_root, content)]
    except ConfigError as e:
        return emit_env(ctx, str(e))
    if issues:
        return emit_deny(ctx, "\n".join(f"- {it['message']}" for it in issues))
    return emit_pass(ctx)


if __name__ == "__main__":
    raise SystemExit(main())
