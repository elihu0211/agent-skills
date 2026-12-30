"""hook.py：各宿主的攔截輸出、Stop 時的連結檢查，以及沒收拾的技能更新提醒。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import guard
import pytest
from conftest import SCRIPTS, git, write


def hook(mode: str, adapter: str, payload: object, cwd: Path) -> subprocess.CompletedProcess[str]:
    cmd = ["uv", "run", "--quiet", "--no-project", str(SCRIPTS / "hook.py"), mode, "--adapter", adapter]
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(cmd, cwd=cwd, input=text, capture_output=True, encoding="utf-8", check=False)


def write_event(root: Path, tool: str, file: str, content: str | None = None) -> dict[str, object]:
    args = {"file_path": str(root / file)} | ({} if content is None else {"content": content})
    return {"cwd": str(root), "tool_name": tool, "tool_input": args}


@pytest.fixture
def project(root: Path) -> Path:
    path = root / "proj"
    git(root, "init", "-q", str(path))
    write(path / "AGENTS.md", "# Project\n")
    write(path / "skills-lock.json", '{"skills": {"demo": {"source": "acme/skills"}}}')
    return path


@pytest.mark.parametrize(
    ("adapter", "tool", "file", "content", "expected"),
    [
        ("claude", "Write", "CLAUDE.md", "# 規範", '"permissionDecision": "deny"'),
        ("claude", "Write", "CLAUDE.md", "@AGENTS.md\n", None),
        ("claude", "Edit", "AGENTS.md", None, None),
        ("claude", "Write", ".agents/skills/new/SKILL.md", "---\nname: new\n---\n", None),  # 連結還沒建，不擋寫入
        ("gemini", "write_file", ".agents/skills/demo/SKILL.md", "x", '"decision": "deny"'),
        ("cursor", "Write", ".cursorrules", "x", '"permission": "deny"'),
        ("cursor", "Write", "AGENTS.md", "x", '"permission": "allow"'),
    ],
)
def test_guard(project: Path, adapter: str, tool: str, file: str, content: str | None, expected: str | None) -> None:
    r = hook("--guard", adapter, write_event(project, tool, file, content), project)
    assert r.returncode == 0 and (expected in r.stdout if expected else r.stdout == ""), r


def test_guard_plain(project: Path) -> None:
    cmd = ["uv", "run", "--quiet", "--no-project", str(SCRIPTS / "hook.py"), "--guard", "--adapter", "plain"]
    assert subprocess.run([*cmd, "--files", "CLAUDE.md"], cwd=project, capture_output=True, check=False).returncode == 1


def test_guard_reminds_when_it_cannot_judge(project: Path) -> None:
    assert "systemMessage" in hook("--guard", "claude", "not json", project).stdout
    write(project / "skills-lock.json", "{bad json")
    event = write_event(project, "Write", ".agents/skills/demo/SKILL.md", "x")
    assert "systemMessage" in hook("--guard", "claude", event, project).stdout


def test_stop_checks_links(project: Path, root: Path) -> None:
    write(project / ".agents/skills/beta/SKILL.md", "---\nname: beta\n---\n")
    stop = {"cwd": str(project), "hook_event_name": "Stop"}
    r = hook("--stop", "claude", stop, project)
    assert r.returncode == 2 and ".claude/skills/beta" in r.stderr
    again = hook("--stop", "claude", {**stop, "stop_hook_active": True}, project)
    assert again.returncode == 0 and "systemMessage" in again.stdout  # 已續跑過一次：只提醒
    assert "followup_message" in hook("--stop", "cursor", stop, project).stdout
    assert '"decision": "deny"' in hook("--stop", "gemini", stop, project).stdout
    link = project / ".claude/skills/beta"
    link.parent.mkdir(parents=True)
    link.symlink_to(Path("../../.agents/skills/beta"))
    # 全域接線時每個專案都會跑到：沒有技能的專案也要安靜
    for quiet in (project, root):
        done = hook("--stop", "claude", {**stop, "cwd": str(quiet)}, quiet)
        assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


# ---- 沒收拾的技能更新 ----------------------------------------------------------


@pytest.fixture
def clone(root: Path) -> Path:
    """裝了技能 demo、停在預設分支的主工作目錄。"""
    seed = root / "seed"
    git(root, "init", "-q", str(seed))
    write(seed / "skills-lock.json", '{"skills": {"demo": {"source": "acme/skills"}}}')
    write(seed / ".agents/skills/demo/SKILL.md", "v1\n")
    (seed / ".claude/skills").mkdir(parents=True)
    (seed / ".claude/skills/demo").symlink_to(Path("../../.agents/skills/demo"))
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "v1")
    git(root, "clone", "-q", "--bare", str(seed), "origin.git")
    git(root, "clone", "-q", "origin.git", "main")
    return root / "main"


def test_residue_is_a_reminder(clone: Path) -> None:
    write(clone / ".agents/skills/demo/SKILL.md", "v2\n")
    r = hook("--stop", "claude", {"cwd": str(clone), "hook_event_name": "Stop"}, clone)
    assert r.returncode == 0 and "systemMessage" in r.stdout and "update_skills.py" in r.stdout


def test_residue_conditions(clone: Path, root: Path) -> None:
    assert guard.find_update_residue(clone) == []
    write(clone / "other.txt", "x")
    write(clone / ".agents/skills/local/SKILL.md", "x")  # 沒列在鎖定檔
    assert guard.find_update_residue(clone) == []
    write(clone / ".agents/skills/demo/SKILL.md", "v2\n")
    assert guard.find_update_residue(clone) == [".agents/skills/demo/SKILL.md"]

    write(clone / ".agents/maintain-agent-context.json", '{"skill_update_residue": false}')
    assert guard.find_update_residue(clone) == []
    (clone / ".agents/maintain-agent-context.json").unlink()

    git(clone, "worktree", "add", "-q", str(root / "wt"), "-b", "upd")
    write(root / "wt/.agents/skills/demo/SKILL.md", "v3\n")
    assert guard.find_update_residue(root / "wt") == []

    git(clone, "switch", "-q", "-c", "feature")
    assert guard.find_update_residue(clone) == []
    git(clone, "switch", "-q", "trunk")
    git(clone, "remote", "remove", "origin")
    assert guard.find_update_residue(clone) == []
