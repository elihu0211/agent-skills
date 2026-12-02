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
        entry: uv run --isolated --project .agents/skills/build-tech-deck/assets/deck-template deckstyle build --check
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
        "hooks": [
          {
            "type": "command",
            "if": "Edit(**/*.yml)",
            "command": "uv run --quiet \"$CLAUDE_PROJECT_DIR\"/.agents/skills/build-tech-deck/scripts/hook.py --adapter claude",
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
            "command": "uv run --quiet \"$CLAUDE_PROJECT_DIR\"/.agents/skills/build-tech-deck/scripts/hook.py --adapter claude --stop",
            "timeout": 600
          }
        ]
      }
    ]
  }
}
```

`if` 寫在每個 handler 上，一次只放一條權限規則（[hooks 文件](https://code.claude.com/docs/en/hooks)，2026-12-02 核對）；規格用 `.yaml` 副檔名時再加一個 `Edit(**/*.yaml)` 的 handler。hook 會再依內容（最上層有 `slides:`）判斷是不是規格。`$CLAUDE_PROJECT_DIR` 由 Claude Code 帶入專案根目錄，agent 切到子目錄也找得到 hook；全域安裝把路徑改成 `$HOME/.agents/skills/build-tech-deck`。

## 方式三：Cursor

在專案的 `.cursor/hooks.json` 加入：

```json
{
  "version": 1,
  "hooks": {
    "afterFileEdit": [
      {
        "command": "uv run --quiet \"$CURSOR_PROJECT_DIR\"/.agents/skills/build-tech-deck/scripts/hook.py --adapter cursor"
      }
    ],
    "stop": [
      {
        "command": "uv run --quiet \"$CURSOR_PROJECT_DIR\"/.agents/skills/build-tech-deck/scripts/hook.py --adapter cursor --stop"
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
            "command": "uv run --quiet \"$GEMINI_PROJECT_DIR\"/.agents/skills/build-tech-deck/scripts/hook.py --adapter gemini"
          }
        ]
      }
    ],
    "AfterAgent": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet \"$GEMINI_PROJECT_DIR\"/.agents/skills/build-tech-deck/scripts/hook.py --adapter gemini --stop"
          }
        ]
      }
    ]
  }
}
```
