"""git_forge：遠端、預設分支、受保護分支、git 別名與 gh 查詢。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import git_forge  # noqa: E402
from git_forge import RemoteBranch, default_branch, default_remote, git_aliases, protected_pattern  # noqa: E402


POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="假的 gh 是 shell 腳本")


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


@pytest.fixture(autouse=True)
def isolated_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "gitconfig"
    config.write_text("[user]\n\tname = t\n\temail = t@example.com\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("PROTECTED_BRANCHES_RE", raising=False)


@pytest.fixture
def cloned(tmp_path: Path) -> Path:
    """預設分支叫 trunk 的遠端，以及它的 clone。"""
    seed, bare, repo = tmp_path / "seed", tmp_path / "remote.git", tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "trunk", str(seed))
    git(seed, "commit", "-q", "--allow-empty", "-m", "init")
    git(seed, "branch", "main")  # 名稱像預設分支，但不是
    git(tmp_path, "clone", "-q", "--bare", str(seed), str(bare))
    git(tmp_path, "clone", "-q", str(bare), str(repo))
    return repo


def test_reads_local_record(cloned: Path) -> None:
    found = default_branch(cloned)
    assert found == RemoteBranch("origin", "trunk")
    assert (str(found), found.ref) == ("origin/trunk", "refs/remotes/origin/trunk")


def test_does_not_guess_by_name(cloned: Path) -> None:
    git(cloned, "remote", "set-head", "origin", "-d")
    assert default_branch(cloned) is None
    assert default_branch(cloned, ask_remote=True) == RemoteBranch("origin", "trunk")


def test_remote_answer_wins_over_stale_record(cloned: Path, tmp_path: Path) -> None:
    git(tmp_path / "remote.git", "symbolic-ref", "HEAD", "refs/heads/main")
    assert default_branch(cloned) == RemoteBranch("origin", "trunk")
    assert default_branch(cloned, ask_remote=True) == RemoteBranch("origin", "main")


def test_unreachable_remote_falls_back_to_record(cloned: Path, tmp_path: Path) -> None:
    git(cloned, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    assert default_branch(cloned, ask_remote=True) == RemoteBranch("origin", "trunk")


def test_remote_not_named_origin(cloned: Path, tmp_path: Path) -> None:
    git(cloned, "remote", "rename", "origin", "upstream")
    assert default_branch(cloned, ask_remote=True) == RemoteBranch("upstream", "trunk")
    git(cloned, "remote", "add", "fork", str(tmp_path / "fork.git"))
    assert default_remote(cloned) is None and default_branch(cloned) is None
    assert default_branch(cloned, override="upstream/trunk") == RemoteBranch("upstream", "trunk")


@pytest.mark.parametrize(
    ("override", "name"),
    [
        ("main", "main"),
        ("origin/main", "main"),
        ("refs/remotes/origin/main", "main"),
        ("release/1.0", "release/1.0"),  # 斜線前不是遠端名：整串是分支名
    ],
)
def test_override(cloned: Path, override: str, name: str) -> None:
    assert default_branch(cloned, override=override) == RemoteBranch("origin", name)


def test_no_remote(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "main", str(tmp_path / "solo"))
    assert default_branch(tmp_path / "solo", ask_remote=True) is None
    assert default_branch(tmp_path / "solo", override="main") is None


def test_protected_pattern(monkeypatch: pytest.MonkeyPatch) -> None:
    default = protected_pattern()
    assert all(default.search(b) for b in ("main", "master", "develop", "staging", "release", "release/1", "release-1"))
    assert not any(default.search(b) for b in ("feat/main", "releases", "main-fix"))
    monkeypatch.setenv("PROTECTED_BRANCHES_RE", "^prod$")
    assert protected_pattern().search("prod") and not protected_pattern().search("main")
    monkeypatch.setenv("PROTECTED_BRANCHES_RE", "^(prod")
    with pytest.raises(ValueError, match="PROTECTED_BRANCHES_RE"):
        protected_pattern()


def test_git_aliases(cloned: Path) -> None:
    assert git_aliases(cloned) == {}
    git(cloned, "config", "alias.bd", "branch -D")
    git(cloned, "config", "alias.nuke.command", "!git push\n--delete")
    assert git_aliases(cloned) == {"bd": "branch -D", "nuke": "!git push\n--delete"}


def _fake_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str) -> None:
    exe = tmp_path / "bin" / "gh"
    exe.parent.mkdir()
    exe.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{exe.parent}:/usr/bin:/bin")


@POSIX_ONLY
def test_branch_rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_gh(tmp_path, monkeypatch, 'printf \'[{"type":"pull_request","path":"%s"}]\' "$2"')
    rules = git_forge.branch_rules(tmp_path, "release/1.0")
    assert rules == [{"type": "pull_request", "path": "repos/{owner}/{repo}/rules/branches/release%2F1.0?per_page=100"}]


@POSIX_ONLY
@pytest.mark.parametrize("script", ["echo 'HTTP 403' >&2; exit 1", "echo '<html>'", "echo '{\"message\":\"x\"}'"])
def test_branch_rules_unknown_is_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str) -> None:
    _fake_gh(tmp_path, monkeypatch, script)
    assert git_forge.branch_rules(tmp_path, "main") is None


@POSIX_ONLY
def test_github_problem(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_gh(tmp_path, monkeypatch, "echo 'none of the git remotes point to a known GitHub host' >&2; exit 1")
    assert "known GitHub host" in (git_forge.github_problem(tmp_path) or "")
    (tmp_path / "bin" / "gh").write_text("#!/bin/sh\nsleep 5\n", encoding="utf-8")
    assert "沒有回應" in (git_forge.github_problem(tmp_path, timeout=0.2) or "")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert git_forge.github_problem(tmp_path) == git_forge.GH_MISSING
