# 跨宿主整合與環境接線

`scripts/hook.py` 與 `scripts/lint_mermaid.py` 僅使用 Python 標準函式庫，毫秒級完成離線檢查，支援 Git/CI、Claude Code、Cursor 與 Gemini CLI。

## 方式一：Git / CI（完全與 AI 工具無關）

```yaml
repos:
  - repo: local
    hooks:
      - id: mermaid-lint
        name: Mermaid 深淺色切換檢查
        entry: python3 <技能路徑>/scripts/lint_mermaid.py --require-frontmatter
        language: system
        files: \.(md|qmd)$
```

## 方式二：Claude Code

在 `.claude/settings.json` 加入：

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write|MultiEdit",
        "hooks": [
          {
            "type": "command",
            "command": "python3 <技能路徑>/scripts/hook.py --adapter claude --require-frontmatter"
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 <技能路徑>/scripts/hook.py --adapter claude --stop --require-frontmatter"
          }
        ]
      }
    ]
  }
}
```

## 方式三：Cursor / Gemini CLI

- **Cursor（`.cursor/hooks.json`）**：`afterFileEdit` 執行 `python3 <技能路徑>/scripts/hook.py --adapter cursor --require-frontmatter`，`stop` 加 `--stop`。
- **Gemini CLI（`.gemini/settings.json`）**：`AfterTool`（`write_file|replace`）與 `AfterAgent` 分別呼叫 `--adapter gemini` 與 `--adapter gemini --stop`。
