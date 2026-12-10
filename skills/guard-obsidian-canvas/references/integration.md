# 跨宿主整合與環境接線

`scripts/hook.py` 與 `scripts/check.py` 僅使用 Python 3.11+ 標準函式庫、離線檢查，支援 Git/CI、Claude Code、Grok Build（原 Cursor）、Gemini CLI 與 Antigravity CLI。hook 在 plain 模式（`--files`）的結束碼：`0` 通過（含略過不存在或非 `.canvas` 路徑）、`1` 有問題、`2` 無法讀取檔案或輸入錯誤（`check.py` 對不存在路徑回 `2`）。

下列宿主設定的核對程度（2026-12-09）：

- **Claude Code**：`.claude/settings.json` 的 `PostToolUse`、`Stop`、matcher 寫法與 `CLAUDE_PROJECT_DIR` 依 [Claude Code hooks](https://code.claude.com/docs/en/hooks) 核對；matcher 裡的 `MultiEdit` 未核對到。
- **Gemini CLI**：`.gemini/settings.json`、`AfterTool`、`AfterAgent` 與 `GEMINI_PROJECT_DIR` 依 [Gemini CLI hooks](https://geminicli.com/docs/hooks/) 核對。
- **Grok Build**：`.cursor/hooks.json`、`afterFileEdit`、`stop` 與 `CURSOR_PROJECT_DIR` 依 [Grok Build hooks](https://docs.grok.com/build/agents-window/hooks) 核對。
- **Antigravity CLI**：`.agents/hooks.json` 格式與事件依 [Antigravity hooks](https://antigravity.google/docs/hooks/) 核對。

## 方式一：Git / CI（與 AI 工具無關）

```yaml
repos:
  - repo: local
    hooks:
      - id: obsidian-canvas-guard
        name: Obsidian Canvas 版面幾何檢查
        entry: uv run --quiet --no-project .agents/skills/guard-obsidian-canvas/scripts/check.py
        language: system
        files: \.canvas$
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
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/guard-obsidian-canvas/scripts/hook.py --adapter claude"
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/guard-obsidian-canvas/scripts/hook.py --adapter claude --stop"
          }
        ]
      }
    ]
  }
}
```

路徑以專案安裝（`.agents/skills/guard-obsidian-canvas`）為例；全域安裝改成 `"$HOME"/.agents/skills/guard-obsidian-canvas`。

## 方式三：Grok Build / Gemini CLI

- **Grok Build（`.cursor/hooks.json`）**：`afterFileEdit` 執行 `uv run --quiet --no-project "$CURSOR_PROJECT_DIR"/.agents/skills/guard-obsidian-canvas/scripts/hook.py --adapter cursor`，`stop` 加 `--stop`。
- **Gemini CLI（`.gemini/settings.json`）**：`AfterTool`（`write_file|replace`）與 `AfterAgent` 分別呼叫 `uv run --quiet --no-project "$GEMINI_PROJECT_DIR"/.agents/skills/guard-obsidian-canvas/scripts/hook.py --adapter gemini`（`AfterAgent` 再加 `--stop`）。

## 方式四：Antigravity CLI（`.agents/hooks.json`）

指令的工作目錄是 `hooks.json` 所在的 `.agents/`，路徑從那裡起算；全域設定 `~/.gemini/config/hooks.json` 改寫 `"$HOME"/.agents/skills/guard-obsidian-canvas/scripts/hook.py`：

```json
{
  "guard-obsidian-canvas": {
    "PostToolUse": [
      {
        "matcher": "write_file|edit_file",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project skills/guard-obsidian-canvas/scripts/hook.py --adapter antigravity",
            "timeout": 60
          }
        ]
      }
    ],
    "Stop": [
      {
        "type": "command",
        "command": "uv run --quiet --no-project skills/guard-obsidian-canvas/scripts/hook.py --adapter antigravity --stop",
        "timeout": 60
      }
    ]
  }
}
```
