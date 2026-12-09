# 跨宿主整合與環境接線

`scripts/hook.py` 與 `scripts/lint_mermaid.py` 僅使用 Python 標準函式庫、離線檢查，支援 Git/CI、Claude Code、Grok Build（原 Cursor）與 Gemini CLI。hook 在 plain 模式（`--files`）的結束碼：`0` 通過（含略過不存在或非 `.md`／`.qmd` 的路徑）、`1` 有問題、`2` 無法讀取檔案或輸入錯誤（`lint_mermaid.py` 對不存在路徑回 `2`、對無法以 UTF-8 讀取的檔案回 `1`）。

下列宿主設定的核對程度（2026-12-09）：

- **Claude Code**：`.claude/settings.json` 的 `PostToolUse`、`Stop`、matcher 寫法與 `CLAUDE_PROJECT_DIR` 依 [Claude Code hooks](https://code.claude.com/docs/en/hooks) 核對；matcher 裡的 `MultiEdit` 未核對到。
- **Gemini CLI**：`.gemini/settings.json`、`AfterTool`、`AfterAgent` 與 `GEMINI_PROJECT_DIR` 依 [Gemini CLI hooks](https://geminicli.com/docs/hooks/)、工具名 `write_file`／`replace` 依 [tools reference](https://geminicli.com/docs/reference/tools/) 核對。免費與 Google AI Pro／Ultra 使用者自 2026-06-18 起改由 Antigravity CLI 提供服務，Gemini Code Assist Standard／Enterprise 授權與付費 API key 不受影響（[公告](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)）。[Antigravity 的 hooks](https://antigravity.google/docs/hooks/) 用另外的設定檔（如 `.agents/hooks.json`）與事件名稱，接線見本頁的 Antigravity CLI 段落。
- **Grok Build**：改名公告見官網 [changelog](https://cursor.com/changelog) 頁首；`cursor.com/docs/agent/hooks` 轉到 [Grok Build 的 hooks 文件](https://docs.grok.com/build/agents-window/hooks)；`.cursor/hooks.json`、`afterFileEdit`（輸入最上層 `file_path`）、`stop` 與 `CURSOR_PROJECT_DIR` 依該文件核對。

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

## 方式三：Grok Build / Gemini CLI

- **Grok Build（`.cursor/hooks.json`）**：`afterFileEdit` 執行 `uv run --quiet --no-project "$CURSOR_PROJECT_DIR"/.agents/skills/draw-mermaid-diagrams/scripts/hook.py --adapter cursor --require-frontmatter`，`stop` 加 `--stop`。
- **Gemini CLI（`.gemini/settings.json`）**：`AfterTool`（`write_file|replace`）與 `AfterAgent` 分別呼叫 `uv run --quiet --no-project "$GEMINI_PROJECT_DIR"/.agents/skills/draw-mermaid-diagrams/scripts/hook.py --adapter gemini --require-frontmatter`（`AfterAgent` 再加 `--stop`）。

## 方式四：Antigravity CLI（`.agents/hooks.json`）

指令的工作目錄是 `hooks.json` 所在的 `.agents/`，路徑從那裡起算；全域設定 `~/.gemini/config/hooks.json` 改寫 `"$HOME"/.agents/skills/draw-mermaid-diagrams/scripts/hook.py`。最上層鍵是 hook 的名稱，多個技能可併在同一個檔案。`timeout` 以秒計、預設 30。hook 跑不起來（找不到指令、逾時、非零結束碼）時 Antigravity 一律放行。`PostToolUse` 沒有附加脈絡的欄位：檢查沒過時，回饋訊息會取代那次工具結果（開頭註明工具已執行）；通過時不回內容，執行環境問題只寫到 stderr。`Stop` 沒過時以 `decision: continue` 要 agent 續跑；已續跑過一次、使用者取消、出錯或超過上限時不阻擋。一個 hook 要求續跑後，排在它後面的 `Stop` hook 這次不執行；續跑後各檢查只寫到 stderr、不再阻擋。格式依 [Antigravity hooks](https://antigravity.google/docs/hooks/) 與 CLI 1.5.25 內附文件，並以 `agy -p`（1.5.27）實跑核對（2026-12-09）。

```json
{
  "draw-mermaid-diagrams": {
    "PostToolUse": [
      {
        "matcher": "write_file|edit_file",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project skills/draw-mermaid-diagrams/scripts/hook.py --adapter antigravity --require-frontmatter",
            "timeout": 60
          }
        ]
      }
    ],
    "Stop": [
      {
        "type": "command",
        "command": "uv run --quiet --no-project skills/draw-mermaid-diagrams/scripts/hook.py --adapter antigravity --stop --require-frontmatter",
        "timeout": 60
      }
    ]
  }
}
```
