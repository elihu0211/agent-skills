#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""分支清理稽核（唯讀）：判定哪些本機分支與 worktree 可以刪，寫出待人工執行的 plan.sh，不刪任何東西。

候選只有本機分支（不是保護分支、也不是預設主幹）：upstream 已不存在（遠端分支已刪）的，判定看 PR／MR 狀態，
再逐檔比對內容是否進了預設主幹；從未推上遠端的，只收 tip 已在預設主幹 first-parent 主線上的（直接推上主幹的
工作流）。GitHub 與 GitLab 只差在「怎麼查 PR／MR」（query_mrs）。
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
import urllib.parse
from collections import Counter
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_forge import detect_default_ref as _detect_default_ref, parse_remote  # noqa: E402
from _hook_runtime import utf8_stdio  # noqa: E402

DEFAULT_PROTECTED_RE = r"^(main|master|develop|staging|release(/.*|-.*)?)$"
LEASE_DIR = "agent-leases"  # 在 <git-common-dir> 之下；hook.py 寫、這裡讀
SAFE, NEEDS_HUMAN = "SAFE", "NEEDS_HUMAN"

ENV_HELP = """\
環境變數：
  FORGE                  github 或 gitlab（預設從 origin URL 判斷：主機名含 github 或 gitlab）
  DEFAULT_BRANCH         預設主幹（預設看 origin/HEAD，再依序試 main、master、trunk、develop）
  PROTECTED_BRANCHES_RE  永不列入候選的分支，Python 正規表示式（re.search）
                         （預設 ^(main|master|develop|staging|release(/.*|-.*)?)$）
  ACTIVE_WINDOW_SECS     worktree 的 reflog 多新算「最近有人在動」（預設 1800）
  STALE_MARKER_SECS      wt 的 🤖 標記超過幾秒算死 session 的殘留、不再擋（預設 21600）
  LEASE_TTL_SECS         agent 租約超過幾秒沒有更新算過期（預設 21600）
  MR_QUERY               查 PR／MR 的替代程式，以 <repo> <branch> 呼叫、印出正規化 JSON 陣列（離線測試用）

輸出：
  stdout                 逐分支判定與每棵 worktree 的佔用訊號（--json 時為 JSON）
  OUTDIR/plan.sh         刪除計畫，人工檢視後自行執行
  OUTDIR/verdict.tsv     分支、PR／MR 編號、判定、merge commit、說明、tip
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
        r = git(self.path, "status", "--porcelain=v1")
        return len([ln for ln in r.stdout.splitlines() if ln.strip()]) if r.returncode == 0 else 0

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


# ---- PR／MR 查詢 ------------------------------------------------------------


def query_mrs(repo: Path, branch: str, forge: str, host: str) -> subprocess.CompletedProcess[str]:
    """印出正規化的 JSON 陣列，每筆含 iid、state（小寫）、merge_commit_sha、title。

    用分支名直查（gh --head、GitLab source_branch=），不用「列出已合併的清單」：
    清單有筆數上限，打滿時漏掉更早的項目，拿它做交集會漏刪也會誤判。
    """
    stub = os.environ.get("MR_QUERY")
    if stub:
        return run([stub, str(repo), branch])
    if forge == "github":
        r = run(
            ["gh", "pr", "list", "--head", branch, "--state", "all", "--limit", "100", "--json", "number,state,mergeCommit,title"],
            cwd=repo,
        )
        # squash 合併的 mergeCommit 是主幹上那顆單親 squash commit，它的 ^1 就是合併前的主幹
        return _normalize(r, lambda p: {
            "iid": p.get("number"),
            "state": (p.get("state") or "").lower(),
            "merge_commit_sha": (p.get("mergeCommit") or {}).get("oid"),
            "title": p.get("title") or "",
        })
    endpoint = f"projects/:id/merge_requests?source_branch={urllib.parse.quote(branch, safe='')}&state=all&per_page=20"
    r = run(["glab", "api", *(["--hostname", host] if host else []), endpoint], cwd=repo)
    # 專案採 fast-forward 合併方式時沒有 merge commit，落地的 commit 只在 squash_commit_sha
    return _normalize(r, lambda m: {**m, "merge_commit_sha": m.get("merge_commit_sha") or m.get("squash_commit_sha")})


def _normalize(r: subprocess.CompletedProcess[str], one) -> subprocess.CompletedProcess[str]:
    try:
        data = json.loads(r.stdout)
    except ValueError:
        return r  # 平台回了非 JSON（錯誤頁）：原樣交給 pick_mr 判成 PARSE_FAIL
    if isinstance(data, list):
        r.stdout = json.dumps([one(x) if isinstance(x, dict) else x for x in data], ensure_ascii=False)
    return r


def pick_mr(r: subprocess.CompletedProcess[str]) -> tuple[str, str, str]:
    """(編號, 狀態, merge commit)；有已合併且帶 SHA 的就取其中編號最大的，否則取編號最大的那筆。"""
    if r.returncode != 0:
        return "-", "QUERY_FAIL", "-"
    try:
        mrs = json.loads(r.stdout)
    except ValueError:
        return "-", "PARSE_FAIL", "-"
    mrs = [m for m in mrs if isinstance(m, dict)] if isinstance(mrs, list) else []
    if not mrs:
        return "-", "NO_MR", "-"
    merged = [m for m in mrs if m.get("state") == "merged" and m.get("merge_commit_sha")]
    m = max(merged or mrs, key=lambda x: x.get("iid") or 0)
    return str(m.get("iid")), str(m.get("state")), str(m.get("merge_commit_sha") or "-")


# ---- 判定 -------------------------------------------------------------------


def changed_lines(repo: Path, base: str, head: str, path: str) -> list[str]:
    """這段 diff 對單一檔案的增刪行。不用 patch-id：它連 context 行一起雜湊，分支基準與 squash
    基準不同（別的 PR 先進主幹）就必然不同，對 squash 工作流是系統性的假警報。"""
    r = git(repo, "--literal-pathspecs", "diff", "--no-renames", "--no-color", "--no-ext-diff", "--no-textconv", base, head, "--", path)
    lines = r.stdout.split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.startswith("@@")), len(lines))
    return [ln for ln in lines[start:] if ln[:1] in "+-" and ln]


def same_file(repo: Path, a: str, b: str, path: str) -> bool:
    return git(repo, "--literal-pathspecs", "diff", "--quiet", "--no-ext-diff", "--no-textconv", a, b, "--", path).returncode == 0


def judge(repo: Path, branch: str, tip: str, mr: tuple[str, str, str], default_ref: str, mainline: set[str], query_err: str) -> tuple[str, str]:
    _, state, sha = mr
    # tip 落在主幹的 first-parent 主線上＝分支只是主幹過去的某個狀態。只問 is-ancestor 不夠：
    # `merge -s ours` 或丟掉分支內容的衝突解法也會讓 tip 成為主幹祖先，內容卻沒進去。
    if tip and tip in mainline:
        return SAFE, f"分支 tip 落在 {default_ref} 的 first-parent 主線上"
    if state == "QUERY_FAIL":
        return NEEDS_HUMAN, f"查 PR／MR 失敗：{query_err or '（沒有錯誤訊息）'}"
    if state != "merged" or sha == "-":
        return NEEDS_HUMAN, f"MR 狀態={state}，無 merge_commit_sha"
    if git(repo, "merge-base", "--is-ancestor", sha, default_ref).returncode != 0:
        return NEEDS_HUMAN, f"merge commit 不在 {default_ref} 歷史內"
    base = git_out(repo, "merge-base", branch, f"{sha}^1")
    if not base:
        return NEEDS_HUMAN, "算不出 merge-base"
    # --no-renames：rename 偵測會讓 --name-only 只吐新路徑，舊路徑落在檢查範圍外，
    # 「rename 只落地一半」（新檔加了、舊檔沒刪）就永遠看不見
    files = git(repo, "diff", "-z", "--name-only", "--no-renames", base, branch).stdout.split("\0")
    missing = [f for f in files if f and not _landed(repo, branch, f, base, sha, default_ref)]
    if missing:
        return NEEDS_HUMAN, f"變更未完整出現在 {default_ref}：{' '.join(missing)}"
    return SAFE, f"貢獻已完整進 {default_ref}"


def _landed(repo: Path, branch: str, path: str, base: str, sha: str, default_ref: str) -> bool:
    """分支對這個檔案的增刪行，是否都在那次合併帶進主幹的變更裡。

    只要求包含、不要求相等：主幹基準較舊時合併帶進來的可以更多。不包含時再退兩步：
    該檔在分支上與現在的主幹相同（落差來自同步主幹時帶進來的別人的工作），
    或與合併結果相同（疊在先合併分支上的 squash），都不算落差。
    """
    ours = changed_lines(repo, base, branch, path)
    if not ours or not (Counter(ours) - Counter(changed_lines(repo, f"{sha}^1", sha, path))):
        return True
    return same_file(repo, default_ref, branch, path) or same_file(repo, branch, sha, path)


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


def write_plan(outdir: Path, repo: Path, verdicts: list[dict[str, str]], trees: list[Worktree], prefix: str) -> Path:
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
            ref = f"{prefix}{v['iid']}" if v["iid"] != "-" else "從未推上遠端"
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
    (outdir / "mr").mkdir(parents=True, exist_ok=True)

    origin = git_out(repo, "remote", "get-url", "origin")
    detected, host = parse_remote(origin)
    forge = os.environ.get("FORGE") or detected
    if not forge and os.environ.get("MR_QUERY"):
        forge = "custom"
    if not forge:
        print(f"無法從 origin URL ({origin or '無'}) 判斷 forge，請設定 FORGE=github 或 FORGE=gitlab", file=sys.stderr)
        return 1
    if forge not in {"github", "gitlab", "custom"} and not os.environ.get("MR_QUERY"):
        print(f"未知的 forge: {forge}", file=sys.stderr)
        return 1
    prefix = "!" if forge == "gitlab" else "#"

    # 裸 git，不經任何會改寫輸出或附加行為的 wrapper（曾有 wrapper 對 fetch 靜默 rebase 並 force-push）
    if run(["git", "-C", str(repo), "fetch", "--prune", "origin"], env={"GIT_TERMINAL_PROMPT": "0"}).returncode != 0:
        print("fetch 失敗，中止", file=sys.stderr)
        return 1
    default_ref = detect_default_ref(repo)
    if default_ref is None:
        print("找不到預設遠端主幹（已查 origin/HEAD 與 main/master/trunk/develop），請設定 DEFAULT_BRANCH", file=sys.stderr)
        return 1
    protected = re.compile(os.environ.get("PROTECTED_BRANCHES_RE") or DEFAULT_PROTECTED_RE)

    mainline = set(git_out(repo, "rev-list", "--first-parent", default_ref).split())

    def tip_of(b: str) -> str:
        return git_out(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{b}")

    # 從未推上的分支只收 tip 已在主線上的：其餘是還沒合併的本機工作，不是清理對象。不用 patch-id 或
    # git cherry 去認「內容其實已進主幹」：它們連 context 行一起雜湊，對 squash 是系統性假結論
    every = [(b, unpushed) for b, unpushed in candidates(repo, default_ref.removeprefix("origin/"), protected)
             if not unpushed or tip_of(b) in mainline]
    picked = every[:limit] if limit > 0 else every
    truncated = len(every) - len(picked)
    (outdir / "candidates.txt").write_text("".join(f"{b}\n" for b, _ in picked), encoding="utf-8")

    verdicts: list[dict[str, str]] = []
    for b, unpushed in picked:
        tip = tip_of(b)
        if unpushed:
            # 從沒推上遠端就不會有 PR／MR，不必查
            verdicts.append({"branch": b, "iid": "-", "verdict": SAFE, "merge_commit_sha": "-",
                             "note": f"從未推上遠端，tip 落在 {default_ref} 的 first-parent 主線上", "tip": tip})
            continue
        r = query_mrs(repo, b, forge, host)
        key = safe_key(b)
        (outdir / "mr" / f"{key}.json").write_text(r.stdout, encoding="utf-8", errors="surrogateescape")
        (outdir / "mr" / f"{key}.err").write_text(r.stderr, encoding="utf-8", errors="surrogateescape")
        mr = pick_mr(r)
        err = (r.stderr.strip().splitlines() or [""])[0]
        verdict, note = judge(repo, b, tip, mr, default_ref, mainline, err)
        verdicts.append({"branch": b, "iid": mr[0], "verdict": verdict, "merge_commit_sha": mr[2], "note": note, "tip": tip})
    (outdir / "verdict.tsv").write_text(
        "".join("\t".join((v["branch"], v["iid"], v["verdict"], v["merge_commit_sha"], v["note"], v["tip"])) + "\n" for v in verdicts),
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
    plan = write_plan(outdir, repo, verdicts, trees, prefix)

    if as_json:
        print(json.dumps({
            "repo": str(repo), "forge": forge, "default_branch": default_ref, "outdir": str(outdir),
            "plan_sh": str(plan), "total_candidates": len(picked), "truncated": truncated,
            "verdicts": verdicts, "worktrees": rows,
        }, ensure_ascii=False, indent=2))
        return 0

    print(f"== repo: {repo}\n== forge: {forge}\n== default: {default_ref}\n== outdir: {outdir}\n")
    more = f"（另有 {truncated} 支因 --limit={limit} 略過）" if truncated else ""
    print(f"候選分支（upstream 已消失，或從未推上遠端且 tip 在主線上；已排除保護分支）：{len(picked)} 支{more}\n")
    if not picked:
        print("無事可做。")
    else:
        print(f"{'分支':<52} {'MR':<6} {'判定':<12} 說明")
        for v in verdicts:
            print(f"{v['branch']:<52} {v['iid']:<6} {v['verdict']:<12} {v['note']}")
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
