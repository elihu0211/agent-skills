"""跨宿主、跨作業系統的薄層 Hook 協議適配器（零外部依賴）。

本模組只做三件事：
1. 安全讀取 stdin JSON / CLI 參數並正規化成統一的 `HookContext`（支援 Claude Code、Cursor、Gemini CLI、純 CLI）。
2. 正確解析 git 工作樹改動檔案（以 git rev-parse --show-toplevel 為準，修復 monorepo 子目錄問題）。
3. 把檢查結果轉譯為各宿主或純 CLI 的標準輸出與結束碼合約。

單技能安裝時會由 `scripts/sync_shared.py` 同步複製為各技能 `scripts/_hook_runtime.py`，
技能不可在執行期跨出技能目錄匯入 repo 根。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ADAPTERS = ("auto", "claude", "cursor", "gemini", "plain")
EVENTS = ("pre_tool", "post_tool", "stop", "session_start", "session_end")


def utf8_stdio() -> None:
    """將 stdin/stdout/stderr 安全切為 UTF-8（Windows 管線預設可能為地區編碼如 cp950）。"""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


@dataclass(frozen=True)
class HookContext:
    adapter: str
    event: str
    tool_name: str
    file_path: Path | None
    command: str | None
    work_dir: Path
    git_root: Path | None
    project_root: Path
    stop_hook_active: bool
    raw: dict[str, Any]
    stdin_error: str | None = None


def _git_toplevel(cwd: Path) -> Path | None:
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError, OSError):
        return None
    out = r.stdout.strip()
    return Path(out).resolve() if out else None


def _detect_adapter(
    requested: str,
    data: dict[str, Any],
    cli_files: list[str] | None,
    tool_name: str,
) -> str:
    if requested != "auto":
        return requested
    if cli_files:
        return "plain"
    if (
        os.environ.get("CURSOR_VERSION")
        or os.environ.get("CURSOR_PROJECT_DIR")
        or "edits" in data
        or ("file_path" in data and "tool_input" not in data)
    ):
        return "cursor"
    if (
        os.environ.get("GEMINI_CLI")
        or os.environ.get("GEMINI_PROJECT_DIR")
        or tool_name in {"write_file", "replace", "edit_file", "run_shell_command", "run_command"}
    ):
        return "gemini"
    return "claude"


def _extract_file_path(
    data: dict[str, Any],
    work_dir: Path,
    cli_files: list[str] | None,
) -> Path | None:
    if cli_files:
        p = Path(cli_files[0])
        return p if p.is_absolute() else (work_dir / p)
    ti = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    raw = (
        ti.get("file_path")
        or ti.get("path")
        or ti.get("TargetFile")
        or ti.get("file")
        or data.get("file_path")
        or data.get("path")
    )
    if not isinstance(raw, str) or not raw.strip():
        return None
    p = Path(raw)
    return p if p.is_absolute() else (work_dir / p)


def _extract_command(data: dict[str, Any]) -> str | None:
    ti = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    cmd = ti.get("command") or ti.get("CommandLine") or ti.get("cmd") or data.get("command")
    return cmd if isinstance(cmd, str) else None


def read_context(
    *,
    adapter: str = "auto",
    event: str = "post_tool",
    cli_files: list[str] | None = None,
    read_stdin: bool = True,
) -> HookContext:
    """讀取 hook 輸入並組出跨宿主 `HookContext`。非 dict JSON 或壞 JSON 不會拋出未處理例外。"""
    utf8_stdio()
    stdin_error: str | None = None
    data: dict[str, Any] = {}
    if read_stdin and not cli_files:
        raw_text = ""
        try:
            if not sys.stdin.isatty():
                raw_text = sys.stdin.read()
        except OSError as e:
            stdin_error = f"讀取 hook stdin 失敗：{e}"
        if raw_text.strip():
            try:
                parsed = json.loads(raw_text)
                if isinstance(parsed, dict):
                    data = parsed
                else:
                    stdin_error = "hook JSON 輸入最上層須為物件"
            except ValueError:
                stdin_error = "hook 讀不到合法的 JSON 輸入"

    cwd_val = data.get("cwd")
    work_dir = Path(cwd_val).resolve() if isinstance(cwd_val, str) and cwd_val.strip() else Path.cwd().resolve()
    git_root = _git_toplevel(work_dir)
    proj_env = (
        os.environ.get("CLAUDE_PROJECT_DIR")
        or os.environ.get("CURSOR_PROJECT_DIR")
        or os.environ.get("GEMINI_PROJECT_DIR")
    )
    if proj_env and proj_env.strip():
        project_root = Path(proj_env).resolve()
    elif isinstance(cwd_val, str) and cwd_val.strip():
        project_root = work_dir
    elif git_root is not None:
        project_root = git_root
    else:
        project_root = work_dir

    tool_name = str(data.get("tool_name") or "")
    resolved_adapter = _detect_adapter(adapter, data, cli_files, tool_name)
    file_path = _extract_file_path(data, work_dir, cli_files)
    command = _extract_command(data)
    stop_active = bool(data.get("stop_hook_active", False))

    return HookContext(
        adapter=resolved_adapter,
        event=event,
        tool_name=tool_name,
        file_path=file_path,
        command=command,
        work_dir=work_dir,
        git_root=git_root,
        project_root=project_root,
        stop_hook_active=stop_active,
        raw=data,
        stdin_error=stdin_error,
    )


def git_changed_files(
    root: Path,
    *,
    include_deleted: bool = False,
) -> list[Path] | None:
    """工作樹裡相對 HEAD 改過、新增或未追蹤（且位於 `root` 之下）的檔案。

    `git status --porcelain=v1 -z` 一律回傳相對於 git repository root 的路徑，
    因此必須以 `git rev-parse --show-toplevel` 解析後再過濾至 `root` 底下，
    避免 monorepo / 子目錄專案組出錯誤路徑。找不到 git 或不在 repo 內時回傳 None。
    """
    top = _git_toplevel(root)
    if top is None:
        return None
    try:
        r = subprocess.run(
            ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
            cwd=top,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError, OSError):
        return None

    resolved_root = root.resolve()
    out: list[Path] = []
    tokens = iter(r.stdout.split("\0"))
    for entry in tokens:
        if len(entry) < 4:
            continue
        status, rel_path = entry[:2], entry[3:]
        if status[0] in "RC":
            next(tokens, None)  # 改名或複製會多帶一筆原路徑
        if not include_deleted and "D" in status:
            continue
        candidate = (top / rel_path).resolve()
        if candidate == resolved_root or candidate.is_relative_to(resolved_root):
            out.append(candidate)
    return out


def emit_pass(ctx: HookContext, context_msg: str | None = None) -> int:
    """通過時的標準輸出。"""
    if context_msg:
        if ctx.adapter == "claude" and ctx.event == "post_tool":
            print(
                json.dumps(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "PostToolUse",
                            "additionalContext": context_msg,
                        }
                    },
                    ensure_ascii=False,
                )
            )
        elif ctx.adapter == "gemini":
            print(
                json.dumps(
                    {"hookSpecificOutput": {"additionalContext": context_msg}},
                    ensure_ascii=False,
                )
            )
        elif ctx.adapter == "cursor":
            print("{}")
        elif ctx.adapter == "plain":
            print(context_msg)
    elif ctx.adapter == "cursor":
        print("{}")
    return 0


def emit_fail(ctx: HookContext, message: str) -> int:
    """內容違規／版面沒過：回傳非零並將問題交回給 agent（或純 CLI 結束碼 1）。"""
    if ctx.adapter == "plain":
        print(message, file=sys.stderr)
        return 1
    if ctx.adapter == "cursor":
        if ctx.event == "stop":
            print(json.dumps({"followup_message": message}, ensure_ascii=False))
        else:
            print(message, file=sys.stderr)
        return 2
    if ctx.adapter == "gemini":
        print(json.dumps({"decision": "block", "reason": message}, ensure_ascii=False))
        print(message, file=sys.stderr)
        return 2
    # claude（預設）
    print(message, file=sys.stderr)
    return 2


def emit_deny(ctx: HookContext, message: str) -> int:
    """`PreToolUse` 攔截危險或違規操作。"""
    if ctx.adapter == "plain":
        print(message, file=sys.stderr)
        return 1
    if ctx.adapter == "cursor":
        print(
            json.dumps(
                {
                    "permission": "deny",
                    "userMessage": message,
                    "agentMessage": message,
                },
                ensure_ascii=False,
            )
        )
        return 2
    if ctx.adapter == "gemini":
        print(json.dumps({"decision": "deny", "reason": message}, ensure_ascii=False))
        return 0
    # claude（預設）：PreToolUse 建議用 hookSpecificOutput.permissionDecision=deny
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": message,
                }
            },
            ensure_ascii=False,
        )
    )
    return 0


def emit_env(ctx: HookContext, message: str) -> int:
    """執行環境異常（缺工具、逾時、壞 JSON）：編輯器 hook 不擋人（exit 0 + systemMessage）；plain 模式回 exit 2。"""
    if ctx.adapter == "plain":
        print(message, file=sys.stderr)
        return 2
    print(json.dumps({"systemMessage": message}, ensure_ascii=False))
    return 0
