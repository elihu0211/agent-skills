"""update_tree.py：更新 worktree 放哪裡、怎麼認，主工作目錄何時快轉。"""

from __future__ import annotations

import subprocess

import update_tree
from conftest import BASH, DEMO, UPDATE, World, git, write

REAL_WORKTRUNK = update_tree.worktrunk


def test_worktrunk_decides_where_the_update_tree_goes(world: World) -> None:
    trees = world.worktrunk(REAL_WORKTRUNK)
    assert world.start() == 0
    (tree,) = trees.iterdir()
    assert (tree / DEMO / "SKILL.md").read_text(encoding="utf-8") == "v2\n"
    assert not list(world.primary.parent.glob("primary.skills-update-*"))
    assert world.start() == 1 and len(list(trees.iterdir())) == 1  # 認得出來，不疊第二份

    git(tree, "push", "-q", "origin", "HEAD:trunk")
    assert world.run("finish") == 0 and world.tidy


def test_explicit_worktree_dir_overrides_worktrunk(world: World) -> None:
    trees = world.worktrunk(REAL_WORKTRUNK)
    chosen = world.primary.parent / "chosen"
    chosen.mkdir()
    assert world.start("--worktree-dir", str(chosen)) == 0
    assert len(list(chosen.glob("primary.skills-update-*"))) == 1 and not trees.exists()


def test_primary_on_an_update_branch_is_not_an_update_tree(world: World) -> None:
    git(world.primary, "switch", "-qc", "chore/skills-update-by-hand")
    assert world.run("finish") == 0
    assert git(world.primary, "branch", "--show-current").strip() == "chore/skills-update-by-hand"


def test_squash_landing_is_recognised_after_later_edits(world: World) -> None:
    world.start()
    world.land()
    write(world.other / DEMO / "SKILL.md", "v3\n")
    world.push(world.other, "v3")
    assert world.run("finish") == 0 and world.tidy


def test_remote_and_default_branch_are_not_assumed(world: World) -> None:
    git(world.primary, "remote", "rename", "origin", "upstream")
    git(world.primary, "remote", "set-head", "upstream", "--delete")
    world.start()
    assert "push upstream HEAD:trunk" in world.output and "origin" not in world.output.replace("origin.git", "")


def test_follows_a_renamed_default_branch(world: World) -> None:
    git(world.origin, "branch", "next", "trunk")
    git(world.origin, "symbolic-ref", "HEAD", "refs/heads/next")
    world.start()
    assert "HEAD:next" in world.output  # 本機的 origin/HEAD 還是 trunk


def test_finish_unblocks_an_identical_manual_update(world: World) -> None:
    subprocess.run([BASH, "-c", UPDATE], cwd=world.primary / "pkg", check=True)
    world.land()
    git(world.primary, "fetch", "-q")
    refused = subprocess.run(["git", "merge", "-q", "--ff-only", "origin/trunk"], cwd=world.primary, capture_output=True, check=False)
    assert refused.returncode != 0  # 前提：內容相同，git 也拒絕快轉
    write(world.primary / "README.md", "draft\n")
    assert world.run("finish") == 0
    assert git(world.primary, "status", "--porcelain") == "M README.md"  # 無關的改動留著
    assert (world.primary / DEMO / "SKILL.md").read_text(encoding="utf-8") == "v2\n"


def test_finish_touches_nothing_when_anything_differs(world: World) -> None:
    write(world.primary / DEMO / "SKILL.md", "hand edit\n")
    write(world.primary / DEMO / "新 檔.md", "new\n")
    world.land()
    assert world.run("finish") == 1 and "SKILL.md" in world.output
    assert (world.primary / DEMO / "SKILL.md").read_text(encoding="utf-8") == "hand edit\n"
    assert (world.primary / DEMO / "新 檔.md").is_file() and (world.primary / DEMO / "old.md").is_file()
