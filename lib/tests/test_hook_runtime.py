"""hook_runtime 的宿主協定：每個宿主收到的輸出與結束碼，以及輸入正規化。

11 個技能的 hook 都靠這一份副本；這裡守的是各宿主文件寫明的合約（見模組 docstring 的核對日期）。
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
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
    for var in ("CLAUDE_PROJECT_DIR", "CURSOR_PROJECT_DIR", "GEMINI_PROJECT_DIR", "CURSOR_VERSION", "GEMINI_CLI"):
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
    (tmp_path / "proj" / "old.md").write_text("x\n")
    (tmp_path / "other.md").write_text("x\n")
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)
    subprocess.run([*git, "mv", "proj/old.md", "proj/new.md"], check=True)
    (tmp_path / "other.md").write_text("y\n")
    (tmp_path / "proj" / "added.md").write_text("z\n")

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
