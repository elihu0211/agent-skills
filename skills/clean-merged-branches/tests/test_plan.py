"""plan.sh：執行當下再確認一次，任何一項和稽核時不同就跳過；不加 --force。"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import audit
import pytest
from conftest import BASH, SYSTEM_PATH, Repo

# BASH 在 macOS 上是內建的 3.2，plan.sh 要在它上面也安全


@pytest.fixture
def tree(repo: Repo, tmp_path: Path) -> Path:
    """停在 local/x（從未推上、tip 在主線上＝SAFE）的乾淨 worktree，路徑含空白。"""
    path = tmp_path.resolve() / "wt with space"
    repo.git("worktree", "add", "-q", str(path), "-b", "local/x", "main")
    return path


@pytest.fixture
def plan(repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_wt: None):
    """`plan()` 稽核並回傳 plan.sh 的路徑。"""

    def write() -> Path:
        monkeypatch.setattr(sys, "argv", ["audit.py", str(repo.path), str(tmp_path / "out")])
        assert audit.main() == 0
        return tmp_path / "out" / "plan.sh"

    return write


def execute(plan: Path, *, path: str = SYSTEM_PATH, cwd: Path | None = None) -> str:
    # UTF-8 地區設定：bash 3.2 在這裡會把緊接變數的全形標點併進變數名
    env = {**os.environ, "PATH": path, "LC_ALL": "en_US.UTF-8"}
    r = subprocess.run([BASH, str(plan)], capture_output=True, encoding="utf-8", errors="replace", cwd=cwd, env=env, check=False)
    return r.stdout + r.stderr


def test_removes_worktree_then_branch(repo: Repo, tree: Path, plan) -> None:
    out = execute(plan())
    assert not tree.exists() and not repo.has_branch("local/x"), out
    assert "FAIL" not in out and "SKIP" not in out


def test_worktree_of_an_unsafe_branch_stays(repo: Repo, tmp_path: Path, plan, prs) -> None:
    """乾淨、沒有佔用的 worktree，只要分支不是 SAFE 就不列入計畫。"""
    repo.branch("feat/x")
    repo.commit("沒有進主幹的工作", x_dot_txt="x\n")
    repo.git("switch", "-q", "main")
    repo.gone("feat/x")
    path = tmp_path.resolve() / "wt"
    repo.git("worktree", "add", "-q", str(path), "feat/x")
    script = plan()
    assert prs.asked() == ["feat/x"] and "remove_wt " + path.as_posix() not in script.read_text(encoding="utf-8")
    assert "OK" not in execute(script) and path.is_dir() and repo.has_branch("feat/x")


def test_running_twice_is_harmless(repo: Repo, tree: Path, plan) -> None:
    script = plan()
    execute(script)
    out = execute(script)
    assert "SKIP local/x：本機分支已不存在" in out and "OK" not in out


def test_branch_moved_after_audit(repo: Repo, plan) -> None:
    repo.git("branch", "local/x", "main")
    script = plan()
    repo.git("switch", "-q", "local/x")
    repo.commit("稽核之後才長出來的工作", late_dot_txt="late\n")
    repo.git("switch", "-q", "main")
    assert "SKIP local/x：tip 已從" in execute(script)
    assert repo.has_branch("local/x")


def test_worktree_dirty_after_audit(repo: Repo, tree: Path, plan) -> None:
    script = plan()
    (tree / "notes.txt").write_text("only copy\n", encoding="utf-8")
    out = execute(script)
    assert f"SKIP worktree {tree.as_posix()}：有 1 個未提交變更" in out and "SKIP local/x：worktree" in out
    assert (tree / "notes.txt").exists() and repo.has_branch("local/x")


def test_worktree_committed_after_audit(repo: Repo, tree: Path, plan) -> None:
    script = plan()
    repo.git("commit", "-q", "--allow-empty", "-m", "稽核之後", cwd=tree)
    assert f"SKIP worktree {tree.as_posix()}：HEAD 已從" in execute(script)
    assert tree.exists() and repo.has_branch("local/x")


def test_shell_inside_the_worktree(repo: Repo, tree: Path, plan) -> None:
    assert "目前 shell 就在這棵樹裡" in execute(plan(), cwd=tree)
    assert tree.exists()


@pytest.mark.parametrize("audit_cmd", ["false", "/nonexistent/python", "sh -c 'exit 2'"])
def test_failed_check_counts_as_busy(repo: Repo, tree: Path, plan, audit_cmd: str) -> None:
    """判定程式崩潰（Python 的結束碼是 1）、找不到、參數錯誤：都不是「沒有佔用」。"""
    script = plan()
    script.write_text(_with_audit(script.read_text(encoding="utf-8"), audit_cmd), encoding="utf-8")
    assert "佔用判定失敗" in execute(script)
    assert tree.exists() and repo.has_branch("local/x")


def _with_audit(text: str, command: str) -> str:
    return "\n".join(f"AUDIT=({command})" if ln.startswith("AUDIT=(") else ln for ln in text.split("\n"))


@pytest.mark.parametrize("tool", ["git", "wt"])
def test_untracked_files_stop_the_removal_itself(repo: Repo, tree: Path, plan, tool: str) -> None:
    """判定之後才出現的未追蹤檔，靠移除指令自己拒絕；使用者把未追蹤檔設成不顯示也一樣。"""
    if tool == "wt" and shutil.which("wt", path=os.defpath + ":" + os.environ.get("HOMEBREW_PREFIX", "/opt/homebrew") + "/bin") is None:
        pytest.skip("這台機器沒有 wt")
    script = plan()
    script.write_text(_with_audit(script.read_text(encoding="utf-8"), "sh -c 'exit 3'"), encoding="utf-8")
    repo.git("config", "status.showUntrackedFiles", "no")
    (tree / "notes.txt").write_text("only copy\n", encoding="utf-8")
    extra = f"{os.pathsep}{os.environ.get('HOMEBREW_PREFIX', '/opt/homebrew')}/bin" if tool == "wt" else ""
    out = execute(script, path=SYSTEM_PATH + extra)
    assert (tree / "notes.txt").exists() and "FAIL" in out, out
    assert repo.has_branch("local/x")


def test_uses_wt_when_available(repo: Repo, tree: Path, plan, tmp_path: Path) -> None:
    """經 wt remove 移除，它的 post-remove hook 才會跑；分支只由 del_branch（有 tip 守衛）刪。"""
    script, stub = plan(), tmp_path / "stub"
    stub.mkdir()
    (stub / "wt").write_text(
        f'#!/bin/bash\n[ "$1" = remove ] || exit 1\nprintf "%s\\n" "$*" >> "{tmp_path.as_posix()}/wt.log"\n'
        f'git -C "{repo.path.as_posix()}" worktree remove "${{@: -1}}"\n',
        encoding="utf-8", newline="\n",
    )
    (stub / "wt").chmod(0o755)
    execute(script, path=f"{stub}{os.pathsep}{SYSTEM_PATH}")
    call = (tmp_path / "wt.log").read_text(encoding="utf-8")
    assert call.strip() == f"remove -y --foreground --no-delete-branch -C {repo.path.as_posix()} {tree.as_posix()}"
    assert not tree.exists() and not repo.has_branch("local/x")


def test_missing_directory_is_pruned(repo: Repo, tree: Path, plan) -> None:
    shutil.rmtree(tree)
    execute(plan())
    assert tree.as_posix() not in repo.git("worktree", "list")


def test_busy_at_audit_time_becomes_a_comment(repo: Repo, tree: Path, plan) -> None:
    (tree / "notes.txt").write_text("x\n", encoding="utf-8")
    text = plan().read_text(encoding="utf-8")
    assert f"# 稽核時已被擋：{tree.as_posix()}（有 1 個未提交變更）" in text and "\nremove_wt " not in text


def test_ignored_files_are_listed(repo: Repo, tree: Path, plan, capsys: pytest.CaptureFixture[str]) -> None:
    """git 不會為了被忽略的檔案拒絕移除 worktree：要讓人在執行前看到。"""
    (repo.path / ".git/info/exclude").write_text(".env\ncache/\n", encoding="utf-8")
    (tree / ".env").write_text("TOKEN=only-here\n", encoding="utf-8")
    (tree / "cache").mkdir()
    (tree / "cache" / "a").write_text("a", encoding="utf-8")
    text = plan().read_text(encoding="utf-8")
    assert "# 會一併刪掉被 git 忽略的檔案：.env、cache/\nremove_wt " in text
    assert ".env、cache/" in capsys.readouterr().out


@pytest.mark.skipif(os.name == "nt", reason="NTFS 的檔名不能有換行")
def test_newline_in_names_cannot_escape_the_comment(repo: Repo, tree: Path, plan) -> None:
    (repo.path / ".git/info/exclude").write_text("*.log\n", encoding="utf-8")
    (tree / "a\ntouch pwned\n.log").write_text("x", encoding="utf-8")
    script = plan()
    execute(script, cwd=script.parent)
    assert "\ntouch pwned" not in script.read_text(encoding="utf-8")
    assert not (script.parent / "pwned").exists()
