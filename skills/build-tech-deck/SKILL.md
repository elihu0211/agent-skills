---
name: build-tech-deck
description: >-
  以 deckstyle 引擎（python-pptx）把宣告式 YAML 規格（deck.yml）建成高密度技術簡報（PPTX）：紙感底色、細框小圓角、不畫裝飾分隔線、flow／arch-graph 連線標籤透明、不留白底、藍靛綠琥珀玫紅語義色票（與 Quarto 文件的 TikZ 圖同一套對齊，品牌讀 _brand.yml）、真正的 PPTX 範本與具名版面、圖表、大數字與實際畫面截圖區塊、單行不折行與白話命名，附可執行的範本、規格驗證與零折行 lint。
  用於製作、重排或美化技術提案、專題報告、工程架構與客戶說明投影片，把實際畫面截圖放進簡報，更換品牌色或作者；修正既有簡報的換行雜亂、lint.py 回報某一頁的孤字或折行、配色不一致與內容口語不聚焦；把投影片與講稿裡客戶看不懂的路徑、設定鍵、程式識別字與倉庫名稱改成白話；或 deckstyle build 回報某頁某區塊（如 arch-graph、表格、截圖）規格錯誤、欄位寫錯時。
license: MIT
compatibility: 需要 uv（python-pptx、pillow、lxml、pyyaml、fonttools、pikepdf 由 uv 依 pyproject 安裝）；檢視與匯出的機器要裝品牌字型；`--pdf` 與 `preview` 支援 macOS／Windows 桌面版 PowerPoint，或任一平台的 LibreOffice（`soffice`，預覽另需 poppler）。
metadata:
  author: elihu0211
---

# 技術簡報排版（Tech Deck）

投影片是資訊密度的載體：紙感底色、細框、留白分區，顏色只表示語義；不用陰影、漸層與裝飾線，文案不寫口號（[style.md](references/style.md)〈去除生成感〉）。內容寫成宣告式規格（YAML），由引擎渲染，可重現、可 diff。

消費端 repo 的 `AGENTS.md` 若已定義簡報目錄、色票或字型，以該 repo 為準。

## 流程

1. **接上引擎**：在要寫簡報的專案以 path 依賴引用本技能附的引擎 [`assets/deck-template/`](assets/deck-template)（專案層安裝時在 `.agents/skills/build-tech-deck/assets/deck-template`）：`pyproject.toml` 的 `[tool.uv.sources]` 寫 `deckstyle = { path = "<到該目錄的相對路徑>", editable = true }`，`uv sync`；技能更新，引擎跟著更新。不另複製引擎（副本停在複製當時的版本），只有要改版面參數 `deckstyle/design.yml` 才需要自己的一份。再把範本附的 `_brand.yml`（品牌）與 `_quarto.yml`（作者）複製到專案根（含 `.git` 的目錄）改成自己的。四份宣告各管什麼、品牌的色票名稱約定見 [references/declarations.md](references/declarations.md)。
2. **檢查環境**（換一台機器第一次建置前）：`uv run deckstyle doctor`（從目前目錄往上找品牌，同建置）逐一確認品牌（`_brand.yml`）用到的字型都已安裝，並回報這台會用哪個程式匯出 PDF（PowerPoint 優先，其次 LibreOffice）。缺字型時結束碼 1 並列出要裝什麼：先裝好再建置，PPTX 不內嵌字型，沒裝的字型會被換掉、字寬一變版面就走樣。
3. **建簡報**：`uv run deckstyle new deck/` 複製範例（`deck.yml` 與 `screens/`），只改 `deck.yml`：封面欄位加每頁一筆 `{ref, title, blocks, notes}`，範例涵蓋全部區塊與分隔頁、結語頁，替換內容、刪掉不用的頁。要改顏色與字型改 `_brand.yml`，要改作者改 `_quarto.yml`，不在 `deck.yml` 重複寫。
4. **建置**：`uv run deckstyle build deck/`（`--pdf` 另匯出向量 PDF：有 PowerPoint 用它，沒有才用 LibreOffice）。建置先驗證整份規格，欄位寫錯會指出頁碼與區塊，再自動跑零折行與白話命名檢查。
5. **lint**：有違規就改寫該行文字，不是調字級，重跑到通過。檢查既有的 .pptx（不限引擎建的）：`uv run <技能路徑>/scripts/lint.py x.pptx --deny 倉庫名,服務代號`。
6. **目視**：`uv run deckstyle preview deck/`（`--watch` 邊改邊看）轉成逐頁 PNG 與接觸表，逐頁看；PowerPoint 與 LibreOffice 都沒有就自己轉 PDF 或圖片。lint 以字寬估算，字型與應用程式不同會有差異。

規格是單一真值源；不在 PowerPoint 裡手動拖曳。要用程式算的數字寫成 `{名稱}` 佔位，在 `deck.yml` 宣告 `facts: 模組:函式`，引擎建置時呼叫它填值，多一個、少一個都停（見 [references/declarations.md](references/declarations.md)）；不另寫腳本產生或改寫 `deck.yml`。

**接上 hook**（每個 repo 一次）：照 [references/integration.md](references/integration.md) 接上跨宿主 hook（支援 Git/CI、Claude Code、Cursor、Gemini CLI）：改了規格就在專案環境建置並跑版面檢查，收尾前依 git 檢查改過的規格與品牌設定，問題直接回到 agent。

## 設計原則

- **語義色票**：`blue` 系統元件／主流程、`indigo` 認證／安全、`green` 成功／內部、`amber` 外部／公開、`red` 錯誤／警示、`gray` 中性，`dark`／`solid_dark` 墨色強調；與 `build-quarto-docs` 的 `tikz-styles.tex` 同一套對齊，重現同一張架構圖時兩邊的 `kind` 該一致。規格只寫 `kind` 名稱，不寫色碼；色票只在 `_brand.yml`。配色、幾何與版式選擇見 [references/style.md](references/style.md)。
- **單行不折行**：標題、卡片、表格每行都要放得進一行；孤字（折行後末行只剩 ≤4 字，見 `design.yml` 的 `lint.orphan-chars`）一律改寫。各版面的字數上限與區塊欄位見 [references/patterns.md](references/patterns.md)。
- **內容結構**：「**四字粗體標籤**：精煉說明」，或「現象／後果」兩層；剔除口語贅字，只留作業現象、數據與管理後果。一頁一個結論，主標題寫結論句。
- **畫面用實際截圖**：用 `shots` 放示範資料的實際截圖，不手繪、不用生成的假畫面；做不到的狀態在頁面寫明，不補假圖。
- **不標進度**：頁面與講稿只描述完成後的長相，不寫「規劃中」「目標流程」「尚未實作」「待核對」；程式現況與待核對事項寫在維護者看的文件。研究與評估報告的限制與未竟之處是內容，照寫。
- **白話命名**：投影片與講稿備註不顯示倉庫名稱與代碼名稱（服務代號、路徑、設定鍵、資料表與欄位、檔名），改成白話的功能名稱。
- **講稿分流**：鋪陳、背景與口頭引導寫進備註（每頁的 `notes`），投影片只留骨架、數據與圖形；數字標明是實測、示例或估算。
- **版心**：16:9（13.333 × 7.50 in）；內容區上緣 1.70 in、下緣 6.85 in，標題區、內容區與頁尾只靠留白分開（`design.yml` 的 `layout`、`frame` 與 `page`，不在規格裡調）。封面是眉標、大標題、副標與左下署名，不畫線；宣告 `cover-figure` 就改成左文右圖的分割封面。

## 規則

- 標題、章節標籤、頁尾與頁碼是版面的佔位符，不手畫文字方塊；外觀改 `_brand.yml` 或範本的母片，不在規格裡逐頁調。
- `flow`／`arch-graph` 的連線標籤文字框不填底色，避免白底方塊蓋住泳道或圖面（`swimlane` 區塊本身沒有 edge label）。
- 表格明確設定 `col-w` 欄寬比例；儲存格可寫 `[文字, green]`（`green`、`red`、`blue`、`amber`）做語義高亮。
- 圖片、圖表與表格有替代文字（`shots` 的 `alt` 可自訂）；所有文字標語言（`lang`）。
- lint 沒通過、或沒逐頁看過渲染結果，不回報完成。
- 需要新區塊時，依 [references/patterns.md](references/patterns.md) 的擴充守則在引擎加區塊，並同步更新範例與測試。
- 驗證本技能的腳本與範本：`bash scripts/test.sh`。
