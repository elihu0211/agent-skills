---
name: build-knowledge-book
description: "建立完整的知識筆記模板體系並將知識庫主題建造成結構一致的成書專論：提供七套 Diátaxis 標準模板（moc、chapter-moc、concept、guide、reference、glossary、postmortem）、\
  百位 order 章序腳手架與流程架構圖優先展開規範，串接多視圖 Obsidian Bases 儀表板、零重疊全景畫布與筆記排版／分層／零異常符號守門。\
  用於在知識庫初始化標準筆記模板、開一本像書籍一樣的多章專論、把散落筆記升級為有章節總覽與術語表的完整專書、檢查 order 與章入口索引，或排查修正中文粗體星號破版（`**` 露出）、表格未跳脫管線與標題跳階時。"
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
- 排版（中文粗體 `**`、表格 `\|`）、分層（標題階層）、圖文配對與跨宿主 Hook 規範：[references/style-and-lint.md](references/style-and-lint.md)。
- 成書六階段工作流、百位 `order` 規則與跨技能守門分工：[references/workflow.md](references/workflow.md)。

## 步驟

1. **初始化標準模板（若尚未具備）**：執行 `uv run <技能目錄>/scripts/scaffold_book.py init-templates <目標/_templates>`，複製 7 套標準模板（預設不覆蓋既有檔案）。完成：`_templates/` 齊備 7 份模板。
2. **規劃章節依賴流並建置主題骨架**：依資料流或學習依賴排出 1–99 總論、`N00` 章節入口、`N01..N99` 各節與最後一章術語；執行 `scaffold-book <主題目錄> --chapters "章一,章二,..." --with-glossary`。完成：主入口、章總覽與術語骨架就緒。
3. **以流程架構圖為主展開每篇正文**：依 [references/templates.md](references/templates.md) 選用對應模板，連線／流程優先用 Mermaid（`look: neo` ＋ 透明語意邊框）且圖後緊接一句結論；成組屬性（3 欄以上）用表；只寫現況與取捨，不寫工作日誌流水帳。完成：每章節內容與圖表完整。
4. **組裝現代多視圖 Bases 與全景互動畫布**：主入口加入 `formulas.chapter` 三視圖 Bases（依章節分組、全書閱讀順序、章節入口卡片）；章入口保留 `## 筆記索引` 並附 `list(topics).contains(this.file.asLink())` Bases；若主題超過 8 篇筆記，另建 `<主題> 全景架構.canvas`（預留 `file` 上方 `40 px`、`group` 上方 `56 px`）。完成：主入口與全景畫布完成。
5. **檢查序號、排版與全套離線守門**：執行 `uv run <技能目錄>/scripts/scaffold_book.py check-orders <主題目錄>` 與 `uv run <技能目錄>/scripts/lint_notes.py <主題目錄> --all`（亦可經 `scaffold_book.py check-notes` 或 `hook.py` 觸發），並跑齊倉庫導覽、知識庫圖譜、Mermaid 與 Canvas 守門。完成：零斷鏈、零重號、零 `**` 破版或表格錯位、零幾何壓疊。
6. **實機目視驗收**：在 Obsidian 開啟主入口驗證 Bases 分組與公式無報錯，並在全景畫布執行 `zoomToFit()` 截圖目視確認標籤清晰無壓疊。

## 七套筆記模板一覽

| 模板（`assets/templates/`） | `type` | 適用時機 | 必備視覺與結構 |
| :--- | :--- | :--- | :--- |
| `moc.md` | `moc` | 主題總入口（`<主題>.md`） | 閱讀路徑 Callout、`## 目錄`、四平面 `flowchart LR`、章節地圖、三視圖 Bases |
| `chapter-moc.md` | `moc` | 章節入口（`<主題> <章>總覽.md`） | 輸入／輸出／不變量 Callout、章架構圖、`## 筆記索引`、`## 本章筆記（Bases）` |
| `concept.md` | `concept` | 概念、系統架構、方案取捨 | 不變量 Callout、流程／ER／狀態圖＋結論句、選項比較表 |
| `guide.md` | `guide` | 操作步驟、部署藍圖、故障排查 | 前置提示 Callout、操作決策流、指令代碼區塊、DITA＋KCS 四欄避坑表 |
| `reference.md` | `reference` | 參數規格、元件清單、協作地圖 | 跨元件關聯圖、中性對照表（不夾議論） |
| `glossary.md` | `reference` | 全書最後一章術語表（`<主題> 術語.md`） | 跨階段術語關聯圖、固定中文譯名表、分章定義速查表 |
| `postmortem.md` | `postmortem` | 事故／異常檢討與防呆對策 | 事件 `sequenceDiagram`、影響與根因表、預防／偵測對策表 |

## 腳本子命令

| 子命令 | 作用 | 常用參數 |
| :--- | :--- | :--- |
| `init-templates <dir>` | 複製 7 套模板到目標 `_templates/` | `--force` 覆寫既有檔案 |
| `scaffold-book <topic_dir>` | 產生主 MOC、各章總覽與選配術語章 | `--chapters "A,B"`、`--layer 專論`、`--with-glossary`、`--dry-run` |
| `check-orders <topic_dir>` | 檢查 `order` 整數性、100 倍數章入口、重號與章索引 | `--json`（共用輸出合約）、`--limit N` |
| `check-notes <paths...>` | 呼叫 `lint_notes.py` 檢查 `**` 定界符、表格管線與階層 | `--check-architecture`、`--check-content`、`--check-commands`、`--all`、`--json` |
| `check-templates <dir>` | 比對庫內 `_templates/` 與內建模板，缺少或不同即漂移；模板只由技能同步 | `--json` |
| `lint_notes.py <paths...>` | 獨立執行排版／分層／架構／內容／指令區塊守門 | `--all`、`--include-templates`、`--json` |
| `hook.py` | 跨宿主 `PostToolUse`／`Stop` 排版與結構守門 | `--adapter`、`--stop`、`--check-architecture`、`--check-commands` |

## 排版、分層、架構與內容守則

- **排版零異常符號（CommonMark CJK 規則）**：全形括號或標點移出粗體外，例如 `**子塊**（child chunk）小`（不可寫成 `**子塊（child chunk）**小` 否則 `**` 直接露出）；表格內 Wikilink 必寫 `[[目標\|別名]]`；表格前留空行；正文不放裸 `<br/>`；連續 `*` 遮罩碼用反引號包住。
- **分層嚴格遞進**：每篇僅保留單一 H1，H2 → H3 不可跳階且標題內不重複加 `**`；章入口（`N00`）管範圍與索引，章內節（`N01+`）寫單一概念。
- **圖表與結論成對出現**：每張 Mermaid 圖（`look: neo` ＋ 透明語意 `subgraph` 邊框）緊接一句文字重述結論；主入口 Bases 必含 `'file.ext == "md"'`。
- **清單用簡單表格，指令用代碼區塊**：清單不放指令；指令放同類一個、一行一條的代碼區塊，bash／sh／zsh 區塊不放 `#` 註解（`--check-commands` 的 `shell-block-comment`，只查 frontmatter 沒宣告 `platforms` 或含 macOS 的筆記，開頭是 shebang 或定義函式的區塊視為腳本不查）。
- **模板只由技能同步**：消費端的 `_templates/` 不手改，改內建模板後用 `init-templates --force` 同步，`check-templates` 擋下漂移。
- **只寫現況與原因，不寫流水帳**：不在正文寫「本日修正了什麼或修了幾個問題」；變更歷程留給 `git log`，會隨時間變動的基準與版本標註「查證於 YYYY-MM」。
- **首尾骨架嚴格對齊**：H1 必與檔名相同；首段第一個連結回連 `topics[0]`；結尾固定順序為 `查證補記（可選） → 待確認事項（必有） → 參考來源（可選）`。
- **驗證本技能的腳本**：修改腳本或模板後執行 `bash scripts/test.sh`。
