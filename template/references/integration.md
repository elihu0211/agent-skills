# 接上自動檢查

接線交給 `dispatch-skill-hooks` 技能：裝進專案後，取得使用者同意再執行它的 `scripts/hook.py --install`，每個宿主的設定檔、事件名與輸出格式都由它處理。檢查時機與秒數只宣告在 [`../host-hook.json`](../host-hook.json)，執行邏輯從 [`../scripts/hook.py`](../scripts/hook.py) 改起（須連同 `_hook_runtime.py` 與 `_hook_runtime.toml` 放在同一目錄）。

這裡只寫本技能特有的事：什麼情況擋下、什麼情況放行、專案怎麼設例外、`--files` 模式的結束碼。派發器的 `--check` 做不到時，才附 pre-commit 或 CI 的片段。
