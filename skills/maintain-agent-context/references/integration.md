# Hook 與自動化整合（maintain-agent-context）

`scripts/hook.py`（底層檢查為 `scripts/guard.py`）在寫入、編輯檔案的工具執行前（`PreToolUse`）把關：

1. **保護下游安裝副本**：目標在 `.agents/skills/<name>/` 且 `<name>` 列在專案根 `skills-lock.json` 的 `skills` 時擋下，提示回到 `source` repo 修改。
2. **一律擋下** `.cursorrules`（舊制）與 `CLAUDE.local.md`（個人覆寫放 `~/.claude/CLAUDE.md`），不論專案有沒有 `AGENTS.md`。
3. **有 `AGENTS.md` 時才擋** `CLAUDE.md`、`.claude/CLAUDE.md`：該檔所在目錄往上到專案根有 `AGENTS.md` 才算。以下情形放行：
   - 第一個非空行是匯入那份 `AGENTS.md` 的 `@路徑`（轉接檔；路徑相對於該檔，根目錄寫 `@AGENTS.md`，`.claude/CLAUDE.md` 寫 `@../AGENTS.md`）。新建時看 Write 工具要寫的內容，編輯既有檔時看磁碟上的現況。
   - `.agents/maintain-agent-context.json` 寫 `{"allow_claude_md": true}`，或環境變數 `ALLOW_CLAUDE_MD=1`。這兩者只放行 `CLAUDE.md` 與 `.claude/CLAUDE.md`，不放行 `CLAUDE.local.md`。

專案根以外的檔案（如 `~/.claude/CLAUDE.md`）一律放行。專案根是宿主帶入的 `$CLAUDE_PROJECT_DIR` 等變數，沒有時是 hook 輸入的 `cwd`，再沒有時是目前目錄所在的 git repo 根。

> 所有腳本路徑皆相對於已安裝的技能目錄（如 `.agents/skills/maintain-agent-context/scripts/hook.py`）。

## Claude Code（`.claude/settings.json`）

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Write|Edit|MultiEdit",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --adapter claude"
          }
        ]
      }
    ]
  }
}
```

路徑以專案安裝（`.agents/skills/maintain-agent-context`）為例：`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook；全域安裝改成 `$HOME/.agents/skills/maintain-agent-context`。

## Cursor（`.cursor/hooks.json`）

```json
{
  "version": 1,
  "hooks": {
    "preToolUse": [
      {
        "matcher": "Write",
        "command": "uv run --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --adapter cursor"
      }
    ]
  }
}
```

`preToolUse` 的 matcher 可用 `Write`，輸出以 `permission: "allow"|"deny"` 決定放行（[Cursor hooks](https://cursor.com/docs/hooks)，轉址至 docs.grok.com，2026-12-02 核對）。`beforeShellExecution` 的輸入只有 `command`、`cwd`、`sandbox`，沒有檔案路徑，接在那裡永遠不會擋。**未核對**：文件沒有列出 Write 工具的 `tool_input` 欄位，hook 依序讀 `tool_input` 的 `file_path`、`path`、`TargetFile`、`file`；若 Cursor 用別的鍵名，hook 讀不到路徑就一律放行。接上後先試建一份 `.cursorrules` 確認會被擋。

## Gemini CLI（`.gemini/settings.json`）

```json
{
  "hooks": {
    "BeforeTool": [
      {
        "matcher": "write_file|edit_file|replace",
        "hooks": [
          {
            "name": "agent-context-guard",
            "type": "command",
            "command": "uv run --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --adapter gemini"
          }
        ]
      }
    ]
  }
}
```

## 獨立 CLI 與 CI

```bash
uv run scripts/guard.py --json --root . AGENTS.md CLAUDE.md
```

有違規時結束碼 1。命令列檢查的是磁碟上的現況，不知道將要寫入的內容。

舊版接線寫的 `--guard` 已移除（它從來不影響行為）；設定裡留著它，argparse 會以結束碼 2 報錯，Claude Code 的 PreToolUse 會因此擋下每次寫檔，升級時一併刪掉。
