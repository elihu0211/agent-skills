"""audit.py：候選、預設分支、PR 查詢與輸出。經 main() 走完整流程，遠端是本機的 bare repo。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import audit
import pytest
from conftest import SCRIPTS, SYSTEM_PATH, Repo


@pytest.fixture
def run(repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], no_wt: None):
    """`run()` 稽核並回傳 JSON 報表；`run(ok=False)` 回傳 stderr。"""

    def call(*args: str, ok: bool = True, path: Path | None = None):
        monkeypatch.setattr(sys, "argv", ["audit.py", "--json", *args, str(path or repo.path), str(tmp_path / "out")])
        code = audit.main()
        out, err = capsys.readouterr()
        assert code == (0 if ok else 1), err
        if ok:
            return json.loads(out)
        assert not out and not (tmp_path / "out" / "plan.sh").exists()
        return err

    return call


def verdicts(report: dict) -> dict[str, str]:
    return {v["branch"]: v["verdict"] for v in report["verdicts"]}


def landed(repo: Repo, prs, branch: str, number: int = 1) -> tuple[str, str]:
    """一支 squash 合併、遠端已刪的分支；回傳 (merge commit, PR head)。"""
    repo.branch(branch)
    head = repo.commit(branch, **{f"f{number}_dot_txt": "x\n"})
    merge = repo.squash(branch)
    repo.publish()
    repo.gone(branch)
    prs(branch, number=number, merge=merge, head=head)
    return merge, head


# ---- 候選 -------------------------------------------------------------------


def test_candidates(repo: Repo, prs, run, tmp_path: Path) -> None:
    landed(repo, prs, "feat/merged")
    repo.branch("feat/open")
    head = repo.commit("審查中", o_dot_txt="o\n")
    prs("feat/open", number=2, merge="", head=head, state="open")
    repo.gone("feat/open")
    repo.branch("local/bookmark")  # 從未推上、tip 在主線上
    repo.branch("local/wip")
    repo.commit("還沒合併的本機工作", wip_dot_txt="wip\n")
    repo.branch("local/pushed-no-u")
    repo.git("push", "-q", "origin", "local/pushed-no-u")
    repo.branch("feat/tracked")
    repo.git("push", "-q", "-u", "origin", "feat/tracked")
    repo.branch("release/v1.2")
    repo.gone("release/v1.2")
    repo.git("switch", "-q", "main")
    repo.advance("主幹又前進", later_dot_txt="later\n")
    repo.publish()

    report = run()
    assert verdicts(report) == {"feat/merged": "SAFE", "feat/open": "NEEDS_HUMAN", "local/bookmark": "SAFE"}
    assert sorted(prs.asked()) == ["feat/merged", "feat/open"]  # 從未推上的分支沒有 PR 可查
    plan = Path(report["plan_sh"]).read_text(encoding="utf-8")
    assert "\ndel_branch feat/merged " in plan and "# #1\n" in plan
    assert "\ndel_branch local/bookmark " in plan and "# 從未推上遠端\n" in plan
    assert "del_branch feat/open" not in plan and "# 跳過分支 feat/open：" in plan

    assert verdicts(run("--limit", "1")) == {"feat/merged": "SAFE"}
    assert run("--limit", "1")["truncated"] == 2
    rows = [ln.split("\t") for ln in (tmp_path / "out/verdict.tsv").read_text(encoding="utf-8").splitlines()]
    assert [r[:3] for r in rows] == [["feat/merged", "1", "SAFE"]]


def test_protected_branches_override(repo: Repo, prs, run, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("keep/bookmark", "develop"):
        repo.git("branch", name, "main")
    monkeypatch.setenv("PROTECTED_BRANCHES_RE", "^keep/")
    assert verdicts(run()) == {"develop": "SAFE"}


def test_broken_protected_pattern_stops(run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROTECTED_BRANCHES_RE", "^(keep")
    assert "PROTECTED_BRANCHES_RE" in run(ok=False)


# ---- 名稱會撞到別的東西 --------------------------------------------------------


@pytest.mark.parametrize("name", ["docs", "v2"])
def test_branch_named_like_directory_or_tag(repo: Repo, prs, run, name: str) -> None:
    landed(repo, prs, name)
    repo.git("tag", "v2", "refs/remotes/origin/main")
    repo.git("switch", "-q", name)
    repo.commit("只在本機", code_dot_txt="l1\nl2\nunpushed\n")
    repo.git("switch", "-q", "main")
    assert verdicts(run()) == {name: "NEEDS_HUMAN"}


def test_tag_named_like_the_remote_branch(repo: Repo, prs, run, monkeypatch: pytest.MonkeyPatch) -> None:
    repo.branch("feat/x")
    head = repo.commit("沒合併的工作", x_dot_txt="x\n")
    repo.gone("feat/x")
    repo.git("tag", "origin/main", "feat/x")
    prs("feat/x", number=1, merge=head, head=head)
    assert verdicts(run()) == {"feat/x": "NEEDS_HUMAN"}
    monkeypatch.setenv("DEFAULT_BRANCH", "origin/main")
    assert verdicts(run()) == {"feat/x": "NEEDS_HUMAN"}


# ---- 遠端與預設分支 -----------------------------------------------------------


def test_default_branch_comes_from_the_remote(repo: Repo, prs, run) -> None:
    repo.git("branch", "-m", "main", "trunk")
    repo.git("push", "-q", "origin", "trunk")
    repo.git("symbolic-ref", "HEAD", "refs/heads/trunk", cwd=repo.path.parent / "origin.git")
    repo.git("branch", "local/bookmark", "trunk")
    report = run()  # 本機的 origin/HEAD 還指著 main
    assert report["default_branch"] == "origin/trunk"
    assert verdicts(report) == {"local/bookmark": "SAFE"}


def test_unknown_default_branch_is_not_guessed(repo: Repo, run) -> None:
    repo.git("symbolic-ref", "HEAD", "refs/heads/unborn", cwd=repo.path.parent / "origin.git")
    repo.git("remote", "set-head", "origin", "-d")
    assert "DEFAULT_BRANCH" in run(ok=False)


def test_fork_workflow_fetches_both_remotes(repo: Repo, prs, run, monkeypatch: pytest.MonkeyPatch) -> None:
    root = repo.path.parent
    repo.git("clone", "-q", "--bare", str(root / "origin.git"), str(root / "upstream.git"))
    repo.git("remote", "add", "upstream", str(root / "upstream.git"))
    merge, _ = landed(repo, prs, "feat/x")
    repo.git("push", "-q", "upstream", "main")
    repo.git("push", "-q", "origin", "--force", f"{merge}^:refs/heads/main")  # fork 的 main 落後
    repo.git("push", "-q", "-u", "origin", "feat/x")
    repo.git("push", "-q", str(root / "origin.git"), "--delete", "feat/x")
    monkeypatch.setenv("DEFAULT_BRANCH", "upstream/main")
    assert verdicts(run()) == {"feat/x": "SAFE"}


def test_fetch_failure_stops(repo: Repo, run) -> None:
    repo.git("remote", "set-url", "origin", str(repo.path.parent / "gone.git"))
    assert "git fetch origin 失敗" in run(ok=False)


def test_not_a_repo(tmp_path: Path, run) -> None:
    assert "不是 git repo" in run(ok=False, path=tmp_path)


# ---- PR head 只在平台上 --------------------------------------------------------


@pytest.mark.parametrize(("keep", "expected"), [(True, "SAFE"), (False, "NEEDS_HUMAN")])
def test_head_pushed_by_someone_else(repo: Repo, prs, run, keep: bool, expected: str) -> None:
    repo.branch("feat/x")
    mine = repo.commit("我的 commit", x_dot_txt="x\n")
    head = repo.commit("平台上才有的 commit", server_dot_txt="server\n")
    prs("feat/x", number=8, merge=repo.squash("feat/x"), head=head)
    repo.publish()
    if keep:
        repo.git("push", "-q", "origin", f"{head}:refs/pull/8/head")
    # 換成一份沒有那顆 commit 的 clone
    clone = Repo(repo.path.parent / "clone")
    repo.git("push", "-q", "origin", f"{mine}:refs/heads/feat/x")
    repo.git("clone", "-q", str(repo.path.parent / "origin.git"), str(clone.path))
    clone.git("branch", "-q", "feat/x", "origin/feat/x")
    repo.git("push", "-q", "origin", "--delete", "feat/x")
    assert verdicts(run(path=clone.path)) == {"feat/x": expected}


# ---- gh ---------------------------------------------------------------------


@pytest.fixture
def gh_repo(repo: Repo, prs, run, fake_bin, monkeypatch: pytest.MonkeyPatch):
    """一支 squash 合併的分支，PR 改由假的 gh 回答；回傳 (repo, merge, head)。"""
    merge, head = landed(repo, prs, "feat/x", number=9)
    monkeypatch.delenv("PR_QUERY")
    monkeypatch.setenv("PATH", f"{fake_bin('noop', '').parent}{os.pathsep}{SYSTEM_PATH}")
    return repo, merge, head


def test_gh_answer_drives_the_verdict(gh_repo, run, fake_bin) -> None:
    _, merge, head = gh_repo
    prs = [
        {"number": 77, "state": "MERGED", "mergeCommit": {"oid": merge}, "headRefOid": head, "title": "t"},
        {"number": 78, "state": "CLOSED", "mergeCommit": None, "headRefOid": head, "title": "同名、關掉沒合併"},
    ]
    fake_bin("gh", f"[ \"$1\" = pr ] || {{ echo '{{}}'; exit 0; }}\necho \"$*\" | grep -q -- '--head feat/x' || exit 9\necho '{json.dumps(prs)}'")
    (row,) = run()["verdicts"]
    assert (row["verdict"], row["number"], row["merge_commit_sha"]) == ("SAFE", "77", merge)


@pytest.mark.parametrize(
    ("script", "reason"),
    [
        ("echo 'To get started with GitHub CLI, please run:  gh auth login' >&2; exit 4", "gh auth login"),
        ("printf '404 Not Found'", "不是 JSON"),
        ("echo '{}'", "不是 JSON 陣列"),
        ("echo '[]'", "查無 PR"),
    ],
)
def test_gh_failure_is_not_a_missing_pr(gh_repo, run, fake_bin, script: str, reason: str) -> None:
    fake_bin("gh", f'[ "$1" = repo ] && exit 0\n{script}')
    (row,) = run()["verdicts"]
    assert row["verdict"] == "NEEDS_HUMAN" and reason in row["note"]


def test_stops_before_asking_when_not_github(gh_repo, run, fake_bin, tmp_path: Path) -> None:
    fake_bin("gh", f'echo "$*" >> "{tmp_path}/calls"\necho "none of the git remotes point to a known GitHub host" >&2; exit 1')
    assert "只支援 GitHub" in run(ok=False)
    assert "pr list" not in (tmp_path / "calls").read_text(encoding="utf-8")


def test_gh_not_installed(gh_repo, run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if os.name == "nt":  # Git 的 cmd 目錄只有 git；symlink 需要額外權限
        only_git = Path(shutil.which("git")).parent
    else:
        only_git = tmp_path / "only-git"  # 系統目錄裡可能也有 gh
        only_git.mkdir()
        (only_git / "git").symlink_to(shutil.which("git"))
    monkeypatch.setenv("PATH", str(only_git))
    assert "找不到 gh" in run(ok=False)


def test_mainline_branch_needs_no_gh(gh_repo, run) -> None:
    repo, *_ = gh_repo
    repo.git("branch", "-qD", "feat/x")
    repo.git("branch", "feat/ff", "main")
    repo.gone("feat/ff")
    assert verdicts(run()) == {"feat/ff": "SAFE"}


# ---- 命令列 ------------------------------------------------------------------


def test_text_report_and_help_run_as_a_script(repo: Repo, prs, tmp_path: Path) -> None:
    landed(repo, prs, "feat/x")
    repo.git("worktree", "add", "-q", str(tmp_path / "wt"), "feat/x")
    cmd = ["uv", "run", "--quiet", "--no-project", str(SCRIPTS / "audit.py")]
    text = subprocess.run([*cmd, str(repo.path), str(tmp_path / "out")], capture_output=True, encoding="utf-8", check=False)
    assert text.returncode == 0, text.stderr
    assert "feat/x" in text.stdout and "沒有佔用訊號" in text.stdout and "plan.sh" in text.stdout
    assert "DEFAULT_BRANCH" in subprocess.run([*cmd, "--help"], capture_output=True, encoding="utf-8", check=True).stdout
