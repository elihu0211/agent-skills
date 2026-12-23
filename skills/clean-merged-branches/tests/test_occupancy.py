"""worktree 佔用：每個訊號單獨成立時都要擋，過期的訊號不擋，讀不到狀態時當成佔用。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import audit
import pytest
from conftest import Repo
from occupancy import LEASE_DIR, Occupancy


@pytest.fixture
def tree(repo: Repo, tmp_path: Path, no_wt: None) -> Path:
    path = tmp_path.resolve() / "wt"
    repo.git("worktree", "add", "-q", str(path), "-b", "local/x", "main")
    assert Occupancy(path).reason() is None
    return path


def reason(tree: Path) -> str:
    return Occupancy(tree).reason() or ""


def test_missing_path(tree: Path) -> None:
    assert reason(tree.with_name("gone")) == "路徑已不存在"


@pytest.mark.parametrize("sub", ["", "docs"])
def test_shell_inside(tree: Path, monkeypatch: pytest.MonkeyPatch, sub: str) -> None:
    monkeypatch.chdir(tree / sub)
    assert "目前 shell" in reason(tree)


def test_sibling_with_same_prefix_is_not_inside(tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sibling = tree.with_name("wt-2")
    sibling.mkdir()
    monkeypatch.chdir(sibling)
    assert reason(tree) == ""


@pytest.mark.parametrize("show", ["normal", "no"])
def test_uncommitted(repo: Repo, tree: Path, show: str) -> None:
    repo.git("config", "status.showUntrackedFiles", show)
    (tree / "notes.txt").write_text("only copy\n", encoding="utf-8")
    (tree / "code.txt").write_text("changed\n", encoding="utf-8")
    assert reason(tree) == "有 2 個未提交變更"


def test_unreadable_status(repo: Repo, tree: Path) -> None:
    Path(repo.git("rev-parse", "--path-format=absolute", "--git-path", "index", cwd=tree)).write_bytes(b"garbage")
    assert "git status 失敗" in reason(tree)


def test_process_inside(tree: Path) -> None:
    proc = subprocess.Popen([sys.executable, "-c", "import time; print(1, flush=True); time.sleep(60)"], cwd=tree, stdout=subprocess.PIPE)
    try:
        proc.stdout.readline()
        got = reason(tree)
    finally:
        proc.kill()
        proc.wait()
    if not Path("/usr/sbin/lsof").exists() and not Path("/usr/bin/lsof").exists():
        pytest.skip("這台機器沒有 lsof")
    assert got.startswith("行程佔用 ") and str(proc.pid) in got


def test_recent_reflog(tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ACTIVE_WINDOW_SECS", "1800")
    assert reason(tree).startswith("reflog ")


# ---- 租約 -------------------------------------------------------------------


def lease(repo: Repo, worktree: Path, age: int, body: str | None = None) -> None:
    folder = repo.path / ".git" / LEASE_DIR
    folder.mkdir(exist_ok=True)
    path = folder / f"{len(list(folder.iterdir()))}.json"
    path.write_text(body or json.dumps({"session_id": "sess-abcdef", "worktree": str(worktree), "harness": "claude"}), encoding="utf-8")
    stamp = time.time() - age
    os.utime(path, (stamp, stamp))


def test_lease(repo: Repo, tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lease(repo, tree.with_name("other"), 0)
    lease(repo, tree, 0, body="not json")
    lease(repo, tree, 0, body="[]")
    assert reason(tree) == ""
    lease(repo, tree, 100)
    assert "agent 租約（claude session sess-abc" in reason(tree)
    monkeypatch.setenv("LEASE_TTL_SECS", "60")
    assert reason(tree) == ""


# ---- wt 標記 -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("marker", "age", "expected"),
    [
        ("🤖", 5, "agent 執行中"),
        ("🤖", 5000, "可能仍有 session"),
        ("🤖", 99999, ""),  # 超過 STALE_MARKER_SECS：死掉的 session 留下的
        ("💬", 5, ""),
    ],
)
def test_wt_marker(tree: Path, fake_bin, monkeypatch: pytest.MonkeyPatch, marker: str, age: int, expected: str) -> None:
    fake_bin("wt", f"""echo '{json.dumps({"marker": marker, "set_at": time.time() - age}, ensure_ascii=False)}'""")
    monkeypatch.setenv("ACTIVE_WINDOW_SECS", "60")
    old = time.time() - 3600
    log = Path(subprocess.check_output(["git", "rev-parse", "--path-format=absolute", "--git-path", "logs/HEAD"], cwd=tree, encoding="utf-8").strip())
    os.utime(log, (old, old))
    got = reason(tree)
    assert expected in got if expected else got == ""


@pytest.mark.parametrize("output", ["", "not json", "null", "exit"])
def test_wt_without_marker(tree: Path, fake_bin, output: str) -> None:
    fake_bin("wt", "exit 1" if output == "exit" else f"echo '{output}'")
    assert reason(tree) == ""


# ---- audit.py --busy ---------------------------------------------------------


def test_busy_exit_codes(tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["audit.py", "--busy", str(tree)])
    assert audit.main() == 3 and capsys.readouterr().out == ""
    (tree / "notes.txt").write_text("x\n", encoding="utf-8")
    assert audit.main() == 0 and "未提交變更" in capsys.readouterr().out


def test_broken_threshold_never_means_free(tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STALE_MARKER_SECS", "six hours")
    monkeypatch.setattr(sys, "argv", ["audit.py", "--busy", str(tree)])
    with pytest.raises(SystemExit, match="STALE_MARKER_SECS 必須是整數"):
        audit.main()
