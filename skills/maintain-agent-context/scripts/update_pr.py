"""更新分支的 PR：遠端規則要不要 PR、開 PR、等檢查通過後併入。"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from _git_forge import branch_rules, first_error, gh
from update_tree import COMMIT_MESSAGE, Repo, git

#: 預設分支出現這些規則類型時，直推一定被遠端擋下，只能經 PR
PR_ONLY_RULES = frozenset({"pull_request", "required_status_checks", "merge_queue"})
#: 等 PR 的檢查最久多久、多久查一次（秒）
MERGE_TIMEOUT, MERGE_POLL = 30 * 60, 10
#: PR 剛開時檢查可能還沒登記：一項都沒有時至少等這麼久，才當作這個 repo 沒有 CI
CHECKS_GRACE = 30
#: 合併方式依序挑第一個 repo 允許的
MERGE_METHODS = (("squash", "squashMergeAllowed"), ("merge", "mergeCommitAllowed"), ("rebase", "rebaseMergeAllowed"))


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
    if subprocess.run(["git", "push", "--set-upstream", repo.target.remote, branch], cwd=tree, check=False).returncode:
        return None
    body = f"更新專案技能（`npx skills update --project`）。\n\n```\n{stat}\n```\n"
    done = gh(tree, "pr", "create", "--base", repo.target.name, "--head", branch, "--title", COMMIT_MESSAGE, "--body", body)
    if done.returncode:
        print(first_error(done), file=sys.stderr)
        return None
    return done.stdout.strip().splitlines()[-1]
