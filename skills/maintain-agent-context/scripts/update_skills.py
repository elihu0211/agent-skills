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
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hook_runtime import utf8_stdio  # noqa: E402
from skill_layout import LOCK_FILE, SKILLS_DIR, locked_skills  # noqa: E402
from skill_locks import relock, relock_here, skill_locks  # noqa: E402
from update_pr import (  # noqa: E402
    merge_pull_request,
    merged_by_pull_request,
    open_pull_request,
    pull_request_url,
    requires_pull_request,
)
from update_tree import (  # noqa: E402
    COMMIT_MESSAGE,
    CannotRun,
    Repo,
    add_worktree,
    fork_point,
    git,
    is_landed,
    names,
    open_repo,
    quoted,
    remove_worktree,
    status,
    succeeds,
    sync_primary,
    update_worktrees,
)

UPDATE_COMMAND = ("npx", "--yes", "skills", "update", "--project", "--yes")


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
