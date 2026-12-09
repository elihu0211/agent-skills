# Hook 與自動化整合

`scripts/hook.py` 透過共用的 `_hook_runtime.py` 支援多種 agent harness 與獨立 CLI。三種模式擇一（必填）：

1. **`--session-start`**：在 `<git-common-dir>/agent-leases/` 寫一份租約，記下這個 session（宿主給的 session 識別，見下表）正在用目前的 worktree，並清掉過期的租約。
2. **`--guard`**（shell 指令執行前）：更新這個 session 在目前 worktree 的租約時間（心跳；還沒有租約就寫一份），並擋下未經 `audit.py`／`plan.sh` 的高風險指令：
   - 強刪分支：`git branch -D`、`--delete --force`、`git update-ref -d refs/heads/…`、`wt remove -D`
   - 強制移除 worktree：`git worktree remove --force`、`wt remove --force`
   - 以 push 刪遠端分支：`git push --delete`、`git push <遠端> :<分支>`、`--prune`、`--mirror`

   指令先拆成逐段的簡單指令再檢查，`bash -c "…"`、`command git …`、`env X=1 git …`、`$(…)`、`git -C <路徑> …` 也看得到；`bash plan.sh` 不受影響。
3. **`--session-end`**：刪掉這個 session 在本 repo 的所有租約，並清掉過期的。

`audit.py` 把未過期的租約當成佔用：租約檔的修改時間距今不超過 `LEASE_TTL_SECS`（預設 21600 秒）。session 被砍掉、沒跑到 `--session-end` 時，租約在最後一次心跳後 `LEASE_TTL_SECS` 秒失效。

宿主沒給 session 識別時不寫租約，守衛照常運作。各宿主的情形（Claude Code 於 2026-12-02、Gemini CLI 與 Grok Build（原 Cursor）於 2026-12-09 核對官方文件）：

| 宿主 | session 識別 | 租約效果 |
|------|--------------|----------|
| Claude Code | `session_id`，每個事件的共同輸入欄位（[hooks](https://code.claude.com/docs/en/hooks)） | 開始、心跳、結束都有 |
| Gemini CLI | `session_id`，每個事件的基本輸入欄位（[hooks reference](https://geminicli.com/docs/hooks/reference/)） | 開始、心跳、結束都有 |
| Grok Build | `conversation_id`，每個 agent 事件的共同輸入欄位，整段對話不變；`sessionStart` 另帶的 `session_id` 與它相同（[hooks](https://docs.grok.com/build/agents-window/hooks)） | 開始、心跳、結束都有 |
| Antigravity CLI | `conversationId`，每個事件的共同輸入欄位（[hooks](https://antigravity.google/docs/hooks/)） | 開始、心跳；沒有結束事件 |

Claude Code 的 SessionEnd hook 預設只有 1.5 秒（同一份 hooks 文件）；`uv run` 第一次建環境可能超過，沒跑完的清理由 `LEASE_TTL_SECS` 收尾，要更穩可在該 hook 設 `timeout`。

> 所有腳本路徑皆相對於已安裝的技能目錄（專案安裝 `.agents/skills/clean-merged-branches/scripts/hook.py`；全域安裝改 `$HOME/.agents/skills/clean-merged-branches/scripts/hook.py`）。`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook。

宿主現況（2026-12-09 核對）：

- **Grok Build**：改名公告見官網 [changelog](https://cursor.com/changelog) 頁首；`cursor.com/docs/agent/hooks` 轉到 [Grok Build 的 hooks 文件](https://docs.grok.com/build/agents-window/hooks)；設定檔仍是 `.cursor/hooks.json`。
- **Gemini CLI**：免費與 Google AI Pro／Ultra 使用者自 2026-06-18 起改由 Antigravity CLI 提供服務，Gemini Code Assist Standard／Enterprise 授權與付費 API key 不受影響（[公告](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)）。[Antigravity 的 hooks](https://antigravity.google/docs/hooks/) 用另外的設定檔（如 `.agents/hooks.json`）與事件名稱，接線見本頁的 Antigravity CLI 段落。

本頁 Grok Build、Gemini CLI 用到的事件名稱、設定檔位置與專案根環境變數同日核對過；Claude Code 的部分這次沒有重新核對。

## 目錄

- Claude Code（`SessionStart`、`SessionEnd`、`PreToolUse`）
- Grok Build（`sessionStart`、`sessionEnd`、`beforeShellExecution`）
- Gemini CLI（`SessionStart`、`SessionEnd`、`BeforeTool`）
- Antigravity CLI（`SessionStart`、`PreToolUse`）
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
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --session-start --adapter claude"
          }
        ]
      }
    ],
    "SessionEnd": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --session-end --adapter claude"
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
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --guard --adapter claude"
          }
        ]
      }
    ]
  }
}
```

## Grok Build（`.cursor/hooks.json`）

```json
{
  "version": 1,
  "hooks": {
    "beforeShellExecution": [
      {
        "command": "uv run --quiet --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --guard --adapter cursor"
      }
    ],
    "sessionStart": [
      {
        "command": "uv run --quiet --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --session-start --adapter cursor"
      }
    ],
    "sessionEnd": [
      {
        "command": "uv run --quiet --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --session-end --adapter cursor"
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
            "command": "uv run --quiet --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --session-start --adapter gemini"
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
            "command": "uv run --quiet --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --session-end --adapter gemini"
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
            "command": "uv run --quiet --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/clean-merged-branches/scripts/hook.py --guard --adapter gemini"
          }
        ]
      }
    ]
  }
}
```

## Antigravity CLI（`.agents/hooks.json`）

指令的工作目錄是 `hooks.json` 所在的 `.agents/`，路徑從那裡起算；全域設定 `~/.gemini/config/hooks.json` 改寫 `"$HOME"/.agents/skills/clean-merged-branches/scripts/hook.py`。最上層鍵是 hook 的名稱，多個技能可併在同一個檔案。`timeout` 以秒計、預設 30。hook 跑不起來（找不到指令、逾時、非零結束碼）時 Antigravity 一律放行。`PreToolUse` 擋下時回 `decision: deny`；放行時不輸出任何內容（回 `{}` 會被 Antigravity 當成拒絕），不會替你核准工具。Antigravity 沒有 `SessionEnd`，租約在最後一次心跳後 `LEASE_TTL_SECS` 秒失效。格式依 [Antigravity hooks](https://antigravity.google/docs/hooks/) 與 CLI 1.5.25 內附文件，並以 `agy -p`（1.5.27）實跑核對（2026-12-09）。

```json
{
  "clean-merged-branches": {
    "SessionStart": [
      {
        "type": "command",
        "command": "uv run --quiet --no-project skills/clean-merged-branches/scripts/hook.py --session-start --adapter antigravity",
        "timeout": 60
      }
    ],
    "PreToolUse": [
      {
        "matcher": "run_command",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project skills/clean-merged-branches/scripts/hook.py --guard --adapter antigravity",
            "timeout": 60
          }
        ]
      }
    ]
  }
}
```

## 獨立或一般 CLI

```bash
uv run --quiet --no-project scripts/hook.py --guard --adapter plain --command "git branch -D feat/x"
```

`plain` 模式下被攔截時結束碼為 `1`，合規則為 `0`；`claude`、`cursor` 模式分別輸出 `permissionDecision: "deny"`、`permission: "deny"`，`gemini` 與 `antigravity` 輸出 `decision: "deny"`。不經宿主時沒有 `session_id`，只做守衛、不寫租約。

三種模式必須擇一（`--guard`、`--session-start`、`--session-end`），不帶模式會以結束碼 2 報錯（舊版 `--pid` 移除原因見 [traps.md](traps.md)）。
