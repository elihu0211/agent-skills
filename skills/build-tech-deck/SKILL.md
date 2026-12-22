---
name: build-tech-deck
description: "以 deckstyle 引擎把宣告式 YAML 規格（deck.yml）建成 16:9 簡報（PPTX，可另匯出 PDF）：\
  先寫結論先行的故事線，每頁一句行動標題配一張主圖（圖表、瀑布圖、2×2 矩陣、系統架構圖、泳道、流程圖、指標算法或截圖），顏色與字型讀 _brand.yml，\
  建置時檢查規格、折行、文字互壓與代碼名稱。用於製作任何主題的簡報、投影片或 PPTX（提案、報告、課程、演講、客戶說明）；\
  改寫簡報：主題式標題與副標改成最有力的論述、不自問自答，刪掉目錄頁、分隔頁、「謝謝」結語與只有條列的空洞頁，去掉 AI 味與自己亂畫的圖表，\
  放入操作畫面截圖，換品牌色、作者與封面署名，把路徑、識別字與倉庫名稱改成白話；審查 deck.yml 或現成 .pptx 的標題、圖表、版面與數字出處；\
  除錯：投影片換行太亂、字詞被腰斬、lint.py 回報孤字、流程圖標籤的白底遮擋、deckstyle build 回報某頁區塊（如 arch-graph）規格錯誤或放不下、簡報匯出 PDF 時品牌字型沒有內嵌；\
  以及替專案接上簡報的自動檢查，或在根 README 寫入簡報與專論產生說明時。"
license: MIT
compatibility: 需要 uv（python-pptx、pillow、lxml、pyyaml、fonttools、pikepdf 由 uv 依 pyproject 安裝）；檢視與匯出的機器要裝品牌字型；`--pdf` 與 `preview` 支援 macOS／Windows 桌面版 PowerPoint，或任一平台的 LibreOffice（`soffice`）；`preview` 另需 poppler（`pdftoppm`）。
metadata:
  author: elihu0211
---

# 簡報排版

簡報先寫成宣告式規格（YAML），再由引擎排版：作者決定論點、證據與每頁用哪一種圖，位置、寬度與字級由引擎計算。規格是唯一來源，不在 PowerPoint 裡拖曳修改，也不另寫腳本改寫 `deck.yml`。

消費端 repo 的 `AGENTS.md` 若已定義簡報目錄、色票或字型，以該 repo 為準。

## 先判斷請求

| 請求 | 起點 | 交付 |
| :--- | :--- | :--- |
| 製作 | 流程第 1 步 | 通過檢查並逐頁看過的 `.pptx` |
| 改寫 | 先跑 `outline --titles` 看現有的論證，從第 3 步改起 | 同上，另說明刪了哪些頁、哪些數字待使用者確認 |
| 審查 | 只做第 5、6 步的檢查與目視 | 逐條列出頁碼、問題與改法；使用者沒要求就不改檔 |
| 除錯 | 〈除錯〉的對照表 | 改掉原因並重新建置，不繞過檢查 |

## 流程

以下指令在依賴 `deckstyle` 的 `pyproject.toml` 所在的專案執行，`deck/` 是簡報目錄。

1. **接上引擎**（每個專案一次）
   - 還沒有 `pyproject.toml` 先 `uv init --bare`；`dependencies` 加 `"deckstyle"`，並寫 `[tool.uv.sources]`：`deckstyle = { path = "<到引擎的相對路徑>", editable = true }`，再 `uv sync`。引擎是本技能的 [`assets/deck-template/`](assets/deck-template)（專案層安裝時在 `.agents/skills/build-tech-deck/assets/deck-template`）。以路徑引用，技能更新引擎就跟著更新；只有要改版面參數 `design.yml` 才複製一份。
   - 把引擎目錄的 `_brand.yml`（品牌）與 `_quarto.yml`（作者）複製到專案根，改成專案自己的（[declarations.md](references/declarations.md)）；`_quarto.yml` 加上 `project: {output-dir: _output}`，產物才集中在專案根的 `_output/`。
   - `uv run deckstyle doctor` 確認品牌字型已安裝、能匯出 PDF；換一台機器也先跑。PPTX 不內嵌字型，缺字型就先裝好。
2. **建立簡報目錄**：`uv run deckstyle new deck/` 複製提案範本；流程說明用 `--template flowchart`，系統架構用 `--template architecture`。範本裡的內容全部換掉，用不到的頁刪掉。`--template gallery` 是每種區塊的寫法圖鑑，查寫法用，不拿來交付。建好後跑 `uv run deckstyle readme --write`，把統一的產生說明寫進根 `README.md`，並讓版控忽略 `_output/`；增刪簡報目錄後都要再跑一次，收尾用 `--check` 核對。
3. **寫故事線**：先只寫封面標題、副標與每頁的 `ref`、`title`，跑 `uv run deckstyle outline --titles deck/`。只讀這份清單就講得完整個論證，才往下填（[storyline.md](references/storyline.md)）。
4. **填主圖**：每頁依要證明的結論選一張圖、表或圖解（[storyline.md](references/storyline.md)〈依分析問題選展圖〉），欄位與字數上限查 [patterns.md](references/patterns.md)，用色與圖表寫法查 [style.md](references/style.md)。缺的數字問使用者，不編造。
5. **建置**：`uv run deckstyle build deck/`（`--pdf` 另匯出 PDF）。規格寫錯會指出頁碼與區塊；排版後檢查折行、文字互壓、代碼名稱與生成式套路。有違規就改文字，重跑到通過。既有的 `.pptx`（不限本引擎建的）用 `uv run <技能路徑>/scripts/lint.py x.pptx --deny 倉庫名,服務代號`。
6. **複查**：再跑一次 `outline --titles`，逐一處理行尾的 ⚠，留下的要說得出理由。`uv run deckstyle preview deck/` 轉成逐頁圖片，逐頁確認：視線先落在證明標題的那一處、沒有溢出與重疊、沒有大片空白。lint 以估計的字寬判斷，不能代替目視。

## 規則

- **答案先行**：封面標題是整份的主張，第一個內容頁是能單獨讀懂的摘要，最後一頁是請求；細節放附錄。
- **一頁一個結論、一張主圖**：卡片、條列、大數字與算式只當輔助。不放目錄、分隔頁與「謝謝」頁。
- **標題都是論點**：封面、投影片、卡片與欄位的標題寫成有主詞與結果的斷言，不寫問句、分類標籤或描述頁面自己的話。
- **數字可追溯**：每個數字都能從頁面資料或 `source` 算出，並標明實測、示例或估算；會變動的數字用 `facts` 由程式供應（[declarations.md](references/declarations.md)）。
- **改文字，不調字級**：放不下就縮短、拆頁或移到講稿（`notes`），不寫尺寸、不用字級覆寫硬塞。
- **顏色只表示語義**：規格只寫 `kind`，色碼只在 `_brand.yml`；同一個角色整份同一色。
- **畫面用實際截圖**：用示範資料擷取，截不到的狀態寫明，不手繪、不用生成的假畫面。
- **投影片講白話**：不出現倉庫名稱、服務代號、路徑、設定鍵與資料表名稱，講稿也一樣。
- **只寫完成後的樣子**：不寫「規劃中」「待核對」這類進度；研究與評估的限制是內容，照寫。
- lint 沒通過、⚠ 沒處理或沒逐頁看過，不回報完成；無法目視就照實說。

## 除錯

| 現象 | 處理 |
| :--- | :--- |
| `第 N 頁…的 X 區塊：…` | 封面是第 1 頁，`slides` 的第一項是第 2 頁。照訊息改 `deck.yml` 的欄位，不改引擎；`uv run deckstyle schema spec -o spec.schema.json` 可讓編輯器即時標錯 |
| 折行、孤字、單行過長 | 縮短那一行，或拆成標題加說明；上限見 [patterns.md](references/patterns.md)〈字數上限速查表〉 |
| 高度或寬度放不下 | 訊息會點名占位最多的區塊或最長的一行：縮短、減項或拆頁 |
| 標籤被蓋住、連線交錯 | 標籤本來就沒有底色，位置由引擎避讓：縮短標籤，流程圖改 `direction` 或分支順序 |
| 顏色或作者不對 | `uv run deckstyle theme`、`uv run deckstyle inspect deck/` 列出實際讀到的檔案與合併結果 |
| 缺字型、匯出失敗、PDF 字型不對 | `uv run deckstyle doctor`，再看 [declarations.md](references/declarations.md)〈匯出 PDF〉 |
| 數字佔位符報錯 | `facts` 函式供應的名稱與規格用到的必須一一對應 |

## 接上 hook

每個 repo 一次，使用者同意後才裝。接線由 `dispatch-skill-hooks` 技能負責，先和本技能一起裝進專案。

1. 預覽：`uv run .agents/skills/dispatch-skill-hooks/scripts/hook.py --install --dry-run`，列出會寫入的設定檔。
2. 徵求同意：說明會改哪些檔案，之後改規格與收尾時會自動建置；規格宣告了 `facts` 時，建置會執行專案的那個函式。
3. 同意後去掉 `--dry-run` 執行，用 `--status` 確認沒有「還沒接」，再改一份規格確認有觸發。沒有同意就不安裝，也不手改這些檔案。

提交前與 CI 的檢查見 [integration.md](references/integration.md)。

## 參考

- [storyline.md](references/storyline.md)：頁序、標題、一頁的結構、依分析問題選展圖。
- [style.md](references/style.md)：語義色、圖表與表格寫法、生成式套路、用語與命名。
- [patterns.md](references/patterns.md)：字數上限、每種區塊的欄位與行為。
- [declarations.md](references/declarations.md)：品牌、作者、`deck.yml`、設計參數、匯出 PDF、根目錄說明。
- [engine.md](references/engine.md)：引擎分層、PPTX 範本、從程式建置、新增區塊。改引擎後跑 `bash scripts/test.sh`。
- [integration.md](references/integration.md)：hook 檢查什麼、pre-commit、CI、過期的交付檔。
