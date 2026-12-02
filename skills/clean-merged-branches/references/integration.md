# Hook 與自動化整合（clean-merged-branches）

`scripts/hook.py` 透過共用的 `_hook_runtime.py` 支援多種 agent harness 與獨立 CLI。三種模式擇一（必填）：

1. **`--session-start`**：在 `<git-common-dir>/agent-leases/` 寫一份租約，記下這個 session（宿主給的 session 識別，見下表）正在用目前的 worktree，並清掉過期的租約。
2. **`--guard`**（shell 指令執行前）：更新這個 session 在目前 worktree 的租約時間（心跳；還沒有租約就寫一份），並擋下未經 `audit.py`／`plan.sh` 的高風險指令：
   - 強刪分支：`git branch -D`、`--delete --force`、`git update-ref -d refs/heads/…`、`wt remove -D`
   - 強制移除 worktree：`git worktree remove --force`、`wt remove --force`
   - 以 push 刪遠端分支：`git push --delete`、`git push <遠端> :<分支>`、`--prune`、`--mirror`

   指令先拆成逐段的簡單指令再檢查，`bash -c "…"`、`command git …`、`env X=1 git …`、`$(…)`、`git -C <路徑> …` 也看得到；`bash plan.sh` 不受影響。
3. **`--session-end`**：刪掉這個 session 在本 repo 的所有租約，並清掉過期的。

`audit.py` 把未過期的租約當成佔用：租約檔的修改時間距今不超過 `LEASE_TTL_SECS`（預設 21600 秒）。session 被砍掉、沒跑到 `--session-end` 時，租約在最後一次心跳後 `LEASE_TTL_SECS` 秒失效。

宿主沒給 session 識別時不寫租約，守衛照常運作。各宿主的情形（2026-12-02 核對官方文件）：

| 宿主 | session 識別 | 租約效果 |
|------|--------------|----------|
| Claude Code | `session_id`，每個事件的共同輸入欄位（[hooks](https://code.claude.com/docs/en/hooks)） | 開始、心跳、結束都有 |
| Gemini CLI | `session_id`，每個事件的基本輸入欄位（[hooks reference](https://geminicli.com/docs/hooks/reference/)） | 開始、心跳、結束都有 |
| Cursor | `conversation_id`，每個 agent 事件的共同輸入欄位，整段對話不變；`sessionStart` 另帶的 `session_id` 與它相同（[hooks](https://cursor.com/docs/hooks)，轉址至 docs.grok.com/build/agents-window/hooks） | 開始、心跳、結束都有 |

Claude Code 的 SessionEnd hook 預設只有 1.5 秒（同一份 hooks 文件）；`uv run` 第一次建環境可能超過，沒跑完的清理由 `LEASE_TTL_SECS` 收尾，要更穩可在該 hook 設 `timeout`。

> 所有腳本路徑皆相對於已安裝的技能目錄（如 `.agents/skills/clean-merged-branches/scripts/hook.py` 或 `~/.agents/skills/clean-merged-branches/scripts/hook.py`），依專案設定調整。

## 目錄

- Claude Code（`SessionStart`、`SessionEnd`、`PreToolUse`）
- Cursor（`sessionStart`、`sessionEnd`、`beforeShellExecution`）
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

`plain` 模式下被攔截時結束碼為 `1`，合規則為 `0`；`claude`／`gemini` 模式會輸出結構化 JSON `permissionDecision: deny`／`decision: deny`。不經宿主時沒有 `session_id`，只做守衛、不寫租約。

舊版的 `--pid` 已移除：它記的是 hook 父行程（`uv`）的 PID，hook 一結束就失效，租約從未生效。三種模式現在必須擇一，不帶模式會以結束碼 2 報錯。
