---
name: build-knowledge-book
description: "建立完整的知識筆記模板體系並將知識庫主題建造成結構一致的成書專論：提供七套 Diátaxis 標準模板（moc、chapter-moc、concept、guide、reference、glossary、postmortem）、\
  百位 order 章序腳手架與流程架構圖優先展開規範，串接多視圖 Obsidian Bases 儀表板、零重疊全景畫布與自動化守門驗收。\
  用於在知識庫初始化標準筆記模板、開一本像書籍一樣的多章專論、把散落筆記升級為有章節總覽與術語表的完整專書，或檢查主題內的 order 編碼與章入口索引時。"
license: MIT
compatibility: 需要 python3（>=3.11，僅標準函式庫，亦可用 uv run 執行）；成書完成後可搭配知識庫稽核、Mermaid 與 Canvas 守門腳本驗收。
metadata:
  author: elihu0211
---

# 知識筆記模板與成書工作流

將零散筆記整理成具備章節脈絡、流程架構圖為主展開、標準化首尾骨架與多視圖 Bases 動態索引的成書型知識專論，並提供開箱即用的 7 套模板（`assets/templates/`）與零外部相依腳手架 `scripts/scaffold_book.py`。

## 先讀

- 消費端知識庫的 `AGENTS.md`：該庫的目錄分層、Frontmatter 受控詞彙與稽核設定優先於本技能。
- 七套模板規格、強制骨架、Diátaxis 比重與 Bases 多視圖範本：[references/templates.md](references/templates.md)。
- 成書六階段工作流、百位 `order` 規則與跨技能守門分工：[references/workflow.md](references/workflow.md)。

## 步驟

1. **初始化標準模板（若尚未具備）**：執行 `uv run <技能目錄>/scripts/scaffold_book.py init-templates <目標/_templates>`，複製 7 套標準模板（預設不覆蓋既有檔案）。完成：`_templates/` 齊備 7 份模板。
2. **規劃章節依賴流並建置主題骨架**：依資料流或學習依賴排出 1–99 總論、`N00` 章節入口、`N01..N99` 各節與最後一章術語；執行 `scaffold-book <主題目錄> --chapters "章一,章二,..." --with-glossary`。完成：主入口、章總覽與術語骨架就緒。
3. **以流程架構圖為主展開每篇正文**：依 [references/templates.md](references/templates.md) 選用對應模板，連線／流程優先用 Mermaid（`look: neo` ＋ 透明語意邊框）且圖後緊接一句結論；成組屬性（3 欄以上）用表；只寫現況與取捨，不寫工作日誌流水帳。完成：每章節內容與圖表完整。
4. **組裝現代多視圖 Bases 與全景互動畫布**：主入口加入 `formulas.chapter` 三視圖 Bases（依章節分組、全書閱讀順序、章節入口卡片）；章入口保留 `## 筆記索引` 並附 `list(topics).contains(this.file.asLink())` Bases；若主題超過 8 篇筆記，另建 `<主題> 全景架構.canvas`（預留 `file` 上方 `40 px`、`group` 上方 `56 px`）。完成：主入口與全景畫布完成。
5. **檢查序號並跑齊離線守門**：執行 `uv run <技能目錄>/scripts/scaffold_book.py check-orders <主題目錄>`（以及倉庫的導覽產生器、知識庫稽核、Mermaid lint 與 Canvas 幾何守門），確認全數結束碼 `0`。完成：零斷鏈、零重號、零幾何壓疊。
6. **實機目視驗收**：在 Obsidian 開啟主入口驗證 Bases 分組與公式無報錯，並在全景畫布執行 `zoomToFit()` 截圖目視確認標籤清晰無壓疊。

## 七套筆記模板一覽

| 模板（`assets/templates/`） | `type` | 適用時機 | 必備視覺與結構 |
| :--- | :--- | :--- | :--- |
| `moc.md` | `moc` | 主題總入口（`<主題>.md`） | 閱讀路徑 Callout、`## 目錄`、四平面 `flowchart LR`、章節地圖、三視圖 Bases |
| `chapter-moc.md` | `moc` | 章節入口（`<主題> <章>總覽.md`） | 輸入／輸出／不變量 Callout、章架構圖、`## 筆記索引`、`## 本章筆記（Bases）` |
| `concept.md` | `concept` | 概念、系統架構、方案取捨 | 不變量 Callout、流程／ER／狀態圖＋結論句、選項比較表 |
| `guide.md` | `guide` | 操作步驟、部署藍圖、故障排查 | 前置提示 Callout、操作決策流、指令驗證表、DITA＋KCS 四欄避坑表 |
| `reference.md` | `reference` | 參數規格、元件清單、協作地圖 | 跨元件關聯圖、中性對照表（不夾議論） |
| `glossary.md` | `reference` | 全書最後一章術語表（`<主題> 術語.md`） | 跨階段術語關聯圖、固定中文譯名表、分章定義速查表 |
| `postmortem.md` | `postmortem` | 事故／異常檢討與防呆對策 | 事件 `sequenceDiagram`、影響與根因表、預防／偵測對策表 |

## 腳本子命令

| 子命令 | 作用 | 常用參數 |
| :--- | :--- | :--- |
| `init-templates <dir>` | 複製 7 套模板到目標 `_templates/` | `--force` 覆寫既有檔案 |
| `scaffold-book <topic_dir>` | 產生主 MOC、各章總覽與選配術語章 | `--chapters "A,B"`、`--layer 專論`、`--with-glossary`、`--dry-run` |
| `check-orders <topic_dir>` | 檢查 `order` 整數性、100 倍數章入口、重號與章索引 | `--json`（共用輸出合約）、`--limit N` |

## 規則

- **只寫現況與原因，不寫流水帳**：不在正文寫「幾月幾日移除了什麼或修了幾個問題」；變更歷程留給 `git log`，會隨時間變動的基準與版本標註「查證於 YYYY-MM」。
- **圖表與結論成對出現**：每張 Mermaid 圖緊接一句文字重述結論；圖不寫死填色或字色，跨 `subgraph` 連線只連 `subgraph` ID 本身。
- **首尾骨架嚴格對齊**：H1 必與檔名相同；首段第一個連結回連 `topics[0]`；結尾固定順序為 `查證補記（可選） → 待確認事項（必有） → 參考來源（可選）`。
- **驗證本技能的腳本**：修改腳本或模板後執行 `bash scripts/test.sh`。
