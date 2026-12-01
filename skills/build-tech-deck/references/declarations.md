# 宣告：品牌、作者、簡報內容與設計參數

簡報由四份宣告決定外觀與內容，各管一件事，都用官方或通行的格式，沒有自訂的設定語言。範本的實作在 [`assets/deck-template/`](../assets/deck-template)。

## 目錄

1. [四份宣告](#四份宣告)
2. [品牌：`_brand.yml`](#品牌_brandyml)
3. [作者與中繼資料：`_quarto.yml`、`_metadata.yml`](#作者與中繼資料_quartoyml_metadatayml)
4. [簡報內容：`deck.yml`](#簡報內容deckyml)
5. [設計參數：`design.yml`](#設計參數designyml)

## 四份宣告

| 要宣告什麼 | 檔案 | 格式 |
| :--- | :--- | :--- |
| 品牌：色票、語義色、字型 | 專案根的 `_brand.yml` | Quarto 的 [brand.yml](https://quarto.org/docs/authoring/brand.html) |
| 作者、日期、語言、lint 名單 | 專案根的 `_quarto.yml`，往下各層的 `_metadata.yml` | Quarto 的專案中繼資料，同一套分層合併規則 |
| 簡報內容 | 簡報目錄的 `deck.yml` | YAML（1.2 的布林），鍵用 kebab-case，附 JSON Schema |
| 版面、字級、區塊高度、lint 門檻 | 引擎內的 `deckstyle/design.yml` | YAML，載入時逐項驗證 |

品牌與作者讓 Quarto 文件與簡報讀同一份，顏色、字型與署名不必維護兩套。引擎沒有全域設定：每個繪圖函式明確收一個不可變的 `Theme`，品牌由簡報目錄往上搜尋，不同目錄的簡報可以有不同品牌。

## 品牌：`_brand.yml`

搜尋規則同 Quarto：從簡報目錄往上第一份 `_brand.yml`（或 `_brand/_brand.yml`），到含 `.git` 的專案根為止；找不到就報錯並說明該放哪。

引擎對色票名稱有約定，缺了簡報畫不出來，載入時就擋（`deckstyle/brand.py`）：

- `color.palette`：`ink`、`white`、`paper`（投影片底色）；色族 `slate`（另需 `-lite`、`-mute`、`-rule`、`-wash`）；色族 `blue`、`green`、`amber`、`rose`（各需 `-lite`、`-text`）。值寫 `"#RRGGBB"`。
- 語義色（`background` 是 Quarto 文件的紙張底色，Typst 拿它填整頁；投影片另用色票 `paper`）：`foreground`、`background`、`primary`、`secondary`、`tertiary`、`success`、`warning`、`danger`、`light`、`dark`、`link`，寫色票名稱或 `#RRGGBB`。
- `typography.base`：字型家族，照 CSS 的 font-family 寫「英數字型, 中文字型」（如 `IBM Plex Sans, Noto Sans TC`），佈景主題的 latin 與 ea 各取一個；只寫一個就共用。`typography.monospace` 是封面架構縮影的等寬字型，沒寫就用英數字型。PPTX 只能引用檢視端已安裝的字型（macOS 用 PingFang TC，Windows 改 Microsoft JhengHei）。

品牌同時寫進 PPTX 的佈景主題：`dk1`＝foreground、`lt1`＝background、`accent1`＝primary、`accent2`＝success、`accent3`＝warning、`accent4`＝danger、`accent5`＝secondary、`accent6`＝tertiary，PowerPoint 的色票與字型選單就是品牌色與品牌字型。`deckstyle template -o brand.pptx` 輸出空的品牌範本，在 PowerPoint 裡手工做頁面時用同一套主題、母片與版面。

## 作者與中繼資料：`_quarto.yml`、`_metadata.yml`

規則與 Quarto 相同：越靠近文件的優先；物件逐鍵合併、陣列串接、純量由較近的一層覆蓋。

```text
<專案根>/_quarto.yml            專案層：全專案共用的作者與單位
<專案根>/<目錄>/_metadata.yml   目錄層：這個目錄要加的作者（選用，可再往下一層）
<簡報目錄>/deck.yml             文件層：deck.yml 裡的 author、date、lang、lint 最後合併
```

作者用 Quarto 的結構寫法，封面印「單位 姓名」：

```yaml
author:
  - name: 範例作者
    affiliation: 範例單位   # 字串或清單；也可寫 affiliations: [..., {name: ...}]
```

- 簡報讀 `author`、`date`、`lang`、`lint`；Quarto 自己的鍵（`project`、`format`、`bibliography`…）與作者的其他欄位（`email`、`orcid`…）忽略。
- 搜尋範圍是簡報目錄往上到含 `.git` 的目錄；找不到就只看簡報目錄自己，不會誤讀無關的上層檔案。
- 陣列是串接不是取代：下層加一位作者是在上層作者後面加人（小組報告用），同名的作者合併成一位；相鄰且單位相同的作者併成一組：`範例單位 作者甲　作者乙`。
- `lang` 預設 `zh-TW`，標在所有文字與文件屬性。`lint.deny`／`lint.allow` 是白話命名檢查的專案專屬名單，也可以放在這幾層。
- `uv run deckstyle inspect deck/` 列出參與合併的檔案與合併後的結果。

### 在 deck.yml 取用其他鍵：`{{< meta 鍵 >}}`

課程名稱、專案代號這類每份簡報都會出現、又不該各寫一次的值，寫在分層設定裡，deck.yml 用 Quarto 官方的 meta 短代碼取用：

```yaml
# <課程>/_metadata.yml
course-name: 範例課程

# <課程>/deck/deck.yml（含短代碼的值要加引號，否則 YAML 把 { 當成對應表）
category: "{{< meta course-name >}}｜期末報告"
```

- 取的是 `_quarto.yml`／`_metadata.yml` 分層合併後的任一個鍵（不限上面四個），鍵照 YAML 原樣，`a.b` 取巢狀鍵；deck.yml 自己的鍵不是來源。
- 任何字串欄位都可用（`category`、頁面的 `ref`、區塊文字…），建置、大綱、預覽與 lint 看到的都是換好的文字。
- `{{< meta author >}}` 與 `{{< meta author-names >}}` 是例外：作者是清單，前者排成「單位 姓名」一行，後者只列姓名（都含 deck.yml 自己加的作者）。封面署名要接指導教授時用後者，作者就不必在 `meta` 重寫一次：`meta: "{{< meta author-names >}}\n指導教授　{{< meta advisor >}}"`。
- 找不到鍵或值不是字串、數字就報錯，不會把佔位字原樣印上投影片。

## 簡報內容：`deck.yml`

鍵用 kebab-case（`short-title`、`col-w`），讀進來後換成內部的 snake_case；只有一種寫法，沒有別名與相容形式。

- 最上層：`title`、`subtitle`、`category`、`short-title`、`slides` 必填；`output-file`、`meta`（封面左下署名，每行一段：第一行粗體墨色、其後輔助灰；預設印作者姓名與單位兩行）、`notes`（封面講稿）、`facts`（佔位符的供值函式）、`cover-figure`（分割封面的架構縮影，見下）選填；`author`、`date`、`lang`、`lint` 可來自分層設定。
- 每頁是一個 mapping：`type`（`content` 預設、`divider`、`closing`）、`ref`、`title`、`sub`、`meta`、`notes`，內容頁另有 `blocks`；每個區塊是 `{block: 名稱, ...欄位}`，表格儲存格的語義高亮寫成 `[文字, green]`。
- YAML 的布林只認 `true`／`false`（YAML 1.2，同 Quarto）：`no`、`on` 不會被吃成布林。
- 由程式算的數字寫成 `{名稱}` 佔位，最上層宣告 `facts: 套件.模組:函式`（從建置環境匯入）或 `facts: 路徑.py:函式`（相對簡報目錄）。函式不帶參數、回傳 `{名稱: 文字}`；引擎解析 YAML 前把佔位符換成文字（可以是一段 YAML，如接在表頭後的一串表格列），規格用到卻沒供應、供應了卻沒用到都停下。數字只有一個來源，不另寫腳本產生或改寫 `deck.yml`。`{名稱}` 只認小寫英數與底線，`{block: x}` 這類流式對應不受影響。
- 編輯器補全與即時驗證：`uv run deckstyle schema spec -o spec.schema.json`，在 `deck.yml` 檔頭加 `# yaml-language-server: $schema=spec.schema.json`。schema 與建置時的驗證出自同一份欄位表。
- 圖片路徑相對於簡報目錄，缺檔就停，不留空框。

### 分割封面：`cover-figure`

宣告 `cover-figure` 時封面改用 `Split Cover` 版面：眉標、標題、副標與署名留在左側 `frame.cover-split`（預設 60%），右側淡底面板（品牌的 `slate-lite`）畫一張由上而下的架構縮影；不宣告就是全寬封面。

```yaml
cover-figure:
  caption: FIG. 01 — ISA-95 TOPOLOGY          # 右下的等寬圖說，選填
  layers:                                      # 由上而下，至少兩層
    - {tag: L4 · CLOUD, note: ERP / Global KPI, title: 雲端集中管理, sub: 跨廠派工與主檔同步}
    - {title: IDMZ · 工業安全隔離區, style: boundary}
    - tag: L3 / L2 · EDGE
      note: CORE AUTONOMY
      title: 邊緣自治執行層
      style: focus
      items: [{title: 斷網過站引擎, sub: Store & Forward}, {title: .NET + ABP 外掛層, sub: Modular Plugins}]
    - {tag: L1 / L0, title: PLC / OPC UA / 產線設備}
```

- 層的長相由內容決定，沒有尺寸參數：有 `note` 或 `sub` 的層分兩排（上排等寬小字左 `tag` 右 `note`，下排標題與靠右的 `sub`，放不下同一行就換到標題下一行）；只有 `tag` 與 `title` 的層壓成一列。
- `style: focus` 是焦點層：上排墨色實底反白，可帶 `items` 子方塊（`{title, sub}`），往下一層的箭頭對齊各子方塊；`style: boundary` 是虛線框加斜線底紋的邊界，只放 `title`。
- 相鄰兩層之間自動畫雙向細箭頭；顏色只用品牌的墨色與中性灰，不用語義色。
- 代號、說明與圖說用品牌 `typography.monospace`（沒寫就用英數字型），其餘文字用主題字型。
- 左側欄寬只有 60%：標題與副標更容易超過一行，照零折行 lint 改寫或用明確換行斷句。

## 設計參數：`design.yml`

版面（版心、區塊間距、頁尾）、頁框幾何（各種頁面的標題、副標與署名位置）、字級與行高、區塊高度上限、轉場、頁尾開關（`page.footer`）、線寬與圓角、lint 門檻。載入時逐項驗證：缺鍵、未知鍵、型別與版面關係（`left < right`、`side-w + side-gap` 小於內容寬…）不合就停下並指出位置。改這裡就改全部簡報，改完重建要交付的簡報，並重測字數上限（見 [patterns.md](patterns.md)）。
