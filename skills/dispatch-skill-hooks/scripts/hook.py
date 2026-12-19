#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""一個專案一條宿主掛鉤：讀同一個技能目錄下各技能的 host-hook.json，分派給它們的 scripts/hook.py。

掛鉤模式（宿主呼叫）：stdin 原樣交給每個適用的技能掛鉤、平行執行，再把結果併成一份宿主看得懂的回應。
任一個要求阻擋就阻擋，訊息全部串起來。適用與否看事件、工具名（matcher）、檔案類型（files，或 claude 的 if 規則）。

    hook.py --adapter claude --event post_tool
    hook.py --adapter plain --event post_tool --files a.qmd b.yml

管理：
    hook.py --install [--dry-run]   接上派發器；已有的逐技能接線改成派發器，行為照舊
    hook.py --status                列出找到的技能掛鉤、是否啟用、哪些事件還沒接

停用寫在 `.agents/dispatch-hooks.json` 的 `skip`：`技能`、`技能:事件` 或 `技能:事件:宿主`。
"""

from __future__ import annotations

import argparse
import fnmatch
import io
import json
import os
import re
import shlex
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import _hook_runtime as hr

NAME = "dispatch-skill-hooks"
HERE = Path(__file__).absolute().parent  # 不 resolve：逐技能軟連結時要留在專案裡
SKILLS = HERE.parents[1]
CONFIG = "dispatch-hooks.json"
EVENTS = ("pre_tool", "post_tool", "stop", "session_start", "session_end")
TOOL_EVENTS = ("pre_tool", "post_tool")
TIMEOUT = 600  # 秒；宿主端的上限，各技能自己的上限在它的 host-hook.json
SKILL_HOOK = re.compile(r"\.agents/skills/([A-Za-z0-9_-]+)/scripts/hook\.py")
FILE_RULE = re.compile(r"\w+\(//\*\*/([^/()]+)\)")
#: Grok Build 的掛鉤輸入帶它自己的工具名，matcher 寫的是 Claude 名稱（對照見 Grok 的 hooks 文件〈Tool Name Aliases〉）
GROK_TOOLS = {
    "search_replace": ("Edit", "Write", "MultiEdit"),
    "hashline_edit": ("Edit", "Write", "MultiEdit"),
    "StrReplace": ("Edit", "Write", "MultiEdit"),
    "write": ("Write",),
    "run_terminal_command": ("Bash",),
    "Shell": ("Bash",),
    "read_file": ("Read",),
}
#: 舊版接線：Cursor 改名 Grok Build 之前的格式，只用來遷移，不新建
CURSOR = {
    "id": "cursor",
    "file": ".cursor/hooks.json",
    "adapter": "cursor",
    "project_dir": "CURSOR_PROJECT_DIR",
    "events": {"post_tool": "afterFileEdit", "stop": "stop"},
}


@dataclass(frozen=True)
class Declared:
    skill: str
    spec: dict

    @property
    def event(self) -> str:
        return self.spec["event"]


def declared() -> tuple[list[Declared], list[str]]:
    """技能目錄裡宣告的掛鉤。宣告壞掉的技能略過並回報，不拖累其他技能。"""
    found: list[Declared] = []
    broken: list[str] = []
    for manifest in sorted(SKILLS.glob("*/host-hook.json")):
        skill = manifest.parent.name
        if skill == NAME or not (manifest.parent / "scripts" / "hook.py").is_file():
            continue
        try:
            hooks = json.loads(manifest.read_text(encoding="utf-8"))["hooks"]
            found += [Declared(skill, h) for h in hooks if h["event"] in EVENTS]
        except (OSError, ValueError, KeyError, TypeError) as e:
            broken.append(f"{skill}/host-hook.json 讀不了（{type(e).__name__}: {e}）")
    return found, broken


def config_path() -> Path:
    return SKILLS.parent / CONFIG


def load_skip() -> list[str]:
    path = config_path()
    if not path.is_file():
        return []
    skip = json.loads(path.read_text(encoding="utf-8")).get("skip", [])
    if not isinstance(skip, list) or not all(isinstance(s, str) for s in skip):
        raise ValueError(f"{path}：skip 須為字串清單")
    return skip


def skipped(skip: list[str], skill: str, event: str, host: str) -> bool:
    return any(key in skip for key in (skill, f"{skill}:{event}", f"{skill}:{event}:{host}"))


def patterns(spec: dict) -> list[str]:
    """這個掛鉤只管哪些檔案；沒宣告就是全部。"""
    if spec.get("files"):
        return list(spec["files"])
    rules = spec.get("if", {}).get("claude") or []
    rules = [rules] if isinstance(rules, str) else rules
    return list(dict.fromkeys(m.group(1) for r in rules if (m := FILE_RULE.fullmatch(r))))


def matcher_of(spec: dict, host: str) -> str | None:
    return spec.get("matchers", {}).get(host, spec.get("matcher"))


def applies(spec: dict, ctx: hr.HookContext, host: str) -> bool:
    if ctx.event in TOOL_EVENTS:
        matcher = matcher_of(spec, host)
        names = (ctx.tool_name, *(GROK_TOOLS.get(ctx.tool_name, ()) if host == "grok" else ()))
        if matcher and ctx.tool_name and not any(re.fullmatch(matcher, n) for n in names):
            return False
    globs = patterns(spec)
    if ctx.event == "post_tool" and globs:
        return any(fnmatch.fnmatch(f.name, g) for f in ctx.files for g in globs)
    return True


@dataclass
class Outcome:
    blocks: list[str]
    notes: list[str]
    warnings: list[str]


def run_one(item: Declared, raw: str, adapter: str, files: list[str] | None) -> Outcome:
    spec = item.spec
    command = [os.environ.get("UV") or "uv", "run", "--quiet"]
    if spec.get("no_project", True):
        command.append("--no-project")
    command += [str(SKILLS / item.skill / "scripts" / "hook.py"), "--adapter", adapter, *spec.get("args", [])]
    if files is not None:
        command += ["--files", *files]
    limit = spec.get("timeout", {}).get("claude", TIMEOUT)
    try:
        done = subprocess.run(
            command, input=raw, capture_output=True, encoding="utf-8", errors="replace", timeout=limit, check=False
        )
    except subprocess.TimeoutExpired:
        return Outcome([], [], [f"{item.skill} 的掛鉤超過 {limit} 秒，略過"])
    except OSError as e:
        return Outcome([], [], [f"{item.skill} 的掛鉤無法執行：{e}"])
    return parse(item.skill, adapter, done.returncode, done.stdout.strip(), done.stderr.strip())


def parse(skill: str, adapter: str, code: int, out: str, err: str) -> Outcome:
    """把一個技能掛鉤的結果（各宿主格式，見 _hook_runtime）拆成阻擋、補充、提醒三類。"""
    result = Outcome([], [], [])
    if adapter == "plain":
        if code == 0:
            result.notes += [out] if out else []
        else:
            (result.blocks if code == 1 else result.warnings).append(err or out or f"{skill} 結束碼 {code}")
        return result
    data: dict = {}
    if out.startswith("{"):
        try:
            data = json.loads(out)
        except ValueError:
            data = {}
    elif out and code == 0:
        result.notes.append(out)
    extra = data.get("hookSpecificOutput") or {}
    reason = None
    if code == 2:
        reason = err or data.get("reason") or f"{skill} 的掛鉤要求阻擋"
    elif data.get("decision") in ("block", "deny", "continue"):
        reason = data.get("reason")
    elif data.get("followup_message"):
        reason = data["followup_message"]
    elif data.get("permission") == "deny":
        reason = data.get("agent_message") or data.get("user_message")
    elif extra.get("permissionDecision") == "deny":
        reason = extra.get("permissionDecisionReason")
    elif data.get("overwriteResult"):
        reason = data["overwriteResult"]
    elif code != 0:
        tail = err.splitlines()[-1] if err else "（沒有輸出）"
        result.warnings.append(f"{skill} 的掛鉤執行失敗（結束碼 {code}）：{tail}")
    if reason:
        result.blocks.append(reason)
    if extra.get("additionalContext"):
        result.notes.append(extra["additionalContext"])
    if data.get("systemMessage"):
        result.warnings.append(data["systemMessage"])
    elif data.get("user_message") and not reason:
        result.warnings.append(data["user_message"])
    return result


def emit(ctx: hr.HookContext, outcomes: list[Outcome]) -> int:
    blocks = [b for o in outcomes for b in o.blocks]
    notes = "\n".join(n for o in outcomes for n in o.notes)
    warnings = "；".join(w for o in outcomes for w in o.warnings)
    if blocks:
        message = "\n\n".join([*blocks, warnings] if warnings else blocks)
        return (hr.emit_deny if ctx.event == "pre_tool" else hr.emit_fail)(ctx, message)
    if ctx.adapter == "plain":
        if notes:
            print(notes)
        return hr.emit_env(ctx, warnings) if warnings else 0
    if notes and ctx.event == "session_start":
        if ctx.adapter == "claude":
            print(notes)
            return 0
        print(json.dumps({"hookSpecificOutput": {"additionalContext": notes}}, ensure_ascii=False))
        return 0
    if warnings and notes and ctx.adapter in ("claude", "gemini") and ctx.event == "post_tool":
        event = {"hookEventName": "PostToolUse"} if ctx.adapter == "claude" else {}
        payload = {"systemMessage": warnings, "hookSpecificOutput": {**event, "additionalContext": notes}}
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    if warnings:
        return hr.emit_env(ctx, warnings)
    return hr.emit_pass(ctx, notes or None)


def grok_input(raw: str) -> dict | None:
    """Grok Build 的輸入另帶 camelCase 欄位；其他宿主沒有。看輸入不看環境變數，免得繼承來的變數誤判。"""
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    return data if isinstance(data, dict) and "hookEventName" in data and "workspaceRoot" in data else None


def grok_has_own_wiring(event: str) -> bool:
    try:
        wiring = (SKILLS.parents[1] / ".grok" / "hooks" / f"{NAME}.json").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    return f"--host grok --event {event}" in wiring


def dispatch(args: argparse.Namespace) -> int:
    hr.utf8_stdio()
    raw = "" if args.files is not None or sys.stdin.isatty() else sys.stdin.read()
    payload = grok_input(raw)
    grok = payload is not None
    if grok and args.event == "stop" and payload.get("reason") not in (None, "end_turn"):
        return 0  # 工作階段結束時補送的 Stop：回覆沒人看，而且 1.5 秒就砍掉，建置會停在一半
    if grok and args.host == "claude" and grok_has_own_wiring(args.event):
        return 0  # Grok 也讀 .claude/settings.json；這個事件另有 Grok 的接線時只跑那一條
    sys.stdin = io.StringIO(raw)
    ctx = hr.read_context(adapter=args.adapter, event=args.event, cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)
    host = "grok" if grok else args.host or ctx.adapter  # skip 與 matcher 看實際的宿主，不看接線檔
    hooks, broken = declared()
    try:
        skip = load_skip()
    except (OSError, ValueError, AttributeError) as e:
        return hr.emit_env(ctx, f"讀不了 {CONFIG}，這次不分派：{e}")
    todo = [
        h for h in hooks if h.event == args.event and not skipped(skip, h.skill, h.event, host) and applies(h.spec, ctx, host)
    ]
    outcomes = [Outcome([], [], broken)] if broken else []
    if todo:
        with ThreadPoolExecutor(len(todo)) as pool:
            outcomes += pool.map(lambda h: run_one(h, raw, ctx.adapter, args.files), todo)
    return emit(ctx, outcomes)


# ── 安裝與遷移 ────────────────────────────────────────────────────────────


def hosts() -> list[dict]:
    catalog = json.loads((HERE / "host-hooks.json").read_text(encoding="utf-8"))
    return [*catalog["hosts"], CURSOR]


def host_files(root: Path, host: dict) -> list[Path]:
    """這個宿主可能放接線的檔案；`{skill}` 代表一個技能一個檔。"""
    pattern = host["file"].replace("{skill}", "*")
    return sorted(p for p in root.glob(pattern) if p.is_file())


def own_file(root: Path, host: dict) -> Path:
    return root / host["file"].replace("{skill}", NAME)


def custom_flags(command: str, spec_args: list[str]) -> list[str]:
    """指令裡超出現行宣告的參數。有就代表使用者改過，這條原樣保留。"""
    try:
        tokens = shlex.split(command)
    except ValueError:
        return [command]
    start = next((i for i, t in enumerate(tokens) if SKILL_HOOK.search(t)), None)
    if start is None:
        return [command]
    rest = tokens[start + 1 :]
    if "--adapter" in rest:
        at = rest.index("--adapter")
        del rest[at : at + 2]
    return [t for t in rest if t not in spec_args]


def handlers(data: dict, host: dict):
    """走訪設定檔裡的每個 handler：(事件名, 所在清單, handler)。"""
    for event, entries in (data.get("hooks") or {}).items():
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            if host["id"] == "cursor":
                yield event, entries, entry
            else:
                nested = entry.get("hooks")
                for handler in nested if isinstance(nested, list) else []:
                    if isinstance(handler, dict):
                        yield event, nested, handler


def prune(data: dict) -> None:
    """拿掉清空的群組與事件；只動我們清掉 handler 之後變空的。"""
    hooks = data.get("hooks") or {}
    for event in list(hooks):
        entries = hooks[event]
        if not isinstance(entries, list):
            continue
        entries[:] = [e for e in entries if not (isinstance(e, dict) and e.get("hooks") == [])]
        if not entries:
            del hooks[event]


def compress(missing: dict[tuple[str, str], set[str]], able: dict[str, set[str]], events: dict[str, set[str]]) -> list[str]:
    """把沒接過的 (技能, 事件, 宿主) 寫成最短的 skip 條目。`able`：每個事件有哪些在用的宿主支援。"""
    result: list[str] = []
    for skill, declared_events in sorted(events.items()):
        whole = [e for e in sorted(declared_events) if able[e] and missing[skill, e] >= able[e]]
        if len(whole) == len(declared_events):
            result.append(skill)
            continue
        for event in sorted(declared_events):
            absent = missing[skill, event]
            if event in whole:
                result.append(f"{skill}:{event}")
            else:
                result += [f"{skill}:{event}:{host}" for host in sorted(absent)]
    return result


def dispatcher_entry(host: dict, event: str, matcher: str | None) -> tuple[dict, str | None]:
    script = f'"${host["project_dir"]}"/.agents/skills/{NAME}/scripts/hook.py'
    command = f"uv run --quiet --no-project {script} --adapter {host['adapter']} --host {host['id']} --event {event}"
    if host["id"] == "cursor":
        return {"command": command}, None
    # Gemini CLI 的 timeout 單位是毫秒，其他宿主是秒
    handler = {"type": "command", "command": command, "timeout": TIMEOUT * (1000 if host["id"] == "gemini" else 1)}
    return handler, matcher if event in TOOL_EVENTS else None


def add_entry(data: dict, host: dict, event: str, handler: dict, matcher: str | None) -> None:
    if host["id"] == "cursor":
        data.setdefault("version", 1)
        data.setdefault("hooks", {}).setdefault(event, []).append(handler)
        return
    group = {"matcher": matcher, "hooks": [handler]} if matcher else {"hooks": [handler]}
    data.setdefault("hooks", {}).setdefault(event, []).append(group)


def union_matcher(items: list[Declared], host: str) -> str | None:
    names: list[str] = []
    for item in items:
        matcher = matcher_of(item.spec, host)
        if not matcher:
            return None
        names += matcher.split("|")
    return "|".join(dict.fromkeys(names))


def install(root: Path, dry_run: bool) -> int:
    if SKILLS != root / ".agents" / "skills":
        print(f"派發器要裝在專案的 .agents/skills/ 才能接線（目前在 {SKILLS}）", file=sys.stderr)
        return 2
    hooks, broken = declared()
    if broken:
        print("\n".join(broken), file=sys.stderr)
        return 2
    by_key = {(h.skill, h.event): h for h in hooks}
    catalog = hosts()

    files: dict[Path, tuple[dict, dict]] = {}  # 檔案 → (宿主, 內容)
    for host in catalog:
        for path in [*host_files(root, host), own_file(root, host)]:
            if path in files or not path.is_file():
                continue
            try:
                files[path] = (host, json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError) as e:
                print(f"{path.relative_to(root)} 讀不了，什麼都沒改：{e}", file=sys.stderr)
                return 2
    before = {path: json.dumps(data, sort_keys=True) for path, (_, data) in files.items()}

    wired: set[tuple[str, str, str]] = set()
    custom: list[tuple[str, str, str, str]] = []
    present: set[str] = set()
    for host, data in files.values():
        canonical = {native: event for event, native in host["events"].items()}
        doomed: list[tuple[list, dict]] = []
        for native, container, handler in handlers(data, host):
            command = str(handler.get("command", ""))
            found = SKILL_HOOK.search(command)
            event = canonical.get(native)
            if not found or event is None:
                continue
            skill = found.group(1)
            if skill == NAME:
                present.add(host["id"])
                doomed.append((container, handler))  # 重寫，讓事件與 matcher 跟上目前的技能
                continue
            if (skill, event) not in by_key:
                continue
            extra = custom_flags(command, by_key[skill, event].spec.get("args", []))
            if extra:
                custom.append((skill, event, host["id"], command))
                continue
            wired.add((skill, event, host["id"]))
            doomed.append((container, handler))
        for container, handler in doomed:
            if handler in container:
                container.remove(handler)
        if doomed:
            prune(data)

    migrating = {host for _, _, host in wired} | {host for _, _, host, _ in custom}
    skip = load_skip()
    if migrating:
        able = {e: {h["id"] for h in catalog if h["id"] in migrating and e in h["events"]} for e in EVENTS}
        missing = {(s, e): {h for h in able[e] if (s, e, h) not in wired} for s, e in by_key}
        events: dict[str, set[str]] = {}
        for skill, event in by_key:
            events.setdefault(skill, set()).add(event)
        skip = list(dict.fromkeys([*skip, *compress(missing, able, events)]))
    targets = migrating | present or {h["id"] for h in catalog if h is not CURSOR}

    for host in catalog:
        if host["id"] not in targets:
            continue
        path = own_file(root, host)
        if path not in files:
            files[path] = (host, {})
        data = files[path][1]
        for event, native in host["events"].items():
            enabled = [h for h in hooks if h.event == event and not skipped(skip, h.skill, event, host["id"])]
            if enabled:
                handler, matcher = dispatcher_entry(host, event, union_matcher(enabled, host["id"]))
                add_entry(data, host, native, handler, matcher)

    changes: list[tuple[Path, str | None]] = []
    for path, (host, data) in files.items():
        if json.dumps(data, sort_keys=True) == before.get(path):
            continue
        if "{skill}" in host["file"] and not data.get("hooks") and set(data) <= {"hooks"}:
            if path in before:
                changes.append((path, None))
            continue
        if path in before or data:
            changes.append((path, json.dumps(data, ensure_ascii=False, indent=2) + "\n"))
    if skip != load_skip():
        changes.append((config_path(), json.dumps({"skip": skip}, ensure_ascii=False, indent=2) + "\n"))

    for path, text in changes:
        print(f"{'刪除' if text is None else '寫入'} {path.relative_to(root).as_posix()}")
        if dry_run:
            continue
        if text is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    if skip:
        print(f"停用（維持原本沒接的行為）：{', '.join(skip)}")
    for skill, event, host, command in custom:
        print(f"保留自訂指令（{host} {skill} {event}）：{command}")
    if not changes:
        print("已是最新")
    return 0


def status() -> int:
    hooks, broken = declared()
    skip = load_skip()
    root = SKILLS.parent.parent
    for item in hooks:
        off = [h["id"] for h in hosts() if skipped(skip, item.skill, item.event, h["id"])]
        state = "啟用" if not off else "停用" if len(off) == len(hosts()) else f"停用於 {', '.join(off)}"
        print(f"{item.skill}\t{item.event}\t{' '.join(patterns(item.spec)) or '*'}\t{state}")
    for host in hosts():
        path = own_file(root, host)
        if not path.is_file() or NAME not in path.read_text(encoding="utf-8"):
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        have = {native for native, _, h in handlers(data, host) if NAME in str(h.get("command", ""))}
        need = {
            host["events"][h.event]
            for h in hooks
            if h.event in host["events"] and not skipped(skip, h.skill, h.event, host["id"])
        }
        if need - have:
            print(f"{host['id']} 還沒接 {', '.join(sorted(need - have))}：再跑一次 --install")
    for line in broken:
        print(line, file=sys.stderr)
    return 1 if broken else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="把一條宿主掛鉤分派給各技能的 hook.py")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--install", action="store_true", help="接上派發器並遷移逐技能接線（先取得使用者同意）")
    mode.add_argument("--status", action="store_true", help="列出技能掛鉤與接線缺口")
    ap.add_argument("--dry-run", action="store_true", help="--install 只列出會改哪些檔案")
    ap.add_argument("--root", type=Path, help="--install 的專案根；省略時是本技能所在的專案")
    ap.add_argument("--event", choices=EVENTS, default="post_tool", help="宿主事件（預設 post_tool）")
    ap.add_argument("--host", help="宿主代號，用於 skip；省略時同 adapter")
    hr.add_host_args(ap)
    args = ap.parse_args(argv)
    if args.install:
        hr.utf8_stdio()
        return install((args.root or SKILLS.parent.parent).expanduser().absolute(), args.dry_run)
    if args.status:
        hr.utf8_stdio()
        return status()
    return dispatch(args)


if __name__ == "__main__":
    raise SystemExit(main())
