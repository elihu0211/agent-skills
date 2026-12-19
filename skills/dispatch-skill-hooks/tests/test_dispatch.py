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
MATCHER = "Edit|Write|MultiEdit"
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


def add_skill(root: Path, name: str, rules: list[str] | None = None, stop: bool = True) -> Path:
    scripts = root / ".agents" / "skills" / name / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "hook.py").write_text(STUB, encoding="utf-8")
    shutil.copy(SCRIPTS / "_hook_runtime.py", scripts)
    post: dict = {"event": "post_tool", "matcher": MATCHER, "matchers": {"gemini": "write_file|replace"}}
    if rules:
        post["if"] = {"claude": [f"{tool}(//**/{glob})" for glob in rules for tool in ("Edit", "Write")]}
    hooks = [post] + ([{"event": "stop", "args": ["--stop"]}] if stop else [])
    (scripts.parent / "host-hook.json").write_text(json.dumps({"skill": name, "hooks": hooks}), encoding="utf-8")
    return scripts.parent


@pytest.fixture
def project(tmp_path: Path) -> Path:
    shutil.copytree(SCRIPTS, tmp_path / ".agents" / "skills" / NAME / "scripts")
    add_skill(tmp_path, "alpha", ["*.yml"])
    add_skill(tmp_path, "beta", ["*.yml", "*.md"])
    return tmp_path


def call(root: Path, *args: str, payload: dict | None = None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.endswith("_PROJECT_DIR") and k not in ("GEMINI_CLI", "CURSOR_VERSION")}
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


def test_tool_outside_the_matcher_is_ignored(project):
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
    (project / ".agents" / "dispatch-hooks.json").write_text('{"skip": ["beta:stop", "alpha:post_tool:grok"]}', encoding="utf-8")
    call(project, "--adapter", "claude", "--event", "stop", payload={"cwd": str(project)})
    assert ran(project, "alpha") and not ran(project, "beta")
    call(project, "--adapter", "claude", "--host", "grok", payload=edit(project, "a.yml"))
    assert len(ran(project, "alpha")) == 1 and len(ran(project, "beta")) == 1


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
def test_grok_tool_names_match_claude_matchers(project, tool):
    done = call(project, "--adapter", "claude", "--host", "grok", payload=grok_edit(project, "bad.yml", tool))
    assert done.returncode == 2 and "alpha 不合格" in done.stderr
    call(project, "--adapter", "claude", "--host", "grok", payload=grok_edit(project, "a.yml", "read_file"))
    assert len(ran(project, "alpha")) == 1


def test_grok_names_only_apply_to_grok(project):
    call(project, "--adapter", "claude", payload=edit(project, "a.yml", tool="search_replace"))
    assert not ran(project, "alpha")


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
    (project / ".agents" / "dispatch-hooks.json").write_text('{"skip": ["alpha:post_tool:grok"]}', encoding="utf-8")
    call(project, "--adapter", "claude", "--host", "claude", payload=grok_edit(project, "a.yml"))
    assert not ran(project, "alpha") and ran(project, "beta")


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
    return [h["command"] for groups in data["hooks"].values() for g in groups for h in g["hooks"]]


def test_migration_keeps_behaviour_and_is_idempotent(project):
    wire_the_old_way(project)
    preview = call(project, "--install", "--dry-run")
    assert preview.returncode == 0 and (project / ".grok/hooks/alpha.json").is_file()

    done = call(project, "--install")
    assert done.returncode == 0, done.stderr
    claude = commands(project / ".claude/settings.json")
    assert claude[0] == "make lint" and len(claude) == 3 and all(NAME in c for c in claude[1:])
    assert not (project / ".grok/hooks/alpha.json").exists()
    assert len(commands(project / f".grok/hooks/{NAME}.json")) == 1
    gemini = json.loads((project / ".gemini/settings.json").read_text(encoding="utf-8"))
    assert list(gemini["hooks"]) == ["AfterTool"]
    assert gemini["hooks"]["AfterTool"][0]["hooks"][0]["timeout"] == 600_000
    skip = json.loads((project / ".agents/dispatch-hooks.json").read_text(encoding="utf-8"))["skip"]
    assert sorted(skip) == sorted(
        ["alpha:stop:gemini", "alpha:stop:grok", "beta:post_tool:gemini", "beta:post_tool:grok", "beta:stop"]
    )
    assert "已是最新" in call(project, "--install").stdout
    assert "還沒接" not in call(project, "--status").stdout


def test_new_skill_needs_no_wiring_change(project):
    wire_the_old_way(project)
    call(project, "--install")
    settings = (project / ".claude/settings.json").read_bytes()
    add_skill(project, "delta", ["*.csv"])
    call(project, "--adapter", "claude", payload=edit(project, "a.csv"))
    assert ran(project, "delta") and (project / ".claude/settings.json").read_bytes() == settings


def test_custom_command_is_kept_and_not_run_twice(project):
    path = project / ".claude/settings.json"
    path.parent.mkdir(parents=True)
    handler = old_handler("alpha", "claude", "CLAUDE_PROJECT_DIR", " --strict")
    path.write_text(json.dumps({"hooks": {"PostToolUse": [{"matcher": MATCHER, "hooks": [handler]}]}}), encoding="utf-8")
    done = call(project, "--install")
    assert "保留自訂指令" in done.stdout and handler["command"] in commands(path)
    skip = json.loads((project / ".agents/dispatch-hooks.json").read_text(encoding="utf-8"))["skip"]
    assert "alpha" in skip or "alpha:post_tool" in skip
