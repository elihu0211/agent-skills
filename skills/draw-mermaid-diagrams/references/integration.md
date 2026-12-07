# 跨宿主整合與環境接線

`scripts/hook.py` 與 `scripts/lint_mermaid.py` 僅使用 Python 標準函式庫、離線檢查，支援 Git/CI、Claude Code、Cursor 與 Gemini CLI。hook 在 plain 模式（`--files`）的結束碼：`0` 通過（含略過不存在或非 `.md`／`.qmd` 的路徑）、`1` 有問題、`2` 無法讀取檔案或輸入錯誤（`lint_mermaid.py` 對不存在路徑回 `2`、對無法以 UTF-8 讀取的檔案回 `1`）。

## 方式一：Git / CI（完全與 AI 工具無關）

```yaml
repos:
  - repo: local
    hooks:
      - id: mermaid-lint
        name: Mermaid 深淺色切換檢查
        entry: uv run --quiet --no-project .agents/skills/draw-mermaid-diagrams/scripts/lint_mermaid.py --require-frontmatter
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
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/draw-mermaid-diagrams/scripts/hook.py --adapter claude --require-frontmatter"
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/draw-mermaid-diagrams/scripts/hook.py --adapter claude --stop --require-frontmatter"
          }
        ]
      }
    ]
  }
}
```

路徑以專案安裝（`.agents/skills/draw-mermaid-diagrams`）為例：`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook；全域安裝改成 `$HOME/.agents/skills/draw-mermaid-diagrams`。

## 方式三：Cursor / Gemini CLI

- **Cursor（`.cursor/hooks.json`）**：`afterFileEdit` 執行 `uv run --quiet --no-project "$CURSOR_PROJECT_DIR"/.agents/skills/draw-mermaid-diagrams/scripts/hook.py --adapter cursor --require-frontmatter`，`stop` 加 `--stop`。
- **Gemini CLI（`.gemini/settings.json`）**：`AfterTool`（`write_file|replace`）與 `AfterAgent` 分別呼叫 `uv run --quiet --no-project "$GEMINI_PROJECT_DIR"/.agents/skills/draw-mermaid-diagrams/scripts/hook.py --adapter gemini --require-frontmatter`（`AfterAgent` 再加 `--stop`）。
