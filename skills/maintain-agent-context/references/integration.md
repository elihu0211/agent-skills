# Hook 與自動化整合

`scripts/hook.py`（底層檢查為 `scripts/guard.py`）在寫入、編輯檔案的工具執行前（`PreToolUse`）把關：

1. **保護下游安裝副本**：目標在 `.agents/skills/<name>/` 且 `<name>` 列在專案根 `skills-lock.json` 的 `skills` 時擋下，提示回到 `source` repo 修改。
2. **一律擋下** `.cursorrules`（舊制）與 `CLAUDE.local.md`（個人覆寫放 `~/.claude/CLAUDE.md`），不論專案有沒有 `AGENTS.md`。
3. **有 `AGENTS.md` 時才擋** `CLAUDE.md`、`.claude/CLAUDE.md`：該檔所在目錄往上到專案根有 `AGENTS.md` 才算。以下情形放行：
   - 第一個非空行是匯入那份 `AGENTS.md` 的 `@路徑`（轉接檔；路徑相對於該檔，根目錄寫 `@AGENTS.md`，`.claude/CLAUDE.md` 寫 `@../AGENTS.md`）。新建時看 Write 工具要寫的內容，編輯既有檔時看磁碟上的現況。
   - `.agents/maintain-agent-context.json` 寫 `{"allow_claude_md": true}`，或環境變數 `ALLOW_CLAUDE_MD=1`。這兩者只放行 `CLAUDE.md` 與 `.claude/CLAUDE.md`，不放行 `CLAUDE.local.md`。

專案根以外的檔案（如 `~/.claude/CLAUDE.md`）一律放行。專案根是宿主帶入的 `$CLAUDE_PROJECT_DIR` 等變數，沒有時是 hook 輸入的 `cwd`，再沒有時是目前目錄所在的 git repo 根。

> 所有腳本路徑皆相對於已安裝的技能目錄（如專案安裝 `.agents/skills/maintain-agent-context/scripts/hook.py`；全域安裝改 `$HOME/.agents/skills/maintain-agent-context/scripts/hook.py`）。`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook。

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
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --guard --adapter claude"
          }
        ]
      }
    ]
  }
}
```

## Cursor（`.cursor/hooks.json`）

```json
{
  "version": 1,
  "hooks": {
    "preToolUse": [
      {
        "matcher": "Write",
        "command": "uv run --quiet --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --guard --adapter cursor"
      }
    ]
  }
}
```

`preToolUse` 的 matcher 可用 `Write`，輸出以 `permission: "allow"|"deny"` 決定放行（[Cursor hooks](https://cursor.com/docs/agent/hooks)，2026-12-05 核對）。`beforeShellExecution` 的輸入是最上層的 `command`、`cwd`、`sandbox`，沒有檔案路徑，接在那裡永遠不會擋。檔案路徑只讀文件欄位：`preToolUse` 的 `tool_input.file_path`，以及 `afterFileEdit`／`beforeReadFile` 最上層的 `file_path`。`path`、`TargetFile`、`file` 這些別名不讀；對不上就沒有路徑，守衛放行。接上後先試建一份 `.cursorrules` 確認會被擋。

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
            "command": "uv run --quiet --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --guard --adapter gemini"
          }
        ]
      }
    ]
  }
}
```

## 獨立 CLI 與 CI

```bash
uv run --quiet --no-project scripts/guard.py --json --root . AGENTS.md CLAUDE.md
```

結束碼：`0` 無違規、`1` 有違規（預設文字印到 stderr）、`2` 鎖定檔或設定檔 JSON 無法解析。`--json` 印出 `{"ok", "issues": [{"code", "path", "message"}]}`。命令列檢查的是磁碟上的現況，不知道將要寫入的內容。

