# 跨宿主整合與環境接線

`scripts/hook.py` 透過 `--adapter auto|claude|cursor|gemini|plain` 支援跨 AI 宿主與純 Git/CI 環境：

- 編輯中（`PostToolUse`）預設只執行純 CPU 的 `--check`（不開瀏覽器、不中途覆寫工作樹 `.png`；若想每次改完就重畫可加 `--render-on-edit`）。被改的檔是不是規格，和 `draw.py` 找目錄時用同一個判斷（頂層有 `bands` 鍵的 `.yml`／`.yaml`）。
- 收尾時（`Stop`）才檢查工作樹改動過的規格與 PNG 新鮮度（只改或刪掉 PNG 時，查同名的 `.yml`／`.yaml` 規格）；`_brand.yml`／`_brand.yaml` 有變更或刪除時驗整個專案。
- 規格沒過守門或 PNG 過期就交回 agent 修；找不到 uv、瀏覽器截圖失敗這類執行環境問題只警告，不擋編輯。
- `--timeout SEC`（預設 240）是整次檢查的上限，要比宿主給 hook 的時限短，逾時才以警告收場而不是被宿主砍掉；`--files PATH...` 不讀 stdin、直接檢查這些檔（plain 模式）。

下列宿主設定依各宿主文件核對：[Claude Code hooks](https://code.claude.com/docs/en/hooks)（2026-12-02）、[Grok Build（原 Cursor） hooks](https://docs.grok.com/build/agents-window/hooks) 與 [Gemini CLI hooks](https://geminicli.com/docs/hooks/)（2026-12-09，含事件名稱、`timeout` 單位與預設）。路徑以專案安裝為例，`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄；全域安裝把路徑改成 `$HOME/.agents/skills/draw-layered-diagrams`。

宿主現況（2026-12-09 核對）：

- **Grok Build**：改名公告見官網 [changelog](https://cursor.com/changelog) 頁首；`cursor.com/docs/agent/hooks` 轉到 [Grok Build 的 hooks 文件](https://docs.grok.com/build/agents-window/hooks)；設定檔仍是 `.cursor/hooks.json`。
- **Gemini CLI**：免費與 Google AI Pro／Ultra 使用者自 2026-06-18 起改由 Antigravity CLI 提供服務，Gemini Code Assist Standard／Enterprise 授權與付費 API key 不受影響（[公告](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)）。[Antigravity 的 hooks](https://antigravity.google/docs/hooks/) 用另外的設定檔（如 `.agents/hooks.json`）與事件名稱，接線見本頁的 Antigravity CLI 段落。

## 目錄

- Git / CI（pre-commit 與命令列）
- Claude Code（`PostToolUse` 與 `Stop`）
- Grok Build（`afterFileEdit` 與 `stop`）
- Gemini CLI（`AfterTool` 與 `AfterAgent`）
- Antigravity CLI（`PostToolUse` 與 `Stop`）

## 方式一：Git / CI（完全與 AI 工具無關）

在 `.pre-commit-config.yaml` 加入（CI 直接跑同一個指令）：

```yaml
repos:
  - repo: local
    hooks:
      - id: layered-diagrams-check
        name: 分層圖規格與 PNG 新鮮度檢查
        entry: uv run --quiet --no-project .agents/skills/draw-layered-diagrams/scripts/draw.py --check --verify-png .
        language: system
        pass_filenames: false
        always_run: true
        stages: [pre-push]
```

給目錄 `.`、不讓 pre-commit 傳檔名：`draw.py` 會把點名給它的每個 YAML 都當規格驗，`_brand.yml` 這類別的 YAML 傳進去會被報成規格錯；給目錄時它只挑頂層有 `bands` 的檔。驗整個目錄也是〈[一次處理多份規格](spec.md#一次處理多份規格)〉要求的：引擎、品牌或規格任一改動都可能讓別張 PNG 過期。`always_run` 讓只刪 PNG 或只改品牌的推送也驗得到。

## 方式二：Claude Code

在 `.claude/settings.json` 加入。`timeout` 以秒計（command hook 預設 600），這裡給 300，比 hook 自己的 240 秒長。`if` 只在工具事件（`PostToolUse` 等）生效，一次只放一條權限規則；寫在 `Stop` 的 handler 上會讓它永遠不跑，所以 `Stop` 不寫 `if`。PostToolUse 的結束碼 `2` 不撤銷這次編輯，只把 stderr 交給 Claude 要它修；Stop 的結束碼 `2` 讓 Claude 繼續工作。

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
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/draw-layered-diagrams/scripts/hook.py --adapter claude",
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
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/draw-layered-diagrams/scripts/hook.py --adapter claude --stop",
            "timeout": 300
          }
        ]
      }
    ]
  }
}
```

規格用 `.yaml` 副檔名時再加一個 `Edit(**/*.yaml)` 的 handler；hook 會再依內容判斷是不是規格。

## 方式三：Grok Build

在 `.cursor/hooks.json` 加入。`timeout` 以秒計，沒寫時用平台預設（文件沒給數字），所以明寫。

```json
{
  "version": 1,
  "hooks": {
    "afterFileEdit": [
      {
        "command": "uv run --quiet --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/draw-layered-diagrams/scripts/hook.py --adapter cursor",
        "timeout": 300
      }
    ],
    "stop": [
      {
        "command": "uv run --quiet --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/draw-layered-diagrams/scripts/hook.py --adapter cursor --stop",
        "timeout": 300
      }
    ]
  }
}
```

## 方式四：Gemini CLI

在 `.gemini/settings.json` 加入 `AfterTool` 與 `AfterAgent`。`timeout` 以毫秒計、預設 60000（一分鐘），比 hook 自己的 240 秒短，所以明寫五分鐘。

```json
{
  "hooks": {
    "AfterTool": [
      {
        "matcher": "write_file|replace",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/draw-layered-diagrams/scripts/hook.py --adapter gemini",
            "timeout": 300000
          }
        ]
      }
    ],
    "AfterAgent": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/draw-layered-diagrams/scripts/hook.py --adapter gemini --stop",
            "timeout": 300000
          }
        ]
      }
    ]
  }
}
```

## 方式五：Antigravity CLI（`.agents/hooks.json`）

指令的工作目錄是 `hooks.json` 所在的 `.agents/`，路徑從那裡起算；全域設定 `~/.gemini/config/hooks.json` 改寫 `"$HOME"/.agents/skills/draw-layered-diagrams/scripts/hook.py`。最上層鍵是 hook 的名稱，多個技能可併在同一個檔案。`timeout` 以秒計、預設 30。hook 跑不起來（找不到指令、逾時、非零結束碼）時 Antigravity 一律放行。`PostToolUse` 沒有附加脈絡的欄位：檢查沒過時，回饋訊息會取代那次工具結果（開頭註明工具已執行）；通過時不回內容，執行環境問題只寫到 stderr。`Stop` 沒過時以 `decision: continue` 要 agent 續跑；已續跑過一次、使用者取消、出錯或超過上限時不阻擋。一個 hook 要求續跑後，排在它後面的 `Stop` hook 這次不執行；續跑後各檢查只寫到 stderr、不再阻擋。`timeout` 要比 hook 自己的 240 秒長。格式依 [Antigravity hooks](https://antigravity.google/docs/hooks/) 與 CLI 1.5.25 內附文件，並以 `agy -p`（1.5.27）實跑核對（2026-12-09）。

```json
{
  "draw-layered-diagrams": {
    "PostToolUse": [
      {
        "matcher": "write_file|edit_file",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project skills/draw-layered-diagrams/scripts/hook.py --adapter antigravity",
            "timeout": 300
          }
        ]
      }
    ],
    "Stop": [
      {
        "type": "command",
        "command": "uv run --quiet --no-project skills/draw-layered-diagrams/scripts/hook.py --adapter antigravity --stop",
        "timeout": 300
      }
    ]
  }
}
```
