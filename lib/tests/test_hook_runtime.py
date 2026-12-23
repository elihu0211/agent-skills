"""hook_runtime 的宿主協定：每個宿主收到的輸出與結束碼，以及輸入正規化。

各技能的 hook 都靠這一份副本；這裡守的是各宿主文件寫明的合約（出處與核對日期見 hook_runtime.toml 與模組 docstring）。
"""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hook_runtime as hr  # noqa: E402


def ctx(adapter: str, event: str, *, retry: bool = False) -> hr.HookContext:
    return hr.HookContext(
        adapter=adapter,
        event=event,
        tool_name="",
        files=(),
        command=None,
        content=None,
        work_dir=Path.cwd(),
        project_root=Path.cwd(),
        session_id=None,
        stop_hook_active=retry,
    )


@pytest.fixture(autouse=True)
def _no_host_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in hr.host_env():
        monkeypatch.delenv(var, raising=False)


def feed(monkeypatch: pytest.MonkeyPatch, payload: dict) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))


def test_cli_files_mean_plain_and_keep_every_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    c = hr.read_context(cli_files=["a.yml", "sub/b.yml"])
    assert c.adapter == "plain"
    assert c.files == (tmp_path / "a.yml", tmp_path / "sub" / "b.yml")


def test_empty_cli_files_still_skip_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    c = hr.read_context(cli_files=[])
    assert (c.adapter, c.files, c.stdin_error) == ("plain", (), None)


def test_claude_stdin_path_and_flags(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    feed(
        monkeypatch,
        {
            "cwd": str(tmp_path),
            "tool_input": {"file_path": "x.qmd", "content": "@AGENTS.md\n"},
            "stop_hook_active": True,
            "session_id": "s1",
        },
    )
    c = hr.read_context(event="stop")
    assert c.adapter == "claude"
    assert c.content == "@AGENTS.md\n"
    assert c.files == (tmp_path.resolve() / "x.qmd",)
    assert c.project_root == tmp_path.resolve()
    assert (c.stop_hook_active, c.session_id) == (True, "s1")


def test_cursor_file_event_uses_the_top_level_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    feed(monkeypatch, {"file_path": str(tmp_path / "deck.yml"), "edits": [{"old_string": "a", "new_string": "b"}]})
    c = hr.read_context(event="post_tool")
    assert c.adapter == "cursor"
    assert c.files == (tmp_path / "deck.yml",)


def test_cursor_shell_event_uses_the_top_level_command(monkeypatch: pytest.MonkeyPatch) -> None:
    feed(monkeypatch, {"command": "git status", "cwd": "/", "sandbox": False})
    assert hr.read_context(adapter="cursor", event="pre_tool").command == "git status"


def test_alias_keys_are_not_a_path_or_a_command(monkeypatch: pytest.MonkeyPatch) -> None:
    feed(monkeypatch, {"tool_input": {"TargetFile": "a.md", "path": "b.md", "file": "c.md", "CommandLine": "git add .", "cmd": "git push"}})
    c = hr.read_context(adapter="claude", event="pre_tool")
    assert c.files == ()
    assert c.command is None


def test_cursor_loop_count_counts_as_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    feed(monkeypatch, {"status": "completed", "loop_count": 1})
    c = hr.read_context(event="stop")
    assert (c.adapter, c.stop_hook_active) == ("cursor", True)


@pytest.mark.parametrize(
    "payload",
    [
        # beforeShellExecution 這類事件只有共同欄位 conversation_id，沒有 session_id
        {"conversation_id": "conv-1", "command": "git status", "cwd": "/"},
        # sessionStart 另帶 session_id，值與 conversation_id 相同；鍵仍取 conversation_id，各事件才對得上
        {"conversation_id": "conv-1", "session_id": "conv-1", "is_background_agent": False},
    ],
)
def test_cursor_session_is_the_conversation_id(monkeypatch: pytest.MonkeyPatch, payload: dict) -> None:
    feed(monkeypatch, payload)
    assert hr.read_context(adapter="cursor", event="pre_tool").session_id == "conv-1"


def test_conversation_id_only_counts_for_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    """其他宿主的 session 鍵是 session_id：沒有就是 None，不拿別的欄位頂替。"""
    feed(monkeypatch, {"conversation_id": "conv-1", "tool_name": "Bash"})
    assert hr.read_context(adapter="claude", event="pre_tool").session_id is None
    feed(monkeypatch, {"session_id": "s1", "conversation_id": "conv-1"})
    assert hr.read_context(adapter="gemini", event="pre_tool").session_id == "s1"


#: 目前磁碟機上的絕對路徑；寫死 "/w" 在 Windows 會被補上磁碟機代號
WORK = Path("/w").absolute()


def grok(**extra) -> dict:
    return {"hookEventName": "post_tool_use", "workspaceRoot": str(WORK), "cwd": str(WORK), "session_id": "s1", **extra}


def test_grok_input_wins_over_the_cursor_variables_it_sets(monkeypatch: pytest.MonkeyPatch) -> None:
    """終端版同時設 CLAUDE_PROJECT_DIR 與 CURSOR_PROJECT_DIR，但協定是 claude：先看輸入，環境變數只是後備。"""
    monkeypatch.setenv("CURSOR_PROJECT_DIR", str(WORK))
    feed(monkeypatch, grok(tool_name="search_replace", tool_input={"file_path": str(WORK / "a.md")}))
    c = hr.read_context()
    assert (c.adapter, c.host, c.session_id, c.files) == ("claude", "grok", "s1", (WORK / "a.md",))
    feed(monkeypatch, {"tool_input": {"file_path": str(WORK / "a.md")}})
    c = hr.read_context()
    assert (c.adapter, c.host) == ("cursor", None)


def test_grok_preset_tools_name_their_fields_differently(monkeypatch: pytest.MonkeyPatch) -> None:
    feed(monkeypatch, grok(tool_name="Write", tool_input={"path": str(WORK / "a.md"), "contents": "x\n"}))
    c = hr.read_context(adapter="claude", event="pre_tool")
    assert (c.files, c.content) == ((WORK / "a.md",), "x\n")


@pytest.mark.parametrize(("status", "interrupted"), [("completed", False), ("aborted", True), ("error", True)])
def test_desktop_grok_stop_after_a_cancelled_turn_asks_for_nothing(monkeypatch, capsys, status: str, interrupted: bool) -> None:
    feed(monkeypatch, {"cursor_version": "3.0", "conversation_id": "c1", "status": status, "loop_count": 0})
    c = hr.read_context(adapter="cursor", event="stop")
    assert c.interrupted is interrupted
    hr.emit_fail(c, "壞")
    assert ("followup_message" in capsys.readouterr().out) is not interrupted


@pytest.mark.parametrize(("reason", "interrupted"), [({}, False), ({"reason": "end_turn"}, False), ({"reason": "shutdown"}, True)])
def test_grok_stop_at_session_end_is_not_a_finished_turn(monkeypatch, capsys, reason: dict, interrupted: bool) -> None:
    feed(monkeypatch, grok(**reason))
    c = hr.read_context(adapter="claude", event="stop")
    assert c.interrupted is interrupted
    assert hr.emit_fail(c, "壞") == (0 if interrupted else 2)


@pytest.mark.parametrize(
    ("emit", "kind"), [(hr.emit_pass, "pass"), (hr.emit_fail, "block"), (hr.emit_deny, "block"), (hr.emit_env, "warn")]
)
@pytest.mark.parametrize("adapter", ["claude", "cursor", "gemini", "antigravity", "plain"])
def test_dispatcher_gets_the_same_report_from_every_adapter(monkeypatch, capsys, emit, kind: str, adapter: str) -> None:
    monkeypatch.setenv(hr.REPORT_ENV, "1")
    assert emit(ctx(adapter, "stop", retry=True), "第一行\n第二行") == 0
    captured = capsys.readouterr()
    assert hr.read_report("別的輸出\n" + captured.out) == (kind, "第一行\n第二行") and not captured.err


def test_output_without_a_report_is_not_mistaken_for_one() -> None:
    assert hr.read_report('{"systemMessage": "x"}\n[1]\n3\n') is None


def test_bad_json_is_reported_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("{oops"))
    assert hr.read_context().stdin_error


def test_project_env_wins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    feed(monkeypatch, {"cwd": "/"})
    assert hr.read_context().project_root == tmp_path.resolve()


@pytest.mark.parametrize(
    ("adapter", "code", "stdout", "stderr"),
    [
        ("claude", 2, None, "boom"),
        ("cursor", 2, None, "boom"),
        ("gemini", 0, {"decision": "deny", "reason": "boom"}, ""),
        ("plain", 1, None, "boom"),
    ],
)
def test_fail_after_edit(capsys, adapter, code, stdout, stderr) -> None:
    assert hr.emit_fail(ctx(adapter, "post_tool"), "boom") == code
    out, err = capsys.readouterr()
    assert (json.loads(out) if out.strip() else None) == stdout
    assert err.strip() == stderr


def test_cursor_stop_continues_with_followup_on_exit_zero(capsys) -> None:
    assert hr.emit_fail(ctx("cursor", "stop"), "fix it") == 0
    assert json.loads(capsys.readouterr().out) == {"followup_message": "fix it"}


@pytest.mark.parametrize("adapter", ["claude", "cursor", "gemini"])
def test_stop_retry_warns_instead_of_blocking(capsys, adapter) -> None:
    assert hr.emit_fail(ctx(adapter, "stop", retry=True), "still broken") == 0
    out = capsys.readouterr().out
    assert "still broken" in out or adapter == "cursor"
    assert "followup_message" not in out


def test_deny_payloads(capsys) -> None:
    assert hr.emit_deny(ctx("cursor", "pre_tool"), "no") == 0
    assert json.loads(capsys.readouterr().out) == {"permission": "deny", "user_message": "no", "agent_message": "no"}
    assert hr.emit_deny(ctx("claude", "pre_tool"), "no") == 0
    out = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert (out["permissionDecision"], out["permissionDecisionReason"]) == ("deny", "no")


def test_cursor_permission_events_always_answer(capsys) -> None:
    hr.emit_pass(ctx("cursor", "pre_tool"))
    assert json.loads(capsys.readouterr().out) == {"permission": "allow"}
    hr.emit_env(ctx("cursor", "pre_tool"), "no uv")
    assert json.loads(capsys.readouterr().out.splitlines()[0]) == {"permission": "allow", "user_message": "no uv"}


def test_pass_note_goes_to_agent_only_after_edit(capsys) -> None:
    hr.emit_pass(ctx("claude", "post_tool"), "ok")
    assert json.loads(capsys.readouterr().out)["hookSpecificOutput"] == {
        "hookEventName": "PostToolUse",
        "additionalContext": "ok",
    }
    hr.emit_pass(ctx("claude", "stop"), "ok")
    assert capsys.readouterr().out == ""


def test_git_changed_files_handles_renames_and_subdirs(tmp_path: Path) -> None:
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], check=True)
    (tmp_path / "proj").mkdir()
    (tmp_path / "proj" / "old.md").write_text("x\n", encoding="utf-8")
    (tmp_path / "other.md").write_text("x\n", encoding="utf-8")
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)
    subprocess.run([*git, "mv", "proj/old.md", "proj/new.md"], check=True)
    (tmp_path / "other.md").write_text("y\n", encoding="utf-8")
    (tmp_path / "proj" / "added.md").write_text("z\n", encoding="utf-8")

    changed = hr.git_changed_files(tmp_path / "proj")
    assert changed is not None
    assert sorted(p.name for p in changed) == ["added.md", "new.md"]
    # 要看刪除時，改名的原路徑也算：它從工作樹消失了
    changed = hr.git_changed_files(tmp_path / "proj", include_deleted=True)
    assert changed is not None
    assert sorted(p.name for p in changed) == ["added.md", "new.md", "old.md"]
    # 搬出 root 的檔案，留在 root 內的只剩原路徑
    subprocess.run([*git, "mv", "-f", "proj/new.md", "moved.md"], check=True)
    changed = hr.git_changed_files(tmp_path / "proj", include_deleted=True)
    assert changed is not None
    assert sorted(p.name for p in changed) == ["added.md", "old.md"]


# ---- Antigravity ------------------------------------------------------------


def antigravity(workspace: Path, **extra) -> dict:
    return {"conversationId": "c1", "workspacePaths": [str(workspace)], "cwd": str(workspace), **extra}


def call(name: str, **args) -> dict:
    return {"id": "t1", "name": name, "args": args}


def test_antigravity_run_command_is_detected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # hook 行程的目錄是 hooks.json 所在的 .agents/；專案根要看輸入，也不吃別的宿主繼承下來的變數
    (tmp_path / ".agents").mkdir()
    monkeypatch.chdir(tmp_path / ".agents")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/elsewhere")
    feed(monkeypatch, antigravity(tmp_path, toolCall=call("run_command", CommandLine="git push")))
    c = hr.read_context(event="pre_tool")
    assert (c.adapter, c.tool_name, c.command, c.files) == ("antigravity", "run_command", "git push", ())
    assert (c.project_root, c.work_dir, c.session_id) == (tmp_path.resolve(), tmp_path.resolve(), "c1")


def test_antigravity_file_tools(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    feed(monkeypatch, antigravity(tmp_path, toolCall=call("write_file", Path="a.md", Content="x\n")))
    c = hr.read_context(adapter="antigravity", event="pre_tool")
    assert (c.files, c.content) == ((tmp_path.resolve() / "a.md",), "x\n")
    for tool, args, files in (
        ("write_file", {"Path": "a.md", "Content": "x", "Append": True}, 1),  # 附加的片段不是整檔內容
        ("edit_file", {"Path": "a.md", "Target": "x", "Replacement": "y"}, 1),
        ("read_file", {"Path": "a.md"}, 0),  # matcher 設太寬時，讀檔不該被擋
    ):
        feed(monkeypatch, antigravity(tmp_path, toolCall=call(tool, **args)))
        c = hr.read_context(event="pre_tool")
        assert (len(c.files), c.content) == (files, None), tool


def test_antigravity_failed_tool_leaves_its_error_alone(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    feed(monkeypatch, antigravity(tmp_path, toolCall=call("write_file", Path="a.md"), error="denied"))
    assert hr.read_context(event="post_tool").files == ()


def test_antigravity_picks_the_workspace(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    one, two = tmp_path / "one", tmp_path / "two"
    (one / ".agents").mkdir(parents=True)
    (two / "sub").mkdir(parents=True)
    payload = {"conversationId": "c1", "workspacePaths": [str(one), str(two)]}
    monkeypatch.chdir(tmp_path)
    feed(monkeypatch, {**payload, "cwd": str(two / "sub")})
    assert hr.read_context(event="stop").project_root == two.resolve()
    # hooks.json 屬於哪個工作區，就檢查哪個
    monkeypatch.chdir(one / ".agents")
    feed(monkeypatch, {**payload, "cwd": str(two)})
    assert hr.read_context(event="stop").project_root == one.resolve()
    # SessionStart 可能沒帶 cwd
    feed(monkeypatch, payload)
    c = hr.read_context(event="session_start")
    assert (c.work_dir, c.project_root) == (one.resolve(), one.resolve())


@pytest.mark.parametrize(
    ("extra", "retry", "interrupted"),
    [
        ({"terminationReason": "NO_TOOL_CALL"}, False, False),
        ({}, False, False),
        ({"terminationReason": "NO_TOOL_CALL", "continuationActive": True}, True, False),
        # 實跑（agy 1.5.27 -p）：續跑後 continuationActive 仍是 false，只有 executionNum 遞增
        ({"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "executionNum": 0}, False, False),
        ({"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "executionNum": 1}, True, False),
        ({"terminationReason": "USER_CANCELED"}, False, True),
        ({"terminationReason": "ERROR"}, False, True),
        ({"terminationReason": "MAX_FORCED_INVOCATIONS"}, False, True),
        ({"terminationReason": "TERMINAL_STEP_TYPE"}, False, False),
    ],
)
def test_antigravity_stop_state(monkeypatch, tmp_path: Path, extra: dict, retry: bool, interrupted: bool) -> None:
    feed(monkeypatch, antigravity(tmp_path, **extra))
    c = hr.read_context(event="stop")
    assert (c.stop_hook_active, c.interrupted) == (retry, interrupted)


@pytest.mark.parametrize(
    ("emit", "event", "expected"),
    [
        # 實測（agy 1.5.27）：PreToolUse 回 `{}` 或空的 decision 會被當成拒絕，什麼都不印才是放行
        ("pass", "pre_tool", None),
        ("pass", "post_tool", {}),
        ("pass", "stop", {}),
        ("pass", "session_start", {}),
        ("env", "pre_tool", None),
        ("deny", "pre_tool", {"decision": "deny", "reason": "壞"}),
        ("fail", "pre_tool", {"decision": "deny", "reason": "壞"}),
        ("fail", "stop", {"decision": "continue", "reason": "壞"}),
    ],
)
def test_antigravity_output(capsys, emit: str, event: str, expected: dict | None) -> None:
    c = ctx("antigravity", event)
    code = {
        "pass": lambda: hr.emit_pass(c, "ok"),
        "env": lambda: hr.emit_env(c, "壞"),
        "deny": lambda: hr.emit_deny(c, "壞"),
        "fail": lambda: hr.emit_fail(c, "壞"),
    }[emit]()
    # 非零結束碼在 Antigravity 等於放行，一律 0
    assert code == 0
    out = capsys.readouterr().out
    assert out == "" if expected is None else json.loads(out) == expected


def test_antigravity_post_tool_failure_replaces_the_result(capsys) -> None:
    assert hr.emit_fail(ctx("antigravity", "post_tool"), "第 3 行壞了") == 0
    out = json.loads(capsys.readouterr().out)
    assert list(out) == ["overwriteResult"]
    assert "第 3 行壞了" in out["overwriteResult"] and "已執行" in out["overwriteResult"]


@pytest.mark.parametrize("state", [{"stop_hook_active": True}, {"interrupted": True}])
def test_antigravity_stop_does_not_block_twice_or_after_cancel(capsys, state: dict) -> None:
    assert hr.emit_fail(replace(ctx("antigravity", "stop"), **state), "壞") == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {} and "壞" in captured.err


def test_antigravity_is_an_adapter_choice() -> None:
    parser = argparse.ArgumentParser()
    hr.add_host_args(parser)
    assert parser.parse_args(["--adapter", "antigravity"]).adapter == "antigravity"


def test_host_env_lists_every_variable_the_host_list_declares() -> None:
    declared = {h["project_dir"] for h in hr.hosts().values() if "project_dir" in h}
    declared |= {name for h in hr.hosts().values() for name in h.get("env", [])}
    assert set(hr.host_env()) == declared and len(hr.host_env()) == len(declared)


def test_uv_is_the_one_that_started_us(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UV", "/opt/tools/uv")
    assert hr.uv() == "/opt/tools/uv"
    monkeypatch.delenv("UV")
    assert hr.uv() == "uv"


@pytest.mark.parametrize(
    ("left", "requested", "expected"),
    [
        (None, None, 240),  # 直接執行：技能自己的預設
        (None, 30, 30),
        (300, None, 300 - hr.GRACE),  # 派發器給的期限，留時間收尾
        (300, 30, 30),  # 命令列只能再縮短
        (300, 900, 300 - hr.GRACE),
        (2, None, 1),  # 期限快到了也至少給 1 秒，逾時由檢查自己回報
    ],
)
def test_budget_comes_from_the_dispatcher_deadline(monkeypatch, left, requested, expected) -> None:
    monkeypatch.setattr(hr.time, "time", lambda: 1000.0)
    monkeypatch.delenv(hr.DEADLINE_ENV, raising=False)
    if left is not None:
        monkeypatch.setenv(hr.DEADLINE_ENV, str(1000 + left))
    assert hr.budget(requested, default=240) == expected


def test_budget_ignores_a_deadline_it_cannot_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(hr.DEADLINE_ENV, "soon")
    assert hr.budget(default=60) == 60


def test_run_uv_returns_output_as_utf8(tmp_path: Path) -> None:
    script = tmp_path / "say.py"
    script.write_text("import sys\nprint('通過')\nprint('警告', file=sys.stderr)\nsys.exit(3)\n", encoding="utf-8")
    done = hr.run_uv(["--no-project", script], timeout=60, cwd=tmp_path)
    assert (done.returncode, done.stdout.strip(), done.stderr.strip(), done.problem) == (3, "通過", "警告", None)


def test_run_uv_reports_why_it_did_not_finish(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    script = tmp_path / "slow.py"
    script.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    assert "超過 1 秒" in hr.run_uv(["--no-project", script], timeout=1).problem
    monkeypatch.setenv("UV", str(tmp_path / "no-such-uv"))
    assert "找不到 uv" in hr.run_uv(["--version"], timeout=5).problem
