#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""在一次性 worktree 更新專案技能，併入後讓主工作目錄跟上遠端。

直接在主工作目錄跑 `npx skills update` 會留下未提交變更；同一批更新由別處（另一個 session、排程 PR）
併入後，這些變更會擋住快轉，內容相同 git 也拒絕。技能以 agent 的完整權限執行，diff 要先審：只有人在
終端機前看過變更、回答 y，才併入遠端預設分支；沒有終端機（agent、排程）不推送。

專案以 path 依賴引用技能裡的套件時，uv.lock 是技能 pyproject.toml 的衍生物：更新後過期的鎖定檔在同一個
commit 重鎖（uv lock，不升級無關的版本），否則守門拿舊鎖定檔建置，技能新增的相依裝不到。守門用
uv run --locked：鎖定檔過期就直接說明；--frozen 不檢查，要到匯入失敗才發現。

例外是呼叫端以 --trust OWNER/REPO 指名信任的來源：更新只動到這些來源的技能、worktree 沒有未提交的東西、
而且 repo 有 pre-push 守門時，不詢問直接併入（有沒有終端機都一樣）；任一項不符就回到上面的規則。
--trust 是技能擁有者替自己的自動化開的開關，只指名自己維護、合併前已審過的來源；agent 不自行加上。
併入方式看遠端規則：預設分支只接受 PR（GitHub ruleset 的 pull_request、required_status_checks、merge_queue）
就推更新分支並開 PR，否則直推。開 PR 需要 gh；開完等所有檢查通過就併入（repo 允許的方式，squash 優先），不下
auto-merge。檢查沒過、要 review、有衝突、draft 或逾時就留著 PR。開著的更新 PR 再跑一次時（在終端機前，或
--trust 的條件仍成立）同樣等檢查通過就併入；要暫緩就把 PR 轉成 draft。

更新 worktree 放哪裡：給了 --worktree-dir 就放那裡；否則裝了 worktrunk 就由它建，照使用者的 worktree-path
設定（不跑 hooks）；再否則和主工作目錄同層。

  update_skills.py start [--trust OWNER/REPO]… [-- 更新指令…]  從最新的遠端預設分支開 worktree、更新、提交
  update_skills.py finish                併入後移除更新 worktree，主工作目錄快轉；手動更新擋住快轉時也用它
  update_skills.py relock [--check]      在目前的 checkout 重鎖過期的鎖定檔（自己跑 skills update 的腳本與 CI 用）；
                                         --check 只列出、不改檔

結束碼：0 完成｜1 有東西要人處理（尚未併入的更新、和遠端不同的本機改動、過期或鎖不起來的鎖定檔）｜2 跑不起來
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_forge import RemoteBranch, branch_rules, default_branch, first_error, gh  # noqa: E402
from _hook_runtime import utf8_stdio, uv  # noqa: E402
from skill_layout import LOCK_FILE, SKILLS_DIR, locked_skills  # noqa: E402

UPDATE_COMMAND = ("npx", "--yes", "skills", "update", "--project", "--yes")
#: 更新 worktree 靠分支前綴或目錄名 `<主工作目錄名><MARK>…` 認：目錄名由 worktrunk 決定時靠前者，
#: detached 或改過分支名靠後者
MARK = ".skills-update-"
BRANCH_PREFIX = "chore/skills-update-"
COMMIT_MESSAGE = "chore(skills): update shared skills"
#: 預設分支出現這些規則類型時，直推一定被遠端擋下，只能經 PR
PR_ONLY_RULES = frozenset({"pull_request", "required_status_checks", "merge_queue"})
#: 等 PR 的檢查最久多久、多久查一次（秒）
MERGE_TIMEOUT, MERGE_POLL = 30 * 60, 10
#: PR 剛開時檢查可能還沒登記：一項都沒有時至少等這麼久，才當作這個 repo 沒有 CI
CHECKS_GRACE = 30
#: 合併方式依序挑第一個 repo 允許的
MERGE_METHODS = (("squash", "squashMergeAllowed"), ("merge", "mergeCommitAllowed"), ("rebase", "rebaseMergeAllowed"))


class CannotRun(Exception):
    """前提不成立或 git 失敗（結束碼 2）。"""


def git(cwd: Path, *args: str, check: bool = True, stdin: str | None = None, index: Path | None = None) -> str:
    env = os.environ if index is None else {**os.environ, "GIT_INDEX_FILE": str(index)}
    done = subprocess.run(
        ["git", *args], cwd=cwd, env=env, input=stdin, capture_output=True, encoding="utf-8", errors="replace"
    )
    if check and done.returncode:
        raise CannotRun(f"git {' '.join(args)}（{cwd}）：{done.stderr.strip()}")
    return done.stdout


def succeeds(cwd: Path, *args: str) -> bool:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True).returncode == 0


def names(cwd: Path, *args: str, index: Path | None = None) -> set[str]:
    out = git(cwd, "diff", "--name-only", "--no-renames", "-z", *args, index=index)
    return {p for p in out.split("\0") if p}


def status(cwd: Path) -> list[tuple[str, str]]:
    out = git(cwd, "status", "--porcelain", "--no-renames", "--untracked-files=all", "-z")
    return [(row[:2], row[3:]) for row in out.split("\0") if row]


@dataclass(frozen=True)
class Repo:
    primary: Path
    #: 遠端的預設分支：給 git 用 `.ref`（完整 ref，不會被同名 tag 蓋過），顯示用 `str()`
    target: RemoteBranch
    #: 指定目錄相對於其工作樹根的位置（技能專案可能在子目錄）
    subdir: Path


def open_repo(root: Path) -> Repo:
    """找出主工作目錄與遠端預設分支，並 fetch：不在舊基準上做任何事。"""
    top = Path(git(root, "rev-parse", "--show-toplevel").strip())
    primary = Path(git(root, "worktree", "list", "--porcelain").splitlines()[0].removeprefix("worktree "))
    target = default_branch(primary, ask_remote=True)
    if target is None:
        raise CannotRun("查不到遠端的預設分支；沒有遠端就不會撞，直接跑 skills update")
    git(primary, "fetch", "--quiet", target.remote, f"+refs/heads/{target.name}:{target.ref}")
    return Repo(primary, target, root.resolve().relative_to(top.resolve()))


def update_worktrees(repo: Repo) -> list[tuple[Path, str]]:
    """（路徑, 分支名；detached 時為空字串）。"""
    found: list[tuple[Path, str]] = []
    blocks = git(repo.primary, "worktree", "list", "--porcelain").strip().split("\n\n")
    for block in blocks[1:]:  # 第一個是主工作目錄：就算停在更新分支上也不是更新 worktree
        fields = dict(line.partition(" ")[::2] for line in block.splitlines())
        path = Path(fields.get("worktree", ""))
        branch = fields.get("branch", "").removeprefix("refs/heads/")
        if branch.startswith(BRANCH_PREFIX) or path.name.startswith(repo.primary.name + MARK):
            found.append((path, branch))
    return found


def quoted(path: Path) -> str:
    """貼進指令用的路徑。Windows 也寫正斜線：Git Bash、PowerShell、cmd 都認得。"""
    return shlex.quote(path.as_posix())


def forget_missing_trees(repo: Repo) -> None:
    """目錄被手動刪掉的更新 worktree 只剩 git 登記，之後在裡面跑 git 會直接失敗：清掉登記，分支保留。"""
    for tree, branch in update_worktrees(repo):
        if tree.is_dir():
            continue
        if not succeeds(repo.primary, "worktree", "remove", str(tree)):
            raise CannotRun(
                f"更新 worktree 的目錄不在，登記也清不掉（可能被 lock 住）：{tree}\n"
                f"  解鎖後再跑一次：git -C {quoted(repo.primary)} worktree unlock {quoted(tree)}"
            )
        print(f"更新 worktree 的目錄已經不在，清掉登記{f'（分支 {branch} 保留）' if branch else ''}：{tree}")
        if url := branch and pull_request_url(repo.primary, branch):
            print(f"  這個分支還有開著的 PR，不要了就關掉：{url}")


def worktrunk() -> str | None:
    """worktrunk 的執行檔；沒裝回 None。Windows 上 `wt` 是 Windows Terminal，worktrunk 叫 `git-wt`；
    別的工具也用這兩個名字，看版本字串確認。"""
    for name in ("git-wt",) if os.name == "nt" else ("wt", "git-wt"):
        if program := shutil.which(name):
            done = subprocess.run([program, "--version"], capture_output=True, encoding="utf-8", errors="replace")
            if done.stdout.startswith("wt "):
                return program
    return None


def add_worktree(repo: Repo, worktree_dir: Path | None) -> tuple[Path, str]:
    """從遠端預設分支開更新 worktree，回傳（路徑, 分支名）。"""
    if worktree_dir is None and (program := worktrunk()):
        branch = BRANCH_PREFIX + secrets.token_hex(4)
        done = subprocess.run(
            [program, "-C", str(repo.primary), "switch", "--create", branch, "--base", repo.target.ref,
             "--no-cd", "--no-hooks", "--format", "json"],
            stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
        )  # fmt: skip
        if done.returncode:
            raise CannotRun(f"worktrunk 建不了 worktree：{done.stderr.strip()}")
        return Path(json.loads(done.stdout)["path"]), branch
    parent = worktree_dir or repo.primary.parent  # 和主工作目錄同層，相對路徑查找的結果一致
    tree = Path(tempfile.mkdtemp(prefix=repo.primary.name + MARK, dir=parent))
    branch = BRANCH_PREFIX + tree.name.rsplit("-", 1)[1]
    git(repo.primary, "worktree", "add", "--quiet", "--no-track", "-b", branch, str(tree), repo.target.ref)
    return tree, branch


def fork_point(repo: Repo, tree: Path) -> str:
    return git(tree, "merge-base", "HEAD", repo.target.ref).strip()


def is_landed(repo: Repo, tree: Path) -> bool:
    """更新改過的檔案，是否在遠端預設分支的某個 commit 上一模一樣（直推、squash、rebase 都認得）。"""
    base = fork_point(repo, tree)
    changed = names(tree, base, "HEAD")
    if not changed:
        return True
    later = git(tree, "rev-list", f"{base}..{repo.target.ref}").split()
    return any(not changed & names(tree, "HEAD", commit) for commit in later)


def differing(cwd: Path, target: str, paths: set[str]) -> set[str]:
    """工作目錄內容和 target 不同的路徑。借暫存 index 讓 git 自己比（含未追蹤、刪除、連結、檔案模式）。"""
    index = Path(git(cwd, "rev-parse", "--path-format=absolute", "--git-path", "index").strip())
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "index"
        shutil.copy2(index, scratch)  # 保留 mtime，git 的 racy 判斷才有效
        git(cwd, "update-index", "--add", "--remove", "-z", "--stdin", stdin="\0".join(paths) + "\0", index=scratch)
        return paths & names(cwd, "--cached", target, index=scratch)


def sync_primary(repo: Repo) -> list[str]:
    """主工作目錄快轉到遠端；擋路的本機改動只有和遠端內容相同的才丟掉。回傳要人處理的事。"""
    primary, target = repo.primary, repo.target
    if git(primary, "rev-parse", "--is-bare-repository").strip() == "true":
        return []
    current = git(primary, "branch", "--show-current").strip()
    if current != target.name:
        print(f"主工作目錄在 {current or 'detached HEAD'}，不是 {target.name}，沒有動它")
        return []
    if not succeeds(primary, "merge-base", "--is-ancestor", "HEAD", target.ref):
        print(f"主工作目錄有 {target} 沒有的 commit，沒有動它")
        return []

    incoming = names(primary, "HEAD", target.ref)
    blocking = [(state, path) for state, path in status(primary) if path in incoming]
    if blocking:
        if differ := differing(primary, target.ref, {path for _, path in blocking}):
            listing = "\n".join(f"  {p}" for p in sorted(differ))
            return [f"主工作目錄這些改動和 {target} 不同，沒有快轉、也沒有動任何檔案：\n{listing}"]
        if tracked := [path for state, path in blocking if state != "??"]:
            spec = "\0".join(tracked) + "\0"
            git(primary, "--literal-pathspecs", "restore", "--source=HEAD", "--staged", "--worktree",
                "--pathspec-from-file=-", "--pathspec-file-nul", stdin=spec)  # fmt: skip
        for state, path in blocking:
            if state == "??":
                (primary / path).unlink()
    git(primary, "merge", "--quiet", "--ff-only", target.ref)
    print(f"主工作目錄已在 {git(primary, 'log', '-1', '--format=%h %s').strip()}")
    return []


def remove_worktree(repo: Repo, tree: Path, branch: str, *, force: bool = False) -> bool:
    if not succeeds(repo.primary, "worktree", "remove", *(["--force"] if force else []), str(tree)):
        return False
    if branch.startswith(BRANCH_PREFIX):  # 內容已確認併入（或是本腳本剛建的空分支）；squash 併入時 -d 會拒絕
        git(repo.primary, "branch", "--quiet", "-D", branch)
    return True


def requires_pull_request(repo: Repo, tree: Path) -> bool:
    """遠端規則是否只接受 PR。查不到（沒有 gh、沒登入、不是 GitHub、方案不開放規則 API）算否，交給推送本身的結果。"""
    return bool(PR_ONLY_RULES & {rule.get("type") for rule in branch_rules(tree, repo.target.name) or []})


def pull_request_url(tree: Path, branch: str) -> str:
    """更新分支上還開著的 PR 網址；沒有或查不到回空字串。"""
    done = gh(tree, "pr", "list", "--head", branch, "--state", "open", "--json", "url", "--jq", ".[0].url // empty")
    return done.stdout.strip() if done.returncode == 0 else ""


def merged_by_pull_request(tree: Path, branch: str) -> bool:
    """目前的 head 是否已由 PR 併入。併入時目標分支動過同一個檔案，is_landed 的內容比對會認不出來。"""
    done = gh(tree, "pr", "list", "--head", branch, "--state", "merged", "--json", "headRefOid", "--jq", ".[].headRefOid")
    return done.returncode == 0 and git(tree, "rev-parse", "HEAD").strip() in done.stdout.split()


def gh_json(tree: Path, *args: str) -> dict:
    """`gh … --json` 的物件；查詢失敗回空字典。"""
    done = gh(tree, *args)
    try:
        data = json.loads(done.stdout) if done.returncode == 0 else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def merge_flags(repo: Repo, tree: Path) -> list[str]:
    rules = branch_rules(tree, repo.target.name) or []
    if any(r.get("type") == "merge_queue" for r in rules):
        return []  # 合併方式由佇列決定
    allowed = {method for method, _ in MERGE_METHODS}
    for r in rules:
        if r.get("type") == "pull_request":
            allowed &= set(r.get("parameters", {}).get("allowed_merge_methods") or allowed)
        elif r.get("type") == "required_linear_history":
            allowed.discard("merge")
    settings = gh_json(tree, "repo", "view", "--json", ",".join(key for _, key in MERGE_METHODS))
    return next(([f"--{m}"] for m, key in MERGE_METHODS if m in allowed and settings.get(key, True)), ["--squash"])


def check_results(rollup: list[dict]) -> tuple[list[str], int]:
    """（沒過的檢查名稱, 還在跑的項數）。同名的檢查重跑過就只看最新一次。"""
    latest = {
        (c.get("workflowName"), c.get("name") or c.get("context")): c
        for c in sorted(rollup, key=lambda c: c.get("startedAt") or "")
    }
    failed: list[str] = []
    pending = 0
    for (_, name), check in latest.items():
        # CheckRun 看 status／conclusion，舊式 commit status 只有 state
        running = check.get("status", "COMPLETED") != "COMPLETED" or check.get("state") in ("PENDING", "EXPECTED")
        if running:
            pending += 1
        elif (check.get("conclusion") or check.get("state")) not in ("SUCCESS", "SKIPPED", "NEUTRAL"):
            failed.append(str(name))
    return sorted(failed), pending


def merge_pull_request(repo: Repo, tree: Path, url: str) -> str | None:
    """等 PR 的檢查全過後併入。回傳 None 表示已併入並抓回目標分支；否則是停下來的原因。"""
    head = git(tree, "rev-parse", "HEAD").strip()
    fields = "state,isDraft,headRefOid,mergeStateStatus,reviewDecision,statusCheckRollup"
    print(f"等 PR 的檢查通過後併入（Ctrl-C 中止，下次再接著做）：{url}")
    started, requested, shown = time.monotonic(), False, 0
    while True:
        if not (pr := gh_json(tree, "pr", "view", url, "--json", fields)):
            return "查不到 PR 的狀態"
        if pr["headRefOid"] != head:
            return "PR 上的 commit 和這份更新不同"
        if pr["state"] == "MERGED":
            break
        rollup = pr.get("statusCheckRollup") or []
        failed, pending = check_results(rollup)
        elapsed = time.monotonic() - started
        if pr["state"] != "OPEN":
            return "PR 已關閉"
        if pr.get("isDraft"):
            return "PR 是 draft"
        if failed:
            return f"檢查沒過：{'、'.join(failed[:3])}"
        if pr.get("reviewDecision") in ("REVIEW_REQUIRED", "CHANGES_REQUESTED"):
            return "PR 要 review 通過"
        if pr.get("mergeStateStatus") in ("DIRTY", "BEHIND"):
            return f"更新分支和 {repo.target} 衝突或落後"
        ready = pr.get("mergeStateStatus") in ("CLEAN", "HAS_HOOKS", "UNSTABLE") and not pending
        if ready and not requested and (rollup or elapsed >= CHECKS_GRACE):
            done = gh(tree, "pr", "merge", url, *merge_flags(repo, tree), "--match-head-commit", head)
            if done.returncode:
                return first_error(done)
            requested = True
            continue
        if elapsed >= MERGE_TIMEOUT:
            return f"等了 {int(elapsed // 60)} 分鐘還不能併入"
        if pending and pending != shown:
            print(f"  檢查中，剩 {pending} 項")
            shown = pending
        time.sleep(MERGE_POLL)
    git(repo.primary, "fetch", "--quiet", repo.target.remote, f"+refs/heads/{repo.target.name}:{repo.target.ref}")
    print(f"PR 已併入 {repo.target}：{url}")
    return None


def open_pull_request(repo: Repo, tree: Path, branch: str, stat: str) -> str | None:
    """推上更新分支並開 PR，回傳網址；失敗回 None（原因已印出）。不下 auto-merge。"""
    if not shutil.which("gh"):
        print("開 PR 需要 gh：安裝並 gh auth login，或改用下面的手動指令", file=sys.stderr)
        return None
    # 不接管輸出：pre-push 可能跑數分鐘，也可能要人看失敗原因
    if subprocess.run(["git", "push", "--set-upstream", repo.target.remote, branch], cwd=tree).returncode:
        return None
    body = f"更新專案技能（`npx skills update --project`）。\n\n```\n{stat}\n```\n"
    done = gh(tree, "pr", "create", "--base", repo.target.name, "--head", branch, "--title", COMMIT_MESSAGE, "--body", body)
    if done.returncode:
        print(first_error(done), file=sys.stderr)
        return None
    return done.stdout.strip().splitlines()[-1]


def discard_commands(tree: Path, branch: str) -> str:
    return f"git worktree remove --force {quoted(tree)} && git branch -D {branch}"


def pending_message(repo: Repo, tree: Path, branch: str, by_pr: bool) -> str:
    """尚未併入的更新：給出審、併、收尾的具體指令，不要讓人只看到「尚未併入」就卡住。"""
    base, where, target = fork_point(repo, tree)[:7], quoted(tree), repo.target
    # gh 以目前目錄認 repo 與預設的 base...head 差異，所以整串要在更新 worktree 裡跑，不是使用者當下的目錄
    by_pull_request = (
        f"cd {where} && git push -u {target.remote} {branch} && gh pr create --base {target.name} --head {branch} --fill"
    )
    if by_pr:
        landing = f"  2. 遠端規則只接受 PR，直推會被擋：{by_pull_request}，再依該 repo 的 AGENTS.md 合併"
    else:
        landing = f"  2. 依該 repo 的 AGENTS.md 併入 {target.name}（直推：git -C {where} push {target.remote} HEAD:{target.name}"
        landing += f"；或開 PR：{by_pull_request}）" if branch else "）"
    lines = [
        f"更新尚未併入 {target}：{tree}",
        f"  1. 審 diff：git -C {where} diff {base} HEAD",
        landing,
        "  3. 併入後再跑 finish",
    ]
    if branch:
        lines.append(f"  不要這份更新：{discard_commands(tree, branch)}")
    return "\n".join(lines)


def waiting_message(url: str, tree: Path, branch: str, reason: str = "") -> str:
    return "\n".join([
        f"更新的 PR 還沒合併：{url}",
        *([f"  沒有自動併入：{reason}"] if reason else []),
        "  1. 依該 repo 的 AGENTS.md 合併（要等必要的 CI 通過）；或排除原因後在終端機再跑一次，檢查全過就併入",
        "  2. 合併後再跑 finish",
        f"  不要這份更新：關閉 PR，再 {discard_commands(tree, branch)}",
    ])  # fmt: skip


def interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def lock_entries(tree: Path, rev: str, path: str) -> dict[str, dict]:
    """某個版本的鎖定檔；沒有或讀不懂回空字典（呼叫端因此不會自動併入）。"""
    try:
        return locked_skills(json.loads(git(tree, "show", f"{rev}:{path}")))
    except (CannotRun, ValueError):
        return {}


def why_ask(repo: Repo, tree: Path, trusted: frozenset[str]) -> str | None:
    """--trust 之下仍要人看的原因；可以自動併入回 None。"""
    hook = Path(git(tree, "rev-parse", "--path-format=absolute", "--git-path", "hooks/pre-push").strip())
    if not (hook.is_file() and os.access(hook, os.X_OK)):
        return "這個 repo 沒有 pre-push 守門"
    if status(tree):
        return "更新 worktree 有未提交的東西"
    base = fork_point(repo, tree)
    lock = (repo.subdir / LOCK_FILE).as_posix()
    old, new = lock_entries(tree, base, lock), lock_entries(tree, "HEAD", lock)

    def ok(entry: object) -> bool:
        return isinstance(entry, dict) and entry.get("sourceType") == "github" and entry.get("source") in trusted

    changed = (n for n in old.keys() | new.keys() if old.get(n) != new.get(n))
    if untrusted := sorted(n for n in changed if not (ok(old.get(n)) and ok(new.get(n)))):
        return f"鎖定檔有不在信任清單的來源，或技能被增刪：{'、'.join(untrusted)}"
    mine = tuple((repo.subdir / SKILLS_DIR / n).as_posix() + "/" for n in new if ok(new[n]) and ok(old.get(n)))
    derived = {lock, *(p.relative_to(tree).as_posix() for p in skill_locks(tree, repo.subdir))}
    if outside := sorted(p for p in names(tree, base, "HEAD") if p not in derived and not p.startswith(mine)):
        return f"改到受信任技能以外的檔案：{'、'.join(outside[:3])}"
    return None


def merge_or_wait(repo: Repo, tree: Path, branch: str, url: str) -> str | None:
    reason = merge_pull_request(repo, tree, url)
    return waiting_message(url, tree, branch, reason) if reason else None


def land(repo: Repo, tree: Path, branch: str, by_pr: bool) -> str | None:
    """併入已獲准的更新。回傳 None 表示已併入；否則是接下來要人做的事（PR 併不了、失敗）。"""
    if by_pr:
        url = open_pull_request(repo, tree, branch, git(tree, "diff", "--stat", fork_point(repo, tree), "HEAD").rstrip())
        return merge_or_wait(repo, tree, branch, url) if url else pending_message(repo, tree, branch, by_pr)
    if not succeeds(tree, "merge-base", "--is-ancestor", repo.target.ref, "HEAD"):
        if not succeeds(tree, "rebase", "--quiet", repo.target.ref):
            succeeds(tree, "rebase", "--abort")
            print(f"rebase 到 {repo.target} 有衝突，沒有推送")
            return pending_message(repo, tree, branch, by_pr)
    # 不接管輸出：pre-push 可能跑數分鐘，也可能要人看失敗原因
    if subprocess.run(["git", "push", repo.target.remote, f"HEAD:refs/heads/{repo.target.name}"], cwd=tree).returncode:
        return pending_message(repo, tree, branch, by_pr)
    return None


def auto_land(repo: Repo, tree: Path, branch: str, trusted: frozenset[str]) -> tuple[bool, str | None]:
    """（有沒有走自動併入, land 的結果）。給了 --trust 卻不能自動時，說明原因。"""
    if not trusted:
        return False, None
    if reason := why_ask(repo, tree, trusted):
        print(f"不自動併入：{reason}")
        return False, None
    print(f"更新只動到受信任來源的技能，交給 pre-push 守門後併入 {repo.target}")
    return True, land(repo, tree, branch, bool(branch) and requires_pull_request(repo, tree))


def offer_landing(repo: Repo, tree: Path, branch: str) -> str | None:
    """給終端機前的人看變更、問要不要併入。回傳 None 表示已併入；否則是接下來要人做的事（略過、PR 併不了、失敗）。"""
    base = fork_point(repo, tree)
    stat = git(tree, "diff", "--stat", base, "HEAD").rstrip()
    print(f"\n更新尚未併入 {repo.target}：{tree}")
    print(stat)
    by_pr = bool(branch) and requires_pull_request(repo, tree)
    ask = f"開 PR 併入 {repo.target}？[y 開 PR、檢查全過就併入／" if by_pr else f"直推 {repo.target}？[y 推送／"
    while True:
        try:
            answer = input(f"{ask}d 看 diff／Enter 略過] ")
        except (EOFError, KeyboardInterrupt):
            print()
            return pending_message(repo, tree, branch, by_pr)
        answer = answer.strip().lower()
        if answer == "y":
            break
        if answer != "d":
            return pending_message(repo, tree, branch, by_pr)
        subprocess.run(["git", "diff", base, "HEAD"], cwd=tree)
    return land(repo, tree, branch, by_pr)


def unsettled(repo: Repo, tree: Path, branch: str, trusted: frozenset[str]) -> str | None:
    """更新已在遠端預設分支上回 None；否則是要人處理的說明（已開 PR 的不重開，獲准時接著併入）。"""
    if is_landed(repo, tree) or (branch and merged_by_pull_request(tree, branch)):
        return None
    if url := branch and pull_request_url(tree, branch):
        # 開著的 PR 是先前獲准開的；沒有終端機時要 --trust 的條件仍成立才併
        if interactive() or (trusted and why_ask(repo, tree, trusted) is None):
            return merge_or_wait(repo, tree, branch, url)
        return waiting_message(url, tree, branch)
    automatic, rest = auto_land(repo, tree, branch, trusted)
    if automatic:
        return rest
    if interactive():
        return offer_landing(repo, tree, branch)
    return pending_message(repo, tree, branch, bool(branch) and requires_pull_request(repo, tree))


def finish(repo: Repo, trusted: frozenset[str] = frozenset()) -> list[str]:
    problems: list[str] = []
    for tree, branch in update_worktrees(repo):
        if rest := unsettled(repo, tree, branch, trusted):
            problems.append(rest)
        elif remove_worktree(repo, tree, branch):
            print(f"已移除併入完成的更新 worktree：{tree}")
        else:
            problems.append(f"更新 worktree 有未提交的東西，沒有移除：{tree}")
    return problems + sync_primary(repo)


def report(problems: list[str]) -> int:
    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0


def skill_locks(tree: Path, subdir: Path) -> list[Path]:
    """以 path 依賴引用到技能目錄（含經連結指進去）的 uv.lock。"""
    skills = (tree / subdir / SKILLS_DIR).resolve()
    found: list[Path] = []
    for name in git(tree, "ls-files", "-z", "--", ":(glob)**/uv.lock").split("\0"):
        if not name:
            continue
        lock = tree / name
        try:
            packages = tomllib.loads(lock.read_text(encoding="utf-8")).get("package", [])
        except (OSError, ValueError):
            continue
        sources = (package.get("source", {}) for package in packages)
        paths = (source.get("editable") or source.get("directory") for source in sources)
        if any(path and (lock.parent / path).resolve().is_relative_to(skills) for path in paths):
            found.append(lock)
    return found


def uv_lock(lock: Path, *options: str, quiet: bool = False) -> int:
    command = [uv(), "lock", "--project", str(lock.parent), *options]
    return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=quiet).returncode


def stale_locks(tree: Path, subdir: Path) -> list[Path]:
    return [lock for lock in skill_locks(tree, subdir) if uv_lock(lock, "--check", quiet=True)]


def relock(tree: Path, subdir: Path) -> int:
    """讓過期的技能衍生鎖定檔跟上；回傳第一個失敗的 uv 結束碼。"""
    for lock in stale_locks(tree, subdir):
        print(f"技能的相依變了，重新鎖定：{lock.relative_to(tree).as_posix()}")
        if code := uv_lock(lock):
            return code
    return 0


def relock_here(root: Path, check: bool) -> int:
    """目前這個 checkout 的重鎖：給自己跑 skills update 的腳本與 CI；check 只列出、不改檔。"""
    tree = Path(git(root, "rev-parse", "--show-toplevel").strip()).resolve()
    subdir = root.relative_to(tree)
    if not check:
        return 1 if relock(tree, subdir) else 0
    stale = stale_locks(tree, subdir)
    for lock in stale:
        print(lock.relative_to(tree).as_posix())
    return 1 if stale else 0


def run_update(program: str, command: Sequence[str], tree: Path, subdir: Path) -> int:
    """跑更新指令，再重鎖衍生的鎖定檔：兩者進同一個 commit。"""
    done = subprocess.run([program, *command[1:]], cwd=tree / subdir, stdin=subprocess.DEVNULL)
    return done.returncode or relock(tree, subdir)


def refresh(repo: Repo, program: str, command: Sequence[str]) -> None:
    """上一份更新還沒併入（多半是守門沒過）時，在同一個 worktree 接著更新：不然修好守門的新版技能被這份
    舊更新擋住，永遠進不來。只動乾淨、沒有開著 PR 的 worktree；有新版就疊一個 commit，併入規則不變。"""
    for tree, branch in update_worktrees(repo):
        if not branch or status(tree) or is_landed(repo, tree) or pull_request_url(tree, branch):
            continue
        if not succeeds(tree, "rebase", "--quiet", repo.target.ref):
            succeeds(tree, "rebase", "--abort")
            continue
        done = False
        try:
            failed = run_update(program, command, tree, repo.subdir)
            done = not failed
        finally:  # 更新前是乾淨的，丟掉的只有這次的半套更新
            if not done:
                git(tree, "reset", "--quiet", "--hard")
                git(tree, "clean", "--quiet", "--force", "-d")
        if failed:
            raise CannotRun(f"更新或重鎖失敗（結束碼 {failed}），保留上一份更新：{tree}")
        if status(tree):
            git(tree, "add", "--all")
            git(tree, "commit", "--quiet", "--message", COMMIT_MESSAGE)
            print(f"上一份更新還沒併入，已在同一個 worktree 更新到最新版：{tree}")


def start(repo: Repo, command: Sequence[str], worktree_dir: Path | None, trusted: frozenset[str]) -> int:
    program = shutil.which(command[0])
    if not program:
        raise CannotRun(f"找不到 {command[0]}")
    refresh(repo, program, command)
    problems = finish(repo, trusted)
    if update_worktrees(repo):  # 疊第二份會在併入時互撞
        return report(problems)
    report(problems)  # 主工作目錄的本機改動不擋更新：併入後再跑 finish 收斂

    tree, branch = add_worktree(repo, worktree_dir)
    done = False
    try:
        failed = run_update(program, command, tree, repo.subdir)
        done = not failed
    finally:  # 失敗或中斷：裡面只有可重新產生的半套更新
        if not done:
            remove_worktree(repo, tree, branch, force=True)
    if failed:
        raise CannotRun(f"更新或重鎖失敗（結束碼 {failed}），已移除 worktree")
    if not status(tree):
        remove_worktree(repo, tree, branch)
        print("技能已是最新")
        return report(problems)
    git(tree, "add", "--all")
    git(tree, "commit", "--quiet", "--message", COMMIT_MESSAGE)  # 失敗時 worktree 留著

    automatic, rest = auto_land(repo, tree, branch, trusted)
    if automatic:
        return report([rest] if rest else finish(repo))
    if interactive():
        if (rest := offer_landing(repo, tree, branch)) is None:
            return report(finish(repo))
        print(rest)
        return 0
    base = git(tree, "rev-parse", "--short", "HEAD~1").strip()
    print(git(tree, "diff", "--stat", base, "HEAD").rstrip())
    print()
    print(pending_message(repo, tree, branch, requires_pull_request(repo, tree)))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    utf8_stdio()
    sys.stdout.reconfigure(line_buffering=True)  # 接管線時和子行程的輸出不錯序
    argv = list(sys.argv[1:] if argv is None else argv)
    command = list(UPDATE_COMMAND)
    if "--" in argv:
        cut = argv.index("--")
        argv, command = argv[:cut], argv[cut + 1 :]
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("start", "finish", "relock"))
    parser.add_argument("--root", type=Path, default=Path.cwd(), help=f"{LOCK_FILE} 所在目錄（預設目前目錄）")
    parser.add_argument("--worktree-dir", type=Path, help="更新 worktree 放哪個目錄下（預設照 worktrunk 設定；沒裝就放主工作目錄的上一層）")
    parser.add_argument("--trust", action="append", default=[], metavar="OWNER/REPO",
                        help="只動到這個來源的技能且 repo 有 pre-push 守門時，不詢問直接併入（可重複）")  # fmt: skip
    parser.add_argument("--check", action="store_true", help="relock 只列出過期的鎖定檔，不改檔")
    args = parser.parse_args(argv)
    if args.check and args.action != "relock":
        parser.error("--check 只用在 relock")
    if not command:
        parser.error("`--` 之後沒有指令")
    try:
        if args.action == "relock":
            return relock_here(args.root.resolve(), args.check)
        repo = open_repo(args.root.resolve())
        forget_missing_trees(repo)
        trusted = frozenset(args.trust)
        if args.action == "start":
            return start(repo, command, args.worktree_dir, trusted)
        return report(finish(repo, trusted))
    except (CannotRun, OSError) as e:
        print(f"update_skills：{e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
