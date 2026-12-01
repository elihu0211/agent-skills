#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨平台 GitHub PR / GitLab MR CLI（自動偵測 forge、主幹與模板）。"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any


def _utf8_stdio() -> None:
    for s in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


def _run(
    cmd: list[str],
    *,
    cwd: Path,
    timeout: int = 60,
    env: dict[str, str] | None = None,
    check: bool = False,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        cmd,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=merged_env,
        check=check,
    )


def _git(cwd: Path, *args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
    return _run(["git", *args], cwd=cwd, check=check)


def _repo_root(start: Path) -> Path:
    r = _git(start, "rev-parse", "--show-toplevel")
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(f"不在 git repository 內: {start}")
    return Path(r.stdout.strip()).resolve()


def _parse_remote(url: str) -> tuple[str, str]:
    """回傳 (forge, hostname)，未認出 forge 時 forge 為空字串。"""
    u = url.strip()
    host = ""
    if "://" in u:
        parsed = urllib.parse.urlparse(u)
        host = parsed.hostname or ""
    else:
        m = re.match(r"^(?:[^@]+@)?([A-Za-z0-9.-]+):", u)
        if m:
            host = m.group(1)
    lower = (host or u).lower()
    if "github" in lower:
        return "github", host or "github.com"
    if "gitlab" in lower:
        return "gitlab", host
    return "", host


def _detect_default_branch(repo: Path, override: str | None = None) -> str:
    if override:
        return override.removeprefix("origin/")
    r = _git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if r.returncode == 0 and r.stdout.strip():
        return r.stdout.strip().removeprefix("origin/")
    for cand in ("main", "master", "trunk", "develop"):
        c = _git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{cand}")
        if c.returncode == 0:
            return cand
    raise RuntimeError("找不到預設遠端主幹，請用 --target 指定")


def _find_templates(repo: Path) -> list[Path]:
    candidates = [
        repo / ".github" / "pull_request_template.md",
        repo / ".github" / "PULL_REQUEST_TEMPLATE.md",
        repo / "PULL_REQUEST_TEMPLATE.md",
    ]
    for folder in (
        repo / ".github" / "PULL_REQUEST_TEMPLATE",
        repo / ".gitlab" / "merge_request_templates",
    ):
        if folder.is_dir():
            candidates.extend(sorted(folder.glob("*.md")))
    return [p for p in candidates if p.is_file()]


def _resolve_forge_and_host(repo: Path, forge_arg: str | None, host_arg: str | None) -> tuple[str, str]:
    url_res = _git(repo, "remote", "get-url", "origin")
    remote_url = url_res.stdout.strip() if url_res.returncode == 0 else ""
    det_forge, det_host = _parse_remote(remote_url)
    forge = forge_arg or det_forge
    host = host_arg or det_host
    if forge not in ("github", "gitlab"):
        raise RuntimeError(f"無法從 origin ({remote_url or '無'}) 判斷平台，請傳入 --forge github 或 --forge gitlab")
    return forge, host


def _glab_host_args(host: str) -> list[str]:
    return ["--hostname", host] if host else []


def cmd_inspect(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    branch = _git(repo, "branch", "--show-current").stdout.strip()
    head_sha = _git(repo, "rev-parse", "--verify", "HEAD").stdout.strip()
    default_branch = _detect_default_branch(repo, args.target)
    forge, host = _resolve_forge_and_host(repo, args.forge, args.host)
    status_lines = [
        ln for ln in _git(repo, "status", "--porcelain=v1").stdout.splitlines() if ln.strip()
    ]
    ahead_res = _git(repo, "log", f"origin/{default_branch}..HEAD", "--oneline")
    commits_ahead = [ln for ln in ahead_res.stdout.splitlines() if ln.strip()] if ahead_res.returncode == 0 else []
    templates = _find_templates(repo)
    return {
        "repo": str(repo),
        "forge": forge,
        "host": host,
        "branch": branch,
        "default_branch": default_branch,
        "head_sha": head_sha,
        "dirty_count": len(status_lines),
        "dirty_files": status_lines[:30],
        "commits_ahead": commits_ahead,
        "templates": [str(p.relative_to(repo)) for p in templates],
    }


def cmd_create(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    forge, host = _resolve_forge_and_host(repo, args.forge, args.host)
    target = _detect_default_branch(repo, args.target)
    branch = _git(repo, "branch", "--show-current").stdout.strip()
    if not branch:
        raise RuntimeError("目前處於 detached HEAD，請先切換到分支")
    body_path = Path(args.body_file) if args.body_file else None
    if body_path and not body_path.is_file():
        raise RuntimeError(f"找不到內文檔案: {body_path}")

    if forge == "github":
        cmd = ["gh", "pr", "create", "--base", target, "--head", branch, "--title", args.title]
        if body_path:
            cmd.extend(["--body-file", str(body_path)])
        else:
            cmd.extend(["--body", args.body or ""])
        if args.draft:
            cmd.append("--draft")
        r = _run(cmd, cwd=repo, timeout=args.timeout)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or r.stdout.strip() or "gh pr create 失敗")
        return {"forge": forge, "branch": branch, "target": target, "output": r.stdout.strip()}

    # GitLab：GLAB_NO_PROMPT=1 + Python subprocess timeout=60 取代 perl alarm
    cmd = [
        "glab",
        "mr",
        "create",
        "--source-branch",
        branch,
        "--target-branch",
        target,
        "--title",
        args.title,
        "--yes",
    ]
    if args.strategy == "squash":
        cmd.append("--squash-before-merge")
    if args.delete_branch:
        cmd.append("--remove-source-branch")
    if args.draft:
        cmd.append("--draft")
    if body_path:
        cmd.extend(["--description-file", str(body_path)])
    else:
        cmd.extend(["--description", args.body or ""])
    try:
        r = _run(cmd, cwd=repo, timeout=args.timeout, env={"GLAB_NO_PROMPT": "1"})
    except subprocess.TimeoutExpired:
        # 逾時時先查 MR 是否已建好，無則改走 API POST
        q = _run(
            [
                "glab",
                "api",
                *_glab_host_args(host),
                f"projects/:id/merge_requests?source_branch={urllib.parse.quote(branch, safe='')}&state=opened",
            ],
            cwd=repo,
            timeout=30,
        )
        try:
            existing = json.loads(q.stdout or "[]")
        except Exception:
            existing = []
        if isinstance(existing, list) and existing:
            return {"forge": forge, "mr": existing[0], "note": "CLI 逾時後已確認 MR 存在"}
        api_cmd = [
            "glab",
            "api",
            *_glab_host_args(host),
            "-X",
            "POST",
            "projects/:id/merge_requests",
            "-f",
            f"source_branch={branch}",
            "-f",
            f"target_branch={target}",
            "-f",
            f"squash={'true' if args.strategy == 'squash' else 'false'}",
            "-f",
            f"remove_source_branch={'true' if args.delete_branch else 'false'}",
            "-f",
            f"title={args.title}",
        ]
        if body_path:
            api_cmd.extend(["-F", f"description=@{body_path}"])
        r = _run(api_cmd, cwd=repo, timeout=args.timeout)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or r.stdout.strip() or "glab api 建 MR 失敗")
        return {"forge": forge, "mr": json.loads(r.stdout), "fallback": "api"}

    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or r.stdout.strip() or "glab mr create 失敗")
    return {"forge": forge, "branch": branch, "target": target, "output": r.stdout.strip()}


def _resolve_pr_id(repo: Path, forge: str, host: str, id_arg: str | None) -> str:
    if id_arg:
        return id_arg
    branch = _git(repo, "branch", "--show-current").stdout.strip()
    if forge == "github":
        r = _run(["gh", "pr", "view", branch, "--json", "number"], cwd=repo, timeout=30)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or f"找不到分支 {branch} 的 PR")
        return str(json.loads(r.stdout)["number"])
    r = _run(
        [
            "glab",
            "api",
            *_glab_host_args(host),
            f"projects/:id/merge_requests?source_branch={urllib.parse.quote(branch, safe='')}&state=opened",
        ],
        cwd=repo,
        timeout=30,
    )
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or f"找不到分支 {branch} 的 MR")
    mrs = json.loads(r.stdout or "[]")
    if not mrs:
        raise RuntimeError(f"分支 {branch} 沒有開啟中的 MR")
    return str(mrs[0]["iid"])


def cmd_auto_merge(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    forge, host = _resolve_forge_and_host(repo, args.forge, args.host)
    item_id = _resolve_pr_id(repo, forge, host, args.id)
    sha = args.sha or _git(repo, "rev-parse", "HEAD").stdout.strip()

    if forge == "github":
        strat_flag = {"squash": "--squash", "merge": "--merge", "rebase": "--rebase"}[args.strategy]
        cmd = ["gh", "pr", "merge", item_id, "--auto", strat_flag, "--match-head-commit", sha]
        if args.delete_branch:
            cmd.append("--delete-branch")
        r = _run(cmd, cwd=repo, timeout=args.timeout)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or r.stdout.strip() or "gh pr merge --auto 失敗")
        return {"forge": forge, "id": item_id, "sha": sha, "strategy": args.strategy, "output": r.stdout.strip()}

    flag_name = "merge_when_pipeline_succeeds" if args.legacy_mwps else "auto_merge"
    cmd = [
        "glab",
        "api",
        *_glab_host_args(host),
        "-X",
        "PUT",
        f"projects/:id/merge_requests/{item_id}/merge",
        "-f",
        f"{flag_name}=true",
        "-f",
        f"squash={'true' if args.strategy == 'squash' else 'false'}",
        "-f",
        f"should_remove_source_branch={'true' if args.delete_branch else 'false'}",
        "-f",
        f"sha={sha}",
    ]
    r = _run(cmd, cwd=repo, timeout=args.timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or r.stdout.strip() or "glab auto-merge API 失敗")
    data = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {"raw": r.stdout.strip()}
    return {"forge": forge, "id": item_id, "sha": sha, "strategy": args.strategy, "response": data}


def cmd_status(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    forge, host = _resolve_forge_and_host(repo, args.forge, args.host)
    item_id = _resolve_pr_id(repo, forge, host, args.id)
    if forge == "github":
        r = _run(
            ["gh", "pr", "view", item_id, "--json", "number,url,state,autoMergeRequest,mergeStateStatus,mergeCommit,headRefOid"],
            cwd=repo,
            timeout=30,
        )
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or "gh pr view 失敗")
        d = json.loads(r.stdout)
        return {
            "forge": forge,
            "id": str(d.get("number")),
            "url": d.get("url"),
            "state": (d.get("state") or "").lower(),
            "auto_merge_active": d.get("autoMergeRequest") is not None,
            "merge_status": d.get("mergeStateStatus"),
            "head_sha": d.get("headRefOid"),
            "merge_commit_sha": (d.get("mergeCommit") or {}).get("oid"),
        }

    r = _run(["glab", "api", *_glab_host_args(host), f"projects/:id/merge_requests/{item_id}"], cwd=repo, timeout=30)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "glab api 查驗 MR 失敗")
    d = json.loads(r.stdout)
    return {
        "forge": forge,
        "id": str(d.get("iid")),
        "url": d.get("web_url"),
        "state": d.get("state"),
        "auto_merge_active": bool(d.get("merge_when_pipeline_succeeds") or d.get("auto_merge")),
        "merge_status": d.get("detailed_merge_status"),
        "head_sha": d.get("sha"),
        "merge_commit_sha": d.get("merge_commit_sha") or d.get("squash_commit_sha"),
        "head_pipeline_id": (d.get("head_pipeline") or {}).get("id"),
        "head_pipeline_status": (d.get("head_pipeline") or {}).get("status"),
    }


def cmd_cancel_stale(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    forge, host = _resolve_forge_and_host(repo, args.forge, args.host)
    if forge != "gitlab":
        return {"forge": forge, "cancelled": [], "note": "僅 GitLab MR 需手動取消過期 pipeline"}
    item_id = _resolve_pr_id(repo, forge, host, args.id)
    mr_res = _run(["glab", "api", *_glab_host_args(host), f"projects/:id/merge_requests/{item_id}"], cwd=repo, timeout=30)
    if mr_res.returncode != 0:
        raise RuntimeError(mr_res.stderr.strip() or "讀取 MR 失敗")
    mr = json.loads(mr_res.stdout)
    head_pid = (mr.get("head_pipeline") or {}).get("id")
    p_res = _run(
        ["glab", "api", *_glab_host_args(host), f"projects/:id/merge_requests/{item_id}/pipelines"],
        cwd=repo,
        timeout=30,
    )
    if p_res.returncode != 0:
        raise RuntimeError(p_res.stderr.strip() or "讀取 MR pipelines 失敗")
    pipelines = json.loads(p_res.stdout or "[]")
    if not pipelines:
        return {"forge": forge, "id": item_id, "cancelled": []}
    newest_id = max(int(p["id"]) for p in pipelines if "id" in p)
    keep_ids = {newest_id}
    if head_pid is not None:
        keep_ids.add(int(head_pid))
    cancelled: list[int] = []
    for p in pipelines:
        pid = int(p.get("id", 0))
        st = p.get("status", "")
        if pid not in keep_ids and st in {"running", "pending", "created", "waiting_for_resource"}:
            c = _run(["glab", "api", *_glab_host_args(host), "-X", "POST", f"projects/:id/pipelines/{pid}/cancel"], cwd=repo, timeout=30)
            if c.returncode == 0:
                cancelled.append(pid)
    return {"forge": forge, "id": item_id, "kept": sorted(keep_ids), "cancelled": cancelled}


def main() -> int:
    _utf8_stdio()
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", default=argparse.SUPPRESS, help="目標 repo 路徑（預設：目前目錄）")
    common.add_argument("--forge", choices=("github", "gitlab"), default=argparse.SUPPRESS, help="明確指定平台（預設從 origin 偵測）")
    common.add_argument("--host", default=argparse.SUPPRESS, help="明確指定 GitLab/GitHub host")
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="以 JSON 格式輸出")
    common.add_argument("--timeout", type=int, default=argparse.SUPPRESS, help="外部 CLI 逾時秒數（預設 60）")

    parser = argparse.ArgumentParser(description="GitHub PR / GitLab MR 非互動自動化輔助 CLI")
    parser.add_argument("--repo", default=".", help="目標 repo 路徑（預設：目前目錄）")
    parser.add_argument("--forge", choices=("github", "gitlab"), default=None, help="明確指定平台（預設從 origin 偵測）")
    parser.add_argument("--host", default=None, help="明確指定 GitLab/GitHub host")
    parser.add_argument("--json", action="store_true", help="強制以 JSON 格式輸出（預設即為 JSON）")
    parser.add_argument("--timeout", type=int, default=60, help="外部 CLI 逾時秒數（預設 60）")

    sub = parser.add_subparsers(dest="subcmd", required=True)
    p_ins = sub.add_parser("inspect", parents=[common], help="檢查分支、預設主幹、未提交檔案與 PR/MR 範本")
    p_ins.add_argument("--target", default=None)

    p_cr = sub.add_parser("create", parents=[common], help="建立 PR/MR（內含 GitLab timeout 保護與 API 退路）")
    p_cr.add_argument("--title", required=True)
    p_cr.add_argument("--body-file", default=None)
    p_cr.add_argument("--body", default=None)
    p_cr.add_argument("--target", default=None)
    p_cr.add_argument("--strategy", choices=("squash", "merge", "rebase"), default="squash")
    p_cr.add_argument("--no-delete-branch", dest="delete_branch", action="store_false")
    p_cr.add_argument("--draft", action="store_true")

    p_am = sub.add_parser("auto-merge", parents=[common], help="啟用 PR/MR auto-merge")
    p_am.add_argument("--id", default=None, help="PR/MR 編號（預設查當前分支）")
    p_am.add_argument("--strategy", choices=("squash", "merge", "rebase"), default="squash")
    p_am.add_argument("--sha", default=None, help="綁定 head commit SHA（預設 HEAD）")
    p_am.add_argument("--no-delete-branch", dest="delete_branch", action="store_false")
    p_am.add_argument("--legacy-mwps", action="store_true", help="GitLab 17.11 以前改用 merge_when_pipeline_succeeds")

    p_st = sub.add_parser("status", parents=[common], help="向平台查驗 PR/MR 真實狀態與 auto-merge 結果")
    p_st.add_argument("--id", default=None)

    p_cs = sub.add_parser("cancel-stale", parents=[common], help="取消 GitLab MR 過期的舊 pipeline（保留 head_pipeline 與最新）")
    p_cs.add_argument("--id", default=None)

    args = parser.parse_args()
    try:
        repo = _repo_root(Path(args.repo))
        handlers = {
            "inspect": cmd_inspect,
            "create": cmd_create,
            "auto-merge": cmd_auto_merge,
            "status": cmd_status,
            "cancel-stale": cmd_cancel_stale,
        }
        result = handlers[args.subcmd](repo, args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"pr.py 錯誤: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
