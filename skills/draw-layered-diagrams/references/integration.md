# 守門接法：Claude Code hook

`scripts/hook.py` 讓分層圖規格一改就重畫旁邊的 PNG，版面守門沒過就把問題回給 agent：圖與規格永遠同步，不必另記得重跑。規格的判定看內容（最上層有 `bands:` 的 YAML，與 `draw.py` 掃目錄的判定相同），不看路徑，所以設定裡不寫死任何圖檔目錄。

## 兩個事件

| 事件 | 做什麼 | 結束碼 |
| --- | --- | --- |
| `PostToolUse`（`Edit`／`Write`） | 剛改的是分層圖規格就執行 `draw.py <規格>`：驗規格、文字寬度與版面，通過才輸出兩倍解析度 PNG | 通過 `0`，以 `additionalContext` 寫出 PNG 路徑與尺寸，方便接著目視；沒過 `2`，問題（規則、位置、訊息）寫到 stderr 交給 agent，舊 PNG 不動 |
| `Stop`（加 `--stop`） | 依 `git status` 找工作樹裡還沒提交的分層圖規格，以 `draw.py --check --verify-png` 驗版面與 PNG 是否由目前的規格、品牌與引擎畫出（不需要瀏覽器）；sed、腳本或其他工具改的規格也攔得到。改到品牌檔（`_brand.yml`）時驗整個專案的規格，因為每張圖的顏色與字型都從它來 | 都過 `0`；有沒過或 PNG 過期 `2`，agent 繼續修 |

執行環境問題（找不到 uv 或瀏覽器、逾時、讀不到 hook 的 JSON）印 `{"systemMessage": …}` 提醒使用者、結束碼 `0`，不擋工作。`--timeout`（預設 240 秒）要小於 hook 設定的 `timeout`。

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
            "command": "uv run \"$CLAUDE_PROJECT_DIR\"/.agents/skills/draw-layered-diagrams/scripts/hook.py",
            "timeout": 300,
            "statusMessage": "分層圖：重畫並檢查版面"
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run \"$CLAUDE_PROJECT_DIR\"/.agents/skills/draw-layered-diagrams/scripts/hook.py --stop",
            "timeout": 300,
            "statusMessage": "分層圖：收尾前檢查改過的規格"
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
- pre-push 與 CI 仍掛 `draw.py --check --verify-png <目錄>`（見 [spec.md](spec.md)〈一次處理多份規格〉）：hook 是編輯當下的回饋，提交前的守門照舊。

## 驗證接上了

把某個方塊的文字改到放不下，存檔時 agent 應收到 `overflow` 的回饋、PNG 不變；改回來後 PNG 重畫、`Stop` 通過。`scripts/test.sh` 第 9 段以範例規格與假的瀏覽器驗同樣的情況，第 10 段驗改品牌後 `Stop` 擋下過期的 PNG。
