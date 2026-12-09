#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""分支清理稽核（唯讀）：判定哪些本機分支與 worktree 可以刪，寫出待人工執行的 plan.sh，不刪任何東西。

候選只有本機分支（不是保護分支、也不是預設主幹）：upstream 已不存在（遠端分支已刪）的，判定看 PR 狀態，
再逐檔比對內容是否進了預設主幹；從未推上遠端的，只收 tip 已在預設主幹 first-parent 主線上的（直接推上主幹的
工作流）。PR 合併後本機又多出的變更（相對 PR head）另外查，只認原封不動出現在主幹的。
worktree 佔用的判定只寫在 Occupancy 一處，稽核報表與 plan.sh（經 `--busy`）都用它。
直接呼叫 git、不經 shell：曾有結論被互動 shell 的 echo 展開跳脫序列、diff 別名成 delta、
`comm` 依地區設定排序悄悄污染。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_forge import detect_default_ref as _detect_default_ref  # noqa: E402
from _hook_runtime import utf8_stdio  # noqa: E402

DEFAULT_PROTECTED_RE = r"^(main|master|develop|staging|release(/.*|-.*)?)$"
LEASE_DIR = "agent-leases"  # 在 <git-common-dir> 之下；hook.py 寫、這裡讀
SAFE, NEEDS_HUMAN = "SAFE", "NEEDS_HUMAN"

ENV_HELP = """\
環境變數：
  DEFAULT_BRANCH         預設主幹（預設看 origin/HEAD，再依序試 main、master、trunk、develop）
  PROTECTED_BRANCHES_RE  永不列入候選的分支，Python 正規表示式（re.search）
                         （預設 ^(main|master|develop|staging|release(/.*|-.*)?)$）
  ACTIVE_WINDOW_SECS     worktree 的 reflog 多新算「最近有人在動」（預設 1800）
  STALE_MARKER_SECS      wt 的 🤖 標記超過幾秒算死 session 的殘留、不再擋（預設 21600）
  LEASE_TTL_SECS         agent 租約超過幾秒沒有更新算過期（預設 21600）
  PR_QUERY               查 PR 的替代程式，以 <repo> <branch> 呼叫、印出正規化 JSON 陣列（離線測試用），每筆含
                         number、state、merge_commit_sha、head_sha、title

輸出：
  stdout                 逐分支判定與每棵 worktree 的佔用訊號（--json 時為 JSON）
  OUTDIR/plan.sh         刪除計畫，人工檢視後自行執行
  OUTDIR/verdict.tsv     分支、PR 編號、判定、merge commit、說明、tip
  OUTDIR/worktrees.tsv   路徑、分支、髒檔數、佔用行程、wt 標記、reflog 秒數、shell 在樹內、租約
"""


def env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    try:
        return int(raw) if raw else default
    except ValueError:
        raise SystemExit(f"{name} 必須是整數：{raw}") from None


def active_window() -> int:
    return env_int("ACTIVE_WINDOW_SECS", 1800)


def stale_marker_secs() -> int:
    return env_int("STALE_MARKER_SECS", 21600)


def lease_ttl() -> int:
    return env_int("LEASE_TTL_SECS", 21600)


def run(cmd: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",  # 非 UTF-8 檔名原樣傳回 git，pathspec 才對得上
        env={**os.environ, **env} if env else None,
    )


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return run(["git", "-C", str(repo), *args], env={"LC_ALL": "C"})


def git_out(repo: Path, *args: str) -> str:
    r = git(repo, *args)
    return r.stdout.strip() if r.returncode == 0 else ""


class GitError(Exception):
    """判定要用的 git 指令失敗。不能當成「沒有差異」：空輸出會讓分支判成 SAFE。"""


def git_must(repo: Path, *args: str) -> str:
    r = git(repo, *args)
    if r.returncode != 0:
        command = next((a for a in args if not a.startswith("-")), "")
        raise GitError(f"git {command} 失敗：{(r.stderr.strip().splitlines() or ['（沒有錯誤訊息）'])[0]}")
    return r.stdout


def git_common_dir(path: Path) -> Path | None:
    raw = git_out(path, "rev-parse", "--git-common-dir")
    return (path / raw).resolve() if raw else None


# ---- 佔用判定 ---------------------------------------------------------------


class Occupancy:
    """一棵 worktree 此刻有沒有人在用。

    沒有任何單一訊號可靠，五個一起看（references/traps.md）：
      髒檔       只抓寫過但未提交的
      lsof       單次快照，會漏（實測命中 0，五分鐘後同一棵是 8）
      agent 租約 hook 依 session 寫在 <git-common-dir>/agent-leases/，每次 shell 指令前更新
      wt 標記    🤖＝agent 執行中；Ctrl+C 中斷或 session 被砍後會殘留
      reflog     只反映 git 操作；純輪詢或編輯中的 session 抓不到
    每個訊號用到才算（lsof +D 在大目錄很慢），reason() 依上列順序取第一個成立的理由。
    """

    def __init__(self, path: Path, now: float | None = None) -> None:
        self.path = path
        self.now = time.time() if now is None else now

    @cached_property
    def exists(self) -> bool:
        return self.path.is_dir()

    @cached_property
    def inside(self) -> bool:
        here = os.path.realpath(os.getcwd())
        root = os.path.realpath(self.path)
        return here == root or here.startswith(root.rstrip(os.sep) + os.sep)

    @cached_property
    def dirty(self) -> int:
        """未提交（含未追蹤）的項目數；git status 失敗時是 -1。

        旗標蓋過使用者設定：`status.showUntrackedFiles=no` 會讓未追蹤檔看起來不存在。
        """
        r = git(self.path, "status", "--porcelain=v1", "--untracked-files=normal", "--ignore-submodules=none")
        return len([ln for ln in r.stdout.splitlines() if ln.strip()]) if r.returncode == 0 else -1

    @cached_property
    def holders(self) -> str:
        if not self.exists or shutil.which("lsof") is None:
            return ""
        r = run(["lsof", "+D", str(self.path)])
        procs = {f"{cols[0]}/{cols[1]}" for line in r.stdout.splitlines()[1:] if len(cols := line.split()) >= 2}
        return ",".join(sorted(procs))

    @cached_property
    def lease(self) -> str:
        common = git_common_dir(self.path) if self.exists else None
        leases = common / LEASE_DIR if common else None
        if leases is None or not leases.is_dir():
            return ""
        target = os.path.realpath(self.path)
        for f in sorted(leases.glob("*.json")):
            try:
                age = int(self.now - f.stat().st_mtime)
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict) or age > lease_ttl():
                continue
            if os.path.realpath(str(data.get("worktree") or "")) == target:
                session = str(data.get("session_id") or "")[:8]
                return f"agent 租約（{data.get('harness') or 'agent'} session {session}，{age}s 前活動）"
        return ""

    @cached_property
    def branch(self) -> str:
        return git_out(self.path, "symbolic-ref", "--short", "-q", "HEAD") if self.exists else ""

    @cached_property
    def marker(self) -> tuple[str, int | None]:
        """(wt 標記, 設定後經過秒數)；沒有 wt 或分支時是 ("", None)。"""
        if not self.branch or shutil.which("wt") is None:
            return "", None
        r = run(["wt", "config", "state", "marker", "get", "--branch", self.branch, "--format", "json", "-C", str(self.path)])
        try:
            data = json.loads(r.stdout) if r.returncode == 0 else {}
        except ValueError:
            data = {}
        if not isinstance(data, dict) or not data.get("marker"):
            return "", None
        set_at = data.get("set_at")
        return str(data["marker"]), int(self.now - set_at) if isinstance(set_at, int | float) else None

    @cached_property
    def reflog_age(self) -> int:
        raw = git_out(self.path, "rev-parse", "--git-path", "logs/HEAD") if self.exists else ""
        try:
            mtime = (self.path / raw).stat().st_mtime if raw else 0.0
        except OSError:
            mtime = 0.0
        return int(self.now - mtime)

    def reason(self) -> str | None:
        """此刻不要動這棵樹的理由；沒有佔用訊號時回傳 None。"""
        if not self.exists:
            return "路徑已不存在"
        if self.inside:
            return "目前 shell 就在這棵樹裡"
        if self.dirty < 0:
            return "git status 失敗，無法確認有沒有未提交變更"
        if self.dirty:
            return f"有 {self.dirty} 個未提交變更"
        if self.holders:
            return f"行程佔用 {self.holders}"
        if self.lease:
            return self.lease
        symbol, age = self.marker
        # 標記在 SessionEnd 才清，session 被 Ctrl+C 或砍掉就永遠留著；超過門檻視為殘留，往下看 reflog
        if symbol == "🤖" and age is not None and age <= stale_marker_secs():
            if age > active_window():
                return f"wt 標記 🤖 {age}s 前更新（未達 {stale_marker_secs()}s 殘留門檻，可能仍有 session）"
            return f"wt 標記 🤖（agent 執行中，{age}s 前更新）"
        if self.reflog_age < active_window():
            return f"reflog {self.reflog_age}s 前才動過"
        return None


# ---- PR 查詢 ------------------------------------------------------------


def gh_unavailable(repo: Path) -> str | None:
    """gh 沒裝、沒登入或認不出這個 repo（非 GitHub）的理由；可以查 PR 時回傳 None。"""
    if shutil.which("gh") is None:
        return "找不到 gh：先安裝 GitHub CLI（https://cli.github.com），再執行 gh auth login"
    r = run(["gh", "repo", "view", "--json", "url"], cwd=repo)
    if r.returncode != 0:
        return f"gh 查不到這個 repo（本技能只支援 GitHub）：{(r.stderr.strip().splitlines() or [f'結束碼 {r.returncode}'])[0]}"
    return None


def query_prs(repo: Path, branch: str) -> subprocess.CompletedProcess[str]:
    """印出正規化的 JSON 陣列，每筆含 number、state（小寫）、merge_commit_sha、head_sha、title。

    用分支名直查（gh --head），不用「列出已合併的清單」：
    清單有筆數上限，打滿時漏掉更早的項目，拿它做交集會漏刪也會誤判。
    """
    stub = os.environ.get("PR_QUERY")
    if stub:
        return run([stub, str(repo), branch])
    if shutil.which("gh") is None:  # tip 在主線上的分支不靠查詢結果，沒有 gh 也要能判定
        return subprocess.CompletedProcess([], 127, "", "找不到 gh")
    r = run(
        ["gh", "pr", "list", "--head", branch, "--state", "all", "--limit", "100", "--json", "number,state,mergeCommit,headRefOid,title"],
        cwd=repo,
    )
    # squash 合併的 mergeCommit 是主幹上那顆單親 squash commit，它的 ^1 就是合併前的主幹
    return _normalize(r, lambda p: {
        "number": p.get("number"),
        "state": (p.get("state") or "").lower(),
        "merge_commit_sha": (p.get("mergeCommit") or {}).get("oid"),
        "head_sha": p.get("headRefOid"),
        "title": p.get("title") or "",
    })


def _normalize(r: subprocess.CompletedProcess[str], one) -> subprocess.CompletedProcess[str]:
    try:
        data = json.loads(r.stdout)
    except ValueError:
        return r  # 平台回了非 JSON（錯誤頁）：原樣交給 pick_pr 判成 PARSE_FAIL
    if isinstance(data, list):
        r.stdout = json.dumps([one(x) if isinstance(x, dict) else x for x in data], ensure_ascii=False)
    return r


def pick_pr(r: subprocess.CompletedProcess[str]) -> tuple[str, str, str, str]:
    """(編號, 狀態, merge commit, PR head)；有已合併且帶 SHA 的就取其中編號最大的，否則取編號最大的那筆。"""
    if r.returncode != 0:
        return "-", "QUERY_FAIL", "-", "-"
    try:
        prs = json.loads(r.stdout)
    except ValueError:
        return "-", "PARSE_FAIL", "-", "-"
    prs = [m for m in prs if isinstance(m, dict)] if isinstance(prs, list) else []
    if not prs:
        return "-", "NO_PR", "-", "-"
    merged = [m for m in prs if m.get("state") == "merged" and m.get("merge_commit_sha")]
    m = max(merged or prs, key=lambda x: x.get("number") or 0)
    return str(m.get("number")), str(m.get("state")), str(m.get("merge_commit_sha") or "-"), str(m.get("head_sha") or "-")


# ---- 判定 -------------------------------------------------------------------


def changed_files(repo: Path, base: str, head: str) -> list[str]:
    # --no-renames：rename 偵測會讓 --name-only 只吐新路徑，舊路徑落在檢查範圍外，
    # 「rename 只落地一半」（新檔加了、舊檔沒刪）就永遠看不見
    out = git_must(
        repo, "diff", "-z", "--name-only", "--no-renames", "--no-ext-diff", "--ignore-submodules=none", base, head, "--"
    )
    return [f for f in out.split("\0") if f]


def changed_lines(repo: Path, base: str, head: str, path: str) -> list[str]:
    """這段 diff 對單一檔案的增刪行。不用 patch-id：它連 context 行一起雜湊，分支基準與 squash
    基準不同（別的 PR 先進主幹）就必然不同，對 squash 工作流是系統性的假警報。"""
    out = git_must(
        repo, "--literal-pathspecs", "diff", "--no-renames", "--no-color", "--no-ext-diff", "--no-textconv", base, head, "--", path
    )
    lines = out.split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.startswith("@@")), len(lines))
    return [ln for ln in lines[start:] if ln[:1] in "+-" and ln]


def tree_entry(repo: Path, rev: str, path: str) -> str:
    """rev 裡這個路徑的「mode 型別 物件」，不存在時是空字串。比內容與權限用它，不受任何 diff 設定影響。"""
    return git_must(repo, "--literal-pathspecs", "ls-tree", "-z", "--full-tree", rev, "--", path).partition("\t")[0]


def same_as_merged(repo: Path, tip: str, path: str, sha: str, default_ref: str) -> bool:
    """分支上的這個項目是否原封不動（含「同樣不存在」）出現在現在的主幹或那次合併的結果。"""
    return tree_entry(repo, tip, path) in (tree_entry(repo, default_ref, path), tree_entry(repo, sha, path))


def has_commit(repo: Path, sha: str, number: str) -> bool:
    """本機有沒有這顆 commit；沒有時抓平台保留的 PR ref（別人推過、或在平台上按過更新分支）。"""
    probe = ("cat-file", "-e", f"{sha}^{{commit}}")
    if git(repo, *probe).returncode == 0:
        return True
    if number.isdigit():
        run(["git", "-C", str(repo), "fetch", "--quiet", "--no-tags", "origin", f"refs/pull/{number}/head"],
            env={"GIT_TERMINAL_PROMPT": "0"})
    return git(repo, *probe).returncode == 0


def judge(repo: Path, tip: str, pr: tuple[str, str, str, str], default_ref: str, mainline: set[str], query_err: str) -> tuple[str, str]:
    """tip 一律傳 commit SHA、default_ref 傳完整 ref：分支名可能同時是檔案路徑或 tag。"""
    number, state, sha, head = pr
    name = default_ref.removeprefix("refs/remotes/")
    # tip 落在主幹的 first-parent 主線上＝分支只是主幹過去的某個狀態。只問 is-ancestor 不夠：
    # `merge -s ours` 或丟掉分支內容的衝突解法也會讓 tip 成為主幹祖先，內容卻沒進去。
    if tip and tip in mainline:
        return SAFE, f"分支 tip 落在 {name} 的 first-parent 主線上"
    if state == "QUERY_FAIL":
        return NEEDS_HUMAN, f"查 PR 失敗：{query_err or '（沒有錯誤訊息）'}"
    if state != "merged" or sha == "-":
        return NEEDS_HUMAN, f"PR 狀態={state}，無 merge_commit_sha"
    if head == "-":
        return NEEDS_HUMAN, "PR 沒有回報 head commit，分不出合併後本機有沒有新增工作"
    if git(repo, "merge-base", "--is-ancestor", sha, default_ref).returncode != 0:
        return NEEDS_HUMAN, f"merge commit 不在 {name} 歷史內"
    if not has_commit(repo, head, number):
        return NEEDS_HUMAN, f"本機沒有 PR 的 head commit {head[:9]}，抓 refs/pull/{number}/head 也拿不到"
    try:
        # PR head 沒有的本機變更（tip 是 head 或其祖先時為空）不能用增刪行子集合判定：拿掉幾行已合併的
        # 內容也是子集合，只認整個項目與主幹或合併結果相同
        fork = git_must(repo, "merge-base", tip, head).strip()
        extra = [f for f in changed_files(repo, fork, tip) if not same_as_merged(repo, tip, f, sha, default_ref)]
        if extra:
            return NEEDS_HUMAN, f"PR 合併的內容之外，本機還有沒進 {name} 的變更：{' '.join(extra)}"
        base = git_must(repo, "merge-base", tip, f"{sha}^1").strip()
        missing = [f for f in changed_files(repo, base, tip) if not _landed(repo, tip, f, base, sha, default_ref)]
    except GitError as exc:
        return NEEDS_HUMAN, str(exc)
    if missing:
        return NEEDS_HUMAN, f"變更未完整出現在 {name}：{' '.join(missing)}"
    return SAFE, f"貢獻已完整進 {name}"


def _landed(repo: Path, tip: str, path: str, base: str, sha: str, default_ref: str) -> bool:
    """分支對這個檔案的增刪行，是否都在那次合併帶進主幹的變更裡。

    只要求包含、不要求相等：主幹基準較舊時合併帶進來的可以更多。不包含，或根本沒有增刪行可比
    （binary、只改權限、空檔）時，只認整個項目相同：與現在的主幹相同（落差來自同步主幹時帶進來的
    別人的工作），或與合併結果相同（疊在先合併分支上的 squash）。
    """
    ours = changed_lines(repo, base, tip, path)
    if ours and not (Counter(ours) - Counter(changed_lines(repo, f"{sha}^1", sha, path))):
        return True
    return same_as_merged(repo, tip, path, sha, default_ref)


# ---- 稽核 -------------------------------------------------------------------


@dataclass
class Worktree:
    path: Path
    branch: str
    head: str
    occ: Occupancy


def detect_default_ref(repo: Path) -> str | None:
    return _detect_default_ref(repo, override=os.environ.get("DEFAULT_BRANCH"), git_runner=lambda r, a: git(r, *a))


def candidates(repo: Path, default_short: str, protected: re.Pattern[str]) -> list[tuple[str, bool]]:
    """(分支, 是否從未推上遠端)。

    upstream 已消失的照舊列入。沒設 upstream、任何遠端也沒有同名分支的也列入：直接推上主幹的工作流
    （`git push origin HEAD:main`）從不推分支本身，session 中斷時留下的分支永遠等不到 upstream 消失。
    只要遠端還有同名分支（推過但沒加 -u），它就還在遠端流程裡，不算從未推上。
    """
    out = git_out(repo, "for-each-ref", "--format=%(refname)%09%(upstream)%09%(upstream:track)", "refs/heads")
    remote = set(git_out(repo, "for-each-ref", "--format=%(refname:lstrip=3)", "refs/remotes").splitlines())
    names: list[tuple[str, bool]] = []
    for line in out.splitlines():
        ref, upstream, track = (line.split("\t") + ["", ""])[:3]
        name = ref.removeprefix("refs/heads/")
        if protected.search(name) or name == default_short:
            continue
        if re.search(r"(^|[\[, ])gone\]$", track):
            names.append((name, False))
        elif not upstream and name not in remote:
            names.append((name, True))
    return names


def list_worktrees(repo: Path) -> list[Worktree]:
    canon_repo = os.path.realpath(repo)
    out = git(repo, "worktree", "list", "--porcelain", "-z").stdout
    records: list[dict[str, str]] = []
    for field in out.split("\0"):
        key, _, value = field.partition(" ")
        if key == "worktree":
            records.append({"path": value})
        elif records and key in {"HEAD", "branch", "detached", "bare"}:
            records[-1][key] = value
    now = time.time()
    trees = []
    for rec in records:
        path = Path(rec["path"])
        if "bare" in rec or os.path.realpath(path) == canon_repo:
            continue
        branch = rec["branch"].removeprefix("refs/heads/") if "branch" in rec else "DETACHED"
        trees.append(Worktree(path, branch, rec.get("HEAD", ""), Occupancy(path, now)))
    return trees


def safe_key(branch: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", branch)[:40] + "_" + hashlib.sha1(branch.encode()).hexdigest()[:10]


PLAN_FUNCTIONS = r"""
run() { if "$@"; then printf 'OK   %s\n' "$*"; else printf 'FAIL %s\n' "$*"; fi; }

# git worktree remove 靠 git status 認未提交的檔案：使用者若設 status.showUntrackedFiles=no，未追蹤檔會
# 跟著整棵樹刪掉。用環境變數蓋過，wt 再呼叫的 git 也吃得到。
CFG_N=${GIT_CONFIG_COUNT:-0}
export "GIT_CONFIG_KEY_$CFG_N=status.showUntrackedFiles" "GIT_CONFIG_VALUE_$CFG_N=normal" "GIT_CONFIG_COUNT=$((CFG_N + 1))"

# 佔用判定只在 audit.py：結束碼 0＝佔用（印出理由）、1＝沒有佔用，其他＝判定本身失敗，一律當成佔用。
busy() {
  local R RC
  R=$("${AUDIT[@]}" --busy "$1" 2>&1); RC=$?
  [ "$RC" -eq 1 ] && return 1
  [ "$RC" -eq 0 ] || R="佔用判定失敗（結束碼 $RC）：$R"
  printf '%s' "$R"
}

remove_wt() {
  local WT="$1" EXPECT="$2" R HEAD
  if R=$(busy "$WT"); then printf 'SKIP worktree %s：%s\n' "$WT" "$R"; return; fi
  HEAD=$(git -C "$WT" rev-parse --verify --quiet HEAD)
  [ "$HEAD" = "$EXPECT" ] \
    || { printf 'SKIP worktree %s：HEAD 已從 %s 移到 %s，稽核結論失效\n' "$WT" "${EXPECT:0:9}" "${HEAD:0:9}"; return; }
  # 有 wt 就經 wt remove，它的 post-remove hook 才會跑；不加 --force，未提交變更擋下是最後一道防線
  if command -v wt >/dev/null 2>&1; then run wt remove -y --foreground --no-delete-branch -C "$REPO" "$WT"
  else run git -C "$REPO" worktree remove "$WT"; fi
}

del_branch() {
  local B="$1" EXPECT="$2" NOW R WT
  NOW=$(git -C "$REPO" rev-parse --verify --quiet "refs/heads/$B") \
    || { printf 'SKIP %s：本機分支已不存在\n' "$B"; return; }
  [ "$NOW" = "$EXPECT" ] \
    || { printf 'SKIP %s：tip 已從 %s 移到 %s，稽核結論失效\n' "$B" "${EXPECT:0:9}" "${NOW:0:9}"; return; }
  while IFS= read -r WT; do
    [ -z "$WT" ] && continue
    if R=$(busy "$WT"); then printf 'SKIP %s：worktree %s（%s）\n' "$B" "$WT" "$R"; return; fi
  done < <(git -C "$REPO" worktree list --porcelain \
           | awk -v b="branch refs/heads/$B" '/^worktree /{ sub(/^worktree /, ""); w=$0 } $0==b{ print w }')
  run git -C "$REPO" branch -D "$B"
}
"""


def write_plan(outdir: Path, repo: Path, verdicts: list[dict[str, str]], trees: list[Worktree]) -> Path:
    q = shlex.quote
    # plan.sh 可能在很窄的 PATH 下執行：沿用跑稽核的直譯器（本檔只用標準函式庫）
    audit_cmd = " ".join(q(x) for x in (os.path.realpath(sys.executable), str(Path(__file__).resolve())))
    safe = {v["branch"] for v in verdicts if v["verdict"] == SAFE}
    lines = [
        "#!/usr/bin/env bash",
        "# 由 audit.py 產生。人工檢視後自行執行；它是稽核當下的快照，不是授權。",
        "# 不用 set -e：worktree remove 被未提交變更擋下是預期結果之一，不該中斷整批。",
        "set -uo pipefail",
        f"REPO={q(str(repo))}",
        f"AUDIT=({audit_cmd})",
        f"export ACTIVE_WINDOW_SECS={active_window()} STALE_MARKER_SECS={stale_marker_secs()} LEASE_TTL_SECS={lease_ttl()}",
        PLAN_FUNCTIONS,
    ]
    if any(not t.occ.exists for t in trees):
        # 目錄被直接 rm -rf 的殘留註冊；--expire 讓正在 worktree move 的樹不被誤收
        lines.append(f'run git -C "$REPO" worktree prune --expire {q(f"{active_window()} seconds ago")}\n')
    for t in trees:
        if t.branch not in safe:
            continue
        reason = t.occ.reason()
        lines.append(f"# 稽核時已被擋：{t.path}（{reason}）" if reason else f"remove_wt {q(str(t.path))} {q(t.head)}")
    lines.append("")
    for v in verdicts:
        if v["verdict"] == SAFE:
            ref = f"#{v['number']}" if v["number"] != "-" else "從未推上遠端"
            lines.append(f"del_branch {q(v['branch'])} {q(v['tip'])}   # {ref}")
        else:
            lines.append(f"# 跳過分支 {v['branch']}：{v['note']}")
    plan = outdir / "plan.sh"
    plan.write_text("\n".join(lines) + "\n", encoding="utf-8")
    plan.chmod(0o755)
    return plan


def audit(repo_arg: str, outdir_arg: str | None, limit: int, as_json: bool) -> int:
    top = git_out(Path(repo_arg), "rev-parse", "--show-toplevel")
    if not top:
        print(f"不是 git repo: {repo_arg}", file=sys.stderr)
        return 1
    repo = Path(top)
    outdir = Path(outdir_arg) if outdir_arg else Path(tempfile.mkdtemp())
    (outdir / "pr").mkdir(parents=True, exist_ok=True)

    # 裸 git，不經任何會改寫輸出或附加行為的 wrapper（曾有 wrapper 對 fetch 靜默 rebase 並 force-push）
    if run(["git", "-C", str(repo), "fetch", "--prune", "origin"], env={"GIT_TERMINAL_PROMPT": "0"}).returncode != 0:
        print("fetch 失敗，中止", file=sys.stderr)
        return 1
    default_ref = detect_default_ref(repo)
    if default_ref is None:
        print("找不到預設遠端主幹（已查 origin/HEAD 與 main/master/trunk/develop），請設定 DEFAULT_BRANCH", file=sys.stderr)
        return 1
    # 之後一律用完整 ref：名為 origin/main 的 tag 或本機分支會蓋過遠端追蹤分支
    default_ref = default_ref.removeprefix("refs/").removeprefix("remotes/")
    default_full = f"refs/remotes/{default_ref}"
    if not git_out(repo, "rev-parse", "--verify", "--quiet", default_full):
        print(f"找不到遠端追蹤分支 {default_full}，請檢查 DEFAULT_BRANCH", file=sys.stderr)
        return 1
    protected = re.compile(os.environ.get("PROTECTED_BRANCHES_RE") or DEFAULT_PROTECTED_RE)

    mainline = set(git_out(repo, "rev-list", "--first-parent", default_full).split())

    def tip_of(b: str) -> str:
        return git_out(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{b}")

    # 從未推上的分支只收 tip 已在主線上的：其餘是還沒合併的本機工作，不是清理對象。不用 patch-id 或
    # git cherry 去認「內容其實已進主幹」：它們連 context 行一起雜湊，對 squash 是系統性假結論
    every = [(b, unpushed) for b, unpushed in candidates(repo, default_ref.removeprefix("origin/"), protected)
             if not unpushed or tip_of(b) in mainline]
    picked = every[:limit] if limit > 0 else every
    truncated = len(every) - len(picked)
    # 有分支要靠 PR 判定才需要 gh；不能查就在逐支查詢前停下，而不是整批報「查 PR 失敗」
    if not os.environ.get("PR_QUERY") and any(not unpushed and tip_of(b) not in mainline for b, unpushed in picked):
        if why := gh_unavailable(repo):
            print(why, file=sys.stderr)
            return 1
    (outdir / "candidates.txt").write_text("".join(f"{b}\n" for b, _ in picked), encoding="utf-8")

    verdicts: list[dict[str, str]] = []
    for b, unpushed in picked:
        tip = tip_of(b)
        if unpushed:
            # 從沒推上遠端就不會有 PR，不必查
            verdicts.append({"branch": b, "number": "-", "verdict": SAFE, "merge_commit_sha": "-",
                             "note": f"從未推上遠端，tip 落在 {default_ref} 的 first-parent 主線上", "tip": tip})
            continue
        r = query_prs(repo, b)
        key = safe_key(b)
        (outdir / "pr" / f"{key}.json").write_text(r.stdout, encoding="utf-8", errors="surrogateescape")
        (outdir / "pr" / f"{key}.err").write_text(r.stderr, encoding="utf-8", errors="surrogateescape")
        pr = pick_pr(r)
        err = (r.stderr.strip().splitlines() or [""])[0]
        verdict, note = judge(repo, tip, pr, default_full, mainline, err)
        verdicts.append({"branch": b, "number": pr[0], "verdict": verdict, "merge_commit_sha": pr[2], "note": note, "tip": tip})
    (outdir / "verdict.tsv").write_text(
        "".join("\t".join((v["branch"], v["number"], v["verdict"], v["merge_commit_sha"], v["note"], v["tip"])) + "\n" for v in verdicts),
        encoding="utf-8",
    )

    trees = list_worktrees(repo)
    rows = []
    for t in trees:
        o = t.occ
        rows.append({
            "path": str(t.path), "branch": t.branch, "dirty": o.dirty, "hold": o.holders or "-",
            "marker": o.marker[0] or "-", "age_secs": o.reflog_age, "inside": o.inside,
            "lease": o.lease or "-", "busy": o.reason(),
        })
    (outdir / "worktrees.tsv").write_text(
        "".join(
            "\t".join(map(str, (w["path"], w["branch"], w["dirty"], w["hold"], w["marker"], w["age_secs"], "yes" if w["inside"] else "no", w["lease"]))) + "\n"
            for w in rows
        ),
        encoding="utf-8",
    )
    plan = write_plan(outdir, repo, verdicts, trees)

    if as_json:
        print(json.dumps({
            "repo": str(repo), "default_branch": default_ref, "outdir": str(outdir),
            "plan_sh": str(plan), "total_candidates": len(picked), "truncated": truncated,
            "verdicts": verdicts, "worktrees": rows,
        }, ensure_ascii=False, indent=2))
        return 0

    print(f"== repo: {repo}\n== default: {default_ref}\n== outdir: {outdir}\n")
    more = f"（另有 {truncated} 支因 --limit={limit} 略過）" if truncated else ""
    print(f"候選分支（upstream 已消失，或從未推上遠端且 tip 在主線上；已排除保護分支）：{len(picked)} 支{more}\n")
    if not picked:
        print("無事可做。")
    else:
        print(f"{'分支':<52} {'PR':<6} {'判定':<12} 說明")
        for v in verdicts:
            print(f"{v['branch']:<52} {v['number']:<6} {v['verdict']:<12} {v['note']}")
        print(f"\n{'worktree':<52} {'髒檔':<6} {'標記':<5} {'樹內':<5} {'reflog':<8} {'租約':<5} 佔用行程")
        for w in rows:
            inside = "yes" if w["inside"] else "no"
            print(f"{Path(w['path']).name:<52} {w['dirty']:<6} {w['marker']:<5} {inside:<5} {str(w['age_secs']) + 's':<8} {w['lease']:<5} {w['hold']}")
    print(f"\n刪除計畫（未執行）：{plan}")
    return 0


def main() -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0], epilog=ENV_HELP, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("repo_path", nargs="?", help="目標 git repo（同 --repo）")
    parser.add_argument("outdir_path", nargs="?", help="輸出目錄（同 --outdir）")
    parser.add_argument("--repo", help="目標 git repo（預設：目前目錄）")
    parser.add_argument("--outdir", help="輸出目錄（預設：新的暫存目錄）")
    parser.add_argument("--json", action="store_true", help="報表改以 JSON 印到 stdout（仍寫 OUTDIR/plan.sh）")
    parser.add_argument("--limit", type=int, default=0, metavar="N", help="只稽核前 N 支候選分支（預設不限）")
    parser.add_argument(
        "--busy", metavar="WORKTREE", help="只判定這棵 worktree 此刻是否被佔用：佔用時印出理由並以 0 結束，否則以 1 結束（plan.sh 用）"
    )
    args = parser.parse_args()
    if args.busy:
        reason = Occupancy(Path(args.busy)).reason()
        if reason:
            print(reason)
        return 0 if reason else 1
    # 位置參數依序補上沒用選項給的 REPO、OUTDIR
    rest = [p for p in (args.repo_path, args.outdir_path) if p]
    repo = args.repo or (rest.pop(0) if rest else ".")
    outdir = args.outdir or (rest.pop(0) if rest else None)
    if rest:
        parser.error(f"多餘參數: {rest[0]}")
    return audit(repo, outdir, args.limit, args.json)


if __name__ == "__main__":
    raise SystemExit(main())
