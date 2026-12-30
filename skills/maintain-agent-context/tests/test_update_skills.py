"""update_skills.py：臨時的 bare origin、主工作目錄與另一個 clone；更新指令與 gh 都是假的。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import update_skills
from conftest import BASH, SCRIPTS, executable, git, write

SKILL = "pkg/.agents/skills/demo"  # 技能專案在 repo 的子目錄
LOCK = "pkg/skills-lock.json"
UPDATE = "printf 'v2\\n' > .agents/skills/demo/SKILL.md; printf 'new\\n' > '.agents/skills/demo/新 檔.md'; rm -f .agents/skills/demo/old.md"
BUMP = f"{UPDATE}; sed 's/\"1\"/\"2\"/' skills-lock.json > l && mv l skills-lock.json"
PR_URL = "https://example.test/pull/1"
REAL_WORKTRUNK = getattr(update_skills, "worktrunk", lambda: None)


def lock(source: str, version: int) -> str:
    entry = {"source": source, "sourceType": "github", "computedHash": str(version)}
    return json.dumps({"skills": {"demo": entry}}) + "\n"


class World:
    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]) -> None:
        self.origin, self.primary, self.other = root / "origin.git", root / "primary", root / "other"
        self.gh = root / "gh"
        self.output = ""
        self._patch, self._capfd = monkeypatch, capfd
        git(root, "init", "-q", "--bare", str(self.origin))
        git(root, "clone", "-q", str(self.origin), str(self.primary))
        write(self.primary / SKILL / "SKILL.md", "v1\n")
        write(self.primary / SKILL / "old.md", "old\n")
        write(self.primary / LOCK, lock("acme/skills", 1))
        write(self.primary / "README.md", "doc\n")
        self.push(self.primary, "v1")
        git(root, "clone", "-q", str(self.origin), str(self.other))

    def push(self, tree: Path, message: str) -> None:
        git(tree, "add", "-A")
        git(tree, "commit", "-qm", message)
        git(tree, "push", "-q", "origin", "HEAD:trunk")

    def land(self, message: str = "squashed") -> None:
        """另一個 clone 用自己的 commit 併入同樣內容（等同 squash 併入）。"""
        git(self.other, "pull", "-q")
        subprocess.run([BASH, "-c", UPDATE], cwd=self.other / "pkg", check=True)
        self.push(self.other, message)

    def run(self, *args: str, answer: str | None = None) -> int:
        """`answer` 是終端機前的人的回答；None 代表沒有終端機。該問卻沒問會失敗。"""
        asked: list[str] = []

        def reply(prompt: str) -> str:
            asked.append(prompt)
            return answer or ""

        self._patch.setattr(update_skills, "interactive", lambda: answer is not None)
        self._patch.setattr("builtins.input", reply)
        self._patch.chdir(self.primary / "pkg")
        self._capfd.readouterr()
        code = update_skills.main(args)
        captured = self._capfd.readouterr()
        self.output, self.asked = captured.out + captured.err, asked
        return code

    def start(self, *args: str, update: str = UPDATE, answer: str | None = None) -> int:
        return self.run("start", *args, "--", "bash", "-c", update, answer=answer)

    def trusting(self, update: str = BUMP) -> int:
        return self.start("--trust", "acme/skills", update=update)

    @property
    def tree(self) -> Path:
        (path,) = self.primary.parent.glob("primary.skills-update-*")
        return path

    @property
    def tidy(self) -> bool:
        """沒有更新 worktree、沒有更新分支、主工作目錄乾淨且等於遠端。"""
        p = self.primary
        return (
            len(git(p, "worktree", "list").splitlines()) == 1
            and not git(p, "branch", "--list", "chore/*")
            and not git(p, "status", "--porcelain")
            and git(p, "rev-parse", "HEAD") == git(self.origin, "rev-parse", "trunk")
        )

    def published(self, file: str = "SKILL.md") -> str:
        return git(self.origin, "show", f"trunk:{SKILL}/{file}")

    def github(self, *rules: str) -> None:
        """這個 repo 在 GitHub 上，預設分支有這些規則。"""
        write(self.gh / "rules", json.dumps([{"type": r} for r in rules]))

    def pull_request(self, **fields: object) -> None:
        """之後 `gh pr view` 看到的 PR（head 由假 gh 填入目前的更新分支）；預設是檢查全過、可併入。"""
        view = {
            "state": "OPEN", "isDraft": False, "mergeStateStatus": "CLEAN", "reviewDecision": "",
            "statusCheckRollup": [{"name": "ci", "status": "COMPLETED", "conclusion": "SUCCESS"}],
        }  # fmt: skip
        write(self.gh / "view", json.dumps(view | fields))

    def worktrunk(self, real: object) -> Path:
        """裝上假的 worktrunk：樹建在它自己設定的 `trees/` 下。回傳那個目錄。"""
        trees = self.primary.parent / "trees"
        for name in ("wt", "git-wt"):
            executable(self.primary.parent / "bin" / name, f"""#!/bin/bash
[ "$1" = --version ] && {{ echo "wt v0.0.0"; exit 0; }}
primary=$2 branch=$5 base=$7
path="{trees.as_posix()}/$(basename "$primary").${{branch//\\//-}}-wt"
git -C "$primary" worktree add -q --no-track -b "$branch" "$path" "$base" >&2 || exit 1
printf '{{"path": "%s"}}\\n' "$path"
""")  # fmt: skip
        self._patch.setattr(update_skills, "worktrunk", real, raising=False)
        return trees

    def pre_push(self, script: str) -> None:
        write(self.primary / ".git/hooks/pre-push", f"#!/bin/sh\n{script}\n").chmod(0o755)


@pytest.fixture
def world(root: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]) -> World:
    w = World(root, monkeypatch, capfd)
    # 預設當作沒裝 worktrunk：本機裝的那套會照使用者設定把樹建到別處
    monkeypatch.setattr(update_skills, "worktrunk", lambda: None, raising=False)
    # 沒有 rules 檔就當作沒登入；pr create 之後 pr list 才查得到。沒設定 view 檔時查不到 PR 狀態（不併入）。
    # pr merge 在 origin 上用更新分支的 tree 疊一個新 commit，等同 squash 併入
    monkeypatch.setattr(update_skills, "MERGE_POLL", 0)
    monkeypatch.setattr(update_skills, "MERGE_TIMEOUT", 0)
    monkeypatch.setattr(update_skills, "CHECKS_GRACE", 0)
    executable(root / "bin" / "gh", f"""#!/bin/bash
cd "{w.gh.as_posix()}" 2>/dev/null && [ -f rules ] || {{ echo "not logged in" >&2; exit 1; }}
case "$1 $2" in
  "api "*/rules/branches/trunk*) cat rules ;;
  "pr list") case "$*" in *"--state merged"*) cat merged 2>/dev/null; true ;; *) [ ! -f pr ] || cat pr ;; esac ;;
  "pr create") printf '%s\\n' "$*" > created; echo {PR_URL} | tee pr ;;
  "pr view")
    [ -f view ] || exit 1
    head=$(git -C "{w.origin.as_posix()}" for-each-ref --format='%(objectname)' 'refs/heads/chore/*')
    sed "s/^{{/{{\\"headRefOid\\": \\"$head\\", /" view ;;
  "pr merge")
    printf '%s\\n' "$*" > merge-args
    cd "{w.origin.as_posix()}"
    head=$(git for-each-ref --format='%(objectname)' 'refs/heads/chore/*')
    new=$(git -c user.name=gh -c user.email=gh@example.test commit-tree "$head^{{tree}}" -p trunk -m squash)
    git update-ref refs/heads/trunk "$new"
    echo "$head" > "{w.gh.as_posix()}/merged"
    rm "{w.gh.as_posix()}/pr"
    sed 's/"OPEN"/"MERGED"/' "{w.gh.as_posix()}/view" > "{w.gh.as_posix()}/v" && mv "{w.gh.as_posix()}/v" "{w.gh.as_posix()}/view" ;;
  "repo view") cat repo 2>/dev/null || echo '{{}}' ;;
  *) exit 1 ;;
esac
""")  # fmt: skip
    return w


# ---- 沒有終端機：只提交到 worktree ------------------------------------------------


def test_start_then_finish(world: World) -> None:
    before = git(world.origin, "rev-parse", "trunk")
    assert world.start() == 0
    assert not git(world.primary, "status", "--porcelain")
    assert (world.tree / SKILL / "SKILL.md").read_text(encoding="utf-8") == "v2\n"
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


def test_worktrunk_decides_where_the_update_tree_goes(world: World) -> None:
    trees = world.worktrunk(REAL_WORKTRUNK)
    assert world.start() == 0
    (tree,) = trees.iterdir()
    assert (tree / SKILL / "SKILL.md").read_text(encoding="utf-8") == "v2\n"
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


def test_squash_landing_is_recognised_after_later_edits(world: World) -> None:
    world.start()
    world.land()
    write(world.other / SKILL / "SKILL.md", "v3\n")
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


def test_failed_update_leaves_nothing(world: World) -> None:
    assert world.start(update="echo half > .agents/skills/demo/SKILL.md; exit 3") == 2 and world.tidy
    git(world.primary, "remote", "remove", "origin")
    assert world.start() == 2 and "沒有遠端" in world.output


# ---- 主工作目錄被手動更新擋住 ------------------------------------------------------


def test_finish_unblocks_an_identical_manual_update(world: World) -> None:
    subprocess.run([BASH, "-c", UPDATE], cwd=world.primary / "pkg", check=True)
    world.land()
    git(world.primary, "fetch", "-q")
    refused = subprocess.run(["git", "merge", "-q", "--ff-only", "origin/trunk"], cwd=world.primary, capture_output=True)
    assert refused.returncode != 0  # 前提：內容相同，git 也拒絕快轉
    write(world.primary / "README.md", "draft\n")
    assert world.run("finish") == 0
    assert git(world.primary, "status", "--porcelain") == "M README.md"  # 無關的改動留著
    assert (world.primary / SKILL / "SKILL.md").read_text(encoding="utf-8") == "v2\n"


def test_finish_touches_nothing_when_anything_differs(world: World) -> None:
    write(world.primary / SKILL / "SKILL.md", "hand edit\n")
    write(world.primary / SKILL / "新 檔.md", "new\n")
    world.land()
    assert world.run("finish") == 1 and "SKILL.md" in world.output
    assert (world.primary / SKILL / "SKILL.md").read_text(encoding="utf-8") == "hand edit\n"
    assert (world.primary / SKILL / "新 檔.md").is_file() and (world.primary / SKILL / "old.md").is_file()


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


# ---- 遠端規則決定直推還是開 PR ------------------------------------------------------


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
    write(world.other / SKILL / "SKILL.md", "resolved\n")
    git(world.other, "add", "-A")
    git(world.other, "commit", "-q", "--amend", "--no-edit")
    git(world.other, "push", "-qf", "origin", "HEAD:trunk")
    assert world.run("finish") == 0 and world.tidy


def test_other_rules_still_allow_a_direct_push(world: World) -> None:
    world.github("deletion", "non_fast_forward")
    assert world.start(answer="y") == 0 and world.tidy
    assert "直推 origin/trunk？" in world.asked[0] and not (world.gh / "created").exists()


def test_rejected_push_offers_both_ways(world: World) -> None:
    script = 'while read old new ref; do [ "$ref" = refs/heads/trunk ] && { echo rejected >&2; exit 1; }; done; exit 0'
    write(world.origin / "hooks/pre-receive", f"#!/bin/sh\n{script}\n").chmod(0o755)
    assert world.start(answer="y") == 0 and world.tree.is_dir()
    assert "push origin HEAD:trunk" in world.output and "gh pr create --base trunk" in world.output


# ---- --trust：受信任來源加上 pre-push 守門才自動併入 ----------------------------------


@pytest.fixture
def gated(world: World) -> World:
    world.pre_push("exit 0")
    return world


def test_trusted_source_lands_unattended(gated: World) -> None:
    assert gated.trusting() == 0 and gated.tidy and gated.published() == "v2"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (f"{BUMP}; echo x >> ../README.md", "README.md"),
        (f"{BUMP}; mkdir -p .agents/skills/demo2; echo x > .agents/skills/demo2/SKILL.md", "demo2"),
        (
            f"{BUMP}; mkdir -p .agents/skills/extra; echo x > .agents/skills/extra/SKILL.md; "
            "sed 's#\"demo\"#\"extra\":{\"source\":\"acme/skills\",\"sourceType\":\"github\"},\"demo\"#' skills-lock.json > l"
            " && mv l skills-lock.json",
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


# ---- 技能衍生的 uv.lock ------------------------------------------------------------


def project(name: str, dependency: str = "", path: str = "") -> str:
    text = f'[project]\nname = "{name}"\nversion = "1"\nrequires-python = ">=3.11"\n'
    if dependency:
        text += f'dependencies = ["{dependency}"]\n[tool.uv.sources]\n{dependency} = {{ path = "{path}" }}\n'
    return text


#: 新版技能的引擎多了一個相依（本機路徑，解析不連網）
ADD_DEPENDENCY = (
    f"{BUMP}; mkdir -p .agents/skills/demo/extra; "
    f"printf '%s' '{project('extra')}' > .agents/skills/demo/extra/pyproject.toml; "
    f"printf '%s' '{project('engine', 'extra', '../extra')}' > .agents/skills/demo/engine/pyproject.toml"
)


def uv_lock(directory: Path, *args: str) -> int:
    return subprocess.run(["uv", "lock", "--project", str(directory), *args], capture_output=True).returncode


def add_uv_project(world: World, directory: str, source: str) -> Path:
    env = world.primary / directory
    write(env / "pyproject.toml", project("env", "engine", source))
    assert uv_lock(env) == 0
    return env


@pytest.fixture
def engine(gated: World, monkeypatch: pytest.MonkeyPatch) -> World:
    monkeypatch.setenv("UV_OFFLINE", "1")
    write(gated.primary / SKILL / "engine/pyproject.toml", project("engine"))
    return gated


def test_relocks_what_the_skill_update_made_stale(engine: World) -> None:
    env = add_uv_project(engine, "env", "../pkg/.agents/skills/demo/engine")
    engine.push(engine.primary, "uv project")

    assert engine.trusting(ADD_DEPENDENCY) == 0 and engine.tidy
    assert uv_lock(env, "--check") == 0 and 'name = "extra"' in (env / "uv.lock").read_text(encoding="utf-8")


@pytest.mark.skipif(os.name == "nt", reason="Windows 的 git 預設不建連結")
def test_relocks_through_a_link_into_the_skill(engine: World) -> None:
    (engine.primary / "engine-link").symlink_to("pkg/.agents/skills/demo/engine")
    env = add_uv_project(engine, "env", "../engine-link")
    engine.push(engine.primary, "uv project")

    # 經連結時 uv 以連結的位置解析引擎自己的相對路徑，所以這裡只改版本，不加巢狀的 path 相依
    newer = project("engine").replace('version = "1"', 'version = "2"')
    update = f"{BUMP}; printf '%s' '{newer}' > .agents/skills/demo/engine/pyproject.toml"
    assert engine.trusting(update) == 0 and engine.tidy and uv_lock(env, "--check") == 0


def test_repairs_a_lock_that_is_already_stale(engine: World) -> None:
    """鎖定檔早就過期、技能沒有新版：也要收斂，不能一直卡在守門。"""
    env = add_uv_project(engine, "env", "../pkg/.agents/skills/demo/engine")
    write(engine.primary / SKILL / "extra/pyproject.toml", project("extra"))
    write(engine.primary / SKILL / "engine/pyproject.toml", project("engine", "extra", "../extra"))
    engine.push(engine.primary, "stale lock")
    assert uv_lock(env, "--check") != 0

    assert engine.trusting("true") == 0 and engine.tidy and uv_lock(env, "--check") == 0


def test_leaves_locks_that_do_not_depend_on_skills(engine: World) -> None:
    write(engine.primary / "lib/pyproject.toml", project("engine"))
    env = add_uv_project(engine, "env", "../lib")
    write(engine.primary / "lib/pyproject.toml", project("engine", "extra", "../extra"))
    write(engine.primary / "extra/pyproject.toml", project("extra"))
    engine.push(engine.primary, "unrelated stale lock")
    before = (env / "uv.lock").read_text(encoding="utf-8")

    assert engine.trusting() == 0 and (env / "uv.lock").read_text(encoding="utf-8") == before


def test_relock_in_place(engine: World) -> None:
    """自己跑 skills update 的腳本與 CI：--check 只列出，relock 直接改目前的 checkout。"""
    env = add_uv_project(engine, "env", "../pkg/.agents/skills/demo/engine")
    engine.push(engine.primary, "uv project")
    assert engine.run("relock", "--check") == 0
    write(engine.primary / SKILL / "extra/pyproject.toml", project("extra"))
    write(engine.primary / SKILL / "engine/pyproject.toml", project("engine", "extra", "../extra"))
    before = (env / "uv.lock").read_text(encoding="utf-8")

    assert engine.run("relock", "--check") == 1 and "env/uv.lock" in engine.output
    assert (env / "uv.lock").read_text(encoding="utf-8") == before
    assert engine.run("relock") == 0 and uv_lock(env, "--check") == 0


def test_unresolvable_dependency_leaves_nothing(engine: World) -> None:
    add_uv_project(engine, "env", "../pkg/.agents/skills/demo/engine")
    engine.push(engine.primary, "uv project")
    broken = f"printf '%s' '{project('engine', 'ghost', '../ghost')}' > .agents/skills/demo/engine/pyproject.toml"

    assert engine.trusting(broken) == 2 and engine.tidy


def test_refreshes_a_stuck_update(gated: World) -> None:
    """上一份更新守門沒過，上游發了修好的版本：在同一個 worktree 接著更新。"""
    gated.pre_push(f"! grep -qx v2 {SKILL}/SKILL.md")
    fixed = "printf 'v3\\n' > .agents/skills/demo/SKILL.md; sed 's/\"2\"/\"3\"/' skills-lock.json > l && mv l skills-lock.json"
    assert gated.trusting() == 1
    skill = gated.tree / SKILL / "SKILL.md"

    write(gated.tree / "wip.txt", "wip\n")
    gated.trusting(fixed)
    assert skill.read_text(encoding="utf-8") == "v2\n" and (gated.tree / "wip.txt").is_file()  # 有未提交的東西就不動
    (gated.tree / "wip.txt").unlink()

    assert gated.trusting("echo half > .agents/skills/demo/SKILL.md; exit 7") == 2
    assert skill.read_text(encoding="utf-8") == "v2\n" and not git(gated.tree, "status", "--porcelain")

    assert gated.trusting(fixed) == 0 and gated.tidy and gated.published() == "v3"
