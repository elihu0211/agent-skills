"""update_skills.py 的流程：start、finish、終端機前的詢問與 --trust。"""

from __future__ import annotations

import os
import shutil
import subprocess

import pytest
from conftest import BUMP, DEMO, PR_URL, SCRIPTS, UPDATE, World, git, write

# ---- 沒有終端機：只提交到 worktree ------------------------------------------------


def test_start_then_finish(world: World) -> None:
    before = git(world.origin, "rev-parse", "trunk")
    assert world.start() == 0
    assert not git(world.primary, "status", "--porcelain")
    assert (world.tree / DEMO / "SKILL.md").read_text(encoding="utf-8") == "v2\n"
    assert git(world.origin, "rev-parse", "trunk") == before

    assert world.run("finish") == 1 and world.tree.is_dir()
    assert world.start() == 1 and world.tree.is_dir()  # 不疊第二份
    for command in (
        f"git -C {world.tree.as_posix()} diff ", f"git -C {world.tree.as_posix()} push origin HEAD:trunk", "finish",
        f"git worktree remove --force {world.tree.as_posix()}", "git branch -D chore/skills-update-",
    ):  # fmt: skip
        assert command in world.output

    git(world.tree, "push", "-q", "origin", "HEAD:trunk")
    assert world.run("finish") == 0 and world.tidy
    assert world.start() == 0 and world.tidy and "已是最新" in world.output


def test_deleted_update_tree_is_forgotten(world: World) -> None:
    world.start()
    tree = world.tree
    branch = git(tree, "branch", "--show-current").strip()
    shutil.rmtree(tree)
    assert world.run("finish") == 0 and str(tree) in world.output and branch in world.output
    assert len(git(world.primary, "worktree", "list").splitlines()) == 1
    assert git(world.primary, "branch", "--list", branch)  # 分支保留
    assert world.start() == 0 and world.tree != tree  # 不擋下一份更新


def test_deleted_update_tree_mentions_its_open_pr(world: World) -> None:
    world.github("pull_request")
    world.start(answer="y")  # PR 開了；假 gh 查不到狀態，併不了
    shutil.rmtree(world.tree)
    assert world.run("finish") == 0 and PR_URL in world.output


def test_deleted_but_locked_tree_says_how_to_unlock(world: World) -> None:
    world.start()
    tree = world.tree
    git(world.primary, "worktree", "lock", str(tree))
    shutil.rmtree(tree)
    assert world.run("finish") == 2
    assert f"worktree unlock {tree.as_posix()}" in world.output and "Errno" not in world.output


def test_failed_update_leaves_nothing(world: World) -> None:
    assert world.start(update="echo half > .agents/skills/demo/SKILL.md; exit 3") == 2 and world.tidy
    git(world.primary, "remote", "remove", "origin")
    assert world.start() == 2 and "沒有遠端" in world.output


def test_refreshes_a_stuck_update(gated: World) -> None:
    """上一份更新守門沒過，上游發了修好的版本：在同一個 worktree 接著更新。"""
    gated.pre_push(f"! grep -qx v2 {DEMO}/SKILL.md")
    fixed = "printf 'v3\\n' > .agents/skills/demo/SKILL.md; sed 's/\"2\"/\"3\"/' skills-lock.json > l && mv l skills-lock.json"
    assert gated.trusting() == 1
    skill = gated.tree / DEMO / "SKILL.md"

    write(gated.tree / "wip.txt", "wip\n")
    gated.trusting(fixed)
    assert skill.read_text(encoding="utf-8") == "v2\n" and (gated.tree / "wip.txt").is_file()  # 有未提交的東西就不動
    (gated.tree / "wip.txt").unlink()

    assert gated.trusting("echo half > .agents/skills/demo/SKILL.md; exit 7") == 2
    assert skill.read_text(encoding="utf-8") == "v2\n" and not git(gated.tree, "status", "--porcelain")

    assert gated.trusting(fixed) == 0 and gated.tidy and gated.published() == "v3"


# ---- 終端機前有人 --------------------------------------------------------------


def test_enter_skips(world: World) -> None:
    world.start()
    before = git(world.origin, "rev-parse", "trunk")
    assert world.run("finish", answer="") == 1 and world.asked and world.tree.is_dir()
    assert git(world.origin, "rev-parse", "trunk") == before


def test_yes_rebases_pushes_and_cleans_up(world: World) -> None:
    world.start()
    write(world.other / "other.md", "x\n")
    world.push(world.other, "other")
    assert world.run("finish", answer="y") == 0 and world.tidy
    assert world.published() == "v2" and (world.primary / "other.md").is_file()


def test_rejected_push_offers_both_ways(world: World) -> None:
    script = 'while read old new ref; do [ "$ref" = refs/heads/trunk ] && { echo rejected >&2; exit 1; }; done; exit 0'
    write(world.origin / "hooks/pre-receive", f"#!/bin/sh\n{script}\n").chmod(0o755)
    assert world.start(answer="y") == 0 and world.tree.is_dir()
    assert "push origin HEAD:trunk" in world.output and "gh pr create --base trunk" in world.output


def test_one_pass_in_a_real_terminal(world: World) -> None:
    """在虛擬終端機裡跑真的提示：出現提示才回答。"""
    cmd = ["uv", "run", "--quiet", "--no-project", str(SCRIPTS / "update_skills.py"), "start", "--", "bash", "-c", UPDATE]
    pty = pytest.importorskip("pty", reason="需要虛擬終端機（POSIX）", exc_type=ImportError)
    fd, terminal = pty.openpty()
    child = subprocess.Popen(cmd, cwd=world.primary / "pkg", stdin=terminal, stdout=terminal, stderr=terminal)
    os.close(terminal)
    seen, sent = b"", False
    while True:
        try:
            chunk = os.read(fd, 1024)
        except OSError:
            break
        if not chunk:
            break
        seen += chunk
        if not sent and "Enter 略過] ".encode() in seen:
            os.write(fd, b"y\n")
            sent = True
    os.close(fd)
    assert child.wait() == 0 and sent, seen.decode()
    assert world.tidy and world.published() == "v2"


# ---- --trust：受信任來源加上 pre-push 守門才自動併入 ----------------------------------


def test_trusted_source_lands_unattended(gated: World) -> None:
    assert gated.trusting() == 0 and gated.tidy and gated.published() == "v2"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (f"{BUMP}; echo x >> ../README.md", "README.md"),
        (f"{BUMP}; mkdir -p .agents/skills/demo2; echo x > .agents/skills/demo2/SKILL.md", "demo2"),
        (
            (f"{BUMP}; mkdir -p .agents/skills/extra; echo x > .agents/skills/extra/SKILL.md; "
            "sed 's#\"demo\"#\"extra\":{\"source\":\"acme/skills\",\"sourceType\":\"github\"},\"demo\"#' skills-lock.json > l"
            " && mv l skills-lock.json"),
            "或技能被增刪：extra",
        ),
        (f"{BUMP}; sed 's#acme/skills#evil/skills#' skills-lock.json > l && mv l skills-lock.json", "信任清單的來源"),
        ("sed 's#acme/skills#evil/skills#' skills-lock.json > l && mv l skills-lock.json", "信任清單的來源"),
        (f"{BUMP}; echo '{{bad' > skills-lock.json", "或技能被增刪：demo"),
    ],
    ids=["技能以外的檔案", "名稱相近的目錄", "多出技能", "來源被換掉", "只換鎖定檔的來源", "鎖定檔壞掉"],
)
def test_not_landed_automatically(gated: World, change: str, reason: str) -> None:
    assert gated.trusting(change) == 0 and gated.tree.is_dir()
    assert "不自動併入：" in gated.output and reason in gated.output
    assert gated.published() == "v1"


def test_untrusted_source_or_missing_gate(world: World) -> None:
    assert world.trusting() == 0 and "守門" in world.output and world.published() == "v1"
    world.pre_push("exit 0")
    assert world.run("finish", "--trust", "other/skills") == 1
    assert "demo" in world.output and world.published() == "v1"


def test_failed_gate_then_recovers(gated: World) -> None:
    gated.pre_push("exit 1")
    assert gated.trusting() == 1 and gated.tree.is_dir() and gated.published() == "v1"
    gated.pre_push("exit 0")
    write(gated.tree / "wip.txt", "wip\n")
    assert gated.run("finish", "--trust", "acme/skills") == 1 and gated.published() == "v1"
    (gated.tree / "wip.txt").unlink()
    assert gated.run("finish", "--trust", "acme/skills") == 0 and gated.tidy


def test_trusted_but_pr_only(gated: World) -> None:
    gated.github("pull_request")
    assert gated.trusting() == 1 and PR_URL in gated.output and (gated.gh / "created").exists()
    assert gated.published() == "v1"

    gated.pull_request()
    assert gated.run("finish", "--trust", "other/skills") == 1 and gated.published() == "v1"
    assert gated.run("finish", "--trust", "acme/skills") == 0 and gated.tidy and gated.published() == "v2"


def test_trusted_pr_merges_unattended(gated: World) -> None:
    gated.github("pull_request")
    gated.pull_request()
    assert gated.trusting() == 0 and gated.tidy and gated.published() == "v2"
