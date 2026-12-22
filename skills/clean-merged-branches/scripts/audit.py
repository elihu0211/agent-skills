#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""分支清理稽核（唯讀）：判定哪些本機分支與 worktree 可以刪，寫出待人工執行的 plan.sh，不刪任何東西。

候選只有本機分支（不是保護分支、也不是預設分支）：upstream 已不存在（遠端分支已刪）的，判定看 PR 狀態，
再逐檔比對內容是否進了預設分支；從未推上遠端的，只收 tip 已在預設分支 first-parent 主線上的（直接推上主幹的
工作流）。判定在 landed.py，worktree 佔用在 occupancy.py，計畫在 plan.py。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_forge import DEFAULT_PROTECTED_RE, default_branch, default_remote, github_problem, protected_pattern  # noqa: E402
from _hook_runtime import utf8_stdio  # noqa: E402
from gitcmd import git, git_out  # noqa: E402
from landed import SAFE, find_pr, judge  # noqa: E402
from occupancy import THRESHOLDS, Occupancy  # noqa: E402
from plan import BUSY, FREE, summarize_ignored, write_plan  # noqa: E402

ENV_HELP = f"""\
環境變數：
  DEFAULT_BRANCH         預設分支，可寫成「分支」或「遠端/分支」（預設向遠端查）
  PROTECTED_BRANCHES_RE  永不列入候選的分支，Python 正規表示式（re.search）
                         （預設 {DEFAULT_PROTECTED_RE}）
  ACTIVE_WINDOW_SECS     worktree 的 reflog 多新算「最近有人在動」（預設 {THRESHOLDS["ACTIVE_WINDOW_SECS"]}）
  STALE_MARKER_SECS      wt 的 🤖 標記超過幾秒算死 session 的殘留、不再擋（預設 {THRESHOLDS["STALE_MARKER_SECS"]}）
  LEASE_TTL_SECS         agent 租約超過幾秒沒有更新算過期（預設 {THRESHOLDS["LEASE_TTL_SECS"]}）
  PR_QUERY               查 PR 的替代程式，以 <repo> <branch> 呼叫、印出 JSON 陣列，每筆含
                         number、state（小寫）、merge_commit_sha、head_sha

輸出：
  stdout                 逐分支判定，與停在候選分支上的 worktree 的佔用訊號（--json 時為 JSON）
  OUTDIR/plan.sh         刪除計畫，人工檢視後自行執行
  OUTDIR/verdict.tsv     分支、PR 編號、判定、merge commit、說明、tip
  OUTDIR/worktrees.tsv   路徑、分支、髒檔數、佔用行程、wt 標記、reflog 秒數、shell 在樹內、租約、忽略檔數

結束碼：0 完成｜1 無法稽核（原因在 stderr）｜2 參數錯誤
"""


class CannotAudit(Exception):
    """前提不成立：什麼都不寫，說明原因後結束。"""


def candidates(repo: Path, default_name: str, protected: re.Pattern[str]) -> list[tuple[str, bool]]:
    """(分支, 是否從未推上遠端)。

    沒設 upstream、任何遠端也沒有同名分支的才算從未推上；遠端還有同名分支（推過但沒加 -u）時，
    它還在遠端流程裡，不列入。
    """
    out = git_out(repo, "for-each-ref", "--format=%(refname)%09%(upstream)%09%(upstream:track)", "refs/heads")
    remote = set(git_out(repo, "for-each-ref", "--format=%(refname:lstrip=3)", "refs/remotes").splitlines())
    names: list[tuple[str, bool]] = []
    for line in out.splitlines():
        ref, upstream, track = (line.split("\t") + ["", ""])[:3]
        name = ref.removeprefix("refs/heads/")
        if protected.search(name) or name == default_name:
            continue
        if track == "[gone]":
            names.append((name, False))
        elif not upstream and name not in remote:
            names.append((name, True))
    return names


def list_worktrees(repo: Path) -> list[dict[str, str]]:
    """repo 以外的 worktree：path、HEAD、branch（detached 時沒有）。"""
    records: list[dict[str, str]] = []
    for field in git(repo, "worktree", "list", "--porcelain", "-z").stdout.split("\0"):
        key, _, value = field.partition(" ")
        if key == "worktree":
            records.append({"path": value})
        elif records and key in {"HEAD", "branch", "bare"}:
            records[-1][key] = value.removeprefix("refs/heads/")
    here = os.path.realpath(repo)
    return [r for r in records if "bare" not in r and os.path.realpath(r["path"]) != here]


def describe(record: dict[str, str], now: float) -> dict[str, object]:
    occ = Occupancy(Path(record["path"]), now)
    return {
        "path": record["path"],
        "branch": record["branch"],
        "head": record.get("HEAD", ""),
        "dirty": occ.dirty,
        "hold": occ.holders or "-",
        "marker": occ.marker[0] or "-",
        "age_secs": occ.reflog_age,
        "inside": occ.inside,
        "lease": occ.lease or "-",
        "ignored": occ.ignored,
        "busy": occ.reason(),
    }


def audit(repo_arg: str, outdir_arg: str | None, limit: int) -> dict[str, object]:
    top = git_out(Path(repo_arg), "rev-parse", "--show-toplevel")
    if not top:
        raise CannotAudit(f"不是 git repo: {repo_arg}")
    repo = Path(top)
    protected = protected_pattern()
    default = default_branch(repo, override=os.environ.get("DEFAULT_BRANCH"), ask_remote=True)
    if default is None:
        raise CannotAudit("查不到遠端的預設分支，請以 DEFAULT_BRANCH=<遠端>/<分支> 指定")
    # 分支推到哪個遠端、預設分支在哪個遠端可能不同（fork 工作流），兩邊都要是最新的
    for remote in dict.fromkeys((default.remote, default_remote(repo) or default.remote)):
        r = git(repo, "fetch", "--prune", remote)
        if r.returncode != 0:
            raise CannotAudit(f"git fetch {remote} 失敗：{r.stderr.strip()}")
    mainline = set(git_out(repo, "rev-list", "--first-parent", default.ref).split())
    if not mainline:
        raise CannotAudit(f"找不到遠端追蹤分支 {default.ref}，請檢查 DEFAULT_BRANCH")

    # 從未推上的分支只收 tip 已在主線上的：其餘是還沒合併的本機工作，不是清理對象
    every = [
        (name, unpushed, tip)
        for name, unpushed in candidates(repo, default.name, protected)
        if (tip := git_out(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}")) in mainline or not unpushed
    ]
    picked = every[:limit] if limit > 0 else every
    # 有分支要靠 PR 判定才需要 gh；不能查就在逐支查詢前停下，而不是整批報「查 PR 失敗」
    if not os.environ.get("PR_QUERY") and any(tip not in mainline for _, _, tip in picked):
        if why := github_problem(repo):
            raise CannotAudit(why)

    verdicts: list[dict[str, str]] = []
    for name, unpushed, tip in picked:
        row = {"branch": name, "number": "-", "verdict": SAFE, "merge_commit_sha": "-", "tip": tip}
        if unpushed:  # 從沒推上遠端就不會有 PR，不必查
            row["note"] = f"從未推上遠端，tip 落在 {default} 的 first-parent 主線上"
        else:
            pr = find_pr(repo, name)
            row["number"], row["merge_commit_sha"] = pr.number, pr.merge_sha or "-"
            row["verdict"], row["note"] = judge(repo, tip, pr, default, mainline)
        verdicts.append(row)

    registered = list_worktrees(repo)
    names, now = {v["branch"] for v in verdicts}, time.time()
    trees = [describe(r, now) for r in registered if r.get("branch") in names]
    missing = any(not os.path.isdir(r["path"]) for r in registered)
    outdir = Path(outdir_arg) if outdir_arg else Path(tempfile.mkdtemp(prefix="branch-audit-"))
    outdir.mkdir(parents=True, exist_ok=True)
    write_tsv(outdir / "verdict.tsv", verdicts, ("branch", "number", "verdict", "merge_commit_sha", "note", "tip"))
    flat = [{**t, "inside": "yes" if t["inside"] else "no", "ignored": len(t["ignored"])} for t in trees]
    write_tsv(
        outdir / "worktrees.tsv", flat,
        ("path", "branch", "dirty", "hold", "marker", "age_secs", "inside", "lease", "ignored"),
    )  # fmt: skip
    plan = write_plan(outdir, repo, Path(__file__).resolve(), verdicts, trees, prune=missing)
    return {
        "repo": str(repo), "default_branch": str(default), "outdir": str(outdir), "plan_sh": str(plan),
        "total_candidates": len(picked), "truncated": len(every) - len(picked), "verdicts": verdicts, "worktrees": trees,
    }  # fmt: skip


def write_tsv(path: Path, rows: list[dict], columns: tuple[str, ...]) -> None:
    # 欄位裡的換行與 tab 會讓一列變成兩列
    text = "".join("\t".join(re.sub(r"[\t\r\n]+", " ", str(row[c])) for c in columns) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8", errors="surrogateescape")


def print_report(d: dict) -> None:
    print(f"== repo: {d['repo']}\n== default: {d['default_branch']}\n== outdir: {d['outdir']}\n")
    more = f"（另有 {d['truncated']} 支因 --limit 略過）" if d["truncated"] else ""
    print(f"候選分支（upstream 已消失，或從未推上遠端且 tip 在主線上；已排除保護分支）：{d['total_candidates']} 支{more}\n")
    if not d["verdicts"]:
        print("無事可做。")
    else:
        print(f"{'分支':<52} {'PR':<6} {'判定':<12} 說明")
        for v in d["verdicts"]:
            print(f"{v['branch']:<52} {v['number']:<6} {v['verdict']:<12} {v['note']}")
    for w in d["worktrees"]:
        print(f"\nworktree {w['path']}（{w['branch']}）")
        print(f"  佔用：{w['busy'] or '沒有佔用訊號'}")
        print(f"  髒檔 {w['dirty']}｜行程 {w['hold']}｜租約 {w['lease']}｜標記 {w['marker']}｜reflog {w['age_secs']}s 前")
        if w["ignored"]:
            print(f"  移除時會一併刪掉被 git 忽略的檔案：{summarize_ignored(w['ignored'])}")
    print(f"\n刪除計畫（未執行）：{d['plan_sh']}")


def main() -> int:
    utf8_stdio()
    sys.stdout.reconfigure(errors="backslashreplace")  # 非 UTF-8 檔名也要印得出來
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
        "--busy", metavar="WORKTREE",
        help=f"只判定這棵 worktree 此刻是否被佔用（plan.sh 用）：佔用時印出理由並以 {BUSY} 結束，"
        f"確定沒有佔用以 {FREE} 結束，其他結束碼是判定失敗",
    )  # fmt: skip
    args = parser.parse_args()
    if args.busy:
        reason = Occupancy(Path(args.busy)).reason()
        if reason:
            print(reason)
        return BUSY if reason else FREE
    # 位置參數依序補上沒用選項給的 REPO、OUTDIR
    rest = [p for p in (args.repo_path, args.outdir_path) if p]
    repo = args.repo or (rest.pop(0) if rest else ".")
    outdir = args.outdir or (rest.pop(0) if rest else None)
    if rest:
        parser.error(f"多餘參數: {rest[0]}")
    try:
        report = audit(repo, outdir, args.limit)
    except (CannotAudit, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_report(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
