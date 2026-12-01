# 守門接法：Claude Code hook

`scripts/hook.py` 讓簡報規格一改就自動建置與檢查，問題直接回到 agent 手上，不必等提交或 pre-push 才發現。規格的判定看內容（最上層有 `slides:` 的 YAML），不看路徑，所以設定裡不寫死任何簡報目錄。

## 兩個事件

| 事件 | 做什麼 | 結束碼 |
| --- | --- | --- |
| `PostToolUse`（`Edit`／`Write`） | 只檢查剛改的那份規格：在規格所屬的 Python 專案環境（往上找第一個依賴 deckstyle 的 `pyproject.toml`）跑 `deckstyle build` 到暫存檔，含規格驗證、版面溢出、零折行與白話命名檢查；`facts` 指的供值模組在專案環境才匯入得到 | 通過 `0`，以 `additionalContext` 寫出頁數；沒過 `2`，問題寫到 stderr 交給 agent |
| `Stop`（加 `--stop`） | 依 `git status` 找工作樹裡還沒提交、內容是簡報規格的檔，逐份建置檢查；同一份內容檢查通過過就不重跑。sed、腳本或其他工具改的規格也攔得到 | 都過 `0`；有沒過的 `2`，agent 繼續修 |

執行環境問題（找不到 uv、逾時、讀不到 hook 的 JSON）印 `{"systemMessage": …}` 提醒使用者、結束碼 `0`，不擋工作。`--timeout`（預設 240 秒）是每份規格建置的上限，要小於 hook 設定的 `timeout`。

## 設定：`.claude/settings.json`

把設定提交進消費端 repo，任何機器與雲端 session 開啟都生效；技能以 skills CLI 裝在 `.agents/skills/` 時：

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          {
            "type": "command",
            "if": "Edit(**/*.yml)",
            "command": "uv run \"$CLAUDE_PROJECT_DIR\"/.agents/skills/build-tech-deck/scripts/hook.py",
            "timeout": 300,
            "statusMessage": "簡報：建置並檢查版面"
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run \"$CLAUDE_PROJECT_DIR\"/.agents/skills/build-tech-deck/scripts/hook.py --stop",
            "timeout": 600,
            "statusMessage": "簡報：收尾前檢查改過的規格"
          }
        ]
      }
    ]
  }
}
```

- `if` 用權限規則語法只在改到 `.yml` 時才啟動 hook（`Edit` 規則涵蓋所有內建的檔案編輯工具）；它是盡力而為的前置過濾，腳本自己仍依內容判定，漏過的由 `Stop` 補上。
- 同一個 hook 只接一處：改用共用設定後，刪掉個人設定（`settings.local.json`）裡相同的項目，避免跑兩次。
- `PostToolUse` 結束碼 `2` 時 Claude Code 把 stderr 交給 agent（工具已執行）；`Stop` 結束碼 `2` 讓 agent 繼續處理，預設最多連續 8 次（[hooks 文件](https://code.claude.com/docs/en/hooks)，2026-12-01 核對）。

## 驗證接上了

故意把一頁標題改得很長，存檔時 agent 應收到「折行」的回饋；改回來後 `Stop` 通過。`scripts/test.sh` 以範本簡報驗同樣三種情況（通過、違規、不是簡報規格）與 `Stop` 的 git 篩選。


## 守門接法：交付簡報過期（pre-commit／pre-push）

上面的 hook 只建到暫存檔，不保證版控裡交付的 `.pptx` 跟著更新：引擎、品牌或資料改了，舊檔仍原樣留著。引擎的輸出可重現，用 `build --check` 重建到暫存檔比對，過期或不存在以 `1` 結束、不寫任何檔：

```bash
uv run deckstyle build deck/ -o report/deck.pptx --check
```

接在消費端的 `repo: local` hook 或簡報測試裡。規格由程式組出、不是 `deck.yml` 時，測試建到暫存檔後呼叫同一套比對：

```python
from deckstyle.verify import stale_reason

assert stale_reason(built, delivered) is None
```

比對依版面量測用的字型與鎖定依賴；守門要在建置交付檔的同一套環境跑。
