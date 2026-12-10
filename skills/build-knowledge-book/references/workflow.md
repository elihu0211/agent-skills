# 成書六階段工作流與跨技能協作

## 目錄

- [百位 `order` 編碼規則](#百位-order-編碼規則)
- [成書六階段執行清單](#成書六階段執行清單)
- [跨技能協作與守門分工](#跨技能協作與守門分工)

## 百位 `order` 編碼規則

| 範圍 | 對象 | 檔名規範 | 說明 |
| :--- | :--- | :--- | :--- |
| `1–99` | 總論筆記（掛在主題 MOC 下） | `<主題> <概念名>` | 技術地圖、全域系統架構與範式演進 |
| `100, 200, ...` | 章節入口 MOC 或單篇成章 | `<主題> <章名>總覽`（術語可寫 `<主題> 術語`） | 依資料流或依賴序號排列 |
| `N01..N99` | 第 `N` 章內各節筆記 | 語意短名（必要時加主題前綴） | 同章不重號；`topics[0]` 指向對應 `N00` 章入口 |

在章中間插入新筆記時，順延同章後續筆記的 `order` 並同步更新章入口的 `## 筆記索引` 表格，再跑 `scaffold_book.py check-orders` 與倉庫的導覽產生器（例如 `book_nav.py`）。

## 成書六階段執行清單

1. **建立隔離工作樹**：不在預設主幹直接編輯多篇筆記；依目標知識庫慣例在獨立 worktree 進行。
2. **模板與章節起稿**：以 `scaffold_book.py init-templates` 與 `scaffold-book` 產出統一底座，鎖定每個概念的唯一權威出處。
3. **流程架構圖為主展開**：依照每篇知識形狀選擇 `flowchart LR`（分層架構）、`flowchart TD`（決策分流）、`sequenceDiagram`（互動時序）、`stateDiagram-v2`（生命週期）或 `erDiagram`（實體模型），全面採用 Mermaid 12 `look: neo` 與透明語意邊框。
4. **組裝動態儀表板與全景畫布**：主入口與章入口掛好 Bases 視圖；以程式化 JSON 序列化生成 `<主題> 全景架構.canvas`，嚴守 `file` 上方 `40 px`、`group` 上方 `56 px` 與 `220+ px` 帶標籤走廊。
5. **執行離線全套守門**：依序通過 `check-orders`、`lint_notes.py --all`（修正所有 CJK 粗體 `**` 破版、表格未跳脫管線與圖後缺結論句）、倉庫導覽檢查、知識庫圖譜稽核（`--strict`）、Mermaid lint（含 `mmdc` 渲染）與 Canvas 幾何守門。
6. **實機抽檢與交付**：推送合併並同步主工作樹後，以 Obsidian CLI 開啟主入口確認 Bases 分組與公式零錯誤，並對全景畫布執行 `zoomToFit()` 截圖目視檢查（若桌面版開啟自動重新格式化 `.canvas` 縮排，記得先還原保持乾淨工作樹）。

## 跨技能協作與守門分工

| 階段 | 負責技能 | 輸出／驗證結果 |
| :--- | :--- | :--- |
| 規範與版面／序號守門 | `build-knowledge-book` | 7 套模板、`order` 與索引、CJK 粗體與符號無破版、`lint_notes.py`／`hook.py` 通過 |
| 語法、Bases 與 `.canvas` 編寫 | `obsidian-markdown`、`obsidian-bases`、`json-canvas` | 合法 wikilink、callout、Bases YAML 與 JSON Canvas 1.0 |
| 圖表與畫布幾何守門 | `draw-mermaid-diagrams`、`guard-obsidian-canvas` | 深淺主題自適應、無保留字衝突、零浮動標題與標籤壓疊 |
| 全庫圖譜與屬性稽核 | `audit-obsidian-vault` | 零斷鏈、零孤兒、受控詞彙與結尾骨架 0 警告 |
| 實機驗收與分支交付 | `obsidian-cli`、`open-pull-request`／`clean-merged-branches` | DOM／截圖實機無錯、PR 合併且工作樹乾淨 |
