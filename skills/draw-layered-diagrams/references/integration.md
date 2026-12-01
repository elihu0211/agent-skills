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
        entry: uv run <技能路徑>/scripts/draw.py --check --verify-png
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
        "if": "Edit(**/*.{yml,yaml})",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet <技能路徑>/scripts/hook.py --adapter claude",
            "timeout": 120
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet <技能路徑>/scripts/hook.py --adapter claude --stop",
            "timeout": 300
          }
        ]
      }
    ]
  }
}
```

## 方式三：Cursor

在 `.cursor/hooks.json` 加入：

```json
{
  "version": 1,
  "hooks": {
    "afterFileEdit": [
      {
        "command": "uv run --quiet <技能路徑>/scripts/hook.py --adapter cursor"
      }
    ],
    "stop": [
      {
        "command": "uv run --quiet <技能路徑>/scripts/hook.py --adapter cursor --stop"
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
            "command": "uv run --quiet <技能路徑>/scripts/hook.py --adapter gemini"
          }
        ]
      }
    ],
    "AfterAgent": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet <技能路徑>/scripts/hook.py --adapter gemini --stop"
          }
        ]
      }
    ]
  }
}
```
