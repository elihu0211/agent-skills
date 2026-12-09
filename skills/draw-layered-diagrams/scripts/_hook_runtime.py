"""跨宿主的 hook 協定轉接層（只用標準函式庫）。

技能的 `scripts/hook.py` 只寫「檢查什麼」；這裡負責：
1. 讀 stdin JSON 或命令列的 `--files`／`--command`，正規化成 `HookContext`。
2. 列出 git 工作樹改過的檔案（git 回報的路徑相對 repo 根，再濾到專案目錄之下）。
3. 把檢查結果翻成各宿主的輸出與結束碼。

輸入只讀各宿主文件寫明的欄位，不猜別名（`path`、`TargetFile`、`file`、`CommandLine`、`cmd` 都不讀）：
- Claude Code、Gemini CLI、Cursor `preToolUse`：`tool_input.file_path`、`tool_input.command`、`tool_input.content`。
- Cursor `afterFileEdit`／`beforeReadFile`：最上層 `file_path`。`beforeShellExecution`：最上層 `command`。

各宿主協定（Claude Code 於 2026-12-05、Cursor 與 Gemini CLI 於 2026-12-09 核對）：
- Claude Code（https://code.claude.com/docs/en/hooks）：exit 2 擋下，stderr 交給 agent
  （PreToolUse 擋工具、PostToolUse 把 stderr 給 agent、Stop 讓對話繼續）；exit 0 讀 stdout JSON。
  Stop 的輸入 `stop_hook_active` 為真，表示這一輪已經因收尾 hook 續跑過。
- Cursor（官網公告改名 Grok Build；https://docs.grok.com/build/agents-window/hooks）：
  exit 0 讀 stdout JSON；exit 2 等同 `permission: "deny"`。權限類事件（beforeShellExecution、
  preToolUse 等）回傳的 JSON 不合格式會擋下動作，所以放行也回 `permission: "allow"`。
  `stop` 以 `followup_message` 續跑，輸入帶 `loop_count`。每個 agent 事件的共同輸入欄位有 `conversation_id`
  （整段對話不變；sessionStart、sessionEnd 另帶 `session_id`，文件只寫明 sessionStart 的值與它相同），
  所以 Cursor 的 session 鍵取它。
- Gemini CLI（https://geminicli.com/docs/hooks/）：exit 0 讀 stdout JSON，`decision: "deny"` 時
  `reason` 交給 agent（AfterTool 取代工具結果、AfterAgent 當成新提示要求重做）；exit 2 以 stderr 為理由。
  2026-06-18 起免費與 Google AI Pro／Ultra 使用者改用 Antigravity CLI；它的 hook 協定不同，這裡沒有轉接。

本檔由 repo 的 `scripts/sync.py` 複製成各技能的 `scripts/_hook_runtime.py`；
技能執行期只匯入自己目錄內的副本，不匯入 repo 根。
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ADAPTERS = ("auto", "claude", "cursor", "gemini", "plain")


def utf8_stdio() -> None:
    """把 stdin／stdout／stderr 切成 UTF-8（Windows 管線預設是地區編碼，例如 cp950）。"""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            with contextlib.suppress(OSError, ValueError):
                stream.reconfigure(encoding="utf-8")


@dataclass(frozen=True)
class HookContext:
    adapter: str
    event: str  # pre_tool、post_tool、stop、session_start、session_end
    tool_name: str
    files: tuple[Path, ...]
    command: str | None
    content: str | None  # 整檔寫入工具（如 Write）要寫的內容；編輯片段的工具沒有
    work_dir: Path
    project_root: Path
    session_id: str | None  # 這段對話的穩定識別；Cursor 取 conversation_id
    stop_hook_active: bool
    stdin_error: str | None = None


def add_host_args(parser: argparse.ArgumentParser, *, files: bool = True, command: bool = False) -> None:
    """各技能 hook 共用的宿主參數；說明只寫在這裡，命令列介面才不會各說各話。"""
    parser.add_argument(
        "--adapter",
        choices=ADAPTERS,
        default="auto",
        help="宿主協定：claude、cursor、gemini 或 plain（預設 auto，依輸入判斷）",
    )
    if files:
        parser.add_argument(
            "--files",
            nargs="*",
            metavar="PATH",
            help="不讀 stdin，直接檢查這些檔案（plain 模式，給 pre-commit 與命令列用）",
        )
    if command:
        parser.add_argument("--command", metavar="CMD", help="不讀 stdin，直接檢查這行 shell 指令（plain 模式）")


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


def _detect_adapter(requested: str, data: dict[str, Any], tool_name: str) -> str:
    if requested != "auto":
        return requested
    if (
        os.environ.get("CURSOR_VERSION")
        or os.environ.get("CURSOR_PROJECT_DIR")
        or "edits" in data
        or "loop_count" in data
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


def _tool_input(data: dict[str, Any]) -> dict[str, Any]:
    ti = data.get("tool_input")
    return ti if isinstance(ti, dict) else {}


def _native_str(primary: Any, fallback: Any) -> str | None:
    """先取工具參數，沒有才取該事件最上層的同名欄位。只接受非空白字串。"""
    for raw in (primary, fallback):
        if isinstance(raw, str) and raw.strip():
            return raw
    return None


def _stdin_path(data: dict[str, Any]) -> str | None:
    """Claude／Gemini／Cursor preToolUse 的 `tool_input.file_path`，或 Cursor 檔案事件最上層的 `file_path`。"""
    return _native_str(_tool_input(data).get("file_path"), data.get("file_path"))


def _stdin_command(data: dict[str, Any]) -> str | None:
    """Claude／Gemini／Cursor preToolUse 的 `tool_input.command`，或 Cursor `beforeShellExecution` 最上層的 `command`。"""
    raw = _tool_input(data).get("command")
    if isinstance(raw, str):
        return raw
    top = data.get("command")
    return top if isinstance(top, str) else None


def _stdin_content(data: dict[str, Any]) -> str | None:
    """Claude Write 的 `tool_input.content`。Cursor `beforeReadFile` 的最上層 `content` 是檔案現況，不是即將寫入的內容。"""
    content = _tool_input(data).get("content")
    return content if isinstance(content, str) else None


def _read_stdin_json() -> tuple[dict[str, Any], str | None]:
    try:
        raw = "" if sys.stdin.isatty() else sys.stdin.read()
    except OSError as e:
        return {}, f"讀取 hook stdin 失敗：{e}"
    if not raw.strip():
        return {}, None
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}, "hook 讀不到合法的 JSON 輸入"
    if not isinstance(parsed, dict):
        return {}, "hook JSON 輸入最上層須為物件"
    return parsed, None


def read_context(
    *,
    adapter: str = "auto",
    event: str = "post_tool",
    cli_files: list[str] | None = None,
    cli_command: str | None = None,
) -> HookContext:
    """讀取 hook 輸入並組出 `HookContext`。

    給了 `cli_files`（空串列也算）或 `cli_command` 就不讀 stdin，`auto` 視為 plain。
    壞 JSON 不拋例外，改放進 `stdin_error`，由呼叫端決定怎麼回報。
    """
    utf8_stdio()
    from_cli = cli_files is not None or cli_command is not None
    data, stdin_error = ({}, None) if from_cli else _read_stdin_json()

    cwd_val = data.get("cwd")
    has_cwd = isinstance(cwd_val, str) and bool(cwd_val.strip())
    work_dir = Path(cwd_val).resolve() if has_cwd else Path.cwd().resolve()
    proj_env = (
        os.environ.get("CLAUDE_PROJECT_DIR")
        or os.environ.get("CURSOR_PROJECT_DIR")
        or os.environ.get("GEMINI_PROJECT_DIR")
    )
    if proj_env and proj_env.strip():
        project_root = Path(proj_env).resolve()
    elif has_cwd:
        project_root = work_dir
    else:
        project_root = _git_toplevel(work_dir) or work_dir

    tool_name = str(data.get("tool_name") or "")
    resolved = "plain" if from_cli and adapter == "auto" else _detect_adapter(adapter, data, tool_name)

    if cli_files is not None:
        raw_paths = cli_files
    else:
        one = _stdin_path(data)
        raw_paths = [one] if one else []
    files = tuple(p if p.is_absolute() else work_dir / p for p in map(Path, raw_paths))

    # Cursor 的 stop 沒有 stop_hook_active，改看 loop_count（已自動續跑幾次）
    loop_count = data.get("loop_count")
    retrying = bool(data.get("stop_hook_active")) or (isinstance(loop_count, int) and loop_count > 0)
    session = data.get("conversation_id" if resolved == "cursor" else "session_id")

    return HookContext(
        adapter=resolved,
        event=event,
        tool_name=tool_name,
        files=files,
        command=cli_command if cli_command is not None else _stdin_command(data),
        content=_stdin_content(data),
        work_dir=work_dir,
        project_root=project_root,
        session_id=session if isinstance(session, str) and session else None,
        stop_hook_active=retrying,
        stdin_error=stdin_error,
    )


def git_changed_files(root: Path, *, include_deleted: bool = False) -> list[Path] | None:
    """工作樹裡相對 HEAD 改過、新增或未追蹤，且位於 `root` 之下的檔案。

    `git status --porcelain` 的路徑一律相對 repo 根，所以先找 repo 根再濾回 `root`，
    monorepo 子目錄才不會組錯路徑。找不到 git 或不在 repo 內時回傳 None。
    `include_deleted` 時，改名的原路徑和刪除的檔案一樣列入。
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
        rel_paths = [rel_path]
        if "R" in status or "C" in status:
            origin = next(tokens, None)  # 改名或複製會多帶一筆原路徑
            if include_deleted and "R" in status and origin:
                rel_paths.append(origin)
        if not include_deleted and "D" in status:
            continue
        for path in rel_paths:
            candidate = (top / path).resolve()
            if candidate == resolved_root or candidate.is_relative_to(resolved_root):
                out.append(candidate)
    return out


def _print_json(obj: dict[str, Any]) -> None:
    print(json.dumps(obj, ensure_ascii=False))


def emit_pass(ctx: HookContext, note: str | None = None) -> int:
    """通過。`note` 只在編輯後（post_tool）交給 agent 當補充脈絡；plain 模式印到 stdout。"""
    if ctx.adapter == "plain":
        if note:
            print(note)
        return 0
    if ctx.adapter == "cursor":
        _print_json({"permission": "allow"} if ctx.event == "pre_tool" else {})
        return 0
    if note and ctx.event == "post_tool":
        extra = {"hookEventName": "PostToolUse"} if ctx.adapter == "claude" else {}
        _print_json({"hookSpecificOutput": {**extra, "additionalContext": note}})
    return 0


def emit_fail(ctx: HookContext, message: str) -> int:
    """內容沒過檢查：把問題交回 agent 要它修（plain 模式結束碼 1）。

    收尾事件已因本 hook 續跑過（`stop_hook_active`）仍沒過時，改成提醒、不再阻擋：
    違規可能早於這次對話或 agent 修不了，一直擋只會卡到宿主的續跑上限。
    """
    if ctx.adapter == "plain":
        print(message, file=sys.stderr)
        return 1
    if ctx.event == "stop" and ctx.stop_hook_active:
        return emit_env(ctx, f"收尾檢查仍未通過（已續跑過一次，不再阻擋）：\n{message}")
    if ctx.adapter == "cursor":
        if ctx.event == "stop":
            _print_json({"followup_message": message})
            return 0
        print(message, file=sys.stderr)
        return 2
    if ctx.adapter == "gemini":
        _print_json({"decision": "deny", "reason": message})
        return 0
    print(message, file=sys.stderr)
    return 2


def emit_deny(ctx: HookContext, message: str) -> int:
    """工具執行前（pre_tool）擋下這個動作，理由同時給使用者與 agent。"""
    if ctx.adapter == "plain":
        print(message, file=sys.stderr)
        return 1
    if ctx.adapter == "cursor":
        _print_json({"permission": "deny", "user_message": message, "agent_message": message})
        return 0
    if ctx.adapter == "gemini":
        _print_json({"decision": "deny", "reason": message})
        return 0
    _print_json(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": message,
            }
        }
    )
    return 0


def emit_env(ctx: HookContext, message: str) -> int:
    """執行環境有問題（缺工具、逾時、壞輸入）：不擋編輯，只提醒使用者；plain 模式結束碼 2。"""
    if ctx.adapter == "plain":
        print(message, file=sys.stderr)
        return 2
    if ctx.adapter == "cursor":
        _print_json({"permission": "allow", "user_message": message} if ctx.event == "pre_tool" else {})
        print(message, file=sys.stderr)
        return 0
    _print_json({"systemMessage": message})
    return 0
