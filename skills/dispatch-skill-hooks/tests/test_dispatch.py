"""派發器：分派、合併各宿主結果、遷移逐技能接線。用假技能（同樣經 _hook_runtime 輸出）實跑。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
NAME = "dispatch-skill-hooks"
MATCHER = "Edit|Write"
STUB = """\
import argparse, sys
from pathlib import Path
import _hook_runtime as hr

ap = argparse.ArgumentParser()
ap.add_argument("--stop", action="store_true")
ap.add_argument("--strict", action="store_true")
hr.add_host_args(ap)
args = ap.parse_args()
ctx = hr.read_context(adapter=args.adapter, event="stop" if args.stop else "post_tool", cli_files=args.files)
here = Path(__file__).resolve().parents[1]
with (here / "ran.log").open("a", encoding="utf-8") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
if args.stop or any("bad" in f.name for f in ctx.files):
    raise SystemExit(hr.emit_fail(ctx, here.name + " 不合格"))
raise SystemExit(hr.emit_pass(ctx, here.name + " 通過"))
"""


def declare(skill: Path, hooks: list[dict], **top) -> None:
    (skill / "host-hook.json").write_text(json.dumps({**top, "hooks": hooks}), encoding="utf-8")


def add_skill(root: Path, name: str, files: list[str], **top) -> Path:
    scripts = root / ".agents" / "skills" / name / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "hook.py").write_text(STUB, encoding="utf-8")
    for part in ("_hook_runtime.py", "_hook_runtime.toml"):
        shutil.copy(SCRIPTS / part, scripts)
    declare(scripts.parent, [{"event": "post_tool", "tool": "edit", "files": files}, {"event": "stop", "args": ["--stop"]}], **top)
    return scripts.parent


@pytest.fixture
def project(tmp_path: Path) -> Path:
    shutil.copytree(SCRIPTS, tmp_path / ".agents" / "skills" / NAME / "scripts")
    add_skill(tmp_path, "alpha", ["*.yml"])
    add_skill(tmp_path, "beta", ["*.yml", "*.md"])
    return tmp_path


def switches(root: Path, **lists) -> None:
    (root / ".agents" / "dispatch-hooks.json").write_text(json.dumps(lists), encoding="utf-8")


def load_switches(root: Path) -> dict:
    return json.loads((root / ".agents" / "dispatch-hooks.json").read_text(encoding="utf-8"))


UV_DIRS = {
    key: subprocess.run(["uv", sub, "dir"], capture_output=True, text=True, check=True).stdout.strip()
    for key, sub in (("UV_CACHE_DIR", "cache"), ("UV_PYTHON_INSTALL_DIR", "python"))
}


def call(root: Path, *args: str, payload: dict | None = None, **extra) -> subprocess.CompletedProcess[str]:
    """跑 `root` 裡的派發器；家目錄換成暫存目錄，測試不碰使用者的設定。"""
    env = {k: v for k, v in os.environ.items() if not k.endswith("_PROJECT_DIR") and k not in ("GEMINI_CLI", "CURSOR_VERSION")}
    env |= {"HOME": str(root / "home"), **UV_DIRS, **extra}
    return subprocess.run(
        [sys.executable, str(root / ".agents" / "skills" / NAME / "scripts" / "hook.py"), *args],
        input=json.dumps(payload) if payload is not None else "",
        cwd=root, env=env, capture_output=True, encoding="utf-8", check=False, timeout=120,
    )


def edit(root: Path, name: str, tool: str = "Write") -> dict:
    return {"tool_name": tool, "tool_input": {"file_path": str(root / name)}, "cwd": str(root)}


def ran(root: Path, skill: str) -> list[str]:
    log = root / ".agents" / "skills" / skill / "ran.log"
    return log.read_text(encoding="utf-8").splitlines() if log.is_file() else []


def test_unrelated_file_starts_no_skill_hook(project):
    done = call(project, "--adapter", "claude", payload=edit(project, "a.py"))
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert not ran(project, "alpha") and not ran(project, "beta")


def test_only_matching_skills_run_and_notes_are_merged(project):
    done = call(project, "--adapter", "claude", payload=edit(project, "a.yml"))
    note = json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"]
    assert done.returncode == 0 and "alpha 通過" in note and "beta 通過" in note
    call(project, "--adapter", "claude", payload=edit(project, "a.md"))
    assert (len(ran(project, "alpha")), len(ran(project, "beta"))) == (1, 2)


def test_other_tools_are_ignored(project):
    call(project, "--adapter", "claude", payload=edit(project, "a.yml", tool="Read"))
    assert not ran(project, "alpha")


def test_every_block_reaches_the_agent(project):
    done = call(project, "--adapter", "claude", payload=edit(project, "bad.yml"))
    assert done.returncode == 2 and "alpha 不合格" in done.stderr and "beta 不合格" in done.stderr


def test_gemini_block_uses_its_own_protocol(project):
    done = call(project, "--adapter", "gemini", payload=edit(project, "bad.md", tool="write_file"))
    answer = json.loads(done.stdout)
    assert done.returncode == 0 and answer["decision"] == "deny" and "beta 不合格" in answer["reason"]


def test_stop_blocks_once(project):
    first = call(project, "--adapter", "claude", "--event", "stop", payload={"cwd": str(project)})
    assert first.returncode == 2 and "alpha 不合格" in first.stderr
    again = call(project, "--adapter", "claude", "--event", "stop", payload={"cwd": str(project), "stop_hook_active": True})
    assert again.returncode == 0 and "alpha 不合格" in json.loads(again.stdout)["systemMessage"]


def test_skip_list_by_event_and_host(project):
    switches(project, skip=["beta:stop", "alpha:post_tool:grok"])
    call(project, "--adapter", "claude", "--event", "stop", payload={"cwd": str(project)})
    assert ran(project, "alpha") and not ran(project, "beta")
    call(project, "--adapter", "claude", "--host", "grok", payload=edit(project, "a.yml"))
    assert len(ran(project, "alpha")) == 1 and len(ran(project, "beta")) == 1


def test_opt_in_skill_runs_only_when_enabled(project):
    add_skill(project, "gamma", ["*.yml"], opt_in=True)
    call(project, "--adapter", "claude", payload=edit(project, "a.yml"))
    assert ran(project, "alpha") and not ran(project, "gamma")
    switches(project, enable=["gamma"])
    call(project, "--adapter", "claude", payload=edit(project, "a.yml"))
    assert ran(project, "gamma")


def test_unknown_switch_keys_change_nothing_and_survive_a_rewrite(project):
    switches(project, _comment="為什麼停用 beta", skip=["beta"])
    call(project, "--adapter", "claude", payload=edit(project, "a.yml"))
    assert ran(project, "alpha") and not ran(project, "beta")
    assert "_comment" in call(project, "--status").stderr
    keep_custom_command(project)
    assert call(project, "--install").returncode == 0
    assert load_switches(project) == {"_comment": "為什麼停用 beta", "skip": ["beta", "alpha"]}


def test_malformed_switches_stop_dispatching(project):
    switches(project, skip="beta")
    done = call(project, "--adapter", "claude", payload=edit(project, "bad.yml"))
    assert done.returncode == 0 and "skip 須為字串清單" in json.loads(done.stdout)["systemMessage"]
    assert call(project, "--install").returncode == 2


def test_crashing_hook_warns_without_blocking(project):
    (project / ".agents/skills/alpha/scripts/hook.py").write_text("raise SystemExit('壞掉了')", encoding="utf-8")
    done = call(project, "--adapter", "claude", payload=edit(project, "a.yml"))
    answer = json.loads(done.stdout)
    assert done.returncode == 0 and "alpha" in answer["systemMessage"] and "壞掉了" in answer["systemMessage"]
    assert "beta 通過" in answer["hookSpecificOutput"]["additionalContext"]


def test_hook_over_its_own_timeout_is_reported(project):
    alpha = project / ".agents/skills/alpha"
    (alpha / "scripts/hook.py").write_text("import time; time.sleep(30)", encoding="utf-8")
    declare(alpha, [{"event": "post_tool", "tool": "edit", "timeout_seconds": 1}])
    done = call(project, "--adapter", "claude", payload=edit(project, "a.yml"))
    assert done.returncode == 0 and "alpha 的掛鉤超過 1 秒" in done.stdout


@pytest.mark.parametrize(
    ("spec", "why"),
    [
        ({"event": "post_tool", "matcher": "Edit"}, "matcher"),
        ({"event": "post_tool"}, "tool"),
        ({"event": "stop", "tool": "edit"}, "tool"),
        ({"event": "pre_tool", "tool": "shell", "files": ["*.sh"]}, "files"),
        ({"event": "post_tool", "tool": "edit", "timeout": {"claude": 300}}, "timeout"),
        ({"event": "post_tool", "tool": "edit", "timeout_seconds": 601}, "timeout_seconds"),
        ({"event": "post_tool", "tool": "edit", "files": "*.yml"}, "files"),
        ({"event": "after_edit"}, "event"),
    ],
)
def test_bad_declaration_is_named_and_the_rest_still_run(project, spec, why):
    declare(project / ".agents/skills/alpha", [spec])
    done = call(project, "--adapter", "claude", payload=edit(project, "a.yml"))
    warning = json.loads(done.stdout)["systemMessage"]
    assert "alpha/host-hook.json" in warning and why in warning and ran(project, "beta")
    assert call(project, "--status").returncode == 1
    assert call(project, "--install").returncode == 2 and not (project / ".claude").exists()


def test_plain_mode_checks_given_files(project):
    done = call(project, "--adapter", "plain", "--files", str(project / "bad.md"))
    assert done.returncode == 1 and "beta 不合格" in done.stderr


def grok_edit(root: Path, name: str, tool: str = "search_replace") -> dict:
    """Grok Build 的輸入：camelCase 欄位外加 Claude 拼法的別名，工具名是它自己的。"""
    payload = edit(root, name, tool=tool)
    return {
        **payload,
        "hookEventName": "post_tool_use",
        "hook_event_name": "PostToolUse",
        "workspaceRoot": str(root),
        "toolName": tool,
        "toolInput": payload["tool_input"],
    }


@pytest.mark.parametrize("tool", ["search_replace", "write"])
def test_grok_tool_names_count_as_edits(project, tool):
    done = call(project, "--adapter", "claude", "--host", "grok", payload=grok_edit(project, "bad.yml", tool))
    assert done.returncode == 2 and "alpha 不合格" in done.stderr
    call(project, "--adapter", "claude", "--host", "grok", payload=grok_edit(project, "a.yml", "read_file"))
    assert len(ran(project, "alpha")) == 1


def test_claude_wiring_stands_down_when_grok_has_its_own(project):
    wiring = project / ".grok" / "hooks" / f"{NAME}.json"
    wiring.parent.mkdir(parents=True)
    wiring.write_text('{"command": "hook.py --adapter claude --host grok --event post_tool"}', encoding="utf-8")
    claude = ("--adapter", "claude", "--host", "claude")
    done = call(project, *claude, "--event", "post_tool", payload=grok_edit(project, "a.yml"))
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "") and not ran(project, "alpha")
    call(project, "--adapter", "claude", "--host", "grok", "--event", "post_tool", payload=grok_edit(project, "a.yml"))
    assert len(ran(project, "alpha")) == 1
    # Claude Code 自己的輸入照跑；Grok 那邊沒接的事件也由這一條跑
    call(project, *claude, "--event", "post_tool", payload=edit(project, "a.yml"))
    assert len(ran(project, "alpha")) == 2
    stop = {**grok_edit(project, "a.yml"), "hookEventName": "stop"}
    assert call(project, *claude, "--event", "stop", payload=stop).returncode == 2


@pytest.mark.parametrize(("reason", "runs"), [("end_turn", 1), ("shutdown", 0), ("channel_closed", 0)])
def test_grok_session_end_stop_runs_nothing(project, reason, runs):
    stop = {"cwd": str(project), "hookEventName": "stop", "hook_event_name": "Stop", "workspaceRoot": str(project), "reason": reason}
    done = call(project, "--adapter", "claude", "--host", "claude", "--event", "stop", payload=stop)
    assert len(ran(project, "alpha")) == runs
    if not runs:
        assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


def test_grok_skip_applies_to_the_claude_wiring(project):
    switches(project, skip=["alpha:post_tool:grok"])
    call(project, "--adapter", "claude", "--host", "claude", payload=grok_edit(project, "a.yml"))
    assert not ran(project, "alpha") and ran(project, "beta")


def test_desktop_grok_runs_one_of_its_two_wirings(project):
    """桌面版自己的接線在 .cursor/hooks.json，也會執行 .claude/settings.json 的。"""
    payload = {**edit(project, "a.yml"), "cursor_version": "3.0", "conversation_id": "c1"}
    call(project, "--adapter", "claude", "--host", "claude", payload=payload)
    assert len(ran(project, "alpha")) == 1
    assert call(project, "--install", "--host", "cursor").returncode == 0
    call(project, "--adapter", "claude", "--host", "claude", "--event", "post_tool", payload=payload)
    assert len(ran(project, "alpha")) == 1
    call(project, "--adapter", "cursor", "--host", "cursor", "--event", "post_tool", payload=payload)
    assert len(ran(project, "alpha")) == 2


def test_antigravity_block_replaces_the_tool_result(project):
    args = {"name": "write_file", "args": {"Path": "bad.md", "Content": "x"}}
    payload = {"conversationId": "c1", "workspacePaths": [str(project)], "cwd": str(project), "toolCall": args}
    done = call(project, "--adapter", "antigravity", "--host", "antigravity", payload=payload)
    assert done.returncode == 0 and "beta 不合格" in json.loads(done.stdout)["overwriteResult"]


def old_handler(skill: str, adapter: str, variable: str, extra: str = "", **more) -> dict:
    command = f'uv run --quiet "${variable}"/.agents/skills/{skill}/scripts/hook.py --adapter {adapter}{extra}'
    return {"type": "command", "command": command, **more}


def wire_the_old_way(project: Path) -> None:
    claude = lambda skill, extra="", **more: old_handler(skill, "claude", "CLAUDE_PROJECT_DIR", extra, **more)  # noqa: E731
    settings = {
        "$schema": "x",
        "hooks": {
            "PostToolUse": [
                {
                    "matcher": MATCHER,
                    "hooks": [
                        claude("alpha", **{"if": "Edit(//**/*.yml)"}),
                        claude("alpha", **{"if": "Write(//**/*.yml)"}),
                        claude("beta"),
                        {"type": "command", "command": "make lint"},
                    ],
                }
            ],
            "Stop": [{"hooks": [claude("alpha", " --stop")]}],
        },
    }
    gemini = {
        "hooks": {
            "AfterTool": [{"matcher": "write_file|replace", "hooks": [old_handler("alpha", "gemini", "GEMINI_PROJECT_DIR")]}]
        }
    }
    grok = {"hooks": {"PostToolUse": [{"matcher": MATCHER, "hooks": [claude("alpha")]}]}}
    for rel, data in ((".claude/settings.json", settings), (".gemini/settings.json", gemini), (".grok/hooks/alpha.json", grok)):
        path = project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")


def commands(path: Path) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [h["command"] for groups in data["hooks"].values() for g in groups for h in g.get("hooks", [g])]


def test_fresh_install_wires_every_host_that_reads_only_its_own_file(project):
    assert call(project, "--install").returncode == 0
    wired = sorted(p.relative_to(project).as_posix() for p in project.rglob("*") if p.is_file() and ".agents/skills" not in p.as_posix())
    assert wired == [".agents/hooks.json", ".claude/settings.json", ".gemini/settings.json"]
    claude = json.loads((project / ".claude/settings.json").read_text(encoding="utf-8"))["hooks"]
    assert claude["PostToolUse"][0]["matcher"] == "Edit|Write" and "matcher" not in claude["Stop"][0]
    assert claude["Stop"][0]["hooks"][0]["timeout"] == 600
    gemini = json.loads((project / ".gemini/settings.json").read_text(encoding="utf-8"))["hooks"]
    assert gemini["AfterTool"][0]["matcher"] == "write_file|replace" and gemini["AfterAgent"][0]["hooks"][0]["timeout"] == 600_000
    # Antigravity：最上層是掛鉤名稱，Stop 不包群組，指令從 .agents/ 起算
    agy = json.loads((project / ".agents/hooks.json").read_text(encoding="utf-8"))[NAME]
    assert agy["PostToolUse"][0]["matcher"] == "write_file|edit_file"
    script = agy["Stop"][0]["command"].split()[4]
    assert (project / ".agents" / script).is_file()
    assert "已是最新" in call(project, "--install").stdout


def test_host_option_adds_one_host(project):
    call(project, "--install", "--host", "claude")
    assert not (project / ".gemini").exists()
    call(project, "--install", "--host", "grok")
    assert (project / f".grok/hooks/{NAME}.json").is_file() and not (project / ".gemini").exists()


def test_installed_command_runs_as_written(project):
    call(project, "--install", "--host", "claude")
    command = next(c for c in commands(project / ".claude/settings.json") if "post_tool" in c)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    done = subprocess.run(
        ["sh", "-c", command], input=json.dumps(edit(project, "bad.yml")), env=env, cwd="/", capture_output=True, text=True, check=False
    )
    assert done.returncode == 2 and "alpha 不合格" in done.stderr


def test_migration_keeps_behaviour_and_is_idempotent(project):
    wire_the_old_way(project)
    preview = call(project, "--install", "--dry-run")
    assert preview.returncode == 0 and (project / ".grok/hooks/alpha.json").is_file()

    done = call(project, "--install")
    assert done.returncode == 0, done.stderr
    claude = commands(project / ".claude/settings.json")
    assert claude[0] == "make lint" and len(claude) == 3 and all(NAME in c for c in claude[1:])
    assert not (project / ".grok/hooks/alpha.json").exists()
    # Grok 也執行 Claude 接的，所以 beta 的編輯檢查與 alpha 的收尾檢查在 Grok 照舊會跑
    assert len(commands(project / f".grok/hooks/{NAME}.json")) == 2
    gemini = json.loads((project / ".gemini/settings.json").read_text(encoding="utf-8"))
    assert list(gemini["hooks"]) == ["AfterTool"]
    assert not (project / ".agents/hooks.json").exists()
    assert sorted(load_switches(project)["skip"]) == ["alpha:stop:gemini", "beta:post_tool:gemini", "beta:stop"]
    assert "已是最新" in call(project, "--install").stdout
    assert "還沒接" not in call(project, "--status").stdout


def test_migration_reads_every_host_format(project):
    """`.cursor/hooks.json` 的扁平項目與 Antigravity 的具名掛鉤也換成派發器，其他人的留著。"""
    cursor = {"version": 1, "hooks": {"afterFileEdit": [old_handler("alpha", "cursor", "CURSOR_PROJECT_DIR"), {"command": "make fmt"}]}}
    agy_command = "uv run --quiet skills/alpha/scripts/hook.py --adapter antigravity --stop"
    agy = {"alpha": {"Stop": [{"type": "command", "command": agy_command}]}, "mine": {"Stop": [{"command": "make test"}]}}
    for rel, data in ((".cursor/hooks.json", cursor), (".agents/hooks.json", agy)):
        (project / rel).parent.mkdir(exist_ok=True)
        (project / rel).write_text(json.dumps(data), encoding="utf-8")
    assert call(project, "--install").returncode == 0
    fmt, dispatcher = commands(project / ".cursor/hooks.json")
    assert fmt == "make fmt" and dispatcher.endswith("--adapter cursor --host cursor --event post_tool")
    after = json.loads((project / ".agents/hooks.json").read_text(encoding="utf-8"))
    assert sorted(after) == [NAME, "mine"] and list(after[NAME]) == ["Stop"]


def test_a_dispatcher_switched_off_by_the_user_is_left_alone(project):
    call(project, "--install", "--host", "antigravity")
    path = project / ".agents/hooks.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[NAME]["enabled"] = False
    path.write_text(json.dumps(data), encoding="utf-8")
    assert "enabled: false" in call(project, "--install", "--host", "antigravity").stdout
    assert json.loads(path.read_text(encoding="utf-8")) == data


def test_migrating_an_opt_in_skill_enables_it(project):
    add_skill(project, "gamma", ["*.md"], opt_in=True)
    path = project / ".claude/settings.json"
    path.parent.mkdir()
    old = {"matcher": MATCHER, "hooks": [old_handler("gamma", "claude", "CLAUDE_PROJECT_DIR")]}
    path.write_text(json.dumps({"hooks": {"PostToolUse": [old]}}), encoding="utf-8")
    call(project, "--install")
    assert load_switches(project) == {"skip": ["alpha", "beta", "gamma:stop"], "enable": ["gamma"]}


def test_new_skill_needs_no_wiring_change(project):
    wire_the_old_way(project)
    call(project, "--install")
    settings = (project / ".claude/settings.json").read_bytes()
    add_skill(project, "delta", ["*.csv"])
    call(project, "--adapter", "claude", payload=edit(project, "a.csv"))
    assert ran(project, "delta") and (project / ".claude/settings.json").read_bytes() == settings


def keep_custom_command(project: Path) -> str:
    """在 Claude Code 的設定裡加一條帶自訂參數的 alpha，回傳那條指令。"""
    path = project / ".claude/settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"hooks": {}}
    handler = old_handler("alpha", "claude", "CLAUDE_PROJECT_DIR", " --strict")
    data["hooks"].setdefault("PostToolUse", []).append({"matcher": MATCHER, "hooks": [handler]})
    path.write_text(json.dumps(data), encoding="utf-8")
    return handler["command"]


def test_custom_command_is_kept_and_not_run_twice(project):
    command = keep_custom_command(project)
    done = call(project, "--install")
    assert "保留自訂指令" in done.stdout and command in commands(project / ".claude/settings.json")
    assert "alpha" in load_switches(project)["skip"]


def test_reinstall_with_a_kept_command_disables_nothing_else(project):
    """保留的自訂指令每次都會被看到；已經由派發器在跑的技能不能因此被當成原本沒接。"""
    wire_the_old_way(project)
    custom = keep_custom_command(project)
    call(project, "--install")
    first, wired = load_switches(project), commands(project / ".claude/settings.json")
    assert custom in wired and sum(NAME in c for c in wired) == 2
    assert "已是最新" in call(project, "--install").stdout
    assert (load_switches(project), commands(project / ".claude/settings.json")) == (first, wired)
    call(project, "--adapter", "claude", "--host", "claude", payload=edit(project, "a.yml"))
    assert ran(project, "alpha") and ran(project, "beta")


def test_custom_command_added_after_install_disables_nothing(project):
    call(project, "--install", "--host", "claude")
    keep_custom_command(project)
    assert "保留自訂指令" in call(project, "--install").stdout
    assert not (project / ".agents/dispatch-hooks.json").exists()


def test_migrating_a_second_host_leaves_the_first_alone(project):
    add_skill(project, "gamma", ["*.yml"], opt_in=True)
    switches(project, enable=["gamma"])
    call(project, "--install", "--host", "claude")
    for host, adapter, rel, event in (("gemini", "gemini", ".gemini/settings.json", "AfterAgent"), ("cursor", "cursor", ".cursor/hooks.json", "stop")):
        handler = old_handler("alpha", adapter, f"{host.upper()}_PROJECT_DIR", " --stop")
        (project / rel).parent.mkdir()
        (project / rel).write_text(json.dumps({"hooks": {event: [handler] if host == "cursor" else [{"hooks": [handler]}]}}), encoding="utf-8")
    assert call(project, "--install").returncode == 0
    # 桌面版 Grok 本來就會執行 Claude 的派發器，所以只有 Gemini 有原本沒接的
    pairs = ("alpha:post_tool", "beta:post_tool", "beta:stop", "gamma:post_tool", "gamma:stop")
    assert load_switches(project) == {"skip": [f"{pair}:gemini" for pair in pairs], "enable": ["gamma"]}
    for host in ("claude", "cursor"):
        call(project, "--adapter", host, "--host", host, payload=edit(project, "a.yml"))
    assert len(ran(project, "alpha")) == len(ran(project, "beta")) == 2
    assert "已是最新" in call(project, "--install").stdout


def test_retired_default_arguments_do_not_count_as_custom(project):
    spec = {"event": "post_tool", "tool": "edit", "files": ["*.yml"], "retired_args": ["--strict"]}
    declare(project / ".agents/skills/alpha", [spec])
    command = keep_custom_command(project)
    done = call(project, "--install")
    assert "保留自訂指令" not in done.stdout and command not in commands(project / ".claude/settings.json")
    call(project, "--adapter", "claude", "--host", "claude", payload=edit(project, "a.yml"))
    assert ran(project, "alpha") == ["--adapter claude"]


def test_unreadable_settings_change_nothing(project):
    (project / ".gemini").mkdir()
    (project / ".gemini/settings.json").write_text("{", encoding="utf-8")
    done = call(project, "--install")
    assert done.returncode == 2 and ".gemini/settings.json" in done.stderr and not (project / ".claude").exists()


def test_user_layer_runs_only_what_declares_user_args(tmp_path):
    home, project = tmp_path / "home", tmp_path / "home" / "work"
    shutil.copytree(SCRIPTS, home / ".agents/skills" / NAME / "scripts")
    add_skill(home, "alpha", ["*.yml"])
    declare(add_skill(home, "beta", ["*.yml"]), [{"event": "post_tool", "tool": "edit", "args": ["--strict"], "user_args": []}])
    at_home = {"HOME": str(home)}
    assert call(home, "--install", **at_home).returncode == 2  # 沒說要裝到使用者層就不動家目錄
    assert call(home, "--install", "--user", **at_home).returncode == 0
    (command,) = commands(home / ".claude/settings.json")
    assert '"$HOME"/.agents/skills' in command and command.endswith("--host claude --event post_tool")
    assert not (home / ".gemini").exists()

    claude = ("--adapter", "claude", "--host", "claude", "--event", "post_tool")
    project.mkdir()
    call(home, *claude, payload=edit(project, "a.yml"), CLAUDE_PROJECT_DIR=str(project), **at_home)
    assert ran(home, "beta") == ["--adapter claude"] and not ran(home, "alpha")
    # 專案自己的派發器已經負責 beta：使用者層不再跑一次
    shutil.copytree(SCRIPTS, project / ".agents/skills" / NAME / "scripts")
    add_skill(project, "beta", ["*.yml"])
    assert call(project, "--install", "--host", "claude", **at_home).returncode == 0
    call(home, *claude, payload=edit(project, "a.yml"), CLAUDE_PROJECT_DIR=str(project), **at_home)
    assert len(ran(home, "beta")) == 1
