#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""GitHub PR 的非互動操作：偵測預設分支、建立、設定 auto-merge、查驗狀態。

每個子指令都向 gh 要結果，不憑 CLI 印出的成功訊息下結論。
預設輸出「鍵: 值」文字；要解析時加 `--json`。
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_forge import detect_default_ref  # noqa: E402
from _hook_runtime import utf8_stdio  # noqa: E402

STRATEGIES = ("squash", "merge", "rebase")


def _run(cmd: list[str], *, cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=cwd,
        stdin=subprocess.DEVNULL,  # 沒有 TTY 時不等互動輸入，直接失敗
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return _run(["git", *args], cwd=cwd, timeout=60)


def _gh(repo: Path, args: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    if shutil.which("gh") is None:
        raise RuntimeError("找不到 gh：先安裝 GitHub CLI（https://cli.github.com），再執行 gh auth login")
    return _run(["gh", *args], cwd=repo, timeout=timeout)


def _require_github(repo: Path, timeout: int) -> None:
    """在 commit、push 之前就停下：由 gh 判斷遠端是不是它能操作的 GitHub（含 GHE），不自己猜主機名。"""
    r = _gh(repo, ["repo", "view", "--json", "url"], timeout)
    if r.returncode != 0:
        reason = (r.stderr.strip().splitlines() or [f"結束碼 {r.returncode}"])[0]
        raise RuntimeError(f"gh 查不到這個 repo（本技能只支援 GitHub）：{reason}")


def _ok(r: subprocess.CompletedProcess[str], what: str) -> str:
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or r.stdout.strip() or f"{what} 失敗（結束碼 {r.returncode}）")
    return r.stdout


def _repo_root(start: Path) -> Path:
    r = _git(start, "rev-parse", "--show-toplevel")
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(f"不在 git repository 內: {start}")
    return Path(r.stdout.strip()).resolve()


def _detect_default_branch(repo: Path, override: str | None) -> str:
    ref = detect_default_ref(repo, override=override, git_runner=lambda r, a: _git(r, *a))
    if ref is None:
        raise RuntimeError("找不到預設遠端主幹，請用 --target 指定")
    return ref.removeprefix("origin/")


def _find_templates(repo: Path) -> list[Path]:
    # 比對目錄裡的實際檔名（大小寫不拘）：逐一測候選路徑，在不分大小寫的檔案系統上會把同一份列兩次
    found = [
        p
        for folder in (repo / ".github", repo)
        if folder.is_dir()
        for p in sorted(folder.iterdir())
        if p.name.lower() == "pull_request_template.md"
    ]
    folder = repo / ".github" / "PULL_REQUEST_TEMPLATE"
    if folder.is_dir():
        found.extend(sorted(folder.glob("*.md")))
    return [p for p in found if p.is_file()]


def _current_branch(repo: Path) -> str:
    return _git(repo, "branch", "--show-current").stdout.strip()


def cmd_inspect(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    _require_github(repo, args.timeout)
    default_branch = _detect_default_branch(repo, args.target)
    status_lines = [ln for ln in _git(repo, "status", "--porcelain=v1").stdout.splitlines() if ln.strip()]
    ahead_res = _git(repo, "log", f"origin/{default_branch}..HEAD", "--oneline")
    return {
        "repo": str(repo),
        "branch": _current_branch(repo),
        "default_branch": default_branch,
        "head_sha": _git(repo, "rev-parse", "--verify", "HEAD").stdout.strip(),
        "dirty_count": len(status_lines),
        "dirty_files": status_lines[:30],
        "commits_ahead": [ln for ln in ahead_res.stdout.splitlines() if ln.strip()] if ahead_res.returncode == 0 else [],
        "templates": [str(p.relative_to(repo)) for p in _find_templates(repo)],
    }


def cmd_create(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    target = _detect_default_branch(repo, args.target)
    branch = _current_branch(repo)
    if not branch:
        raise RuntimeError("目前處於 detached HEAD，請先切換到分支")
    # 相對路徑照使用者下指令的位置解讀；gh 的 cwd 是 repo 根，不一定是同一處
    body_path = Path(args.body_file).resolve() if args.body_file else None
    if body_path and not body_path.is_file():
        raise RuntimeError(f"找不到內文檔案: {body_path}")
    cmd = ["pr", "create", "--base", target, "--head", branch, "--title", args.title]
    cmd += ["--body-file", str(body_path)] if body_path else ["--body", args.body or ""]
    if args.draft:
        cmd.append("--draft")
    out = _ok(_gh(repo, cmd, args.timeout), "gh pr create")
    return {"branch": branch, "target": target, "url": out.strip()}


def _resolve_id(repo: Path, args: argparse.Namespace) -> str:
    if args.id:
        return args.id
    branch = _current_branch(repo)
    r = _gh(repo, ["pr", "view", branch, "--json", "number"], args.timeout)
    return str(json.loads(_ok(r, f"查分支 {branch} 的 PR"))["number"])


def cmd_auto_merge(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    item_id = _resolve_id(repo, args)
    sha = args.sha or _git(repo, "rev-parse", "HEAD").stdout.strip()
    cmd = ["pr", "merge", item_id, "--auto", f"--{args.strategy}", "--match-head-commit", sha]
    if args.delete_branch:
        cmd.append("--delete-branch")
    out = _ok(_gh(repo, cmd, args.timeout), "gh pr merge --auto")
    return {"id": item_id, "sha": sha, "strategy": args.strategy, "output": out.strip()}


def _checks(repo: Path, item_id: str, timeout: int) -> list[dict[str, Any]]:
    r = _gh(repo, ["pr", "checks", item_id, "--json", "name,state,bucket,link"], timeout)
    # 沒有任何 check 時 gh 以錯誤結束（cli/cli v2.106.0 pkg/cmd/pr/checks/checks.go）
    if r.returncode != 0 and "no checks reported" in r.stderr:
        return []
    return json.loads(_ok(r, "gh pr checks") or "[]")


def _summarize_buckets(checks: list[dict[str, Any]]) -> str:
    buckets = {c.get("bucket") for c in checks}
    for b in ("fail", "pending", "cancel"):
        if b in buckets:
            return b
    return "pass" if checks else "none"


def cmd_status(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    item_id = _resolve_id(repo, args)
    fields = "number,url,state,autoMergeRequest,mergeStateStatus,mergeCommit,headRefOid"
    r = _gh(repo, ["pr", "view", item_id, "--json", fields], args.timeout)
    d = json.loads(_ok(r, "gh pr view"))
    checks = _checks(repo, item_id, args.timeout)
    return {
        "id": str(d.get("number")),
        "url": d.get("url"),
        "state": (d.get("state") or "").lower(),
        "auto_merge_active": d.get("autoMergeRequest") is not None,
        "merge_status": d.get("mergeStateStatus"),
        "head_sha": d.get("headRefOid"),
        "merge_commit_sha": (d.get("mergeCommit") or {}).get("oid"),
        "pipeline_status": _summarize_buckets(checks),
        "failed_jobs": [c.get("name") for c in checks if c.get("bucket") == "fail"],
    }


def _text(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _print(result: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    for key, value in result.items():
        if isinstance(value, list):
            print(f"{key}:" + ("" if value else " -"))
            for item in value:
                print(f"  {_text(item)}")
        else:
            print(f"{key}: {_text(value)}")


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", default=".", help="目標 repo 路徑（預設：目前目錄）")
    common.add_argument("--json", action="store_true", help="輸出 JSON（預設是「鍵: 值」文字）")
    common.add_argument("--timeout", type=int, default=60, help="每次呼叫 gh 的逾時秒數（預設 60）")

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="subcmd", required=True)
    p = sub.add_parser("inspect", parents=[common], help="分支、預設主幹、未提交檔案、領先的 commit 與 PR 範本")
    p.add_argument("--target", help="預設主幹（預設從 origin/HEAD 偵測）")
    p.set_defaults(handler=cmd_inspect)

    p = sub.add_parser("create", parents=[common], help="建立 PR")
    p.add_argument("--title", required=True)
    p.add_argument("--body-file", help="內文檔案（相對路徑以目前目錄解讀）")
    p.add_argument("--body", help="內文字串；有 --body-file 時忽略")
    p.add_argument("--target", help="目標分支（預設從 origin/HEAD 偵測）")
    p.add_argument("--draft", action="store_true")
    p.set_defaults(handler=cmd_create)

    p = sub.add_parser("auto-merge", parents=[common], help="設定 auto-merge，綁定目前的 head commit")
    p.add_argument("--id", help="PR 編號（預設查目前分支）")
    p.add_argument("--strategy", choices=STRATEGIES, default="squash", help="合併策略（預設 squash）")
    p.add_argument("--sha", help="綁定的 head commit SHA（預設 HEAD）")
    p.add_argument("--no-delete-branch", dest="delete_branch", action="store_false", help="合併後保留來源分支")
    p.set_defaults(handler=cmd_auto_merge)

    p = sub.add_parser("status", parents=[common], help="向 GitHub 查 PR 狀態、auto-merge、checks 與失敗的 job")
    p.add_argument("--id", help="PR 編號（預設查目前分支）")
    p.set_defaults(handler=cmd_status)
    return parser


def main() -> int:
    utf8_stdio()
    args = _parser().parse_args()
    try:
        result = args.handler(_repo_root(Path(args.repo)), args)
    except (RuntimeError, ValueError, KeyError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"pr.py 錯誤: {exc}", file=sys.stderr)
        return 1
    _print(result, args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
