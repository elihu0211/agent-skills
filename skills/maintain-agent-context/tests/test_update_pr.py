"""update_pr.py：遠端規則決定直推還是開 PR，檢查通過才併入。"""

from __future__ import annotations

import json

import pytest
from conftest import DEMO, PR_URL, World, git, write


@pytest.mark.parametrize("rule", ["pull_request", "required_status_checks", "merge_queue"])
def test_pr_only_without_a_terminal(world: World, rule: str) -> None:
    world.github("deletion", rule)
    world.start()
    assert "只接受 PR" in world.output and "HEAD:trunk" not in world.output
    assert f"cd {world.tree.as_posix()} && git push -u origin chore/skills-update-" in world.output  # gh 以目前目錄認 repo
    assert "gh pr create --base trunk --head chore/skills-update-" in world.output


def test_pr_flow(world: World) -> None:
    world.github("deletion", "pull_request", "required_status_checks")
    before = git(world.origin, "rev-parse", "trunk")
    assert world.start(answer="y") == 0 and world.tree.is_dir()
    assert "開 PR 併入 origin/trunk？" in world.asked[0]
    assert PR_URL in world.output and "合併後再跑 finish" in world.output
    assert git(world.origin, "rev-parse", "trunk") == before
    assert git(world.origin, "branch", "--list", "chore/skills-update-*")
    assert (world.gh / "created").read_text(encoding="utf-8").startswith("pr create --base trunk --head chore/skills-update-")

    assert world.run("finish", answer="y") == 1 and not world.asked  # PR 還開著：不再問、不重開
    assert PR_URL in world.output and world.tree.is_dir()

    (world.gh / "pr").unlink()
    world.land("squashed PR")
    assert world.run("finish") == 0 and world.tidy


def test_pr_merges_once_checks_pass(world: World) -> None:
    world.github("pull_request", "required_status_checks")
    world.pull_request()
    assert world.start(answer="y") == 0 and world.tidy and world.published() == "v2"
    args = (world.gh / "merge-args").read_text(encoding="utf-8")
    assert args.startswith(f"pr merge {PR_URL} --squash --match-head-commit ")


@pytest.mark.parametrize(
    ("rules", "settings", "method"),
    [
        (["pull_request"], {"squashMergeAllowed": False, "mergeCommitAllowed": True}, "merge"),
        (
            ["pull_request", "required_linear_history"],
            {"squashMergeAllowed": False, "mergeCommitAllowed": True, "rebaseMergeAllowed": True},
            "rebase",
        ),
    ],
    ids=["squash 關閉", "線性歷史不收 merge commit"],
)
def test_merge_method_follows_the_repo(world: World, rules: list[str], settings: dict[str, bool], method: str) -> None:
    world.github(*rules)
    world.pull_request()
    write(world.gh / "repo", json.dumps(settings))
    assert world.start(answer="y") == 0
    assert f" --{method} " in (world.gh / "merge-args").read_text(encoding="utf-8")


def check(**fields: str) -> dict:
    return {"statusCheckRollup": [{"name": "ci", **fields}], "mergeStateStatus": "BLOCKED"}


@pytest.mark.parametrize(
    ("view", "reason"),
    [
        (check(status="COMPLETED", conclusion="FAILURE"), "檢查沒過：ci"),
        (check(state="ERROR"), "檢查沒過：ci"),
        (check(status="IN_PROGRESS", conclusion=""), "還不能併入"),
        ({"isDraft": True}, "draft"),
        ({"reviewDecision": "REVIEW_REQUIRED"}, "review"),
        ({"mergeStateStatus": "DIRTY"}, "衝突或落後"),
    ],
    ids=["檢查失敗", "commit status 失敗", "逾時", "draft", "要 review", "衝突"],
)
def test_pr_left_open(world: World, view: dict, reason: str) -> None:
    world.github("pull_request")
    world.pull_request(**view)
    assert world.start(answer="y") == 0 and world.tree.is_dir()
    assert reason in world.output and PR_URL in world.output
    assert world.published() == "v1" and not (world.gh / "merge-args").exists()


def test_open_pr_is_merged_on_the_next_run(world: World) -> None:
    world.github("pull_request")
    world.pull_request(**check(status="QUEUED"))
    world.start(answer="y")
    world.pull_request()
    assert world.run("finish") == 1 and world.published() == "v1"  # 沒有終端機、沒有 --trust：不併
    assert world.run("finish", answer="") == 0 and not world.asked and world.tidy and world.published() == "v2"


def test_merged_pr_is_recognised_when_the_target_changed_the_same_file(world: World) -> None:
    world.github("pull_request")
    world.start(answer="y")
    write(world.gh / "merged", git(world.tree, "rev-parse", "HEAD") + "\n")
    (world.gh / "pr").unlink()
    world.land("squashed PR")
    write(world.other / DEMO / "SKILL.md", "resolved\n")
    git(world.other, "add", "-A")
    git(world.other, "commit", "-q", "--amend", "--no-edit")
    git(world.other, "push", "-qf", "origin", "HEAD:trunk")
    assert world.run("finish") == 0 and world.tidy


def test_other_rules_still_allow_a_direct_push(world: World) -> None:
    world.github("deletion", "non_fast_forward")
    assert world.start(answer="y") == 0 and world.tidy
    assert "直推 origin/trunk？" in world.asked[0] and not (world.gh / "created").exists()
