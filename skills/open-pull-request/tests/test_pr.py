"""pr.py：平台的規定從 gh 查、查不到就說查不到；沒有必要 check 時不下 auto-merge。"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pr
import pytest
from conftest import SCRIPTS, FakeGh, git

RULES = "api repos/{owner}/{repo}/rules/branches/trunk"
BRANCH = "api repos/{owner}/{repo}/branches/trunk"


@pytest.fixture
def run(repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    """`run("inspect")` 回傳 JSON；`run(…, ok=False)` 回傳 stderr。"""

    def call(*args: str, ok: bool = True):
        monkeypatch.setattr(sys, "argv", ["pr.py", *args, "--repo", str(repo), "--json"])
        code = pr.main()
        out, err = capsys.readouterr()
        assert code == (0 if ok else 1), err
        return json.loads(out) if ok else err

    return call


# ---- inspect ----------------------------------------------------------------


def test_inspect(repo: Path, gh: FakeGh, run) -> None:
    git(repo, "commit", "-q", "--allow-empty", "-m", "feat: x")
    git(repo, "push", "-q", "origin", "HEAD~1:refs/heads/tmp")
    other = git(repo, "commit-tree", "HEAD^{tree}", "-p", "trunk", "-m", "別人的 commit")
    git(repo, "push", "-q", "origin", f"{other}:refs/heads/trunk")
    (repo / "note.md").write_text("x", encoding="utf-8")
    d = run("inspect")
    assert (d["branch"], d["default_branch"], d["base_ref"]) == ("feat/x", "trunk", "origin/trunk")
    assert len(d["commits_ahead"]) == 1 and d["commits_behind"] == 1  # 先 fetch，才看得到遠端的新 commit
    assert d["dirty_files"] == ["?? note.md"]
    assert d["merge_methods"] == ["squash", "merge", "rebase"] and d["required_checks"] == ["ci"]
    assert (d["merge_queue"], d["auto_merge_allowed"], d["delete_branch_on_merge"]) == (False, True, True)


def test_default_branch_is_the_platforms_answer(repo: Path, gh: FakeGh, run) -> None:
    git(repo, "push", "-q", "origin", "trunk:refs/heads/next")
    gh.reply("repo view", {"nameWithOwner": "acme/demo", "defaultBranchRef": {"name": "next"}})
    assert run("inspect")["default_branch"] == "next"  # 本機的 origin/HEAD 仍是 trunk


def test_base_repo_remote_in_a_fork(repo: Path, gh: FakeGh, run, tmp_path: Path) -> None:
    fork = tmp_path / "github.com" / "me" / "demo.git"
    git(repo, "clone", "-q", "--bare", str(repo), str(fork))
    git(repo, "remote", "rename", "origin", "upstream")
    git(repo, "remote", "add", "origin", str(fork))
    assert run("inspect")["base_ref"] == "upstream/trunk"


def test_templates(repo: Path, gh: FakeGh, run) -> None:
    for name in (".github/Pull_Request_Template.md", ".github/PULL_REQUEST_TEMPLATE/bug.md", "docs/pull_request_template.md"):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text("## 摘要\n", encoding="utf-8")
    assert run("inspect")["templates"] == [  # 實際檔名，不分大小寫的檔案系統上也只列一次
        ".github/PULL_REQUEST_TEMPLATE/bug.md", ".github/Pull_Request_Template.md", "docs/pull_request_template.md",
    ]  # fmt: skip


def test_policy_combines_rulesets_and_classic_protection(repo: Path, gh: FakeGh, run) -> None:
    gh.reply(RULES, [
        {"type": "pull_request", "parameters": {"allowed_merge_methods": ["merge", "squash"]}},
        {"type": "required_linear_history"},
        {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "lint"}]}},
        {"type": "merge_queue", "parameters": {"merge_method": "SQUASH"}},
    ])  # fmt: skip
    gh.reply(BRANCH, {"protection": {"required_status_checks": {"contexts": ["test", "lint"]}}})
    d = run("inspect")
    assert d["merge_methods"] == ["squash"] and d["required_checks"] == ["lint", "test"] and d["merge_queue"] is True


def test_unknown_is_not_reported_as_none(repo: Path, gh: FakeGh, run) -> None:
    gh.fail(RULES, "HTTP 403")
    gh.fail("api repos/{owner}/{repo}", "HTTP 403")
    d = run("inspect")
    assert d["required_checks"] is None and d["merge_queue"] is None and d["auto_merge_allowed"] is None


def test_not_github(repo: Path, gh: FakeGh, run) -> None:
    gh.fail("repo view", "none of the git remotes configured for this repository point to a known GitHub host.")
    assert "只支援 GitHub" in run("inspect", ok=False)


@pytest.mark.parametrize("args", [("inspect",), ("status", "--id", "42"), ("create", "--title", "t")])
def test_gh_not_installed(repo: Path, run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: tuple[str, ...]) -> None:
    real = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None if name == "gh" else real(name, *a, **k))
    assert "找不到 gh" in run(*args, ok=False)


# ---- create -----------------------------------------------------------------


def test_create(repo: Path, gh: FakeGh, run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    body = tmp_path.resolve() / "elsewhere" / "body.md"
    body.parent.mkdir()
    body.write_text("內文\n", encoding="utf-8")
    monkeypatch.chdir(body.parent)  # 相對路徑以下指令的位置解讀，不是 repo 根
    assert run("create", "--title", "feat: x", "--body-file", "body.md", "--draft")["url"].endswith("/42")
    assert gh.sent("pr", "create") == [
        ["pr", "create", "--base", "trunk", "--head", "feat/x", "--title", "feat: x", "--body-file", str(body), "--draft"]
    ]
    assert "找不到內文檔案" in run("create", "--title", "t", "--body-file", "nope.md", ok=False)


def test_create_refuses_from_the_target_branch(repo: Path, gh: FakeGh, run) -> None:
    git(repo, "switch", "-q", "trunk")
    assert "git switch -c" in run("create", "--title", "t", ok=False)
    git(repo, "switch", "-q", "--detach")
    assert "detached" in run("create", "--title", "t", ok=False)
    assert not gh.sent("pr", "create")


# ---- auto-merge -------------------------------------------------------------


def merge_flags(gh: FakeGh) -> list[str]:
    (call,) = gh.sent("pr", "merge")
    return call[3:]


def test_auto_merge_binds_head_and_rechecks(repo: Path, gh: FakeGh, run) -> None:
    d = run("auto-merge")
    head = git(repo, "rev-parse", "HEAD")
    # 不帶 --delete-branch：gh 立刻合併時會連本機分支、甚至別的 worktree 一起刪
    assert merge_flags(gh) == ["--auto", "--squash", "--match-head-commit", head]
    assert (d["id"], d["state"], d["auto_merge_active"], d["merge_status"]) == ("42", "open", True, "BLOCKED")


@pytest.mark.parametrize(
    ("allowed", "asked", "flag"),
    [
        (["merge"], [], "--merge"),
        (["rebase"], [], "--rebase"),
        (["squash", "merge"], [], "--squash"),
        (["squash", "merge"], ["--strategy", "merge"], "--merge"),
        (["merge", "rebase"], [], None),  # 分不出該用哪個：要人指定
        (["merge", "rebase"], ["--strategy", "squash"], None),  # 不允許的方式
    ],
)
def test_strategy(repo: Path, gh: FakeGh, run, allowed: list[str], asked: list[str], flag: str | None) -> None:
    fields = {"squash": "squashMergeAllowed", "merge": "mergeCommitAllowed", "rebase": "rebaseMergeAllowed"}
    gh.reply("repo view", {"nameWithOwner": "acme/demo", **{f: m in allowed for m, f in fields.items()}})
    if flag is None:
        assert "merge、rebase" in run("auto-merge", *asked, ok=False).replace("rebase、merge", "merge、rebase")
        assert not gh.sent("pr", "merge")
    else:
        run("auto-merge", *asked)
        assert merge_flags(gh)[1] == flag


def test_merge_queue_decides_the_method(repo: Path, gh: FakeGh, run) -> None:
    gh.reply(RULES, [
        {"type": "merge_queue", "parameters": {}},
        {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "ci"}]}},
    ])  # fmt: skip
    gh.reply("api repos/{owner}/{repo}", {"allow_auto_merge": False})
    assert run("auto-merge")["strategy"] == "merge queue"
    assert merge_flags(gh)[:2] == ["--auto", "--match-head-commit"]


@pytest.mark.parametrize("known", [True, False])
def test_refuses_without_required_checks(repo: Path, gh: FakeGh, run, known: bool) -> None:
    gh.reply(RULES, []) if known else gh.fail(RULES, "HTTP 403")
    assert ("沒有必要的" if known else "查不到必要的") in run("auto-merge", ok=False)
    assert not gh.sent("pr", "merge")
    run("auto-merge", "--allow-no-required-checks")
    assert merge_flags(gh)[0] == "--auto"


def test_refuses_draft_and_disabled_auto_merge(repo: Path, gh: FakeGh, run) -> None:
    gh.reply("api repos/{owner}/{repo}", {"allow_auto_merge": False})
    assert "沒有開放 auto-merge" in run("auto-merge", ok=False)
    gh.reply("pr view", {"number": 42, "baseRefName": "trunk", "isDraft": True})
    assert "draft" in run("auto-merge", ok=False)
    assert not gh.sent("pr", "merge")


# ---- status -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("buckets", "expected"),
    [
        (["pass", "skipping"], "pass"),
        (["pass", "pending"], "pending"),
        (["pass", "cancel"], "cancel"),
        (["pending", "fail"], "fail"),
    ],
)
def test_status(repo: Path, gh: FakeGh, run, buckets: list[str], expected: str) -> None:
    gh.reply("pr checks", [{"name": f"job-{b}", "state": "X", "bucket": b, "link": ""} for b in buckets])
    d = run("status")
    assert d["pipeline_status"] == expected and d["failed_jobs"] == [f"job-{b}" for b in buckets if b == "fail"]
    assert d["auto_merge_active"] is True and gh.sent("pr", "view", "feat/x")


def test_status_without_checks(repo: Path, gh: FakeGh, run) -> None:
    gh.fail("pr checks", "no checks reported on the 'feat/x' branch")
    assert run("status", "--id", "42")["pipeline_status"] == "none"
    gh.fail("pr checks", "HTTP 502")
    assert "502" in run("status", "--id", "42", ok=False)


def test_runs_as_a_script(repo: Path, gh: FakeGh) -> None:
    cmd = ["uv", "run", "--quiet", "--no-project", str(SCRIPTS / "pr.py")]
    out = subprocess.run([*cmd, "status", "--repo", str(repo)], capture_output=True, encoding="utf-8", check=True).stdout
    assert "pipeline_status: pass\n" in out and "merge_commit_sha: -\n" in out and "failed_jobs: （沒有）\n" in out
    assert "auto-merge" in subprocess.run([*cmd, "--help"], capture_output=True, encoding="utf-8", check=True).stdout
