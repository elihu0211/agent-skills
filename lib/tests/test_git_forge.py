"""git_forge：clean-merged-branches 與 open-pull-request 共用的預設主幹偵測。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from git_forge import detect_default_ref  # noqa: E402


def _init_repo_with_remote(tmp_path: Path, branch: str, *, set_origin_head: bool) -> Path:
    bare = tmp_path / "remote.git"
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    subprocess.run(["git", "-C", str(bare), "symbolic-ref", "HEAD", f"refs/heads/{branch}"], check=True)
    subprocess.run(["git", "clone", "-q", str(bare), str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(repo), "switch", "-q", "-c", branch], check=True)
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "init"], check=True)
    subprocess.run(["git", "-C", str(repo), "push", "-q", "-u", "origin", branch], check=True)
    if set_origin_head:
        subprocess.run(["git", "-C", str(repo), "remote", "set-head", "origin", branch], check=True)
    else:
        subprocess.run(["git", "-C", str(repo), "remote", "set-head", "origin", "-d"], check=True)
    return repo


def test_detect_default_ref_overrides(tmp_path: Path) -> None:
    assert detect_default_ref(tmp_path, override="main") == "origin/main"
    assert detect_default_ref(tmp_path, override="upstream/trunk") == "upstream/trunk"


def test_detect_default_ref_origin_head(tmp_path: Path) -> None:
    repo = _init_repo_with_remote(tmp_path, "trunk", set_origin_head=True)
    assert detect_default_ref(repo) == "origin/trunk"


@pytest.mark.parametrize("branch", ["main", "master", "develop"])
def test_detect_default_ref_fallback_candidates(tmp_path: Path, branch: str) -> None:
    repo = _init_repo_with_remote(tmp_path, branch, set_origin_head=False)
    assert detect_default_ref(repo) == f"origin/{branch}"


def test_detect_default_ref_returns_none_without_remote_refs(tmp_path: Path) -> None:
    repo = tmp_path / "empty"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    assert detect_default_ref(repo) is None
