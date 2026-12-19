#!/usr/bin/env python3
"""依倉庫根目錄 host-hooks.json 與各技能 host-hook.json 寫入宿主接線。

用法（在 agent-skills 倉庫）：

    python scripts/host_hooks.py install --skill structure-docs --root <專案>
    python scripts/host_hooks.py install --all --root <專案>
    python scripts/host_hooks.py install --skill draw-mermaid-diagrams --user

`--user` 寫進 `~/.claude/settings.json`（只有 Claude Code），任何 repo 都生效；只收 host-hook.json
宣告了 `user_args` 的技能，避免把某個專案的規範套到所有 repo。

build-tech-deck 另有自己的 hook.py --install（含 pre-commit），不走這支。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "host-hooks.json"
SKIP = {"build-tech-deck"}
# Claude Code 的 `if` 依工具名比對，和權限規則不同：`Edit(...)` 不會比對到 Write（2.1.347 實測，2026-12-19）
STALE_IF = {"Edit(**/*.yml)"}


def load_json(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"{path} 最上層須為物件")
    return data


def skills(selected: list[str] | None, install_all: bool) -> list[Path]:
    found = sorted(p for p in (ROOT / "skills").glob("*/host-hook.json") if p.parent.name not in SKIP)
    if install_all:
        return found
    if not selected:
        raise SystemExit("指定 --skill 或 --all")
    by_name = {p.parent.name: p for p in found}
    missing = [name for name in selected if name not in by_name]
    if missing:
        raise SystemExit(f"沒有 host-hook.json：{', '.join(missing)}")
    return [by_name[name] for name in selected]


def command(skill: str, host: dict, hook: dict, *, user: bool = False, args: list | None = None) -> str:
    if user:
        script = f'"$HOME"/.claude/skills/{skill}/scripts/hook.py'
    else:
        script = f'"${host["project_dir"]}"/.agents/skills/{skill}/scripts/hook.py'
    parts = ["uv run --quiet"]
    if hook.get("no_project", True):
        parts.append("--no-project")
    parts.append(script)
    parts.append(f"--adapter {host['adapter']}")
    if args is None:
        args = hook.get("user_args" if user else "args") or []
    if args:
        parts.append(" ".join(args))
    return " ".join(parts)


def handlers_for(skill: str, host: dict, hook: dict, *, user: bool) -> list[dict]:
    """一個事件要寫的 handler；`if` 一次只能寫一條規則，多條就多個 handler。"""
    handler: dict = {"type": "command", "command": command(skill, host, hook, user=user)}
    timeout = hook.get("timeout", {}).get(host["id"])
    if timeout is not None:
        handler["timeout"] = timeout
    rules = hook.get("if", {}).get(host["id"])
    if not rules:
        return [handler]
    return [{**handler, "if": rule} for rule in ([rules] if isinstance(rules, str) else rules)]


def upgrade(old: dict, wanted: list[dict], previous: set[str]) -> list[dict]:
    """舊版寫出的 handler 換成現行接線；使用者改過的指令與其他欄位原樣保留。"""
    stale = old.get("if") in STALE_IF
    outdated = old.get("command") in previous and "if" not in old
    if not (stale or outdated):
        return [old]
    result = []
    for new in wanted:
        merged = {key: value for key, value in old.items() if key != "if"}
        if old.get("command") in previous:
            merged["command"] = new["command"]
        if "if" in new:
            merged["if"] = new["if"]
        if "timeout" in new:
            merged.setdefault("timeout", new["timeout"])
        result.append(merged)
    return result


def add_grouped(
    data: dict, event: str, matcher: str | None, wanted: list[dict], script: str, previous: set[str]
) -> None:
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise SystemExit("hooks 不是物件")
    groups = hooks.setdefault(event, [])
    if not isinstance(groups, list):
        raise SystemExit(f"hooks.{event} 不是陣列")

    def ours(handler: object) -> bool:
        return isinstance(handler, dict) and script in str(handler.get("command", ""))

    wired = [g for g in groups if isinstance(g, dict) and isinstance(g.get("hooks"), list) and any(map(ours, g["hooks"]))]
    if wired:
        for group in wired:
            group["hooks"] = [h for old in group["hooks"] for h in (upgrade(old, wanted, previous) if ours(old) else [old])]
        return
    target = None
    for item in groups:
        if (
            isinstance(item, dict)
            and isinstance(item.get("hooks"), list)
            and (matcher is None or item.get("matcher") == matcher)
        ):
            target = item
            break
    if target is None:
        target = {"hooks": []} if matcher is None else {"matcher": matcher, "hooks": []}
        groups.append(target)
    target["hooks"].extend(wanted)


def outdated_flags(script: Path, spec: dict, *, user: bool) -> list[str]:
    """裝在目標的 hook.py 還不認得的旗標。舊版腳本收到未知旗標以 2 結束，會擋下每一次編輯。"""
    if not script.is_file():
        return []
    text = script.read_text(encoding="utf-8")
    wanted = {a for hook in spec["hooks"] for a in (hook.get("user_args" if user else "args") or [])}
    return sorted(a for a in wanted if a.startswith("--") and f'"{a}"' not in text)


def install_skill(project: Path, spec_path: Path, catalog: dict, *, user: bool = False) -> list[str]:
    spec = load_json(spec_path)
    skill = spec["skill"]
    installed = project / (".claude" if user else ".agents") / "skills" / skill / "scripts/hook.py"
    if unknown := outdated_flags(installed, spec, user=user):
        raise SystemExit(f"{installed} 是舊版，不認得 {' '.join(unknown)}：先更新技能再接線")
    written: list[str] = []
    for host in catalog["hosts"]:
        if user and host["id"] != "claude":
            continue
        rel = host["file"].replace("{skill}", skill)
        path = project / rel
        data = load_json(path) if path.is_file() else {}
        before = json.dumps(data, ensure_ascii=False, sort_keys=True)
        for hook in spec["hooks"]:
            event = host["events"][hook["event"]]
            matcher = hook.get("matchers", {}).get(host["id"], hook.get("matcher"))
            previous = {command(skill, host, hook, args=args) for args in hook.get("previous_args", [])}
            add_grouped(
                data,
                event,
                matcher,
                handlers_for(skill, host, hook, user=user),
                f"skills/{skill}/scripts/hook.py",
                set() if user else previous,
            )
        text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        if json.dumps(data, ensure_ascii=False, sort_keys=True) == before:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        written.append(rel)
    return written


def user_level(specs: list[Path], install_all: bool) -> list[Path]:
    """只留宣告了 `user_args` 的技能，且家目錄真的裝了它：腳本不存在時 uv 以 2 結束，會擋下每一次編輯。"""
    allowed = [p for p in specs if all("user_args" in h for h in load_json(p)["hooks"])]
    refused = [p.parent.name for p in specs if p not in allowed]
    if refused and not install_all:
        raise SystemExit(f"沒有宣告 user_args，不能裝到使用者層：{', '.join(refused)}")
    missing = [
        p.parent.name
        for p in allowed
        if not (Path.home() / ".claude/skills" / p.parent.name / "scripts/hook.py").is_file()
    ]
    if missing:
        raise SystemExit(f"~/.claude/skills 裡沒有：{', '.join(missing)}，先安裝技能")
    return allowed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="依 host-hooks.json 寫入各技能的宿主接線")
    parser.add_argument("action", choices=["install"])
    parser.add_argument("--skill", action="append", default=[])
    parser.add_argument("--all", action="store_true")
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--root", help="寫進這個專案")
    where.add_argument("--user", action="store_true", help="寫進 ~/.claude/settings.json，任何 repo 都生效")
    args = parser.parse_args(argv)
    project = Path.home() if args.user else Path(args.root).expanduser().resolve()
    if not project.is_dir():
        raise SystemExit(f"找不到專案根：{project}")
    catalog = load_json(CATALOG)
    wrote = False
    specs = skills(args.skill, args.all)
    if args.user:
        specs = user_level(specs, args.all)
    for spec in specs:
        for rel in install_skill(project, spec, catalog, user=args.user):
            print(rel)
            wrote = True
    if not wrote:
        print("已接上", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
