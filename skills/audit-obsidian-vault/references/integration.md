# 跨宿主整合與環境接線

`audit-obsidian-vault` 建議只在「收尾（`Stop`）」或 `pre-commit` 時檢查，不在每次編輯單篇筆記時觸發（搬遷與多筆記重構途中必然短暫出現未閉合的連結或孤兒）。

## 方式一：Git `pre-commit`（與 AI 宿主無關）

```yaml
repos:
  - repo: local
    hooks:
      - id: obsidian-vault-audit
        name: Obsidian 知識庫健康稽核
        entry: uv run --quiet .agents/skills/audit-obsidian-vault/scripts/audit.py . --strict --limit 20
        language: system
        pass_filenames: false
        files: \.(md|base)$|\.obsidian-audit\.json$|\.agents/audit\.json$
```

## 方式二：AI 編輯器 Stop Hook（Claude Code / Cursor / Gemini CLI）

- **Claude Code（`.claude/settings.json`）**：`Stop` 呼叫 `uv run --quiet "$CLAUDE_PROJECT_DIR"/.agents/skills/audit-obsidian-vault/scripts/hook.py --adapter claude --stop --strict`
- **Cursor（`.cursor/hooks.json`）**：`stop` 呼叫 `uv run --quiet "$CURSOR_PROJECT_DIR"/.agents/skills/audit-obsidian-vault/scripts/hook.py --adapter cursor --stop --strict`
- **Gemini CLI（`.gemini/settings.json`）**：`AfterAgent` 呼叫 `uv run --quiet "$GEMINI_PROJECT_DIR"/.agents/skills/audit-obsidian-vault/scripts/hook.py --adapter gemini --stop --strict`

路徑以專案安裝（`.agents/skills/audit-obsidian-vault`）為例：`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook；全域安裝改成 `$HOME/.agents/skills/audit-obsidian-vault`。
