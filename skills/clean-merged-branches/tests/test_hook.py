"""hook.py：強刪守衛擋哪些寫法，以及 session 租約的登記、心跳與釋放。"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import hook
import pytest
from conftest import SCRIPTS, Repo
from occupancy import LEASE_DIR, Occupancy

DENIED = [
    "git branch -D feat/x",
    "git branch --delete --force feat/x",
    "git branch -df feat/x",
    "git branch --delet --forc feat/x",
    "git branch -d --forc feat/x",
    "git -C repo branch -D feat/x",
    "git worktree remove --force ../wt",
    "git worktree remove --forc ../wt",
    "git worktree remove -f ../wt",
    "wt remove -D feat/x",
    "wt remove --force-delete feat/x",
    "wt -C repo remove --force feat/x",
    "wt -y -C repo remove -f feat/x",
    "git push origin --delete feat/x",
    "git push --delet origin feat/x",
    "git push -d origin feat/x",
    "git push origin :feat/x",
    "git push origin +:feat/x",
    "git push --recurse-submodules check origin :feat/x",
    "git push --prune origin 'refs/heads/*:refs/heads/*'",
    "git push --prun origin",
    "git push --mirr origin",
    "git update-ref -d refs/heads/feat/x",
    "git update-ref --stdin < refs.txt",
    'bash -c "git branch -D feat/x"',
    "command git branch -D feat/x",
    "sudo git branch -D feat/x",
    "git branch --merged | xargs git branch -D",
    "git branch --merged | xargs -n 1 git branch -D",
    "git status\ngit branch -D feat/x",
    "cat <<EOF\n$(git branch -D feat/x)\nEOF",
    "git commit -m \"$(cat <<'EOF'\ndon't\nEOF\n)\" && git branch -D feat/x",
    "git commit -m $'it\\'s done' && git branch -D feat/x",
]
ALLOWED = [
    "git branch -d feat/x",
    "git branch --delet feat/x",
    "git branch --format=%(refname) --list",
    "git branch --format '-D' --list",
    "git branch -m old new",
    "wt remove feat/x",
    "wt switch -c feat/x",
    "git worktree remove ../wt",
    "git push origin feat/x",
    "git push --force-with-lease origin feat/x",
    "git push -o --delete origin feat/x",
    "git update-ref -d refs/remotes/origin/feat/x",
    "bash /tmp/out/plan.sh",
    'git commit -m "不要用 git branch -D"',
    "grep -rn 'git branch -D' docs",
    "echo x | xargs echo git branch -D",
]


@pytest.mark.parametrize("command", DENIED)
def test_denied(tmp_path: Path, command: str) -> None:
    assert hook.detect_dangerous_command(command, tmp_path)


@pytest.mark.parametrize("command", ALLOWED)
def test_allowed(tmp_path: Path, command: str) -> None:
    assert hook.detect_dangerous_command(command, tmp_path) is None


def test_git_alias(repo: Repo) -> None:
    assert hook.detect_dangerous_command("git nuke feat/x", repo.path) is None
    repo.git("config", "alias.nuke", "branch -D")
    assert hook.detect_dangerous_command("git nuke feat/x", repo.path)


@pytest.mark.parametrize(
    ("adapter", "payload", "code", "expected"),
    [
        ("claude", {"tool_name": "Bash", "tool_input": {"command": "git branch -D x"}}, 0, '"permissionDecision": "deny"'),
        ("claude", {"tool_name": "Bash", "tool_input": {"command": "git status"}}, 0, ""),
        ("gemini", {"tool_name": "run_shell_command", "tool_input": {"command": "git push --delete origin x"}}, 0, '"decision": "deny"'),
        ("plain", None, 1, "audit.py"),
    ],
)
def test_runs_as_a_script(tmp_path: Path, adapter: str, payload: dict | None, code: int, expected: str) -> None:
    """以宿主的方式起 hook：uv 執行、JSON 走 stdin（plain 用 --command）。"""
    cmd = ["uv", "run", "--quiet", "--no-project", str(SCRIPTS / "hook.py"), "--guard", "--adapter", adapter]
    cmd += ["--command", "git branch -D x"] if payload is None else []
    r = subprocess.run(cmd, input=json.dumps(payload) if payload else "", capture_output=True, encoding="utf-8", cwd=tmp_path, check=False)
    assert r.returncode == code, r.stderr
    assert expected in r.stdout + r.stderr


# ---- 租約 -------------------------------------------------------------------


@pytest.fixture
def tree(repo: Repo, tmp_path: Path, no_wt: None) -> Path:
    path = tmp_path.resolve() / "wt"
    repo.git("worktree", "add", "-q", str(path), "-b", "local/x", "main")
    return path


@pytest.fixture
def send(repo: Repo, monkeypatch: pytest.MonkeyPatch):
    """像宿主一樣送一個事件，回傳目前的租約檔。"""

    def call(mode: str, payload: dict, adapter: str = "claude") -> list[Path]:
        monkeypatch.setattr(sys, "argv", ["hook.py", mode, "--adapter", adapter])
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
        assert hook.main() == 0
        return sorted((repo.path / ".git" / LEASE_DIR).glob("*.json"))

    return call


def expire(lease: Path) -> None:
    os.utime(lease, (946684800, 946684800))


@pytest.mark.parametrize(
    ("adapter", "start", "command"),
    [
        (
            "claude",
            {"session_id": "sess-a"},
            {"session_id": "sess-a", "tool_name": "Bash", "tool_input": {"command": "git status"}},
        ),
        # shell 事件只有 conversation_id，開始與結束事件另帶同值的 session_id：要對到同一份租約
        ("cursor", {"conversation_id": "sess-a", "session_id": "sess-a"}, {"conversation_id": "sess-a", "command": "git status"}),
    ],
)
def test_lease_follows_the_session(tree: Path, send, adapter: str, start: dict, command: dict) -> None:
    where = {"cwd": str(tree)}
    (lease,) = send("--session-start", {**start, **where}, adapter)
    assert "session sess-a" in (Occupancy(tree).reason() or "")
    expire(lease)
    assert Occupancy(tree).reason() is None
    assert send("--guard", {**command, **where}, adapter) == [lease]  # 心跳更新同一份
    assert "租約" in (Occupancy(tree).reason() or "")
    assert send("--session-end", {**start, **where}, adapter) == []
    assert Occupancy(tree).reason() is None


def test_session_end_keeps_other_sessions(tree: Path, send) -> None:
    send("--session-start", {"session_id": "a", "cwd": str(tree)})
    assert len(send("--session-start", {"session_id": "b", "cwd": str(tree)})) == 2
    (left,) = send("--session-end", {"session_id": "a", "cwd": str(tree)})
    assert json.loads(left.read_text(encoding="utf-8"))["session_id"] == "b"
    expire(left)
    assert send("--session-end", {"session_id": "c", "cwd": str(tree)}) == []  # 順手清掉過期的


def test_no_session_id_no_lease(tree: Path, send) -> None:
    assert send("--session-start", {"cwd": str(tree)}) == []


def test_outside_a_repo(tmp_path: Path, send) -> None:
    assert send("--session-start", {"session_id": "a", "cwd": str(tmp_path)}) == []
