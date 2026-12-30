# 引擎：分層、範本、從程式建置與新增區塊

只在要改引擎、從程式組規格或新增區塊時讀。只是寫簡報看 [patterns.md](patterns.md) 就夠。改引擎前先複製一份到專案（見 [SKILL.md](../SKILL.md) 流程第 1 步），或直接改技能的來源。

## 目錄

1. [分層](#分層)
2. [從程式建置](#從程式建置)
3. [PPTX 範本](#pptx-範本)
4. [高度怎麼分配](#高度怎麼分配)
5. [新增區塊](#新增區塊)

## 分層

規格裡的 `{block: …}` 叫**區塊**（`blocks/`，每種一個模組）；`draw.py` 的文字、線、卡片叫**繪圖原語**。兩者的第一個參數都是 `t: Theme`，沒有模組層級的全域設定，所以不同目錄的簡報可以用不同品牌。

| 檔案（`deckstyle/`） | 職責 |
| :--- | :--- |
| `brand.py` | 讀 `_brand.yml` 並驗證，推導沒寫的色階 |
| `design.py`、`design.yml` | 設計參數與它的型別；加一節就是加一個 dataclass、`Design` 的欄位與 yml 的內容 |
| `theme.py` | 品牌加設計參數組成不可變的 `Theme` |
| `draw.py`、`measure.py` | 繪圖原語；估算與實量字寬 |
| `linebreak.py` | 方框裡的中文換行：斷在標點與詞界（斷詞用 BudouX），行寬均衡 |
| `units.py` | 英吋、點與形狀調整值換成檔案裡的整數，四捨五入；引擎不用 `pptx.util` 的 `Inches`、`Pt`，它們會截斷，算式重排就差 1 EMU，交付檔被判過期 |
| `flowlayout.py` | 流程圖的分層、排序、座標與繞線，不碰 PPTX |
| `ortho.py` | 方框與線段是否重疊、折線化簡；流程圖、架構圖與散佈圖共用 |
| `blocks/` | 每種區塊一個模組；`REGISTRY` 收齊。`_base.py` 是 `Block`、`Context`、卡片欄與徽章避讓，`_plot.py` 是統計圖共用的版面與軸，`_arch_layout.py`、`_arch_edges.py`、`_arch_badges.py`、`_fields.py` 屬於 `arch-graph` |
| `template.py`、`cover.py`、`legend.py` | PPTX 範本；分割封面的架構縮影；每頁的圖例 |
| `engine.py`、`pipeline.py` | 逐頁配置版面並產出整份；建置加上全部檢查 |
| `spec.py`、`schema.py`、`outline.py` | 驗證規格、輸出 JSON Schema、輸出大綱與故事線，三者都讀區塊的欄位表 |
| `config.py`、`yamlio.py`、`facts.py` | 分層設定、YAML 載入、佔位數字 |
| `chartdata.py` | 原生圖表的資料，同樣的輸入寫出同樣的位元組 |
| `wording.py` | 用詞規則：禁用詞、代碼名稱的判斷與改法；要加一個詞就改這裡 |
| `lint.py`、`mathfont.py`、`pdffonts.py`、`cfffonts.py`、`export.py`、`preview.py`、`platforms.py`、`verify.py`、`readme.py`、`doctor.py`、`cli.py` | 檢查、數學符號字型、PDF 字型、匯出、預覽、外部工具位置、過期比對、根目錄說明、環境自檢、命令列 |

`spec.py`、`design.py`、`config.py`、`yamlio.py`、`facts.py`、`outline.py`、`schema.py`、`flowlayout.py`、`ortho.py` 匯入時不載入 python-pptx（測試會檢查），只讀設定的工具不必帶簡報套件。

數值放哪裡：值得調的外觀（間距、內距、線寬、字級、上限）進 `design.yml`，載入時逐項驗證；演算法的成本、容差與次數留在模組裡命名；色碼只在 `_brand.yml`。

## 從程式建置

專案自己的建置腳本（在程式裡組規格、一次建好幾份）用 `deckstyle.pipeline`：

- `build(spec, out, base)` 建置並檢查，`check(spec, 交付檔, base)` 另比對交付檔是否過期。
- 回傳的 `Result` 有 `ok`、`issues()`（每處一行）與 `summary()`。
- 規格先以 `config.resolve` 併入分層設定。

不要自己呼叫 `engine.build` 再逐項呼叫 `lint`：檢查項目只在 `pipeline` 接線，自己組的腳本會漏掉之後新增的檢查。

程式另外畫圖（matplotlib 等）放進投影片時，用 `deckstyle.blocks.shots.figure_slot(theme, …)` 取得圖的寬高（頁面有算式面板寫 `formula={…}`、有資料列寫 `lede=True`），用 `deckstyle.measure.require_fit(text, size, avail_in, what)` 確認字放得下。

## PPTX 範本

與 Quarto、pandoc 的 `reference-doc` 同一個模型：版面以名稱找，內容放進版面的佔位符。標題、章節標籤、頁尾與頁碼都是佔位符，大綱檢視、閱讀順序、「重設投影片」與換佈景主題因此照 PowerPoint 的規矩運作。

| 版面 | 佔位符 idx | 說明 |
| :--- | :--- | :--- |
| `Title Slide` | 標題 0、副標 1、類別 13、署名 14 | 封面 |
| `Split Cover` | 同上 | 分割封面，佔位符只占左側，右側面板是版面的一部分 |
| `Title Only` | 標題 0、章節標籤 13、頁尾 11、頁碼 12 | 內容頁；區塊畫在自由畫布上 |
| `Section Header` | 標題 0、說明 1、章節標籤 13、頁尾與頁碼 | `type: divider` |
| `Closing` | 標題 0、副標 1、署名 14 | `type: closing` |
| `Title and Content`、`Blank` | Office 慣例 | 供 Quarto、pandoc 當 `reference-doc`，也供手工加頁 |

品牌色寫進佈景主題的槽：`dk1`＝foreground、`lt1`＝background、`accent1` 到 `accent6`＝primary、success、warning、danger、secondary、tertiary；標題與內文字型也由佈景主題決定，不在每段文字寫字型名稱（等寬小字例外，佈景主題沒有這個槽）。佈景主題的效果樣式全空，手工加的形狀也不會有陰影。

`uv run deckstyle template -o brand.pptx` 輸出空範本，在 PowerPoint 手工做頁面時用同一套主題與版面。

## 高度怎麼分配

一頁的可用高度由引擎分給疊放的區塊：

- `Block.floor` 是「再矮就畫不下」的高度，引擎先保證它；各區塊下限加起來放不下，建置停下並點名占高度的區塊。
- `Block.height` 是配到某個份額時實際畫多高。依內容取高度的區塊（表格、流程、卡片）只拿需要的，其餘讓給撐滿份額的圖表、截圖與架構圖；沒給就是撐滿。
- 擠的時候先壓留白（`design.yml` 裡成對的 `…-min`），再不夠，`arch-graph`、`cards` 與 `table` 改用小一階的字；其餘區塊不縮字。
- `arch-graph` 的節點放不下一行時，同一字級先調欄距，再由 `linebreak.balance` 換行，仍放不下才換小一階。
- `limits` 的上下限讓字少的方框不被拉成大塊、圖不被壓到看不清楚。

下限要剛好：`tests/test_layout_floors.py` 對範本裡每一種有下限的區塊驗證，畫在下限高度裡不壓疊、再矮一點就放不下，而且高度隨份額單調不減。

## 新增區塊

先確認現有區塊真的不夠用。在 `deckstyle/blocks/` 加一個模組並登記進 `REGISTRY`；驗證、JSON Schema、大綱與版面配置都讀登記表，不必改別處。模組裡的 `BLOCK = Block(...)`：

1. `fields`：`req` 必填、`opt` 選填、`lists` 元素的欄位表、`kinds` 值須為 `kind`、`enums` 列舉；`types` 補 JSON 型別。
2. `draw`：`(t, slide, y, height, ctx, *, 欄位…) -> 實際占用的高度`。`ctx` 帶簡報目錄與同頁共用的欄寬。
3. `outline`：這個區塊在 Markdown 大綱裡的一段。
4. 需要時：`check`（欄位表以外的驗證）、`height`、`floor`、`side`（卡片欄寬）、`label`（類別標籤欄寬）、`placement`（`fixed` 先拿自己的高度，`bottom` 釘在頁底）、`data`（畫的是數據，故事線會查 `source`）、`exhibit`（能當主圖）。

其餘規則：

- 顏色、線寬、圓角與間距取自 `Theme`，不寫死色碼（測試會擋）。
- 形狀不加陰影與漸層，連線標籤的文字框不填底色，連線用直角。
- 圖片放在消費端專案，引擎只收路徑，缺檔在建置時停下。
- 在 `deckstyle/templates/gallery/deck.yml` 示範每個選填欄位與列舉值；測試要求圖鑑用到每一種區塊、四份範本合起來用到每個欄位，確實不適合示範的寫進 `tests/test_template_coverage.py` 的 `EXEMPT` 並註明理由。
- [patterns.md](patterns.md) 的欄位表同步加一列；`tests/test_docs.py` 會比對。改了字級或欄寬，字數上限表也要更新。
