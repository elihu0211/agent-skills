# Hook 與自動化整合（clean-merged-branches）

`scripts/hook.py` 透過共用的 `_hook_runtime.py` 支援多種 agent harness 與獨立 CLI，負責兩件事：

1. **PID 租約（`--session-start` / `--session-end`）**：在 `<git-common-dir>/agent-leases/*.json` 寫入並清理活躍 session 的 PID 與 worktree 路徑，讓 `occupancy.sh` 能辨識純讀或非 git 活動中的 agent，不再只靠 `reflog` 與 `lsof`。死掉的 PID 會自動被略過並清理。
2. **強刪守衛（`--guard`，PreToolUse）**：在執行 shell 指令前攔截未經 `audit.sh` / `plan.sh` 的高風險指令：
   - `git branch -D` 或 `git branch --delete --force`
   - `git worktree remove --force` / `wt remove --force`
   - `git push --delete` / `-d`（應改走 `gh api` / `glab api`）

> 所有腳本路徑皆相對於已安裝的技能目錄（如 `.agents/skills/clean-merged-branches/scripts/hook.py` 或 `~/.claude/skills/clean-merged-branches/scripts/hook.py`），依專案設定調整。

## 目錄

- Claude Code（`SessionStart`、`SessionEnd`、`PreToolUse`）
- Cursor（`beforeShellExecution`、`sessionStart`、`sessionEnd`）
- Gemini CLI（`SessionStart`、`SessionEnd`、`BeforeTool`）
- 獨立或一般 CLI

## Claude Code（`.claude/settings.json`）

```json
{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --session-start --adapter claude"
          }
        ]
      }
    ],
    "SessionEnd": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --session-end --adapter claude"
          }
        ]
      }
    ],
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --guard --adapter claude"
          }
        ]
      }
    ]
  }
}
```

路徑以專案安裝（`.agents/skills/clean-merged-branches`）為例：`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook；全域安裝改成 `$HOME/.agents/skills/clean-merged-branches`。

## Cursor（`.cursor/hooks.json`）

```json
{
  "version": 1,
  "hooks": {
    "beforeShellExecution": [
      {
        "command": "uv run --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --guard --adapter cursor"
      }
    ],
    "sessionStart": [
      {
        "command": "uv run --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --session-start --adapter cursor"
      }
    ],
    "sessionEnd": [
      {
        "command": "uv run --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --session-end --adapter cursor"
      }
    ]
  }
}
```

## Gemini CLI（`.gemini/settings.json`）

```json
{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {
            "name": "branch-lease-start",
            "type": "command",
            "command": "uv run --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --session-start --adapter gemini"
          }
        ]
      }
    ],
    "SessionEnd": [
      {
        "hooks": [
          {
            "name": "branch-lease-end",
            "type": "command",
            "command": "uv run --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --session-end --adapter gemini"
          }
        ]
      }
    ],
    "BeforeTool": [
      {
        "matcher": "run_shell_command",
        "hooks": [
          {
            "name": "branch-delete-guard",
            "type": "command",
            "command": "uv run --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --guard --adapter gemini"
          }
        ]
      }
    ]
  }
}
```

## 獨立或一般 CLI

```bash
uv run --no-project scripts/hook.py --guard --adapter plain --command "git branch -D feat/x"
```

`plain` 模式下被攔截時結束碼為 `1`，合規則為 `0`；`claude`／`gemini` 模式會輸出結構化 JSON `permissionDecision: deny`／`decision: deny`。
