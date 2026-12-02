# 跨宿主整合與環境接線

`scripts/hook.py` 透過 `--adapter auto|claude|cursor|gemini|plain` 支援跨 AI 宿主與純 Git/CI 環境：
- 編輯中（`PostToolUse`）預設只執行純 CPU 的 `--check`（不開瀏覽器、不中途覆寫工作樹 `.png`；若想每次改完就重畫可加 `--render-on-edit`）。
- 收尾時（`Stop`）才檢查工作樹改動過的規格與 PNG 新鮮度（含 `_brand.yml`／`_brand.yaml` 變更與刪除）。

## 目錄

- Git / CI（Pre-commit 與命令行）
- Claude Code（`PostToolUse` 與 `Stop`）
- Cursor（`afterFileEdit` 與 `stop`）
- Gemini CLI（`AfterTool` 與 `AfterAgent`）

## 方式一：Git / CI（完全與 AI 工具無關）

在 `.pre-commit-config.yaml` 或 CI 加入：

```yaml
repos:
  - repo: local
    hooks:
      - id: layered-diagrams-check
        name: 分層圖規格與 PNG 新鮮度檢查
        entry: uv run .agents/skills/draw-layered-diagrams/scripts/draw.py --check --verify-png
        language: system
        files: \.(ya?ml)$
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
            "if": "Edit(**/*.yml)",
            "command": "uv run --quiet \"$CLAUDE_PROJECT_DIR\"/.agents/skills/draw-layered-diagrams/scripts/hook.py --adapter claude",
            "timeout": 300
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet \"$CLAUDE_PROJECT_DIR\"/.agents/skills/draw-layered-diagrams/scripts/hook.py --adapter claude --stop",
            "timeout": 300
          }
        ]
      }
    ]
  }
}
```

`if` 寫在每個 handler 上，一次只放一條權限規則（[hooks 文件](https://code.claude.com/docs/en/hooks)，2026-12-02 核對）；規格用 `.yaml` 副檔名時再加一個 `Edit(**/*.yaml)` 的 handler。hook 會再依內容（最上層有 `bands:`）判斷是不是規格。`$CLAUDE_PROJECT_DIR` 由 Claude Code 帶入專案根目錄，agent 切到子目錄也找得到 hook；全域安裝把路徑改成 `$HOME/.agents/skills/draw-layered-diagrams`。

## 方式三：Cursor

在 `.cursor/hooks.json` 加入：

```json
{
  "version": 1,
  "hooks": {
    "afterFileEdit": [
      {
        "command": "uv run --quiet \"$CURSOR_PROJECT_DIR\"/.agents/skills/draw-layered-diagrams/scripts/hook.py --adapter cursor"
      }
    ],
    "stop": [
      {
        "command": "uv run --quiet \"$CURSOR_PROJECT_DIR\"/.agents/skills/draw-layered-diagrams/scripts/hook.py --adapter cursor --stop"
      }
    ]
  }
}
```

## 方式四：Gemini CLI

在 `.gemini/settings.json` 加入 `AfterTool` 與 `AfterAgent`：

```json
{
  "hooks": {
    "AfterTool": [
      {
        "matcher": "write_file|replace",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet \"$GEMINI_PROJECT_DIR\"/.agents/skills/draw-layered-diagrams/scripts/hook.py --adapter gemini"
          }
        ]
      }
    ],
    "AfterAgent": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet \"$GEMINI_PROJECT_DIR\"/.agents/skills/draw-layered-diagrams/scripts/hook.py --adapter gemini --stop"
          }
        ]
      }
    ]
  }
}
```
