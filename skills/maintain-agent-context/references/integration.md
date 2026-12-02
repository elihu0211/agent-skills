# Hook 與自動化整合（maintain-agent-context）

`scripts/hook.py`（底層檢查為 `scripts/guard.py`）在寫入／編輯檔案工具執行前（`PreToolUse`）自動把關兩件事：

1. **保護下游安裝副本**：目標在 `.agents/skills/<name>/` 且 `<name>` 列於 `skills-lock.json` 時直接攔截，提示回到 `source` repo 修改。
2. **阻止平行廠商設定檔分裂**：專案已有 `AGENTS.md` 時攔截新建 `CLAUDE.md`、`.claude/CLAUDE.md`、`CLAUDE.local.md` 與 `.cursorrules`（個人覆寫 `~/.claude/CLAUDE.md` 放行；如確定需舊版轉接檔可在 `.agents/maintain-agent-context.json` 設定 `{"allow_claude_md": true}`）。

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
            "command": "uv run --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --guard --adapter claude"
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
    "beforeShellExecution": [
      {
        "command": "uv run --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --guard --adapter cursor"
      }
    ]
  }
}
```

> Cursor 亦可搭配 `afterFileEdit` 觸發 `guard.py` 作為檔案異動後稽核。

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
            "command": "uv run --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --guard --adapter gemini"
          }
        ]
      }
    ]
  }
}
```

## 獨立 CLI 與 CI

```bash
python3 scripts/guard.py --json --root . AGENTS.md CLAUDE.md
```
