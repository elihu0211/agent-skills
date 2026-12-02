#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""GitHub PR／GitLab MR 的非互動操作：偵測平台與預設分支、建立、設定 auto-merge、查驗狀態、取消過期 pipeline。

每個子指令都向平台 CLI（gh、glab）要結果，不憑 CLI 印出的成功訊息下結論。
預設輸出「鍵: 值」文字；要解析時加 `--json`。
"""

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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _hook_runtime import utf8_stdio  # noqa: E402

STRATEGIES = ("squash", "merge", "rebase")
_PENDING_PIPELINE = {"running", "pending", "created", "waiting_for_resource", "preparing", "scheduled"}


def _run(
    cmd: list[str], *, cwd: Path, timeout: int, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=cwd,
        stdin=subprocess.DEVNULL,  # 沒有 TTY 時 glab 可能等互動輸入；關掉 stdin 讓它直接失敗
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env={**os.environ, **env} if env else None,
    )


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return _run(["git", *args], cwd=cwd, timeout=60)


def _ok(r: subprocess.CompletedProcess[str], what: str) -> str:
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or r.stdout.strip() or f"{what} 失敗（結束碼 {r.returncode}）")
    return r.stdout


def _repo_root(start: Path) -> Path:
    r = _git(start, "rev-parse", "--show-toplevel")
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(f"不在 git repository 內: {start}")
    return Path(r.stdout.strip()).resolve()


def parse_remote(url: str) -> tuple[str, str]:
    """origin URL → (平台, 主機)。主機名含 github／gitlab 就認得（涵蓋 GHE 與自架 GitLab）；認不出平台時回傳空字串。"""
    u = url.strip()
    if "://" in u:
        host = urllib.parse.urlparse(u).hostname or ""
    else:
        m = re.match(r"^(?:[^@/]+@)?([A-Za-z0-9.-]+):", u)
        host = m.group(1) if m else ""
    probe = (host or u).lower()
    if "github" in probe:
        return "github", host or "github.com"
    if "gitlab" in probe:
        return "gitlab", host
    return "", host


def _detect_default_branch(repo: Path, override: str | None) -> str:
    if override:
        return override.removeprefix("origin/")
    r = _git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if r.returncode == 0 and r.stdout.strip():
        return r.stdout.strip().removeprefix("origin/")
    for cand in ("main", "master", "trunk", "develop"):
        if _git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{cand}").returncode == 0:
            return cand
    raise RuntimeError("找不到預設遠端主幹，請用 --target 指定")


def _find_templates(repo: Path) -> list[Path]:
    candidates = [
        repo / ".github" / "pull_request_template.md",
        repo / ".github" / "PULL_REQUEST_TEMPLATE.md",
        repo / "PULL_REQUEST_TEMPLATE.md",
    ]
    for folder in (repo / ".github" / "PULL_REQUEST_TEMPLATE", repo / ".gitlab" / "merge_request_templates"):
        if folder.is_dir():
            candidates.extend(sorted(folder.glob("*.md")))
    return [p for p in candidates if p.is_file()]


def _forge(repo: Path, args: argparse.Namespace) -> tuple[str, str]:
    url_res = _git(repo, "remote", "get-url", "origin")
    remote_url = url_res.stdout.strip() if url_res.returncode == 0 else ""
    det_forge, det_host = parse_remote(remote_url)
    forge = args.forge or det_forge
    if forge not in ("github", "gitlab"):
        raise RuntimeError(f"無法從 origin ({remote_url or '無'}) 判斷平台，請傳入 --forge github 或 --forge gitlab")
    if forge == "github" and args.host:
        # gh 在 repo 內一律從 git remote 推得主機，GH_HOST 也只在推不出來時才用（gh help environment）
        raise RuntimeError("--host 只用於 GitLab；GitHub 的主機由 gh 依 origin 推得")
    return forge, args.host or det_host


def _glab_api(host: str, *args: str) -> list[str]:
    return ["glab", "api", *(["--hostname", host] if host else []), *args]


def _mr_query(branch: str) -> str:
    return f"projects/:id/merge_requests?source_branch={urllib.parse.quote(branch, safe='')}&state=opened"


def _gitlab_strategy(strategy: str) -> bool:
    """GitLab 每個 MR 只能選要不要 squash；merge commit 或 fast-forward 由專案的合併方式決定。"""
    if strategy == "rebase":
        raise RuntimeError("GitLab 沒有逐 MR 的 rebase 合併：合併方式由專案設定決定，--strategy 請用 squash 或 merge")
    return strategy == "squash"


def _current_branch(repo: Path) -> str:
    return _git(repo, "branch", "--show-current").stdout.strip()


def cmd_inspect(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    default_branch = _detect_default_branch(repo, args.target)
    forge, host = _forge(repo, args)
    status_lines = [ln for ln in _git(repo, "status", "--porcelain=v1").stdout.splitlines() if ln.strip()]
    ahead_res = _git(repo, "log", f"origin/{default_branch}..HEAD", "--oneline")
    return {
        "repo": str(repo),
        "forge": forge,
        "host": host,
        "branch": _current_branch(repo),
        "default_branch": default_branch,
        "head_sha": _git(repo, "rev-parse", "--verify", "HEAD").stdout.strip(),
        "dirty_count": len(status_lines),
        "dirty_files": status_lines[:30],
        "commits_ahead": [ln for ln in ahead_res.stdout.splitlines() if ln.strip()] if ahead_res.returncode == 0 else [],
        "templates": [str(p.relative_to(repo)) for p in _find_templates(repo)],
    }


def cmd_create(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    forge, host = _forge(repo, args)
    target = _detect_default_branch(repo, args.target)
    branch = _current_branch(repo)
    if not branch:
        raise RuntimeError("目前處於 detached HEAD，請先切換到分支")
    # 相對路徑照使用者下指令的位置解讀；平台 CLI 的 cwd 是 repo 根，不一定是同一處
    body_path = Path(args.body_file).resolve() if args.body_file else None
    if body_path and not body_path.is_file():
        raise RuntimeError(f"找不到內文檔案: {body_path}")

    if forge == "github":
        cmd = ["gh", "pr", "create", "--base", target, "--head", branch, "--title", args.title]
        cmd += ["--body-file", str(body_path)] if body_path else ["--body", args.body or ""]
        if args.draft:
            cmd.append("--draft")
        out = _ok(_run(cmd, cwd=repo, timeout=args.timeout), "gh pr create")
        return {"forge": forge, "branch": branch, "target": target, "url": out.strip()}

    squash = _gitlab_strategy(args.strategy)
    cmd = ["glab", "mr", "create", "--source-branch", branch, "--target-branch", target, "--title", args.title, "--yes"]
    if squash:
        cmd.append("--squash-before-merge")
    if args.delete_branch:
        cmd.append("--remove-source-branch")
    if args.draft:
        cmd.append("--draft")
    cmd += ["--description-file", str(body_path)] if body_path else ["--description", args.body or ""]
    try:
        r = _run(cmd, cwd=repo, timeout=args.timeout, env={"GLAB_NO_PROMPT": "1"})
    except subprocess.TimeoutExpired:
        return _create_mr_via_api(repo, host, branch, target, args, squash, body_path)
    return {"forge": forge, "branch": branch, "target": target, "output": _ok(r, "glab mr create").strip()}


def _create_mr_via_api(
    repo: Path, host: str, branch: str, target: str, args: argparse.Namespace, squash: bool, body_path: Path | None
) -> dict[str, Any]:
    """glab mr create 逾時：MR 可能其實已建好，先查；沒有才改走 API，不重跑 CLI。"""
    q = _run(_glab_api(host, _mr_query(branch)), cwd=repo, timeout=args.timeout)
    try:
        existing = json.loads(q.stdout or "[]") if q.returncode == 0 else []
    except ValueError:
        existing = []
    if isinstance(existing, list) and existing:
        mr = existing[0]
        return {"forge": "gitlab", "id": str(mr.get("iid")), "url": mr.get("web_url"), "note": "CLI 逾時，MR 已存在"}
    # API 沒有 draft 參數，草稿以標題前綴 `Draft:` 標示（GitLab drafts 文件）
    title = f"Draft: {args.title}" if args.draft else args.title
    api = _glab_api(
        host,
        "-X", "POST", "projects/:id/merge_requests",
        "-f", f"source_branch={branch}",
        "-f", f"target_branch={target}",
        "-f", f"squash={'true' if squash else 'false'}",
        "-f", f"remove_source_branch={'true' if args.delete_branch else 'false'}",
        "-f", f"title={title}",
    )
    api += ["-F", f"description=@{body_path}"] if body_path else ["-f", f"description={args.body or ''}"]
    mr = json.loads(_ok(_run(api, cwd=repo, timeout=args.timeout), "glab api 建立 MR"))
    return {"forge": "gitlab", "id": str(mr.get("iid")), "url": mr.get("web_url"), "fallback": "api"}


def _resolve_id(repo: Path, forge: str, host: str, args: argparse.Namespace) -> str:
    if args.id:
        return args.id
    branch = _current_branch(repo)
    if forge == "github":
        r = _run(["gh", "pr", "view", branch, "--json", "number"], cwd=repo, timeout=args.timeout)
        return str(json.loads(_ok(r, f"查分支 {branch} 的 PR"))["number"])
    r = _run(_glab_api(host, _mr_query(branch)), cwd=repo, timeout=args.timeout)
    mrs = json.loads(_ok(r, f"查分支 {branch} 的 MR") or "[]")
    if not mrs:
        raise RuntimeError(f"分支 {branch} 沒有開啟中的 MR")
    return str(mrs[0]["iid"])


def cmd_auto_merge(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    forge, host = _forge(repo, args)
    item_id = _resolve_id(repo, forge, host, args)
    sha = args.sha or _git(repo, "rev-parse", "HEAD").stdout.strip()

    if forge == "github":
        cmd = ["gh", "pr", "merge", item_id, "--auto", f"--{args.strategy}", "--match-head-commit", sha]
        if args.delete_branch:
            cmd.append("--delete-branch")
        out = _ok(_run(cmd, cwd=repo, timeout=args.timeout), "gh pr merge --auto")
        return {"forge": forge, "id": item_id, "sha": sha, "strategy": args.strategy, "output": out.strip()}

    squash = _gitlab_strategy(args.strategy)
    flag_name = "merge_when_pipeline_succeeds" if args.legacy_mwps else "auto_merge"
    cmd = _glab_api(
        host,
        "-X", "PUT", f"projects/:id/merge_requests/{item_id}/merge",
        "-f", f"{flag_name}=true",
        "-f", f"squash={'true' if squash else 'false'}",
        "-f", f"should_remove_source_branch={'true' if args.delete_branch else 'false'}",
        "-f", f"sha={sha}",
    )
    out = _ok(_run(cmd, cwd=repo, timeout=args.timeout), "glab auto-merge API").strip()
    data = json.loads(out) if out.startswith("{") else {}
    return {"forge": forge, "id": item_id, "sha": sha, "strategy": args.strategy, "state": data.get("state")}


def _github_checks(repo: Path, item_id: str, timeout: int) -> list[dict[str, Any]]:
    r = _run(["gh", "pr", "checks", item_id, "--json", "name,state,bucket,link"], cwd=repo, timeout=timeout)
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
    forge, host = _forge(repo, args)
    item_id = _resolve_id(repo, forge, host, args)
    if forge == "github":
        fields = "number,url,state,autoMergeRequest,mergeStateStatus,mergeCommit,headRefOid"
        r = _run(["gh", "pr", "view", item_id, "--json", fields], cwd=repo, timeout=args.timeout)
        d = json.loads(_ok(r, "gh pr view"))
        checks = _github_checks(repo, item_id, args.timeout)
        return {
            "forge": forge,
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

    r = _run(_glab_api(host, f"projects/:id/merge_requests/{item_id}"), cwd=repo, timeout=args.timeout)
    d = json.loads(_ok(r, "glab api 查驗 MR"))
    pipeline = d.get("head_pipeline") or {}
    failed: list[str] = []
    if pipeline.get("id"):
        jobs_q = f"projects/:id/pipelines/{pipeline['id']}/jobs?scope[]=failed"
        jobs = json.loads(_ok(_run(_glab_api(host, jobs_q), cwd=repo, timeout=args.timeout), "glab api 查 job") or "[]")
        failed = [j.get("name") for j in jobs]
    return {
        "forge": forge,
        "id": str(d.get("iid")),
        "url": d.get("web_url"),
        "state": d.get("state"),
        "auto_merge_active": bool(d.get("merge_when_pipeline_succeeds") or d.get("auto_merge")),
        "merge_status": d.get("detailed_merge_status"),
        "head_sha": d.get("sha"),
        "merge_commit_sha": d.get("merge_commit_sha") or d.get("squash_commit_sha"),
        "head_pipeline_id": pipeline.get("id"),
        "pipeline_status": pipeline.get("status"),
        "failed_jobs": failed,
    }


def cmd_cancel_stale(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    forge, host = _forge(repo, args)
    if forge != "gitlab":
        raise RuntimeError("cancel-stale 只支援 GitLab MR")
    item_id = _resolve_id(repo, forge, host, args)
    mr = json.loads(
        _ok(_run(_glab_api(host, f"projects/:id/merge_requests/{item_id}"), cwd=repo, timeout=args.timeout), "讀取 MR")
    )
    p_res = _run(_glab_api(host, f"projects/:id/merge_requests/{item_id}/pipelines"), cwd=repo, timeout=args.timeout)
    pipelines = json.loads(_ok(p_res, "讀取 MR pipelines") or "[]")
    if not pipelines:
        return {"forge": forge, "id": item_id, "kept": [], "cancelled": []}
    # merged-results pipeline 的 sha 是暫時的 merge commit，不能拿來和 HEAD 比；只保留 head_pipeline 與最新一條
    keep = {max(int(p["id"]) for p in pipelines)}
    if (mr.get("head_pipeline") or {}).get("id") is not None:
        keep.add(int(mr["head_pipeline"]["id"]))
    cancelled: list[int] = []
    for p in pipelines:
        pid = int(p.get("id", 0))
        if pid not in keep and p.get("status") in _PENDING_PIPELINE:
            c = _run(_glab_api(host, "-X", "POST", f"projects/:id/pipelines/{pid}/cancel"), cwd=repo, timeout=args.timeout)
            if c.returncode == 0:
                cancelled.append(pid)
    return {"forge": forge, "id": item_id, "kept": sorted(keep), "cancelled": cancelled}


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
    common.add_argument("--forge", choices=("github", "gitlab"), help="平台（預設從 origin URL 偵測）")
    common.add_argument("--host", help="GitLab 主機（glab --hostname；預設從 origin URL 取）；GitHub 不接受")
    common.add_argument("--json", action="store_true", help="輸出 JSON（預設是「鍵: 值」文字）")
    common.add_argument("--timeout", type=int, default=60, help="每次呼叫 gh／glab 的逾時秒數（預設 60）")

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="subcmd", required=True)
    p = sub.add_parser("inspect", parents=[common], help="分支、預設主幹、未提交檔案、領先的 commit 與 PR／MR 範本")
    p.add_argument("--target", help="預設主幹（預設從 origin/HEAD 偵測）")
    p.set_defaults(handler=cmd_inspect)

    p = sub.add_parser("create", parents=[common], help="建立 PR／MR（GitLab 逾時時先查已建好的 MR，再改走 API）")
    p.add_argument("--title", required=True)
    p.add_argument("--body-file", help="內文檔案（相對路徑以目前目錄解讀）")
    p.add_argument("--body", help="內文字串；有 --body-file 時忽略")
    p.add_argument("--target", help="目標分支（預設從 origin/HEAD 偵測）")
    p.add_argument("--strategy", choices=STRATEGIES, default="squash",
                   help="只用於 GitLab：squash 或 merge（預設 squash）；GitHub 在 auto-merge 時才決定")
    p.add_argument("--no-delete-branch", dest="delete_branch", action="store_false",
                   help="只用於 GitLab：合併後保留來源分支；GitHub 在 auto-merge 時才決定")
    p.add_argument("--draft", action="store_true")
    p.set_defaults(handler=cmd_create)

    p = sub.add_parser("auto-merge", parents=[common], help="設定 auto-merge，綁定目前的 head commit")
    p.add_argument("--id", help="PR／MR 編號（預設查目前分支）")
    p.add_argument("--strategy", choices=STRATEGIES, default="squash",
                   help="合併策略（預設 squash）；GitLab 只接受 squash 或 merge")
    p.add_argument("--sha", help="綁定的 head commit SHA（預設 HEAD）")
    p.add_argument("--no-delete-branch", dest="delete_branch", action="store_false", help="合併後保留來源分支")
    p.add_argument("--legacy-mwps", action="store_true", help="改送 merge_when_pipeline_succeeds（給不接受 auto_merge 的舊版 GitLab）")
    p.set_defaults(handler=cmd_auto_merge)

    p = sub.add_parser("status", parents=[common], help="向平台查 PR／MR 狀態、auto-merge、pipeline 與失敗的 job")
    p.add_argument("--id", help="PR／MR 編號（預設查目前分支）")
    p.set_defaults(handler=cmd_status)

    p = sub.add_parser("cancel-stale", parents=[common], help="取消 GitLab MR 過期的 pipeline（保留 head_pipeline 與最新一條）")
    p.add_argument("--id", help="MR 編號（預設查目前分支）")
    p.set_defaults(handler=cmd_cancel_stale)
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
