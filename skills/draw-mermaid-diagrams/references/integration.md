# 接上圖表檢查

## 編輯與收尾時

接線交給 `dispatch-skill-hooks` 技能：裝進專案後，取得使用者同意再執行它的 `scripts/hook.py --install`，每個宿主的設定檔、事件名與輸出格式都由它處理。本技能要在哪些時機檢查，宣告在 [`../host-hook.json`](../host-hook.json)。要在所有專案都檢查時，把兩個技能裝在家目錄，改用 `--install --user`。

掛鉤沒有觸發時先看接在哪一層：專案的接線只套用在開在該專案的工作階段，從別的 repo 改到這裡的文件不會檢查；使用者層的編輯後檢查只看被編輯的那個檔案、不限專案，收尾檢查只看工作階段所在 repo 的 `git status`。用 shell 重導向寫出的檔案不經過編輯工具，只有收尾時看得到。

`--check-layout` 要另外安裝 `mmdc`，沒有就只略過版面這一項；一份文件的圖合併成一次渲染（4 張圖實測 0.7 秒，逐張是 2 秒，於 2026-12-19 核對）。Obsidian 知識庫（有 `.obsidian/` 的目錄）要另給 `--check-pele <版本>`，`.md` 改由 Pele 排版量測，只需要 Node；沒給時掛鉤不量版面，因為 Mermaid.js 排出的高寬與 Obsidian 差很多。閱讀欄寬預設跟著引擎（Obsidian 700px、`mmdc` 800px）；佈景主題或 CSS snippet 改過 `--file-line-width`、或網站的內文欄不是這個寬度時，加 `--column-px <N>`。這兩個參數因專案而異，自己寫的指令帶了它們，派發器會原樣保留。

## pre-commit 與 CI

```yaml
repos:
  - repo: local
    hooks:
      - id: mermaid-lint
        name: Mermaid 深淺色切換檢查
        entry: uv run --quiet --no-project .agents/skills/draw-mermaid-diagrams/scripts/lint_mermaid.py
        language: system
        files: \.(md|qmd)$
```

## 結束碼

`hook.py --adapter plain --files`：`0` 通過（含略過不存在或非 `.md`／`.qmd` 的路徑）、`1` 有問題、`2` 無法讀取檔案或輸入錯誤。`lint_mermaid.py` 對不存在的路徑回 `2`、對無法以 UTF-8 讀取的檔案回 `1`。
