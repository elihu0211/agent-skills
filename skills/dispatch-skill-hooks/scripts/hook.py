#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""一個事件一條宿主掛鉤：讀同一個技能目錄下各技能的 host-hook.json，分派給它們的 scripts/hook.py。

分派（宿主呼叫）：stdin 原樣交給每個適用的技能掛鉤、平行執行，再把結果併成一份宿主看得懂的回應。
任一個要求阻擋就阻擋，訊息全部串起來。

    hook.py --adapter claude --host claude --event post_tool
    hook.py --adapter plain --files a.qmd b.yml          # pre-commit 與命令列

管理：
    hook.py --install [--dry-run] [--host 代號] [--user]   接上派發器；已有的逐技能接線改成派發器，行為照舊
    hook.py --status                                       列出技能掛鉤、是否啟用、哪些事件還沒接

技能的宣告（host-hook.json）與宿主無關：

    {"hooks": [{"event": "post_tool", "tool": "edit", "files": ["*.yml"], "args": ["--strict"], "timeout_seconds": 300}]}

- event：pre_tool、post_tool、stop、session_start、session_end，一個事件一筆
- tool：edit（編輯檔案）或 shell（執行指令）；工具事件必填，其他事件不寫
- files：檔名樣式，都不符合就不啟動；只給 edit 用，省略就是全部檔案
- args：交給 hook.py 的參數
- timeout_seconds：這個掛鉤的時限，省略時是上限 600
- retired_args：以前的預設參數；接線帶著它們不算使用者自訂，照常遷移
- user_args：裝在使用者層（所有專案）時改用的參數；沒寫就不在使用者層執行
- 最上層 opt_in: true：預設不執行，專案列進 enable 才啟用

宿主的設定檔、事件名、工具名與逾時單位在 _hook_runtime.toml。
專案的開關是 `.agents/dispatch-hooks.json`：`skip` 停用（`技能`、`技能:事件` 或 `技能:事件:宿主`），`enable` 啟用 opt_in 的技能。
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
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import _hook_runtime as hr

NAME = "dispatch-skill-hooks"
SKILLS = Path(__file__).absolute().parents[2]  # 不 resolve：逐技能軟連結時要留在專案裡
ROOT = SKILLS.parents[1]
CONFIG = SKILLS.parent / "dispatch-hooks.json"
#: 事件 → 能不能寫 tool
EVENTS = {"pre_tool": True, "post_tool": True, "stop": False, "session_start": False, "session_end": False}
TOOLS = ("edit", "shell")
TIMEOUT = 600  # 秒；寫進宿主設定的上限
MARGIN = 10  # 秒；單一技能逾時要早於宿主，才來得及把其他結果交回去
SKILL_HOOK = re.compile(r"(?:^|[/\s\"'])skills/([A-Za-z0-9_-]+)/scripts/hook\.py")


@dataclass(frozen=True)
class Hook:
    skill: str
    event: str
    tool: str | None = None
    files: tuple[str, ...] = ()
    args: tuple[str, ...] = ()
    timeout: int = TIMEOUT
    opt_in: bool = False
    retired_args: tuple[str, ...] = ()

    def applies(self, ctx: hr.HookContext) -> bool:
        if self.tool and ctx.tool_name and not any(ctx.tool_name in h["tools"][self.tool] for h in hr.hosts().values()):
            return False
        return not self.files or any(fnmatch.fnmatch(f.name, g) for f in ctx.files for g in self.files)


def user_layer() -> bool:
    return ROOT == Path.home()


def parse_manifest(skill: str, data: object, *, user: bool = False) -> list[Hook]:
    """把一份 host-hook.json 轉成 Hook；格式不對就拋 ValueError。`user`：只取能裝在使用者層的，參數改用 user_args。"""

    def strings(spec: dict, key: str) -> tuple[str, ...]:
        value = spec.get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ValueError(f"{key} 須為字串清單")
        return tuple(value)

    if not isinstance(data, dict) or not isinstance(data.get("hooks"), list) or not data["hooks"]:
        raise ValueError("最上層須是物件，hooks 是非空清單")
    if unknown := data.keys() - {"hooks", "opt_in"}:
        raise ValueError(f"最上層有不認得的鍵 {', '.join(sorted(unknown))}")
    if not isinstance(data.get("opt_in", False), bool):
        raise ValueError("opt_in 須為 true 或 false")
    found: list[Hook] = []
    seen: set[str] = set()
    for spec in data["hooks"]:
        if not isinstance(spec, dict) or spec.get("event") not in EVENTS:
            raise ValueError(f"event 須為 {'、'.join(EVENTS)} 之一")
        event, tool, limit = spec["event"], spec.get("tool"), spec.get("timeout_seconds", TIMEOUT)
        if unknown := spec.keys() - {"event", "tool", "files", "args", "timeout_seconds", "user_args", "retired_args"}:
            raise ValueError(f"{event} 有不認得的鍵 {', '.join(sorted(unknown))}")
        if event in seen:
            raise ValueError(f"{event} 重複")
        if (tool in TOOLS) if not EVENTS[event] else (tool not in TOOLS):
            raise ValueError(f"{event} 的 tool 須為 {' 或 '.join(TOOLS)}" if EVENTS[event] else f"{event} 不能寫 tool")
        if "files" in spec and tool != "edit":
            raise ValueError(f"{event} 不能寫 files：只有 tool 是 edit 時有檔案")
        if type(limit) is not int or not 0 < limit <= TIMEOUT:
            raise ValueError(f"{event} 的 timeout_seconds 須為 1 到 {TIMEOUT} 的整數")
        seen.add(event)
        args, user_args, retired = (strings(spec, key) for key in ("args", "user_args", "retired_args"))
        if user and "user_args" not in spec:
            continue
        opt_in = data.get("opt_in", False)
        found.append(Hook(skill, event, tool, strings(spec, "files"), user_args if user else args, limit, opt_in, retired))
    return found


def declared() -> tuple[list[Hook], list[str]]:
    """技能目錄裡宣告的掛鉤。宣告壞掉的技能略過並回報，不拖累其他技能。"""
    found: list[Hook] = []
    broken: list[str] = []
    for manifest in sorted(SKILLS.glob("*/host-hook.json")):
        skill = manifest.parent.name
        try:
            hooks = parse_manifest(skill, json.loads(manifest.read_text(encoding="utf-8")), user=user_layer())
            if not (manifest.parent / "scripts" / "hook.py").is_file():
                raise ValueError("沒有 scripts/hook.py")
            found += hooks
        except (OSError, ValueError) as e:
            broken.append(f"{skill}/host-hook.json 用不了：{e}。更新這個技能（npx skills update {skill}）")
    return found, broken


@dataclass
class Switches:
    """`.agents/dispatch-hooks.json`：哪些掛鉤停用、哪些 opt_in 的技能啟用。"""

    skip: list[str] = field(default_factory=list)
    enable: list[str] = field(default_factory=list)
    unknown: dict = field(default_factory=dict)  # 不認得的鍵不影響分派，改寫時原樣留著

    @classmethod
    def load(cls) -> Switches:
        if not CONFIG.is_file():
            return cls()
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("最上層須是物件")
        lists = {key: data.pop(key) for key in ("skip", "enable") if key in data}
        for key, value in lists.items():
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError(f"{key} 須為字串清單")
        return cls(**lists, unknown=data)

    def dump(self) -> str:
        lists = {key: value for key, value in (("skip", self.skip), ("enable", self.enable)) if value}
        return json.dumps({**self.unknown, **lists}, ensure_ascii=False, indent=2) + "\n"

    def remind(self) -> None:
        if self.unknown:
            print(f"{CONFIG.name} 有不認得的鍵，沒有作用：{', '.join(self.unknown)}（可用 skip、enable）", file=sys.stderr)

    def on(self, hook: Hook, *hosts: str) -> bool:
        if hook.opt_in and hook.skill not in self.enable:
            return False
        event = f"{hook.skill}:{hook.event}"
        return not any(key in self.skip for key in (hook.skill, event, *(f"{event}:{h}" for h in hosts)))


# ── 分派 ──────────────────────────────────────────────────────────────────


def wired(root: Path, host: str, event: str) -> bool:
    """`root` 裡這個宿主自己的設定檔有沒有接這個事件的派發器。"""
    try:
        return f"--host {host} --event {event}" in own_file(root, hr.hosts()[host]).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False


def project_covers(project: Path, skill: str, host: str, event: str) -> bool:
    """使用者層用：專案自己的派發器已經負責這個技能，就不再跑一次。"""
    sources = (host, *hr.hosts()[host].get("reads", []))
    return (project / ".agents" / "skills" / skill / "host-hook.json").is_file() and any(
        wired(project, source, event) for source in sources
    )


def run_one(hook: Hook, raw: str, adapter: str, files: list[str] | None) -> tuple[str, str]:
    """執行一個技能掛鉤，回傳（pass｜block｜warn, 訊息）。"""
    script = SKILLS / hook.skill / "scripts" / "hook.py"
    command = [os.environ.get("UV") or "uv", "run", "--quiet", "--no-project", str(script), "--adapter", adapter, *hook.args]
    if files is not None:
        command += ["--files", *files]
    limit = min(hook.timeout, TIMEOUT - MARGIN)
    try:
        done = subprocess.run(
            command, input=raw, capture_output=True, encoding="utf-8", errors="replace", timeout=limit, check=False,
            env={**os.environ, hr.REPORT_ENV: "1"},
        )
    except subprocess.TimeoutExpired:
        return "warn", f"{hook.skill} 的掛鉤超過 {limit} 秒，略過"
    except OSError as e:
        return "warn", f"{hook.skill} 的掛鉤無法執行：{e}"
    if report := hr.read_report(done.stdout):
        return report
    tail = (done.stderr.strip() or "沒有回報結果").splitlines()[-1]
    return "warn", f"{hook.skill} 的掛鉤執行失敗（結束碼 {done.returncode}）：{tail}"


def dispatch(args: argparse.Namespace) -> int:
    hr.utf8_stdio()
    raw = "" if args.files is not None or sys.stdin.isatty() else sys.stdin.read()
    sys.stdin = io.StringIO(raw)
    ctx = hr.read_context(adapter=args.adapter, event=args.event, cli_files=args.files)
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)
    wiring = args.host or ctx.host or ctx.adapter  # 這條接線寫在誰的設定檔
    host = ctx.host or wiring  # 實際執行的宿主：有些宿主也讀別人的設定檔
    if ctx.interrupted or (host != wiring and wired(ROOT, host, args.event)):
        return hr.emit_pass(ctx)  # 不是一輪正常結束，或這個宿主另有自己的接線，由那一條負責
    hooks, broken = declared()
    try:
        switches = Switches.load()
    except (OSError, ValueError) as e:
        return hr.emit_env(ctx, f"讀不了 {CONFIG.name}，這次不分派：{e}")
    todo = [h for h in hooks if h.event == args.event and switches.on(h, host, wiring) and h.applies(ctx)]
    if user_layer() and host in hr.hosts():
        todo = [h for h in todo if not project_covers(ctx.project_root, h.skill, host, h.event)]
    results = [("warn", line) for line in broken]
    if todo:
        with ThreadPoolExecutor(len(todo)) as pool:
            results += pool.map(lambda h: run_one(h, raw, ctx.adapter, args.files), todo)
    blocks, warnings, notes = ([m for kind, m in results if kind == want and m] for want in ("block", "warn", "pass"))
    if blocks:
        emit = hr.emit_deny if ctx.event == "pre_tool" else hr.emit_fail
        return emit(ctx, "\n\n".join([*blocks, *warnings]))
    note = "\n".join(notes) or None
    return hr.emit_env(ctx, "；".join(warnings), note) if warnings else hr.emit_pass(ctx, note)


# ── 安裝與遷移 ────────────────────────────────────────────────────────────


def own_file(root: Path, host: dict) -> Path:
    return root / host["file"].replace("{skill}", NAME)


def sections(data: dict, host: dict) -> list[dict]:
    """設定檔裡放「事件 → 清單」的物件；以掛鉤名稱當鍵的宿主可能有好幾個。"""
    if host["section"] == "{skill}":
        return [s for s in data.values() if isinstance(s, dict) and s.get("enabled", True)]
    section = data.get(host["section"])
    return [section] if isinstance(section, dict) else []


def handlers(data: dict, host: dict) -> Iterator[tuple[str, list, dict]]:
    """走訪設定檔裡的每個 handler：(宿主事件名, 所在清單, handler)。"""
    for section in sections(data, host):
        for event, entries in section.items():
            for entry in entries if isinstance(entries, list) else []:
                nested = entry.get("hooks") if isinstance(entry, dict) else None
                if isinstance(nested, list):
                    yield from ((event, nested, h) for h in nested if isinstance(h, dict))
                elif isinstance(entry, dict):
                    yield event, entries, entry


def prune(data: dict, host: dict) -> None:
    """拿掉清空的群組、事件與掛鉤名稱。"""
    for section in sections(data, host):
        for event, entries in list(section.items()):
            if isinstance(entries, list):
                entries[:] = [e for e in entries if not (isinstance(e, dict) and e.get("hooks") == [])]
                if not entries:
                    del section[event]
    if host["section"] == "{skill}":
        for name in [n for n, s in data.items() if s == {}]:
            del data[name]


def customised(command: str, hook: Hook) -> bool:
    """指令帶了宣告沒有、以前也不是預設的參數，代表使用者改過，這條原樣保留。"""
    try:
        tokens = shlex.split(command)
    except ValueError:
        return True
    rest = tokens[next((i for i, t in enumerate(tokens) if SKILL_HOOK.search(t)), len(tokens)) + 1 :]
    if "--adapter" in rest:
        at = rest.index("--adapter")
        del rest[at : at + 2]
    return any(t not in (*hook.args, *hook.retired_args) for t in rest)


def add_dispatcher(data: dict, name: str, event: str, tools: list[str]) -> None:
    """把派發器接到 `name` 宿主的 `event`；`tools` 是啟用的技能用到的工具種類。"""
    host = hr.hosts()[name]
    where = '"$HOME"/.agents/skills' if user_layer() else host.get("skills") or f'"${host.get("project_dir")}"/.agents/skills'
    script = f"{where}/{NAME}/scripts/hook.py"
    handler = {
        "type": "command",
        "command": f"uv run --quiet --no-project {script} --adapter {host['adapter']} --host {name} --event {event}",
        "timeout": TIMEOUT * (1000 if host.get("timeout_unit") == "ms" else 1),
    }
    for key, value in host.get("root", {}).items():
        data.setdefault(key, value)
    entries = data.setdefault(host["section"].replace("{skill}", NAME), {}).setdefault(host["events"][event], [])
    if event in host.get("flat", []):
        entries.append(handler)
        return
    names = host.get("matcher", host["tools"])
    matcher = {"matcher": "|".join(n for t in tools for n in names[t])} if tools else {}
    entries.append({**matcher, "hooks": [handler]})


def absent(hooks: list[Hook], runs: set[tuple[str, str, str]], hosts: set[str]) -> list[str]:
    """`runs` 以外的（技能, 事件, 宿主），寫成最短的 skip 條目。"""
    result: list[str] = []
    for skill in sorted({h.skill for h in hooks}):
        entries: list[str] = []
        whole = True
        for event in sorted(h.event for h in hooks if h.skill == skill):
            able = {h for h in hosts if event in hr.hosts()[h]["events"]}
            missing = {h for h in able if (skill, event, h) not in runs}
            if able and missing == able:
                entries.append(f"{skill}:{event}")
            else:
                whole = False
                entries += [f"{skill}:{event}:{h}" for h in sorted(missing)]
        result += [skill] if whole else entries
    return result


def install(args: argparse.Namespace) -> int:
    layer = "使用者層" if user_layer() else "專案層"
    if SKILLS.parts[-2:] != (".agents", "skills") or user_layer() != args.user:
        print(
            f"這份派發器在 {SKILLS}（{layer}）。專案層要裝在專案的 .agents/skills/；使用者層裝在 ~/.agents/skills/ 並加 --user",
            file=sys.stderr,
        )
        return 2
    hooks, broken = declared()
    if broken:
        print("\n".join(broken), file=sys.stderr)
        return 2
    by_key = {(h.skill, h.event): h for h in hooks}
    hosts = {name: h for name, h in hr.hosts().items() if h.get("user") or not args.user}
    if args.host and args.host not in hosts:
        print(f"{args.host} 不支援使用者層", file=sys.stderr)
        return 2

    files: dict[Path, tuple[str, dict]] = {}  # 檔案 → (宿主, 內容)
    for name, host in hosts.items():
        for path in sorted(p for p in ROOT.glob(host["file"].replace("{skill}", "*")) if p.is_file()):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("最上層須是物件")
            except (OSError, ValueError) as e:
                print(f"{path.relative_to(ROOT)} 讀不了，什麼都沒改：{e}", file=sys.stderr)
                return 2
            files[path] = (name, data)
    before = {path: json.dumps(data, sort_keys=True) for path, (_, data) in files.items()}

    direct: set[tuple[str, str, str]] = set()  # 逐技能接線：這次換成派發器
    kept: list[tuple[str, str, str, str]] = []
    present: set[str] = set()
    for name, data in files.values():
        canonical = {native: event for event, native in hosts[name]["events"].items()}
        doomed: list[tuple[list, dict]] = []
        for native, container, handler in handlers(data, hosts[name]):
            command = str(handler.get("command", ""))
            found = SKILL_HOOK.search(command)
            event = canonical.get(native)
            if not found or event is None:
                continue
            skill = found.group(1)
            if skill == NAME:
                present.add(name)
                doomed.append((container, handler))  # 重寫，讓事件與 matcher 跟上目前的技能
            elif hook := by_key.get((skill, event)):
                if customised(command, hook):
                    kept.append((skill, event, name, command))
                else:
                    direct.add((skill, event, name))
                    doomed.append((container, handler))
        for container, handler in doomed:
            container[:] = [h for h in container if h is not handler]
        if doomed:
            prune(data, hosts[name])

    switches = Switches.load()
    switches.remind()
    unchanged = switches.dump()
    migrating = {name for *_, name in direct} | {name for _, _, name, _ in kept}
    if migrating:
        # 遷移前就會執行的：逐技能接線、已接派發器的宿主上啟用的，以及讀這些設定檔的宿主；其餘寫進 skip，行為才照舊
        runs = direct | {(h.skill, h.event, n) for h in hooks for n in present if switches.on(h, n)}
        runs |= {(s, e, n) for n in hosts for s, e, r in runs if r in hosts[n].get("reads", [])}
        opted = {s for s, e, _ in direct if by_key[s, e].opt_in}
        switches.enable += sorted(opted - set(switches.enable))
        candidates = [h for h in hooks if not h.opt_in or h.skill in {s for s, *_ in runs}]
        runs |= {(h.skill, h.event, n) for h in candidates for n in hosts if not switches.on(h, n)}  # 已經停用，不必再寫
        switches.skip += absent(candidates, runs, migrating | present)
    # 讀別的宿主設定檔的那幾個不主動新建：接了 claude 就會執行
    targets = migrating | present | ({args.host} if args.host else set())
    targets = targets or {name for name, host in hosts.items() if not host.get("reads")}

    for name in (n for n in hosts if n in targets):
        data = files.setdefault(own_file(ROOT, hosts[name]), (name, {}))[1]
        if hosts[name]["section"] == "{skill}" and not data.get(NAME, {}).get("enabled", True):
            print(f"{name} 的 {NAME} 設了 enabled: false，沒有改")
            continue
        for event in hosts[name]["events"]:
            if enabled := [h for h in hooks if h.event == event and switches.on(h, name)]:
                add_dispatcher(data, name, event, [t for t in TOOLS if any(h.tool == t for h in enabled)])

    changes: list[tuple[Path, str | None]] = []
    for path, (name, data) in files.items():
        if json.dumps(data, sort_keys=True) == before.get(path):
            continue
        if "{skill}" in hosts[name]["file"] and data in ({}, {"hooks": {}}):
            changes += [(path, None)] if path in before else []
        elif path in before or data:
            changes.append((path, json.dumps(data, ensure_ascii=False, indent=2) + "\n"))
    if switches.dump() != unchanged:
        changes.append((CONFIG, switches.dump()))

    for path, text in changes:
        print(f"{'刪除' if text is None else '寫入'} {path.relative_to(ROOT).as_posix()}")
        if args.dry_run:
            continue
        if text is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    if switches.skip:
        print(f"停用：{', '.join(switches.skip)}")
    for skill, event, name, command in kept:
        print(f"保留自訂指令（{name} {skill} {event}）：{command}")
    if not changes:
        print("已是最新")
    return 0


def status() -> int:
    hooks, broken = declared()
    switches = Switches.load()
    switches.remind()
    for hook in hooks:
        off = [name for name in hr.hosts() if not switches.on(hook, name)]
        state = "啟用" if not off else "停用" if len(off) == len(hr.hosts()) else f"停用於 {', '.join(off)}"
        print(f"{hook.skill}\t{hook.event}\t{' '.join(hook.files) or '*'}\t{state}")
    for name, host in hr.hosts().items():
        have = {event for event in host["events"] if wired(ROOT, name, event)}
        need = {h.event for h in hooks if h.event in host["events"] and switches.on(h, name)}
        if have and need - have:
            print(f"{name} 還沒接 {', '.join(sorted(need - have))}：再跑一次 --install")
    for line in broken:
        print(line, file=sys.stderr)
    return 1 if broken else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="把一條宿主掛鉤分派給各技能的 hook.py")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--install", action="store_true", help="接上派發器並遷移逐技能接線（先取得使用者同意）")
    mode.add_argument("--status", action="store_true", help="列出技能掛鉤與接線缺口")
    ap.add_argument("--dry-run", action="store_true", help="--install 只列出會改哪些檔案")
    ap.add_argument("--user", action="store_true", help="--install 接在使用者層（所有專案），只跑宣告了 user_args 的掛鉤")
    ap.add_argument("--event", choices=EVENTS, default="post_tool", help="宿主事件（預設 post_tool）")
    ap.add_argument("--host", choices=hr.hosts(), help="這條接線屬於哪個宿主；--install 時另外新接這一個")
    hr.add_host_args(ap)
    args = ap.parse_args(argv)
    if not args.install and not args.status:
        return dispatch(args)
    hr.utf8_stdio()
    try:
        return install(args) if args.install else status()
    except (OSError, ValueError) as e:
        print(f"{CONFIG.name}：{e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
