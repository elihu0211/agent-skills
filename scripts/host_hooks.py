#!/usr/bin/env python3
"""依倉庫根目錄 host-hooks.json 與各技能 host-hook.json 寫入宿主接線。

用法（在 agent-skills 倉庫）：

    python scripts/host_hooks.py install --skill structure-docs --root <專案>
    python scripts/host_hooks.py install --all --root <專案>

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


def command(skill: str, host: dict, hook: dict) -> str:
    script = f'"${host["project_dir"]}"/.agents/skills/{skill}/scripts/hook.py'
    parts = ["uv run --quiet"]
    if hook.get("no_project", True):
        parts.append("--no-project")
    parts.append(script)
    parts.append(f"--adapter {host['adapter']}")
    extra = hook.get("args") or []
    if extra:
        parts.append(" ".join(extra))
    return " ".join(parts)


def add_grouped(data: dict, event: str, matcher: str | None, handler: dict) -> None:
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise SystemExit("hooks 不是物件")
    groups = hooks.setdefault(event, [])
    if not isinstance(groups, list):
        raise SystemExit(f"hooks.{event} 不是陣列")
    wanted = handler["command"]
    for item in groups:
        if not isinstance(item, dict):
            continue
        nested = item.get("hooks")
        if isinstance(nested, list) and any(isinstance(h, dict) and h.get("command") == wanted for h in nested):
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
    target["hooks"].append(handler)


def install_skill(project: Path, spec_path: Path, catalog: dict) -> list[str]:
    spec = load_json(spec_path)
    skill = spec["skill"]
    written: list[str] = []
    for host in catalog["hosts"]:
        rel = host["file"].replace("{skill}", skill)
        path = project / rel
        data = load_json(path) if path.is_file() else {}
        before = json.dumps(data, ensure_ascii=False, sort_keys=True)
        for hook in spec["hooks"]:
            event = host["events"][hook["event"]]
            matcher = hook.get("matchers", {}).get(host["id"], hook.get("matcher"))
            handler: dict = {"type": "command", "command": command(skill, host, hook)}
            if_value = hook.get("if", {}).get(host["id"])
            if if_value:
                handler["if"] = if_value
            timeout = hook.get("timeout", {}).get(host["id"])
            if timeout is not None:
                handler["timeout"] = timeout
            add_grouped(data, event, matcher, handler)
        text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        if json.dumps(data, ensure_ascii=False, sort_keys=True) == before:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        written.append(rel)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="依 host-hooks.json 寫入各技能的宿主接線")
    parser.add_argument("action", choices=["install"])
    parser.add_argument("--skill", action="append", default=[])
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--root", required=True)
    args = parser.parse_args(argv)
    project = Path(args.root).expanduser().resolve()
    if not project.is_dir():
        raise SystemExit(f"找不到專案根：{project}")
    catalog = load_json(CATALOG)
    wrote = False
    for spec in skills(args.skill, args.all):
        for rel in install_skill(project, spec, catalog):
            print(rel)
            wrote = True
    if not wrote:
        print("已接上", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
