# 跨宿主整合與環境接線

`scripts/hook.py` 透過 `--adapter auto|claude|cursor|gemini|plain` 自動適配不同 AI 開發工具與純 Git/CI 環境，核心邏輯與檢查完全獨立於特定廠商。

建議優先由專案依賴（或全域工具）提供 `deckstyle`，避免把整包程式碼複製進各個消費端；需要自訂版面母片時，再複製 `assets/deck-template/` 為起始套件。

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
      - id: deckstyle-check
        name: 技術簡報規格與版面檢查
        entry: uv run --isolated --project <技能路徑>/assets/deck-template deckstyle build --check
        language: system
        files: (^|/)deck\.ya?ml$
```

也可直接將 `scripts/hook.py --adapter plain --files <規格路徑>` 當成跨平台 CLI 檢查入口。

## 方式二：Claude Code

在專案的 `.claude/settings.json` 加入 `PostToolUse`（即時檢查）與 `Stop`（收尾對齊）：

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
            "command": "uv run --quiet <技能路徑>/scripts/hook.py --adapter claude --stop",
            "timeout": 600
          }
        ]
      }
    ]
  }
}
```

> [!NOTE]
> `<技能路徑>` 請依實際安裝方式填寫（單人本機全域安裝通常在 `~/.agents/skills/build-tech-deck`，團隊專案安裝在 `.agents/skills/build-tech-deck`）；Windows 不支援 POSIX `$VAR` 展開時，請直接寫相對路徑或 Python 包裝。

## 方式三：Cursor

在專案的 `.cursor/hooks.json` 加入：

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

在 `.gemini/settings.json` 的 `hooks` 加入 `AfterTool` 與 `AfterAgent`：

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
