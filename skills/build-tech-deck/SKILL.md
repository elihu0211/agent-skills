---
name: build-tech-deck
description: "以 deckstyle 引擎把宣告式 YAML 規格（deck.yml）建成 16:9 簡報（PPTX，可另匯出 PDF）：\
  依金字塔原理先寫行動標題的故事線，每頁以一張圖、表或圖解為主，讀 _brand.yml 色票與字型，畫圖表、瀑布圖、2×2 矩陣、系統架構圖、泳道、流程圖並放截圖，\
  建置時檢查規格、折行與白話命名。用於任何主題的簡報、投影片或 PPTX（提案、報告、課程、演講、客戶說明）：\
  製作、改寫、重排或審查，改成答案先行與一頁一圖，標題與副標寫成論點、不寫問句與自問自答，刪掉分隔頁、目錄、「謝謝」結語與只有條列的空洞頁，去掉 AI 生成的套路與自己畫的圖表，放入操作畫面截圖，換簡報品牌色或作者與封面署名；\
  修正換行雜亂、字詞被腰斬、lint.py 回報孤字、流程圖標籤白底遮擋或內容口語不聚焦；把路徑、識別字與倉庫名稱改成白話；\
  排查 deckstyle build 回報某頁區塊（如 arch-graph、swimlane）的規格錯誤；或在專案根 README 寫入簡報與專論產生說明時。"
license: MIT
compatibility: 需要 uv（python-pptx、pillow、lxml、pyyaml、fonttools、pikepdf 由 uv 依 pyproject 安裝）；檢視與匯出的機器要裝品牌字型；`--pdf` 與 `preview` 支援 macOS／Windows 桌面版 PowerPoint，或任一平台的 LibreOffice（`soffice`）；`preview` 另需 poppler（`pdftoppm`）。
metadata:
  author: elihu0211
---

# 簡報排版

簡報是一座論證的金字塔：封面先給答案，每頁的行動標題串起來就是完整的故事線，一頁一張圖、表或圖解證明一個結論，不放分隔頁、議程與「謝謝」這類鋪陳頁（[storyline.md](references/storyline.md)）。版面是資訊密度的載體：紙感底色、細線、留白分區，顏色只表示語義；不用陰影、漸層、裝飾線、外框卡片與動畫，文案不寫口號與生成式套路（[style.md](references/style.md)）。內容寫成宣告式規格（YAML），由引擎渲染，可重現、可 diff。

消費端 repo 的 `AGENTS.md` 若已定義簡報目錄、色票或字型，以該 repo 為準。

## 流程

1. **接上引擎**：在要寫簡報的專案以 path 依賴引用本技能附的引擎 [`assets/deck-template/`](assets/deck-template)（專案層安裝時在 `.agents/skills/build-tech-deck/assets/deck-template`）：`pyproject.toml` 的 `[project]` `dependencies` 加 `"deckstyle"`、`[tool.uv.sources]` 寫 `deckstyle = { path = "<到該目錄的相對路徑>", editable = true }`（還沒有 `pyproject.toml` 先 `uv init --bare`），`uv sync`；技能更新，引擎跟著更新。不另複製引擎（副本停在複製當時的版本），只有要改版面參數 `deckstyle/design.yml` 才需要自己的一份。再把範本附的 `_brand.yml`（品牌）與 `_quarto.yml`（作者）複製到專案根（含 `.git` 的目錄）改成自己的。`_quarto.yml` 的 `project.output-dir` 設為 `_output`。四份宣告各管什麼、品牌的色票名稱約定見 [references/declarations.md](references/declarations.md)。
2. **根目錄說明**：在專案根執行 `uv run deckstyle readme --write`。它把同一份「簡報與專論」寫進 `README.md` 的 `deckstyle:readme` 標記，路徑取自 `project.render` 與倉庫裡的 `deck.yml`，`uv run` 的位置取自宣告 deckstyle 依賴的 `pyproject.toml`（引擎掛在子專案時，這裡的指令也加 `--project <子目錄>`），並在 `.gitignore` 補上 `_output/`；專案不能直接 `quarto render` 時，先在 `_quarto.yml` 宣告 `deckstyle.render-command`。標記裡的文字只由這個指令改。收尾跑 `uv run deckstyle readme --check`，結束碼 0 才算說明仍與倉庫一致、輸出目錄是 `_output`、產物目錄有被忽略。細節見 [references/declarations.md](references/declarations.md)〈根目錄說明〉。
3. **檢查環境**（換一台機器第一次建置前）：`uv run deckstyle doctor`（從目前目錄往上找品牌，同建置）逐一確認品牌（`_brand.yml`）用到的字型都已安裝，並回報這台會用哪個程式匯出 PDF（PowerPoint 優先，其次 LibreOffice）。缺字型時結束碼 1 並列出要裝什麼：先裝好再建置，PPTX 不內嵌字型，沒裝的字型會被換掉、字寬一變版面就走樣。
4. **建簡報**：`uv run deckstyle new deck/` 複製範例（`deck.yml` 與 `screens/`；`--list` 列出內建範本；整份是流程說明時加 `--template flowchart`，要畫架構圖時加 `--template architecture`，要查某個區塊有哪些選填欄位與列舉值怎麼寫時加 `--template gallery`），只改 `deck.yml`：封面欄位加每頁一筆 `{ref, title, blocks, source, notes}`。預設範本是一份核心提案，照「摘要、現況、做法、成效、下一步、附錄」排序，每頁都以圖或表為主；`gallery` 圖鑑把每個區塊的選填欄位與列舉值都示範一遍，按要回答的問題（趨勢、比較、分布、診斷、評估、結構、流程、畫面、參考）分組，是查寫法用的，不當成要交的簡報。替換內容、刪掉不用的頁。要改顏色與字型改 `_brand.yml`，要改作者改 `_quarto.yml`，不在 `deck.yml` 重複寫。
5. **先寫故事線**：封面標題寫頂層主張、副標寫最有力的證據或請求；每頁先只寫 `ref`（屬於哪一段）與行動標題，第一個內容頁是執行摘要。跑 `uv run deckstyle outline --titles deck/`，只讀這份清單就能講完整個論證，才往下填區塊。
6. **填展圖**：每頁依要證明的結論選一張圖、表或圖解當主圖（[storyline.md](references/storyline.md)〈依分析問題選展圖〉），`highlight` 或語義 `kind` 標出重點，右側卡片放解讀所需的證據，`note` 寫這個發現對建議的意義，有數據就寫 `source`。卡片、條列、大數字只當輔助，疊在主圖旁或下方；條列文字改寫成表格或圖表。請求寫進摘要與最後一頁，細部證據與備用分析移到最後一頁之後的附錄（`ref` 標「附錄」）。
7. **建置**：`uv run deckstyle build deck/`（`--pdf` 另匯出向量 PDF：有 PowerPoint 用它，沒有才用 LibreOffice）。建置先驗證整份規格，欄位寫錯會指出頁碼與區塊，再自動跑零折行、文字互壓與超出框（兩段字實際占的範圍重疊、字比方框高）、白話命名與生成式套路（否定對比、總結套語、粗體標頭條列、口號、口語與備忘語、表情符號、問句與自問自答、標籤式標題、後設描述、佔位文字）檢查。
8. **lint**：有違規就改寫該行文字，不是調字級，重跑到通過。檢查既有的 .pptx（不限引擎建的）：`uv run <技能路徑>/scripts/lint.py x.pptx --deny 倉庫名,服務代號`。
9. **複查**：再跑一次 `outline --titles`，行尾的 ⚠（分隔頁或結語頁、沒有圖或表、一頁多張主圖、有數據沒寫來源、像主題的標題或封面標題）逐一處理或寫下留著的理由。`uv run deckstyle preview deck/`（`--watch` 邊改邊看）轉成逐頁 PNG 與接觸表，逐頁看：視線是否先落在證明標題的那一處、有沒有大片空白（空白代表證據不夠，補數字或併頁，不放大字級）。PowerPoint 與 LibreOffice 都沒有就自己轉 PDF 或圖片。lint 以字寬估算，字型與應用程式不同會有差異。

規格是單一真值源；不在 PowerPoint 裡手動拖曳。要用程式算的數字寫成 `{名稱}` 佔位，在 `deck.yml` 宣告 `facts: 模組:函式`，引擎建置時呼叫它填值，多一個、少一個都停（見 [references/declarations.md](references/declarations.md)）；不另寫腳本產生或改寫 `deck.yml`。

**接上 hook**（每個 repo 一次，使用者同意後才裝）：先向使用者說明兩件事再詢問：

- 安裝會寫入或併入專案的 `.claude/settings.json`、`.grok/hooks/build-tech-deck.json`、`.gemini/settings.json`、`.pre-commit-config.yaml`（Claude Code、Grok Build、Gemini CLI 與 Git／CI），其他設定與已有的同一條留著。Grok 這份用 `PostToolUse` 與 `Stop`，`--adapter claude`。
- 之後改規格、收尾與提交時 hook 會自動建置簡報；規格宣告了 `facts` 時，建置會匯入並執行專案的那個函式。

同意了才在專案根執行 `uv run .agents/skills/build-tech-deck/scripts/hook.py --install`，不必請人手貼設定。結束碼 0 就繼續；結束碼 2 依 stderr 處理（如某個設定檔讀不了）再跑一次。沒有同意就不安裝，也不自行改這些設定檔；建置與 lint 照流程手動跑。寫入的內容見 [references/integration.md](references/integration.md)。

## 設計原則

- **語義色票**：規格只寫 `kind`（`blue`、`indigo`、`green`、`amber`、`red`、`gray`、`dark`／`solid_dark`），色票只在 `_brand.yml`，與 `build-quarto-docs` 的 `tikz-styles.tex` 同套對齊；同一個角色整份用同一色，一張圖最多三種語義色，並列的元件不各給一色。各色語義與幾何見 [references/style.md](references/style.md)，色票換算見 [references/declarations.md](references/declarations.md)。
- **單行不折行**：標題、卡片、表格每行都要放得進一行；孤字（折行後末行只剩 ≤4 字，見 `design.yml` 的 `lint.orphan-chars`）一律改寫。各版面的字數上限與區塊欄位見 [references/patterns.md](references/patterns.md)。
- **答案先行**：頁序照金字塔排，執行摘要能單獨讀懂；同一組並列的段落與卡片互斥且窮盡（MECE）。細節見 [references/storyline.md](references/storyline.md)。
- **一頁一個結論**：主標題寫行動標題（完整、具體、有據的結論句），頁面只放一張證明它的主圖；會削弱結論的元素刪掉。
- **標題都是論點**：封面、投影片、卡片、欄位與旁註的標題都寫成帶主詞與結果的斷言；不寫問句、自問自答、標籤式標題（「已驗證」「請求：」）、描述頁面自己的話與佔位文字。數字都要能從資料算出，缺資料就問使用者，不編造（[storyline.md](references/storyline.md)〈行動標題〉）。
- **圖表為主，不放鋪陳頁**：每頁的主圖是圖、表或圖解；分隔頁、議程、「謝謝／Q&A」結語與只有條列的頁都不放，段落靠 `ref` 眉標，致謝與聯絡方式寫進講稿（[storyline.md](references/storyline.md)〈不放鋪陳頁〉）。
- **內容結構**：卡片與註記的內文一兩行寫成因或對策；並列的「標籤：說明」改成表格。剔除口語贅字，只留作業現象、數據與管理後果。
- **書面用語**：精準、克制、去口語，但不刻意堆砌艱澀文言文，口頭報告時聽眾一眼讀懂（對照表見 [style.md](references/style.md)〈書面用語〉）。
- **用現成的圖表語法**：圖表是 PowerPoint 原生圖表，長條從 0 起算、數值直接標在長條上（不畫數值軸與格線）、只高亮一處；表格只畫橫線、數字靠右。規則與出處（IBCS、Schwabish、英國政府 Analysis Function）見 [style.md](references/style.md)〈讓視線落在論點上〉。
- **數據可追溯**：直接標註數值、只高亮一處；單位、小數位與期間全份一致；資料來源寫在 `source`，釘在每頁同一位置（[style.md](references/style.md)〈讓視線落在論點上〉）。
- **畫面用實際截圖**：用 `shots` 放示範資料的實際截圖，不手繪、不用生成的假畫面；做不到的狀態在頁面寫明，不補假圖。
- **不標進度**：頁面與講稿只描述完成後的長相，不寫「規劃中」「目標流程」「尚未實作」「待核對」；程式現況與待核對事項寫在維護者看的文件。研究與評估報告的限制與未竟之處是內容，照寫。
- **白話命名**：投影片與講稿備註不顯示倉庫名稱與代碼名稱（服務代號、路徑、設定鍵、資料表與欄位、檔名），改成白話的功能名稱。
- **講稿分流**：鋪陳、背景與口頭引導寫進備註（每頁的 `notes`），投影片只留骨架、數據與圖形；數字標明是實測、示例或估算。
- **版心**：16:9（13.333 × 7.50 in）；內容區上緣 1.70 in、下緣 6.85 in，標題區、內容區與頁尾只靠留白分開（`design.yml` 的 `layout`、`frame` 與 `page`，不在規格裡調）。封面是眉標、大標題、副標與左下署名，不畫線；宣告 `cover-figure` 就改成左文右圖的分割封面。

## 規則

- 標題、章節標籤、頁尾與頁碼是版面的佔位符，不手畫文字方塊；外觀改 `_brand.yml` 或範本的母片，不在規格裡逐頁調。
- 圖解只寫意圖（哪一格、誰連誰、哪幾列是一層、誰疊成金字塔），寬度與比例不寫進規格；佈局、外形與線條的數值集中在 `design.yml` 的 `diagram` 與 `edges`。
- `flow`／`arch-graph`／`flowchart`／`swimlane` 的連線標籤文字框不填底色，避免白底方塊蓋住泳道或圖面；`swimlane` 的標籤寫在步驟的 `edge-label`。
- 表格明確設定 `col-w` 欄寬比例；儲存格可寫 `[文字, green]`（`green`、`red`、`blue`、`indigo`、`amber`）做語義高亮。
- 圖片、圖表與表格有替代文字（`shots` 的 `alt` 可自訂）；所有文字標語言（`lang`）。
- lint 沒通過、故事線的 ⚠ 沒處理、或沒逐頁看過渲染結果，不回報完成。
- 2×2 矩陣的兩軸是可量測、彼此獨立的維度，點的位置由數值決定；瀑布圖用來勾稽差額，總計對不上建置就停。
- 需要新區塊時，依 [references/patterns.md](references/patterns.md) 的擴充守則在引擎加區塊，並同步更新範例與測試。
- 驗證本技能的腳本與範本：`bash scripts/test.sh`。
