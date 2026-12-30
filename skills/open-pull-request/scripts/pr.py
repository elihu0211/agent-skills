#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""GitHub PR 的非互動操作：檢視現況與平台規定、建立、設定 auto-merge、查驗狀態。

預設分支、允許的合併方式、必要的 check 都向 GitHub 查，不在這裡假設；查不到就說查不到。
每個子指令都向 gh 要結果，不憑 CLI 印出的成功訊息下結論。預設輸出「鍵: 值」文字；要解析時加 `--json`。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _git_forge import (
    branch_rules,
    default_remote,
    first_error,
    gh,
    gh_api,
    github_problem,
    run,
)
from _hook_runtime import utf8_stdio

STRATEGIES = ("squash", "merge", "rebase")
#: `gh repo view --json` 的欄位 → 合併方式
_ALLOWED_FIELDS = {"squashMergeAllowed": "squash", "mergeCommitAllowed": "merge", "rebaseMergeAllowed": "rebase"}
_REPO_FIELDS = ("nameWithOwner", "defaultBranchRef", "deleteBranchOnMerge", *_ALLOWED_FIELDS)
_DIRTY_SHOWN = 30


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return run(["git", *args], cwd=cwd, timeout=60)


def _ok(r: subprocess.CompletedProcess[str], what: str) -> str:
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or r.stdout.strip() or f"{what} 失敗（結束碼 {r.returncode}）")
    return r.stdout


def _repo_root(start: Path) -> Path:
    r = _git(start, "rev-parse", "--show-toplevel")
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(f"不在 git repository 內: {start}")
    return Path(r.stdout.strip()).resolve()


def _current_branch(repo: Path) -> str:
    return _git(repo, "branch", "--show-current").stdout.strip()


# ---- 平台的規定 ---------------------------------------------------------------


def _repo_info(repo: Path, timeout: int) -> dict[str, Any]:
    r = gh(repo, "repo", "view", "--json", ",".join(_REPO_FIELDS), timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(github_problem(repo, timeout=timeout) or f"gh repo view 失敗：{first_error(r)}")
    return json.loads(r.stdout)


def _default_branch(info: dict[str, Any]) -> str:
    name = (info.get("defaultBranchRef") or {}).get("name")
    if not name:
        raise RuntimeError("GitHub 沒有回報預設分支（空的 repo？），請用 --target 指定")
    return name


def _policy(repo: Path, base: str, info: dict[str, Any], timeout: int) -> dict[str, Any]:
    """GitHub 對併入 base 的規定。查不到的項目是 None，和「沒有規定」分開。"""
    rules = branch_rules(repo, base, timeout=timeout)
    quoted = urllib.parse.quote(base, safe="")
    classic = gh_api(repo, f"repos/{{owner}}/{{repo}}/branches/{quoted}", timeout=timeout)
    settings = gh_api(repo, "repos/{owner}/{repo}", timeout=timeout)

    methods = {name for field, name in _ALLOWED_FIELDS.items() if info.get(field)}
    checks: set[str] = set()
    for rule in rules or []:
        params = rule.get("parameters") or {}
        if rule.get("type") == "pull_request" and params.get("allowed_merge_methods"):
            methods &= set(params["allowed_merge_methods"])
        elif rule.get("type") == "required_linear_history":
            methods.discard("merge")
        elif rule.get("type") == "required_status_checks":
            checks |= {c["context"] for c in params.get("required_status_checks") or []}
    protection = (classic or {}).get("protection") or {}
    checks |= set((protection.get("required_status_checks") or {}).get("contexts") or [])
    known = rules is not None and classic is not None
    return {
        "merge_methods": [m for m in STRATEGIES if m in methods],
        "merge_queue": None if rules is None else any(r.get("type") == "merge_queue" for r in rules),
        "required_checks": sorted(checks) if checks or known else None,
        "auto_merge_allowed": (settings or {}).get("allow_auto_merge"),
        "delete_branch_on_merge": info.get("deleteBranchOnMerge"),
    }


def _pick_strategy(asked: str | None, policy: dict[str, Any]) -> str | None:
    """指定的 > 唯一允許的 > squash（有允許時）；merge queue 由佇列決定，不給。"""
    if policy["merge_queue"]:
        return None
    allowed = policy["merge_methods"]
    if asked:
        if allowed and asked not in allowed:
            raise RuntimeError(f"這個分支不允許 {asked} 合併；允許的是 {'、'.join(allowed)}")
        return asked
    if len(allowed) == 1:
        return allowed[0]
    if "squash" in allowed:
        return "squash"
    raise RuntimeError(f"請用 --strategy 指定合併方式（允許：{'、'.join(allowed) or '查不到'}）")


# ---- 子指令 ------------------------------------------------------------------


def _remote_of(repo: Path, name_with_owner: str) -> str:
    """gh 認定的 base repo 是哪個遠端（fork 工作流裡不是 origin）。"""
    wanted = f"/{name_with_owner}".lower()
    for line in _git(repo, "remote", "-v").stdout.splitlines():
        name, url, *_ = line.split()
        if url.lower().removesuffix(".git").replace(":", "/").replace("\\", "/").endswith(wanted):
            return name
    if remote := default_remote(repo):
        return remote
    raise RuntimeError(f"沒有指向 {name_with_owner} 的 git 遠端")


def _find_templates(repo: Path) -> list[Path]:
    """GitHub 認的位置：根目錄、`docs/`、`.github/` 裡的單一範本，或其中的 `PULL_REQUEST_TEMPLATE/`。"""
    # 比對目錄裡的實際檔名（大小寫不拘）：逐一測候選路徑，在不分大小寫的檔案系統上會把同一份列兩次
    found: list[Path] = []
    for folder in (repo / ".github", repo, repo / "docs"):
        for p in sorted(folder.iterdir()) if folder.is_dir() else []:
            if p.is_file() and p.name.lower() == "pull_request_template.md":
                found.append(p)
            elif p.is_dir() and p.name.lower() == "pull_request_template":
                found.extend(sorted(p.glob("*.md")))
    return found


def cmd_inspect(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    info = _repo_info(repo, args.timeout)  # 先確認 gh 能用，在 commit、push 之前就停下
    target = args.target or _default_branch(info)
    remote = _remote_of(repo, info["nameWithOwner"])
    _ok(_git(repo, "fetch", "--quiet", remote, f"+refs/heads/{target}:refs/remotes/{remote}/{target}"), "git fetch")
    base = f"refs/remotes/{remote}/{target}"
    dirty = [ln for ln in _git(repo, "status", "--porcelain=v1").stdout.splitlines() if ln.strip()]
    ahead = _git(repo, "log", "--oneline", f"{base}..HEAD")
    behind = _git(repo, "rev-list", "--count", f"HEAD..{base}")
    return {
        "repo": str(repo),
        "branch": _current_branch(repo),
        "default_branch": target,
        "base_ref": f"{remote}/{target}",
        "head_sha": _git(repo, "rev-parse", "--verify", "HEAD").stdout.strip(),
        "dirty_count": len(dirty),
        "dirty_files": dirty[:_DIRTY_SHOWN],
        "commits_ahead": ahead.stdout.splitlines() if ahead.returncode == 0 else [],
        "commits_behind": int(behind.stdout) if behind.returncode == 0 else None,
        "templates": [p.relative_to(repo).as_posix() for p in _find_templates(repo)],
        **_policy(repo, target, info, args.timeout),
    }


def cmd_create(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    target = args.target or _default_branch(_repo_info(repo, args.timeout))
    branch = _current_branch(repo)
    if not branch:
        raise RuntimeError("目前處於 detached HEAD，請先切換到分支")
    if branch == target:
        raise RuntimeError(f"目前就在目標分支 {target}，請先 git switch -c <type/desc>")
    # 相對路徑照使用者下指令的位置解讀；gh 的 cwd 是 repo 根，不一定是同一處
    body_path = Path(args.body_file).resolve() if args.body_file else None
    if body_path and not body_path.is_file():
        raise RuntimeError(f"找不到內文檔案: {body_path}")
    cmd = ["pr", "create", "--base", target, "--head", branch, "--title", args.title]
    cmd += ["--body-file", str(body_path)] if body_path else ["--body", args.body or ""]
    if args.draft:
        cmd.append("--draft")
    out = _ok(gh(repo, *cmd, timeout=args.timeout), "gh pr create")
    return {"branch": branch, "target": target, "url": out.strip()}


def _view(repo: Path, args: argparse.Namespace, *fields: str) -> dict[str, Any]:
    """指定的 PR，或目前分支的 PR。"""
    selector = args.id or _current_branch(repo)
    if not selector:
        raise RuntimeError("目前處於 detached HEAD，請用 --id 指定 PR")
    r = gh(repo, "pr", "view", selector, "--json", ",".join(fields), timeout=args.timeout)
    return json.loads(_ok(r, f"查 PR {selector}"))


def cmd_auto_merge(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    pr = _view(repo, args, "number", "baseRefName", "isDraft")
    base = pr["baseRefName"]
    policy = _policy(repo, base, _repo_info(repo, args.timeout), args.timeout)
    if pr.get("isDraft"):
        raise RuntimeError("這是 draft PR，請先 gh pr ready")
    if policy["auto_merge_allowed"] is False and not policy["merge_queue"]:
        raise RuntimeError("repo 沒有開放 auto-merge（Settings → General → Pull Requests）")
    if not policy["required_checks"] and not args.allow_no_required_checks:
        found = "查不到" if policy["required_checks"] is None else "沒有"
        raise RuntimeError(
            f"{base} {found}必要的 status check：--auto 不會等 CI，可能立刻合併。"
            "請等 status 顯示 checks 全過再合併；使用者確認不用等時加 --allow-no-required-checks"
        )
    strategy = _pick_strategy(args.strategy, policy)
    sha = args.sha or _git(repo, "rev-parse", "HEAD").stdout.strip()
    number = str(pr["number"])
    cmd = ["pr", "merge", number, "--auto", *([f"--{strategy}"] if strategy else []), "--match-head-commit", sha]
    _ok(gh(repo, *cmd, timeout=args.timeout), "gh pr merge --auto")
    after = _view(repo, argparse.Namespace(id=number, timeout=args.timeout), "state", "autoMergeRequest", "mergeStateStatus")
    return {
        "id": number,
        "sha": sha,
        "strategy": strategy or "merge queue",
        "required_checks": policy["required_checks"],
        "state": (after.get("state") or "").lower(),
        "auto_merge_active": after.get("autoMergeRequest") is not None,
        "merge_status": after.get("mergeStateStatus"),
    }


def _checks(repo: Path, item_id: str, timeout: int) -> list[dict[str, Any]]:
    r = gh(repo, "pr", "checks", item_id, "--json", "name,state,bucket,link", timeout=timeout)
    if r.returncode != 0 and "no checks reported" in r.stderr:  # 沒有任何 check 時 gh 以錯誤結束
        return []
    return json.loads(_ok(r, "gh pr checks") or "[]")


def _summarize_buckets(checks: list[dict[str, Any]]) -> str:
    buckets = {c.get("bucket") for c in checks}
    for b in ("fail", "pending", "cancel"):
        if b in buckets:
            return b
    return "pass" if checks else "none"


def cmd_status(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    d = _view(repo, args, "number", "url", "state", "isDraft", "autoMergeRequest", "mergeStateStatus", "mergeCommit", "headRefOid")
    checks = _checks(repo, str(d["number"]), args.timeout)
    return {
        "id": str(d["number"]),
        "url": d.get("url"),
        "state": (d.get("state") or "").lower(),
        "draft": d.get("isDraft"),
        "auto_merge_active": d.get("autoMergeRequest") is not None,
        "merge_status": d.get("mergeStateStatus"),
        "head_sha": d.get("headRefOid"),
        "merge_commit_sha": (d.get("mergeCommit") or {}).get("oid"),
        "pipeline_status": _summarize_buckets(checks),
        "failed_jobs": [c.get("name") for c in checks if c.get("bucket") == "fail"],
    }


# ---- 命令列 ------------------------------------------------------------------


def _text(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _print(result: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    for key, value in result.items():
        if isinstance(value, list):
            print(f"{key}:" + ("" if value else " （沒有）"))
            for item in value:
                print(f"  {_text(item)}")
        else:
            print(f"{key}: {_text(value)}")


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", default=".", help="目標 repo 路徑（預設：目前目錄）")
    common.add_argument("--json", action="store_true", help="輸出 JSON（預設是「鍵: 值」文字，`-` 代表查不到）")
    common.add_argument("--timeout", type=int, default=60, help="每次呼叫 gh 的逾時秒數（預設 60）")

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="subcmd", required=True)
    p = sub.add_parser("inspect", parents=[common], help="分支現況、PR 範本，與 GitHub 對目標分支的合併規定")
    p.add_argument("--target", help="目標分支（預設用 GitHub 的預設分支）")
    p.set_defaults(handler=cmd_inspect)

    p = sub.add_parser("create", parents=[common], help="建立 PR")
    p.add_argument("--title", required=True)
    p.add_argument("--body-file", help="內文檔案（相對路徑以目前目錄解讀）")
    p.add_argument("--body", help="內文字串；有 --body-file 時忽略")
    p.add_argument("--target", help="目標分支（預設用 GitHub 的預設分支）")
    p.add_argument("--draft", action="store_true")
    p.set_defaults(handler=cmd_create)

    p = sub.add_parser("auto-merge", parents=[common], help="設定 auto-merge，綁定目前的 head commit")
    p.add_argument("--id", help="PR 編號（預設查目前分支）")
    p.add_argument("--strategy", choices=STRATEGIES, help="合併方式（預設：唯一允許的那種，或 squash）")
    p.add_argument("--sha", help="綁定的 head commit SHA（預設 HEAD）")
    p.add_argument("--allow-no-required-checks", action="store_true", help="目標分支沒有必要的 check 時也照樣設定（可能立刻合併）")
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
    except (RuntimeError, ValueError, KeyError, OSError) as exc:
        print(f"pr.py 錯誤: {exc}", file=sys.stderr)
        return 1
    _print(result, args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
