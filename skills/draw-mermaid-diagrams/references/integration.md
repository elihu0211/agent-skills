# 接上圖表檢查

## 編輯與收尾時

接線交給 `dispatch-skill-hooks` 技能：裝進專案後，取得使用者同意再執行它的 `scripts/hook.py --install`，每個宿主的設定檔、事件名與輸出格式都由它處理。本技能要在哪些時機檢查，宣告在 [`../host-hook.json`](../host-hook.json)。要在所有專案都檢查時，把兩個技能裝在家目錄，改用 `--install --user`。

`--check-layout` 要另外安裝 `mmdc`，沒有就只略過版面這一項。Obsidian 知識庫（有 `.obsidian/` 的目錄）要另給 `--check-pele <版本>`，`.md` 改由 Pele 排版量測，只需要 Node；沒給時掛鉤不量版面，因為 Mermaid.js 排出的高寬與 Obsidian 差很多。閱讀欄寬預設跟著引擎（Obsidian 700px、`mmdc` 800px）；佈景主題或 CSS snippet 改過 `--file-line-width`、或網站的內文欄不是這個寬度時，加 `--column-px <N>`。這兩個參數因專案而異，寫進 `.agents/dispatch-hooks.json` 的 `args`：`{"args": {"draw-mermaid-diagrams": ["--check-pele", "1.13.0"]}}`。

## pre-commit 與 CI

提交時與 CI 用派發器的 `--check`；只裝本技能時直接呼叫 `uv run <技能目錄>/scripts/lint_mermaid.py <檔案>`。

## 結束碼

`hook.py --adapter plain --files`：`0` 通過（含略過不存在或非 `.md`／`.qmd` 的路徑）、`1` 有問題、`2` 無法讀取檔案或輸入錯誤。`lint_mermaid.py` 對不存在的路徑回 `2`、對無法以 UTF-8 讀取的檔案回 `1`。
