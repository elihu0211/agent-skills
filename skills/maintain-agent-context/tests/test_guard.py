"""guard.py：指示檔、安裝副本與逐技能連結的規則，以及文件裡的 CI 指令。"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import guard
import pytest
from conftest import BASH, SCRIPTS, SKILL, git, write

LOCK = json.dumps({"version": 2, "skills": {"demo-skill": {"source": "acme/agent-skills"}}})
LOCKED = ".agents/skills/demo-skill/SKILL.md"


def codes(root: Path, *files: str, content: str | None = None) -> list[str]:
    return [i["code"] for f in files for i in guard.check_target(root / f, root, content)]


@pytest.fixture
def project(root: Path) -> Path:
    path = root / "proj"
    write(path / "AGENTS.md", "# Project\n")
    write(path / "skills-lock.json", LOCK)
    return path


# ---- 指示檔 ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("file", "expected"),
    [
        ("CLAUDE.md", ["shadow-claude-md"]),
        (".claude/CLAUDE.md", ["shadow-claude-md"]),
        ("pkg/CLAUDE.md", ["shadow-claude-md"]),  # 上層的 AGENTS.md 也會被蓋過
        (".cursorrules", ["legacy-cursorrules"]),
        ("CLAUDE.local.md", ["claude-local-md"]),
        (LOCKED, ["locked-skill-copy"]),
        (".agents/skills/demo-skill/references/x.md", ["locked-skill-copy"]),
        ("AGENTS.md", []),
        (".cursor/rules/api.mdc", []),
        (".agents/skills/local-only/SKILL.md", []),
        (".agents/skills/version/SKILL.md", []),  # 鎖定檔的頂層鍵不是技能名
        ("../home/.claude/CLAUDE.md", []),  # 專案外的個人設定
    ],
)
def test_check_target(project: Path, file: str, expected: list[str]) -> None:
    assert codes(project, file) == expected


@pytest.mark.parametrize(
    ("file", "expected"), [("CLAUDE.md", 0), (".cursorrules", 1), ("CLAUDE.local.md", 1)]
)
def test_project_without_agents_md(root: Path, file: str, expected: int) -> None:
    assert len(codes(root, file)) == expected


def test_dot_claude_agents_md_counts(root: Path) -> None:
    write(root / ".claude/AGENTS.md", "# x\n")
    assert codes(root, "CLAUDE.md") == ["shadow-claude-md"]


@pytest.mark.parametrize(
    ("file", "text", "allowed"),
    [
        ("CLAUDE.md", "@AGENTS.md\n\n# Claude 專屬補充\n", True),
        ("CLAUDE.md", "\n@./AGENTS.md\n", True),
        (".claude/CLAUDE.md", "@../AGENTS.md\n", True),
        ("CLAUDE.md", "# 規範\n@AGENTS.md\n", False),
        ("CLAUDE.md", "@README.md\n", False),
        ("CLAUDE.md", "@other/AGENTS.md\n", False),  # 不是被它蓋過的那一份
        ("CLAUDE.md", "", False),
    ],
)
@pytest.mark.parametrize("on_disk", [True, False], ids=["編輯既有檔", "整檔寫入"])
def test_adapter_file(project: Path, file: str, text: str, allowed: bool, on_disk: bool) -> None:
    write(project / "README.md", "x")
    write(project / "other/AGENTS.md", "x")
    if on_disk:
        write(project / file, text)
    assert codes(project, file, content=None if on_disk else text) == ([] if allowed else ["shadow-claude-md"])


def test_allow_claude_md(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOW_CLAUDE_MD", "1")
    assert codes(project, "CLAUDE.md") == []
    monkeypatch.delenv("ALLOW_CLAUDE_MD")
    write(project / ".agents/maintain-agent-context.json", '{"allow_claude_md": true}')
    assert codes(project, "CLAUDE.md", "CLAUDE.local.md") == ["claude-local-md"]


# ---- 逐技能連結 ---------------------------------------------------------------


@pytest.fixture
def linked(root: Path) -> Path:
    """技能 alpha 連結正確的 git 專案；`notes` 沒有 SKILL.md，不算技能。"""
    path = root / "links"
    write(path / ".agents/skills/alpha/SKILL.md", "---\nname: alpha\n---\n")
    write(path / ".agents/skills/notes/README.md", "x")
    git(root, "init", "-q", str(path))
    (path / ".claude/skills").mkdir(parents=True)
    (path / ".claude/skills/alpha").symlink_to(Path("../../.agents/skills/alpha"))
    return path


def link_codes(path: Path) -> list[str]:
    return [i["code"] for i in guard.check_skill_links(path)]


def test_links_ok(linked: Path, root: Path) -> None:
    assert link_codes(linked) == [] and link_codes(root) == []


def test_missing_and_dangling(linked: Path) -> None:
    link = linked / ".claude/skills/alpha"
    link.unlink()
    (issue,) = guard.check_skill_links(linked)
    assert issue["code"] == "missing-skill-link"
    # 訊息裡的指令要能直接用
    subprocess.run([BASH, "-c", re.search(r"`(mkdir [^`]+)`", issue["message"]).group(1)], cwd=linked, check=True)
    assert link_codes(linked) == []
    (linked / ".claude/skills/gone").symlink_to(Path("../../.agents/skills/gone"))
    assert link_codes(linked) == ["dangling-skill-link"]


def test_wrong_links(linked: Path) -> None:
    link, real = linked / ".claude/skills/alpha", linked / ".agents/skills/alpha"
    link.unlink()
    link.symlink_to(real)  # 絕對路徑，換一台機器就斷
    assert link_codes(linked) == ["wrong-skill-link"]
    link.unlink()
    shutil.copytree(real, link)
    assert link_codes(linked) == ["wrong-skill-link"]


def test_whole_directory_link(linked: Path) -> None:
    shutil.rmtree(linked / ".claude/skills")
    (linked / ".claude/skills").symlink_to(Path("../.agents/skills"))
    assert link_codes(linked) == ["whole-skills-dir-link"]


def test_ignored_link(linked: Path) -> None:
    write(linked / ".git/info/exclude", ".claude/\n")
    assert link_codes(linked) == ["ignored-skill-link"]
    git(linked, "add", "-f", ".claude/skills/alpha")
    assert link_codes(linked) == []


def test_links_can_be_turned_off(linked: Path) -> None:
    (linked / ".claude/skills/alpha").unlink()
    write(linked / ".agents/maintain-agent-context.json", '{"claude_skill_links": false}')
    assert link_codes(linked) == []


# ---- 命令列 ------------------------------------------------------------------


def cli(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    cmd = ["uv", "run", "--quiet", "--no-project", str(SCRIPTS / "guard.py"), "--root", str(root), *args]
    return subprocess.run(cmd, capture_output=True, encoding="utf-8", check=False)


def test_cli(project: Path, linked: Path) -> None:
    r = cli(project, "--json", "CLAUDE.md", LOCKED)
    data = json.loads(r.stdout)
    assert r.returncode == 1 and data["ok"] is False
    assert [i["code"] for i in data["issues"]] == ["shadow-claude-md", "locked-skill-copy"]
    assert "acme/agent-skills" in data["issues"][1]["message"]
    assert cli(project, "AGENTS.md").returncode == 0
    (linked / ".claude/skills/alpha").unlink()
    assert cli(linked).returncode == cli(linked, "AGENTS.md").returncode == 1  # 有沒有列檔案都檢查連結


def test_cli_reports_a_broken_lock_file(project: Path) -> None:
    write(project / "skills-lock.json", "{bad json")
    r = cli(project, LOCKED)
    assert r.returncode == 2 and "skills-lock.json" in r.stderr


def test_documented_ci_commands(root: Path) -> None:
    """取 integration.md〈獨立 CLI 與 CI〉的第一個 bash 區塊，在裝了本技能的專案根照跑。"""
    section = (SKILL / "references/integration.md").read_text(encoding="utf-8").split("\n## 獨立 CLI 與 CI", 1)[1]
    block = re.search(r"```bash\n(.*?)```", section, re.DOTALL).group(1)
    project, name = root / "ci", "maintain-agent-context"
    installed = project / ".agents/skills" / name
    (installed / "scripts").mkdir(parents=True)
    for source in SCRIPTS.glob("*.py"):
        shutil.copy2(source, installed / "scripts")
    shutil.copy2(SKILL / "SKILL.md", installed)
    link = project / ".claude/skills" / name
    link.parent.mkdir(parents=True)
    link.symlink_to(Path(f"../../.agents/skills/{name}"))
    write(project / "AGENTS.md", "# Project\n")
    git(root, "init", "-q", str(project))

    def passes() -> bool:
        git(project, "add", "-A")
        return subprocess.run([BASH, "-eo", "pipefail", "-c", block], cwd=project, capture_output=True, check=False).returncode == 0

    assert passes()
    write(project / "CLAUDE.md", "# 規範\n")
    assert not passes()
    write(project / "CLAUDE.md", "@AGENTS.md\n")
    write(project / "my pkg/CLAUDE.md", "@../AGENTS.md\n")
    assert passes()
    (project / "CLAUDE.md").unlink()
    (project / "my pkg/CLAUDE.md").unlink()
    link.unlink()
    assert not passes()  # 沒有任何指示檔可列時，仍檢查逐技能連結
