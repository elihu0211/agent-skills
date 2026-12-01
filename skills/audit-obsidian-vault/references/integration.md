# 跨宿主整合與環境接線

`audit-obsidian-vault` 建議只在「收尾（`Stop`）」或 `pre-commit` 時檢查，不在每次編輯單篇筆記時觸發（搬遷與多筆記重構途中必然短暫出現未閉合的連結或孤兒）。

## 方式一：Git `pre-commit`（與 AI 宿主無關）

```yaml
repos:
  - repo: local
    hooks:
      - id: obsidian-vault-audit
        name: Obsidian 知識庫健康稽核
        entry: uv run --quiet <技能路徑>/scripts/audit.py . --strict --limit 20
        language: system
        pass_filenames: false
        files: \.(md|base)$|\.obsidian-audit\.json$|\.agents/audit\.json$
```

## 方式二：AI 編輯器 Stop Hook（Claude Code / Cursor / Gemini CLI）

- **Claude Code（`.claude/settings.json`）**：`Stop` 呼叫 `uv run --quiet <技能路徑>/scripts/hook.py --adapter claude --stop --strict`
- **Cursor（`.cursor/hooks.json`）**：`stop` 呼叫 `uv run --quiet <技能路徑>/scripts/hook.py --adapter cursor --stop --strict`
- **Gemini CLI（`.gemini/settings.json`）**：`AfterAgent` 呼叫 `uv run --quiet <技能路徑>/scripts/hook.py --adapter gemini --stop --strict`
