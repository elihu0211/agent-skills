#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""檢查編輯／建立的 agent 指示檔或技能副本是否違反單一來源規範。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any


def _utf8_stdio() -> None:
    for s in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


def _load_lockfile(project_root: Path) -> dict[str, Any]:
    lock_path = project_root / "skills-lock.json"
    if not lock_path.is_file():
        return {}
    try:
        data = json.loads(lock_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _load_config(project_root: Path) -> dict[str, Any]:
    cfg_path = project_root / ".agents" / "maintain-agent-context.json"
    if not cfg_path.is_file():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _has_agents_md(target: Path, project_root: Path) -> Path | None:
    cur = target.parent
    root_res = project_root.resolve()
    while True:
        cand = cur / "AGENTS.md"
        if cand.is_file():
            return cand
        if cur.resolve() == root_res or cur.parent == cur:
            break
        cur = cur.parent
    root_agents = root_res / "AGENTS.md"
    return root_agents if root_agents.is_file() else None


def check_target(target: Path, project_root: Path) -> list[dict[str, str]]:
    """回傳違規清單，每筆包含 code 與 message。"""
    issues: list[dict[str, str]] = []
    root_res = project_root.resolve()
    try:
        target_res = target.resolve()
    except OSError:
        target_res = target

    # 非專案內的個人全域檔（例如 ~/.claude/CLAUDE.md）放行
    if not target_res.is_relative_to(root_res):
        return issues

    rel = target_res.relative_to(root_res)
    parts = rel.parts
    cfg = _load_config(root_res)

    # 1. 禁止直接編輯受 skills-lock.json 管理的安裝副本
    if len(parts) >= 3 and parts[0] == ".agents" and parts[1] == "skills":
        skill_name = parts[2]
        lock = _load_lockfile(root_res)
        skills_map = lock.get("skills") if isinstance(lock.get("skills"), dict) else lock
        if isinstance(skills_map, dict) and skill_name in skills_map:
            entry = skills_map[skill_name]
            src = entry.get("source") if isinstance(entry, dict) else None
            src_hint = f"（來源：{src}）" if src else ""
            issues.append(
                {
                    "code": "locked-skill-copy",
                    "path": rel.as_posix(),
                    "message": (
                        f"`.agents/skills/{skill_name}` 列在 `skills-lock.json` 中，屬下游安裝副本{src_hint}。"
                        "請勿直接改副本；請改來源 repo 後以 `npx skills update` 或排程 pipeline 同步。"
                    ),
                }
            )

    # 2. 禁止在已有 AGENTS.md 的專案中新建廠商專屬或舊制指示檔
    name = target.name
    parent_name = target.parent.name
    agents_file = _has_agents_md(target_res, root_res)

    if name == ".cursorrules":
        issues.append(
            {
                "code": "legacy-cursorrules",
                "path": rel.as_posix(),
                "message": "`.cursorrules` 為舊制；共用規範請寫進 `AGENTS.md`，路徑限定規則請改用 `.cursor/rules/*.mdc`。",
            }
        )
    elif name == "CLAUDE.local.md":
        issues.append(
            {
                "code": "claude-local-md",
                "path": rel.as_posix(),
                "message": "禁止建 `CLAUDE.local.md`；個人覆寫請放 `~/.claude/CLAUDE.md` 或 `.claude/settings.local.json`。",
            }
        )
    elif name == "CLAUDE.md" and agents_file is not None:
        allow_claude = cfg.get("allow_claude_md") is True or os.environ.get("ALLOW_CLAUDE_MD") == "1"
        if not allow_claude:
            # 若檔案已存在且以 @AGENTS.md 開頭（為了相容舊版而保留的薄轉接檔），允許維護
            is_shim = False
            if target_res.is_file():
                try:
                    first_line = target_res.read_text(encoding="utf-8").lstrip().splitlines()[0]
                    is_shim = first_line.startswith("@AGENTS.md")
                except Exception:
                    is_shim = False
            if not is_shim:
                kind = ".claude/CLAUDE.md" if parent_name == ".claude" else "CLAUDE.md"
                issues.append(
                    {
                        "code": "shadow-claude-md",
                        "path": rel.as_posix(),
                        "message": (
                            f"專案已存在 `{agents_file.relative_to(root_res)}`：建立 `{kind}` 會讓 Claude Code "
                            "停止讀取 `AGENTS.md`。共用規範請寫入 `AGENTS.md`（或於 `.agents/maintain-agent-context.json` 設定 `allow_claude_md: true`）。"
                        ),
                    }
                )

    return issues


def main() -> int:
    _utf8_stdio()
    parser = argparse.ArgumentParser(description="檢查指示檔或技能副本是否違反單一來源規範")
    parser.add_argument("files", nargs="+", help="要檢查的檔案路徑")
    parser.add_argument("--root", default=".", help="專案根目錄（預設目前目錄）")
    parser.add_argument("--json", action="store_true", help="輸出 JSON 格式")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    all_issues: list[dict[str, str]] = []
    for f in args.files:
        p = Path(f)
        if not p.is_absolute():
            p = (root / p).resolve()
        all_issues.extend(check_target(p, root))

    if args.json:
        print(json.dumps({"ok": not all_issues, "issues": all_issues}, ensure_ascii=False, indent=2))
    elif all_issues:
        for it in all_issues:
            print(f"[{it['code']}] {it['path']}: {it['message']}", file=sys.stderr)
    return 1 if all_issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
