# 跨宿主整合與環境接線

`scripts/hook.py` 以 `--adapter auto|claude|cursor|gemini|plain` 接上不同的 AI 開發工具與純 Git／CI 環境；檢查本身與宿主無關。引擎怎麼接進專案（path 依賴，不另複製）見 [SKILL.md](../SKILL.md)〈流程〉第 1 步。

hook 做的事：被改到的檔案若是簡報規格（最上層有 `slides:` 的 YAML），就建置到暫存檔，跑規格驗證、版面溢出、零折行與白話命名檢查。

- **違規清單由引擎給**：hook 逐行轉述建置結果的 `issues`（`deckstyle build --json`），不自己認得各項檢查，所以檢查項目增減時 hook 不必改、也不會漏報。
- **只管 YAML 規格**：在程式裡組規格的專案（沒有 `deck.yml`）不會觸發 hook；它的建置腳本用 `deckstyle.pipeline.build` 取得同一組檢查（見 [patterns.md](patterns.md)），測試以 `--check` 或 `pipeline.check` 擋過期交付檔。
- **只檢查專案自己的簡報**：本技能目錄裡的範例與測試規格不檢查（`npx skills update` 會改到它們，pre-commit 因此收到這些檔名），點開頭的目錄（如 `.agents/skills/`）與 `node_modules`、`_output` 裡的 YAML 也略過。
- **在哪個環境建置**：規格往上第一個依賴 `deckstyle` 的 `pyproject.toml` 所在的專案，以 `uv run --frozen` 執行：照專案的 `uv.lock` 跑、不改寫它；專案沒有 `uv.lock` 時 hook 不建置，當成環境問題回報（在該目錄跑 `uv lock`）。找不到這樣的專案才用本技能附的引擎（`uv run --isolated`，不在技能目錄留下環境或鎖定檔）。
- **會執行專案的程式**：規格宣告了 `facts: 模組:函式` 時，建置會匯入並呼叫那個函式（見 [declarations.md](declarations.md)），它做什麼 hook 不管；只在信任的專案接上這個 hook。
- **收尾（`--stop`）不重跑沒變的規格**：依賴指紋（規格文字、引擎程式碼與 `design.yml`、專案的 `pyproject.toml` 與 `uv.lock`、往上的品牌與分層設定、規格以 `image:` 引用的圖片）和上次通過時相同就略過；宣告 `facts` 的規格每次都重建，供值函式讀哪些資料 hook 看不到。

宿主現況（2026-12-09 核對）：

- **Grok Build**：專案 hook 是 `.grok/hooks/*.json`，事件是 `PostToolUse` 與 `Stop`，指令用 `--adapter claude`（grok 2.0.21，2026-12-15）。`CLAUDE_PROJECT_DIR` 由 Grok 帶入。`.cursor/hooks.json` 的 `afterFileEdit` 與 `stop` 在 `cursor_hook_entries` 關閉時不執行。
- **Gemini CLI**：免費與 Google AI Pro／Ultra 使用者自 2026-06-18 起改由 Antigravity CLI 提供服務，Gemini Code Assist Standard／Enterprise 授權與付費 API key 不受影響（[公告](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)）。[Antigravity 的 hooks](https://antigravity.google/docs/hooks/) 用另外的設定檔（如 `.agents/hooks.json`）與事件名稱，接線見本頁的 Antigravity CLI 段落。

本頁 Grok Build、Gemini CLI 用到的事件名稱、設定檔位置與專案根環境變數同日核對過；Claude Code 的部分這次沒有重新核對。

## 自動接上

安裝前先告訴使用者會寫入哪四份設定檔（`.claude/settings.json`、`.grok/hooks/build-tech-deck.json`、`.gemini/settings.json`、`.pre-commit-config.yaml`），以及 hook 建置時會執行專案的 `facts` 函式（見上），取得同意才跑。指令本身非互動，在專案根執行。已有同一條 command 的檔案不改，只印有寫入的路徑；四份都已接上時沒有輸出，結束碼 0。

```bash
uv run .agents/skills/build-tech-deck/scripts/hook.py --install
```

專案裡沒有這份技能、這次跑的是家目錄那份時，寫入的路徑改指家目錄的 `.agents/skills/build-tech-deck`：三個 AI 工具的指令寫 `$HOME`，pre-commit 的寫法見〈方式一〉。舊版寫出的 pre-commit `"$HOME"` entry 跑不起來，重跑 `--install` 會換掉。某一份設定讀不了時結束碼 2，四份都不寫。下面是寫入的內容。

## 目錄

- 自動接上
- Git / CI（pre-commit 與命令列）
- Claude Code（`PostToolUse` 與 `Stop`）
- Grok Build（`afterFileEdit` 與 `stop`）
- Gemini CLI（`AfterTool` 與 `AfterAgent`）
- Antigravity CLI（`PostToolUse` 與 `Stop`）

## 方式一：Git / CI（與 AI 工具無關）

在 `.pre-commit-config.yaml` 加入：

```yaml
repos:
  - repo: local
    hooks:
      - id: deckstyle
        name: 簡報規格建置與版面檢查
        entry: uv run --quiet .agents/skills/build-tech-deck/scripts/hook.py --adapter plain --files
        language: system
        types: [yaml]
```

pre-commit 把這次涉及的 YAML 檔名接在 `--files` 後面，一次可能好幾份；hook 依內容挑出規格（檔名不必叫 `deck.yml`），逐份檢查後一起回報。結束碼：0 通過，1 有規格沒過（訊息點名是哪一份），2 執行環境有問題（找不到 uv、專案沒有 `uv.lock`、逾時）。CI 或命令列直接跑同一行：`uv run .agents/skills/build-tech-deck/scripts/hook.py --adapter plain --files <規格…>`。

全域安裝（技能只在家目錄）時，pre-commit 不經過 shell、不展開 `$HOME`，`entry` 改由 Python 展開家目錄（`--install` 寫的就是這行）：

```yaml
        entry: 'uv run --quiet --no-project --python ">=3.11" python -c "import os, runpy; runpy.run_path(os.path.expanduser(''~/.agents/skills/build-tech-deck/scripts/hook.py''), run_name=''__main__'')" --adapter plain --files'
```

要擋「版控裡交付的 .pptx 不是現在建得出來的那一份」，在專案自己的測試對每份交付檔跑 `deckstyle build <規格> -o <交付檔> --check`（或 `deckstyle.verify.stale_reason`）：交付檔在哪裡只有專案知道，hook 不猜。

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

## 方式三：Grok Build

宿主路徑、adapter 與事件名在倉庫根目錄 `host-hooks.json`（技能目錄裡的 `scripts/host-hooks.json` 是同一份，測試會核對）。這支技能要掛的事件在 `host-hook.json`。`--install` 依這兩份寫入。Grok 的檔案是 `.grok/hooks/build-tech-deck.json`，格式與 Claude Code 相同，`--adapter claude`。Grok 每次連線都帶 `CLAUDE_PROJECT_DIR`。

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

## 方式五：Antigravity CLI（`.agents/hooks.json`）

指令的工作目錄是 `hooks.json` 所在的 `.agents/`，路徑從那裡起算；全域設定 `~/.gemini/config/hooks.json` 改寫 `"$HOME"/.agents/skills/build-tech-deck/scripts/hook.py`。最上層鍵是 hook 的名稱，多個技能可併在同一個檔案。`timeout` 以秒計、預設 30。hook 跑不起來（找不到指令、逾時、非零結束碼）時 Antigravity 一律放行。`PostToolUse` 沒有附加脈絡的欄位：檢查沒過時，回饋訊息會取代那次工具結果（開頭註明工具已執行）；通過時不回內容，執行環境問題只寫到 stderr。`Stop` 沒過時以 `decision: continue` 要 agent 續跑；已續跑過一次、使用者取消、出錯或超過上限時不阻擋。一個 hook 要求續跑後，排在它後面的 `Stop` hook 這次不執行；續跑後各檢查只寫到 stderr、不再阻擋。`hook.py --install` 不寫 `.agents/hooks.json`，這份要自己加。格式依 [Antigravity hooks](https://antigravity.google/docs/hooks/) 與 CLI 1.5.25 內附文件，並以 `agy -p`（1.5.27）實跑核對（2026-12-09）。

```json
{
  "build-tech-deck": {
    "PostToolUse": [
      {
        "matcher": "write_file|edit_file",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet skills/build-tech-deck/scripts/hook.py --adapter antigravity",
            "timeout": 300
          }
        ]
      }
    ],
    "Stop": [
      {
        "type": "command",
        "command": "uv run --quiet skills/build-tech-deck/scripts/hook.py --adapter antigravity --stop",
        "timeout": 600
      }
    ]
  }
}
```
