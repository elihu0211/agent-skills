"""分支的貢獻是否已完整進預設分支：查 PR，再逐檔比對。每條規則的理由見 references/traps.md。"""

from __future__ import annotations

import json
import os
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from _git_forge import RemoteBranch, first_error, gh
from gitcmd import GitError, git, git_exact, git_must, run

SAFE, NEEDS_HUMAN = "SAFE", "NEEDS_HUMAN"


@dataclass(frozen=True)
class PullRequest:
    number: str = "-"
    state: str = ""
    merge_sha: str = ""
    head_sha: str = ""
    error: str = ""  # 查詢失敗的說明；和「查得到、但沒有 PR」分開


def _query(repo: Path, branch: str) -> tuple[list[dict[str, object]], str]:
    """(正規化的 PR 清單, 錯誤)。用分支名直查，不列清單再找：清單有筆數上限，打滿時漏掉更早的項目。"""
    if stub := os.environ.get("PR_QUERY"):
        r = run([stub, str(repo), branch], cwd=repo)
    else:
        r = gh(repo, "pr", "list", "--head", branch, "--state", "all", "--limit", "100",
               "--json", "number,state,mergeCommit,headRefOid,title")  # fmt: skip
    if r.returncode != 0:
        return [], first_error(r)
    try:
        data = json.loads(r.stdout)
    except ValueError:
        return [], "回應不是 JSON"
    if not isinstance(data, list):
        return [], "回應不是 JSON 陣列"
    prs = [p for p in data if isinstance(p, dict)]
    if stub:
        return prs, ""
    # squash 合併的 mergeCommit 是主幹上那顆單親 squash commit，它的 ^1 就是合併前的主幹
    return [
        {
            "number": p.get("number"),
            "state": str(p.get("state") or "").lower(),
            "merge_commit_sha": (p.get("mergeCommit") or {}).get("oid"),
            "head_sha": p.get("headRefOid"),
        }
        for p in prs
    ], ""


def find_pr(repo: Path, branch: str) -> PullRequest:
    """有已合併且帶 merge commit 的就取其中編號最大的，否則取編號最大的那筆。"""
    prs, error = _query(repo, branch)
    if error or not prs:
        return PullRequest(error=error)
    merged = [p for p in prs if p.get("state") == "merged" and p.get("merge_commit_sha")]
    p = max(merged or prs, key=lambda x: x.get("number") or 0)
    return PullRequest(
        number=str(p.get("number") or "-"),
        state=str(p.get("state") or "未知"),
        merge_sha=str(p.get("merge_commit_sha") or ""),
        head_sha=str(p.get("head_sha") or ""),
    )


def judge(repo: Path, tip: str, pr: PullRequest, default: RemoteBranch, mainline: set[str]) -> tuple[str, str]:
    """(判定, 理由)。tip 一律傳 commit SHA，主幹用完整 ref：分支名可能同時是檔案路徑或 tag。"""
    # 只問 is-ancestor 不夠：`merge -s ours` 或丟掉分支內容的衝突解法也會讓 tip 成為主幹祖先，內容卻沒進去
    if tip and tip in mainline:
        return SAFE, f"分支 tip 落在 {default} 的 first-parent 主線上"
    if pr.error:
        return NEEDS_HUMAN, f"查 PR 失敗：{pr.error}"
    if not pr.state:
        return NEEDS_HUMAN, "查無 PR"
    if pr.state != "merged":
        return NEEDS_HUMAN, f"PR 狀態是 {pr.state}，沒有合併"
    if not pr.merge_sha:
        return NEEDS_HUMAN, "PR 沒有回報 merge commit"
    if not pr.head_sha:
        return NEEDS_HUMAN, "PR 沒有回報 head commit，分不出合併後本機有沒有新增工作"
    if git(repo, "merge-base", "--is-ancestor", pr.merge_sha, default.ref).returncode != 0:
        return NEEDS_HUMAN, f"merge commit 不在 {default} 歷史內"
    if not _has_commit(repo, pr, default.remote):
        return NEEDS_HUMAN, f"本機沒有 PR 的 head commit {pr.head_sha[:9]}，抓 refs/pull/{pr.number}/head 也拿不到"
    try:
        # PR head 沒有的本機變更（tip 是 head 或其祖先時為空）不能用增刪行子集合判定：拿掉幾行已合併的
        # 內容也是子集合，只認整個項目與主幹或合併結果相同
        fork = git_must(repo, "merge-base", tip, pr.head_sha).strip()
        extra = [f for f in _changed_files(repo, fork, tip) if not _same_as_merged(repo, tip, f, pr.merge_sha, default.ref)]
        if extra:
            return NEEDS_HUMAN, f"PR 合併的內容之外，本機還有沒進 {default} 的變更：{' '.join(extra)}"
        base = git_must(repo, "merge-base", tip, f"{pr.merge_sha}^1").strip()
        # 本機落後 PR head：PR 上後來的 commit（機器人補檔尾換行、別人改權限）會讓這兩項和本機不同，不算沒進主幹
        exact = tip == pr.head_sha or fork != tip
        missing = [f for f in _changed_files(repo, base, tip) if not _landed(repo, tip, f, base, pr.merge_sha, default.ref, exact)]
    except GitError as exc:
        return NEEDS_HUMAN, str(exc)
    if missing:
        return NEEDS_HUMAN, f"變更未完整出現在 {default}：{' '.join(missing)}"
    return SAFE, f"貢獻已完整進 {default}"


def _has_commit(repo: Path, pr: PullRequest, remote: str) -> bool:
    """本機有沒有 PR head；沒有時抓平台保留的 PR ref（別人推過、或在平台上按過更新分支）。"""
    probe = ("cat-file", "-e", f"{pr.head_sha}^{{commit}}")
    if git(repo, *probe).returncode == 0:
        return True
    if pr.number.isdigit():
        git(repo, "fetch", "--quiet", "--no-tags", remote, f"refs/pull/{pr.number}/head")
    return git(repo, *probe).returncode == 0


def _changed_files(repo: Path, base: str, head: str) -> list[str]:
    # --no-renames：rename 偵測會讓 --name-only 只吐新路徑，「rename 只落地一半」（舊檔沒刪）就看不見
    out = git_exact(
        repo, "diff", "-z", "--name-only", "--no-renames", "--no-ext-diff", "--ignore-submodules=none", base, head, "--"
    )
    return [f for f in out.split("\0") if f]


def _changed_lines(repo: Path, base: str, head: str, path: str, exact: bool) -> list[str]:
    """這段 diff 對單一檔案的增刪行，不含 context；`exact` 時少了檔尾換行的那一行帶著 git 的標記，和有換行的不同。"""
    out = git_exact(
        repo, "--literal-pathspecs", "diff", "--no-renames", "--no-color", "--no-ext-diff", "--no-textconv",
        base, head, "--", path,
    )  # fmt: skip
    lines = out.split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.startswith("@@")), len(lines))
    body = lines[start:]
    marks = [after if exact and after.startswith("\\") else "" for after in [*body[1:], ""]]
    return [ln + mark for ln, mark in zip(body, marks) if ln[:1] in "+-" and ln]


def _tree_entry(repo: Path, rev: str, path: str) -> str:
    """rev 裡這個路徑的「mode 型別 物件」，不存在時是空字串。比內容與權限用它，不受任何 diff 設定影響。"""
    return git_exact(repo, "--literal-pathspecs", "ls-tree", "-z", "--full-tree", rev, "--", path).partition("\t")[0]


def _mode(repo: Path, rev: str, path: str) -> str:
    return _tree_entry(repo, rev, path).partition(" ")[0]


def _same_as_merged(repo: Path, tip: str, path: str, sha: str, default_ref: str) -> bool:
    """分支上的這個項目是否原封不動（含「同樣不存在」）出現在現在的主幹或那次合併的結果。"""
    return _tree_entry(repo, tip, path) in (_tree_entry(repo, default_ref, path), _tree_entry(repo, sha, path))


def _landed(repo: Path, tip: str, path: str, base: str, sha: str, default_ref: str, exact: bool) -> bool:
    """分支對這個檔案的增刪行，是否都在那次合併帶進主幹的變更裡；`exact` 時分支動過的 mode（含刪檔、改型別）也要在。

    只要求包含、不要求相等：主幹基準較舊時合併帶進來的可以更多。不包含，或根本沒有增刪行可比
    （binary、只改權限、空檔）時，只認整個項目相同：與現在的主幹相同（落差來自同步主幹時帶進來的
    別人的工作），或與合併結果相同（疊在先合併分支上的 squash）。
    """
    ours = _changed_lines(repo, base, tip, path, exact)
    if ours and not (Counter(ours) - Counter(_changed_lines(repo, f"{sha}^1", sha, path, exact))):
        if not exact:
            return True
        mode, merged = _mode(repo, tip, path), _mode(repo, sha, path)
        if mode == merged or (merged and mode == _mode(repo, base, path)):
            return True
    return _same_as_merged(repo, tip, path, sha, default_ref)
