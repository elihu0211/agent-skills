# 宣告：品牌、作者、簡報內容與設計參數

簡報由四份宣告決定外觀與內容，各管一件事，都用官方或通行的格式，沒有自訂的設定語言。範本的實作在 [`assets/deck-template/`](../assets/deck-template)。

## 目錄

1. [四份宣告](#四份宣告)
2. [品牌：`_brand.yml`](#品牌_brandyml)
3. [作者與中繼資料：`_quarto.yml`、`_metadata.yml`](#作者與中繼資料_quartoyml_metadatayml)
4. [簡報內容：`deck.yml`](#簡報內容deckyml)
5. [設計參數：`design.yml`](#設計參數designyml)
6. [匯出 PDF：PowerPoint 優先，其次 LibreOffice](#匯出-pdfpowerpoint-優先其次-libreoffice)
7. [根目錄說明](#根目錄說明)

## 四份宣告

| 要宣告什麼 | 檔案 | 格式 |
| :--- | :--- | :--- |
| 品牌：色票、語義色、字型 | 專案根的 `_brand.yml` | Quarto 的 [brand.yml](https://quarto.org/docs/authoring/brand.html) |
| 作者、日期、語言、lint 名單 | 專案根的 `_quarto.yml`，往下各層的 `_metadata.yml` | Quarto 的專案中繼資料，分層合併（與 Quarto 的差別見下） |
| 簡報內容 | 簡報目錄的 `deck.yml` | YAML（布林、整數與浮點照 1.2 核心結構），鍵用 kebab-case，附 JSON Schema |
| 版面、字級、區塊高度、lint 門檻 | 引擎內的 `deckstyle/design.yml` | YAML，載入時逐項驗證 |

品牌與作者讓 Quarto 文件與簡報讀同一份，顏色、字型與署名不必維護兩套。引擎沒有全域設定：每個繪圖函式明確收一個不可變的 `Theme`，品牌由簡報目錄往上搜尋，不同目錄的簡報可以有不同品牌。

## 品牌：`_brand.yml`

找法：從簡報目錄往上取最近的一份 `_brand.yml`（或 `_brand.yaml`、`_brand/_brand.yml`、`_brand/_brand.yaml`），到含 `.git` 的專案根為止；找不到就報錯並說明該放哪。這和 Quarto 不同：Quarto 只認專案根（`_quarto.yml` 旁）的 `_brand.yml`，或 `brand:` 鍵指定的路徑（[Quarto 的 brand.yml 文件](https://quarto.org/docs/authoring/brand.html)，2026-12-02 核對）。專案只在根目錄放一份時兩者相同；子目錄另放一份時，簡報用近的那份，Quarto 文件仍用根的那份。

色票與語義色（`deckstyle/brand.py`）：

- **必填七個基準色**：`color.palette` 的 `ink`、`white`、`slate`、`blue`、`green`、`amber`、`rose`，值寫 `"#RRGGBB"`（或 `#RGB`），缺了載入時就擋。沒寫 `amber` 時依序借用 `orange`、`yellow` 的值。
- **`indigo`（認證／安全）不在七色之內**：沒寫時依序借用 `purple`、`blue` 的值——與 `build-quarto-docs` 的 `tikz-styles.tex` 同一套退用順序（該技能缺 `indigo` 退用 `purple`），`blue` 是本引擎才有的最終備援，只寫七色的極簡跨技能 `_brand.yml` 仍可用，只是認證／安全的節點暫時跟系統元件同色。
- **其餘色階沒寫就推導**，寫了就用寫的：`paper`（投影片底色）是 `white` 混 3% `slate`；`slate-lite`、`slate-rule`、`slate-wash` 是 `slate` 依 14%、30%、6% 混 `white`；`slate-mute`（頁尾與輔助小字）是 72% 混出後，在 `slate-lite` 上對比不到 4.5 就往 `ink` 加深；`slate-dim`（圖表裡淡化的資料）從 `slate-rule` 往 `slate` 加深到對 `paper` 有 2:1；`blue`、`indigo`、`green`、`amber`、`rose` 各自的 `-lite` 是本色 14% 混 `white`，`-text` 從本色起步，在 `-lite` 上對比不到 4.5 就逐步往 `ink` 加深。
- **語義色**：`foreground`、`background`、`primary`、`secondary`、`tertiary`、`success`、`warning`、`danger`、`light`、`dark`、`link`，寫色票名稱或 `#RRGGBB`；沒寫的依序取 `ink`、`white`、`blue`、`slate`、`slate-lite`、`green`、`amber`、`rose`、`slate-wash`、`ink`、`blue-text`。`background` 是 Quarto 文件的紙張底色（Typst 拿它填整頁），投影片另用色票 `paper`。
- `typography`：字型分角色宣告，見下方〈字型角色〉。

規格的語義 `kind` 對到色票色族，`red` 是唯一不同名的：

| 規格的 `kind` | 語義（與 tikz-styles.tex 對齊） | 畫投影片用的色族（本色、`-text`、`-lite`） | 同色族的品牌語義色預設 |
| :--- | :--- | :--- | :--- |
| `blue` | 系統元件／主流程 | `blue` | `primary` |
| `indigo` | 認證／安全 | `indigo`（沒有就 `purple`、再沒有就 `blue`） | — |
| `green` | 成功／內部 | `green` | `success` |
| `amber` | 外部／公開 | `amber` | `warning` |
| `red` | 錯誤／警示 | `rose` | `danger` |

引擎畫投影片時讀色票色族，不讀語義色；語義色只寫進佈景主題的槽（下段），所以把 `danger` 改成別的色碼，PowerPoint 的色票變了、`kind: red` 的卡片不變。

### 字型角色

| 角色 | 鍵 | 用在哪裡 | 沒寫時 |
| :--- | :--- | :--- | :--- |
| 標題 | `typography.headings` | 佈景主題的 major 字型：投影片標題、封面、分隔頁與結語頁的大標 | 同 `base` |
| 內文 | `typography.base`（必填） | minor 字型：其餘所有文字，含表格與圖表 | 載入時報錯 |
| 等寬 | `typography.monospace` | 封面架構縮影的層級代號與圖說（佈景主題沒有等寬字型，寫在文字上） | 內文的英數字型 |

- 標題與內文都照 CSS 的 font-family 寫「英數字型, 中文字型」（如 `Source Sans 3, Noto Sans CJK TC`）：佈景主題的 latin（與 cs）取第一個、ea 取第二個，只寫一個就英數與中文共用，第三個以後不用；`serif` 這類通用家族不算。只看位置、不從字型名稱猜哪個是中文，與 PDF 文件的品牌濾鏡同一條規則。也可照 brand.yml 寫成 `{family: ..., weight: ...}`，沒有 `family`（例如只設顏色）就當沒寫。等寬只取第一個家族。
- `typography.fonts` 列出用到的家族（系統安裝的寫 `source: system`）；Quarto 文件據此載入字型，`deckstyle doctor` 也一併檢查。
- 邏輯與集合符號（∀、∃、∧、¬、⊑、⊓、≡ 等，清單在 `deckstyle/mathfont.py`）品牌字型大多沒有：引擎存檔前把它們指名為 Cambria Math（隨 Office 安裝），匯出 PDF 後檢查有沒有內嵌。要換一套，在 `typography.fonts` 加一套名稱以 Math 結尾的字型（如 `STIX Two Math`）。
- **PPTX 不內嵌字型**：引擎產出的 .pptx 只記字型家族名稱，檢視、投影與匯出 PDF 的機器都要裝同一套字型；沒裝的由 PowerPoint 換成替代字型，字寬一變，版面與零折行檢查的結論都失準。要給沒裝字型的人看，給匯出的 PDF（字型內嵌在 PDF 裡）。
- 換一台機器第一次建置前跑 `uv run deckstyle doctor`：從目前目錄（或給的簡報目錄）往上找品牌，掃作業系統的字型目錄（各平台的位置寫在引擎的資料檔 `deckstyle/_machine.toml`，是與其他技能共用的副本；缺字型的裝法寫在 `deckstyle/platforms.yml`；程式碼不寫死路徑）；PDF 由 PowerPoint 匯出時另掃它自帶的字型目錄（Mac 版的微軟正黑體只在那裡，寫在 `platforms.yml`）。以字型檔名稱表的家族名（含 .ttc 集合）比對上面每個角色與 `typography.fonts` 的每個家族，並回報能不能匯出 PDF、預覽。缺字型時列出要裝什麼並以結束碼 1 結束；`--json` 給程式讀。

品牌同時寫進 PPTX 的佈景主題：`dk1`＝foreground、`lt1`＝background、`accent1`＝primary、`accent2`＝success、`accent3`＝warning、`accent4`＝danger、`accent5`＝secondary、`accent6`＝tertiary，標題字型＝headings、內文字型＝base，PowerPoint 的色票與字型選單就是品牌色與品牌字型。`deckstyle template -o brand.pptx` 輸出空的品牌範本，在 PowerPoint 裡手工做頁面時用同一套主題、母片與版面。

## 作者與中繼資料：`_quarto.yml`、`_metadata.yml`

越靠近文件的優先；物件逐鍵合併、陣列串接、純量由較近的一層覆蓋。和 Quarto 的差別（[Quarto 專案文件](https://quarto.org/docs/projects/quarto-projects.html)，2026-12-02 核對）：Quarto 串接陣列時去掉重複項，純量併進陣列時加進那個陣列；這裡只串接、純量一律覆蓋，作者另依姓名合併成一位。

```text
<專案根>/_quarto.yml            專案層：全專案共用的作者、單位與輸出位置
<專案根>/<目錄>/_metadata.yml   目錄層：這個目錄要加的作者（選用，可再往下一層）
<簡報目錄>/deck.yml             文件層：deck.yml 裡的 author、date、lang、lint、output-dir 最後合併
```

作者用 Quarto 的結構寫法；封面左下預設印兩行，姓名一行、單位一行：

```yaml
author:
  - name: 範例作者
    affiliation: 範例單位   # 字串或清單；也可寫 affiliations: [..., {name: ...}]
```

- 簡報讀 `author`、`date`、`lang`、`lint`、`output-dir`；Quarto 其餘的鍵（`format`、`bibliography`…）與作者的其他欄位（`email`、`orcid`…）忽略。`output-dir` 是唯一的例外：它是 Quarto 專案本身的設定，官方格式寫在 `project:` 底下（`project:\n  output-dir: _output`）而不是最上層，真實的 `_quarto.yml` 不會有最上層的 `output-dir`，這裡認的是 `project.output-dir`。
- 搜尋範圍是簡報目錄往上到含 `.git` 的目錄；找不到就只看簡報目錄自己，不會誤讀無關的上層檔案。
- 陣列是串接不是取代：下層加一位作者是在上層作者後面加人（小組報告用），同名的作者合併成一位。大綱與 `{{< meta author >}}` 排成一行時，相鄰且單位相同的作者併成一組：`範例單位 作者甲　作者乙`。
- `lang` 預設 `zh-TW`，標在所有文字與文件屬性。`lint.deny`／`lint.allow` 是白話命名檢查的專案專屬名單，也可以放在這幾層。
- `output-dir` 不設就用預設：輸出緊鄰簡報來源（`<簡報目錄>/_output/`），不需要知道專案結構，這是套件對外提供時唯一不必知道專案慣例就能用的預設。要讓輸出改成鏡射到專案根（例如與 Quarto 文件的 `_output/` 同一個慣例），在 `_quarto.yml` 的 `project:` 底下設一次 `output-dir: _output`（Quarto 官方格式），往下所有簡報的輸出都變成 `<專案根>/<output-dir>/<簡報目錄相對專案根的路徑>/`，不必逐份簡報重複宣告。
- `uv run deckstyle inspect deck/` 列出參與合併的檔案與合併後的結果。

### 在 deck.yml 取用其他鍵：`{{< meta 鍵 >}}`

課程名稱、專案代號這類每份簡報都會出現、又不該各寫一次的值，寫在分層設定裡，deck.yml 用 Quarto 官方的 meta 短代碼取用：

```yaml
# <課程>/_metadata.yml
course-name: 範例課程

# <課程>/deck/deck.yml（含短代碼的值要加引號，否則 YAML 把 { 當成對應表）
category: "{{< meta course-name >}}｜期末報告"
```

- 取的是 `_quarto.yml`／`_metadata.yml` 分層合併後的任一個鍵（不限上面五個），鍵照 YAML 原樣，`a.b` 取巢狀鍵；deck.yml 自己的鍵不是來源。
- 任何字串欄位都可用（`category`、頁面的 `ref`、區塊文字…），建置、大綱、預覽與 lint 看到的都是換好的文字。
- `{{< meta author >}}` 與 `{{< meta author-names >}}` 是例外：作者是清單，前者排成「單位 姓名」一行，後者只列姓名（都含 deck.yml 自己加的作者）。封面署名要接指導教授時用後者，作者就不必在 `meta` 重寫一次：`meta: "{{< meta author-names >}}\n指導教授　{{< meta advisor >}}"`。
- 找不到鍵或值不是字串、數字就報錯，不會把佔位字原樣印上投影片。

## 簡報內容：`deck.yml`

鍵用 kebab-case（`short-title`、`col-w`），讀進來後換成內部的 snake_case；只有一種寫法，沒有別名與相容形式。

- 最上層：`title`、`subtitle`、`category`、`short-title`、`slides` 必填；`output-file`、`meta`（封面左下署名，每行一段：第一行粗體墨色、其後輔助灰；預設印作者姓名與單位兩行）、`notes`（封面講稿）、`facts`（佔位符的供值函式）、`cover-figure`（分割封面的架構縮影，見下）、`legend`（每種顏色代表什麼，見下）選填；`author`、`date`、`lang`、`lint` 可來自分層設定。
- 每頁是一個 mapping，可用欄位依 `type`，寫了別的建置就停：`content`（預設）收 `title`、`blocks`（必填）與 `ref`、`lede`、`source`、`notes`；`divider` 收 `title`、`ref`、`sub`、`notes`；`closing` 收 `title`、`sub`、`meta`、`notes`。每個區塊是 `{block: 名稱, ...欄位}`，表格儲存格的語義高亮寫成 `[文字, green]`。
- 布林、整數與浮點照 YAML 1.2 的核心結構解析（[規格 10.3.2 節](https://yaml.org/spec/1.2.2/#1032-tag-resolution)，2026-12-02 核對），不是 PyYAML 預設的 1.1：`no`、`on` 是字串不是布林，`9:30` 是字串不是六十進位的 570，`010` 是十進位的 10。
- 由程式算的數字寫成 `{名稱}` 佔位，最上層宣告 `facts: 套件.模組:函式`（從建置環境匯入）或 `facts: 路徑.py:函式`（相對簡報目錄）。函式不帶參數、回傳 `{名稱: 文字}`；引擎解析 YAML 前把佔位符換成文字（可以是一段 YAML，如接在表頭後的一串表格列），規格用到卻沒供應、供應了卻沒用到都停下。數字只有一個來源，不另寫腳本產生或改寫 `deck.yml`。`{名稱}` 只認小寫英數與底線，`{block: x}` 這類流式對應不受影響。
- 編輯器補全與即時驗證：`uv run deckstyle schema spec -o spec.schema.json`，在 `deck.yml` 檔頭加 `# yaml-language-server: $schema=spec.schema.json`。schema 與建置時的驗證出自同一份欄位表。
- 圖片路徑相對於簡報目錄，缺檔就停，不留空框。

### 圖例：`legend`

整份宣告一次「哪個 `kind` 代表什麼」，每頁右上（眉標同一行）只列那一頁用到的幾項，不占內容區：

```yaml
legend:            # 寫的順序就是圖例的順序
  blue: 資料
  dark: 規則
  green: 程式
  white: 外部系統
```

- 項目由引擎看方框的 `kind` 決定，不逐頁寫；色塊照頁上的樣子畫（`blue_fill` 或帶 `fields` 的方框是淡底）。一頁只有一種有說明的顏色就不畫。
- 宣告了 `legend`，頁上的方框用到沒說明的語義色（含 `dark`）建置就停；`gray`、`white`、`solid_dark` 不強制。連線的 `kind` 另有線條樣式，不列進圖例。
- 同一頁的兩種方框太像也停（`design.yml` 的 `lint.legend-min-delta`）：深海軍藍的品牌，`blue` 的框線和 `dark` 分不出來，其中一種改用淡底 `blue_fill`。

### 分割封面：`cover-figure`

宣告 `cover-figure` 時封面改用 `Split Cover` 版面：眉標、標題、副標與署名留在左側 `frame.cover-split`（預設 60%），右側淡底面板（品牌的 `slate-lite`）畫一張架構縮影；不宣告就是全寬封面。版型由 `layout` 選：`layers`（預設，由上而下分層）或 `mapping`（左右兩欄的欄位對照）。右側面板窄，放不下由左到右的流程：流程用分層加 `link: down` 由上而下表達，橫向流程放內容頁的 `flow`、`flowchart`。

```yaml
cover-figure:
  layers:                                      # 由上而下，至少兩層
    - {tag: L4, note: 雲端, title: 跨廠派工與主檔, sub: 全廠僅一份}
    - {title: 工業安全隔離區, style: boundary}
    - tag: L3 / L2
      note: 廠內邊緣
      title: 斷網也能過站
      style: focus
      items: [{title: 過站判定, sub: 恢復後補送}, {title: 外掛模組, sub: 依產線擴充}]
    - {tag: L1 / L0, title: PLC 與產線設備}
```

- `tag` 寫層級代號；`note`、`sub` 與 `caption`（右下的等寬圖說，選填）補標題沒說的事，不寫標題的英文翻譯與圖號。

- 層的長相由內容決定，沒有尺寸參數：有 `note` 或 `sub` 的層分兩排（上排等寬小字左 `tag` 右 `note`，下排標題與靠右的 `sub`，放不下同一行就換到標題下一行）；只有 `tag` 與 `title` 的層壓成一列。
- `style: focus` 是焦點層：上排墨色實底反白，可帶 `items` 子方塊（`{title, sub}`）。子方塊預設並排、往下一層的箭頭對齊各子方塊；任一格放不下（照零折行檢查的估寬，三格約只放五個中文字）就整組改成一個一列直排，往下只有一支箭頭。
- `style: boundary` 是虛線框加斜線底紋的邊界，放置中的 `title`，左側可帶 `tag`（和其他層一起編號時用，不讓層號看起來跳號）；兩者會重疊就停下。
- 相鄰兩層之間預設畫雙向細箭頭。`link: both｜down｜up｜none` 改方向或不畫：寫在 `cover-figure` 是整張圖的預設，寫在某一層只改它與下一層之間（最後一層不寫）。有先後順序的流程寫 `down`，不用雙向箭頭。

欄位對照（`layout: mapping`）每列左右各一格、中間一支箭頭，至少兩列：

```yaml
cover-figure:
  layout: mapping
  headers: [現場資料, 判定項目]                 # 兩欄的欄名，選填
  rows:
    - {left: 機台碼, right: 站別核對}
    - {left: 工單碼, left-sub: 一單一碼, right: 撞單攔截, style: focus}
    - {left: 完工時間, right: 工時結算, link: both}
```

- 每列 `left`、`right` 必填，`left-sub`、`right-sub` 是第二行小字；`style: focus` 的列墨色實底反白。
- 箭頭預設向右；`link: right｜left｜both｜none` 寫在 `cover-figure` 或單列。
- 每欄寬約 1.6 in，格內標題約放七個中文字，超過由零折行檢查回報。

兩種版型共通：

- 整張圖在頁高內垂直置中。放不下時引擎先縮層距或列距，再往上移讓出圖說；仍放不下就停下，改成減少層數、子方塊或列數。
- 顏色只用品牌的墨色與中性灰，不用語義色。`deckstyle outline` 一併列出圖上的文字與非預設的連線方向。
- 代號、說明與圖說用品牌 `typography.monospace`（沒寫就用內文的英數字型），中文與其餘文字用主題字型。
- 左側欄寬只有 60%：標題與副標更容易超過一行，照零折行 lint 改寫或用明確換行斷句。

## 設計參數：`design.yml`

版面（版心、區塊間距、資料來源列、頁尾）、頁框幾何（各種頁面的標題、副標與署名位置）、字級與行高（字級表在 `scale`，頁面框架的在 `type`，各區塊自己的在 `blocks`，都寫字級表的階名，依欄數分階的寫成清單；封面的架構縮影寫數字，不跟字級表）、區塊高度上限、轉場（預設 `none`）、頁尾開關（`page.footer`）、線寬與圓角（含表格格線）、lint 門檻。區塊裡的間距、內距與列高也在這裡，依用途分節（`gaps`、`box`、`diagram`、`plot`、`cover`…），每個值的意義寫在旁邊的註解；模組裡只留對齊用的微調與佈局演算法的成本。載入時逐項驗證：缺鍵、未知鍵、型別與版面關係（`left < right`、`side-w + side-gap` 小於內容寬…）不合就停下並指出位置。改這裡就改全部簡報，改完重建要交付的簡報，並重測字數上限（見 [patterns.md](patterns.md)）。

## 匯出 PDF：PowerPoint 優先，其次 LibreOffice

`deckstyle build --pdf` 與 `deckstyle preview` 先選定一個匯出程式，只跑它一次。桌面版 Microsoft PowerPoint 另存的 PDF 與投影所見一致（向量、字型內嵌、圓角形狀照原樣），有裝就用它；沒有 PowerPoint 的機器（含 Linux）才用 LibreOffice。環境變數 `DECKSTYLE_PDF_BACKEND`（`auto`｜`powerpoint`｜`libreoffice`，預設 `auto`）可指定，寫錯值就停。兩者都在簡報旁複製一份唯一檔名的副本，只開、只轉這份副本，再刪掉；使用者開著的簡報（含同名的）不受影響。同時匯出的行程以檔案鎖輪流；等檔案鎖與跑匯出程式各自上限 180 秒（`export.py` 的 `EXPORT_TIMEOUT_S`）。

| 匯出程式 | 平台與驅動方式 | 怎麼判斷有裝 |
| :--- | :--- | :--- |
| PowerPoint | macOS：AppleScript（`osascript`）；第一次執行時系統會詢問是否允許控制 PowerPoint | 問 Launch Services（不啟動它） |
| PowerPoint | Windows：Windows PowerShell 的 COM 自動化（`PowerPoint.Application`；`Presentations.Open` 以唯讀、不開視窗開檔，`SaveAs` 的格式 32 是 `ppSaveAsPDF`，[Microsoft Learn](https://learn.microsoft.com/en-us/office/vba/api/powerpoint.ppsaveasfiletype)，2026-12-02 核對）；網頁版不能自動化 | 登錄檔有沒有這個 COM 類別 |
| LibreOffice | 任何平台：`soffice --headless --convert-to pdf`，另用一份暫存的使用者設定檔，使用者開著 LibreOffice 也不受影響；macOS 另以 `SAL_USE_VCLPLUGIN=osx` 指定原生繪圖後端：2026-12-01 在 macOS 實測，不指定時匯出的 PDF 內嵌的是 LibreOffice 自帶的 DejaVu 等字型、中文成了方框，指定後內嵌的是已安裝的品牌字型；官方文件只說這個變數選擇繪圖外掛，沒寫無頭模式的預設（2026-12-02 核對） | 先找 PATH，再找安裝程式的預設位置 |

- PowerPoint 裝了卻匯出失敗（卡在對話框、檔案壞掉）就照實停下，訊息帶它的錯誤（AppleScript 錯誤碼或 COM 的 HRESULT），卡在對話框、PowerPoint 忙碌或沒裝桌面版這幾類附處置；不改用 LibreOffice，免得默默產出字型與形狀都不同的 PDF。兩個都沒有時以結束碼 2 停下，說明這個平台要裝什麼，`.pptx` 照常產出。
- 匯出後先確認品牌字型真的內嵌（`pdffonts.substituted`）：簡報用到的佈景主題字型（有中日韓字才查 ea、有英數字才查 latin）沒出現在 PDF 的字型資源裡，就是匯出程式找不到、悄悄換成別的（PowerPoint 換成 Arial 或系統黑體、LibreOffice 缺字留空白），畫面照樣出得來、版面卻不是品牌的樣子。此時刪掉那份 PDF、點名缺的字型並說明這台怎麼安裝，`.pptx` 照常產出。數學符號與少數字元另用別的字型（如 CambriaMath）不算。PowerPoint 卡住的處置另附一條近似的出路：`DECKSTYLE_PDF_BACKEND=libreoffice`，並說明字型與圓角形狀可能不同。
- 匯出被強制中止（行程被殺、斷電）會留下副本：下次匯出前先清掉同資料夾裡超過 `_STALE_AFTER_S`（等鎖加匯出上限的兩倍多一點）的 `deckstyle-export-*` 檔案；PowerPoint 裡還開著的這種檔名的簡報也在持有檔案鎖時先關掉（只有 deckstyle 會建這種檔名），免得新匯出卡在它後面。
- 另存後引擎就地瘦身 PDF 的內嵌字型：PowerPoint for Mac 把 OpenType（CFF）字型的子集連同整套共用字形程式（subroutine）一起嵌入、每頁各一份。2026-12-01 實測一份 19 頁、用 Noto Sans CJK 的簡報匯出 13.4 MB；展開共用程式（desubroutinize）後只留用到字形的輪廓，同一份降到 558 KB，19 頁逐點相同。TrueType 與讀不了的字型原樣保留。
- `preview` 另需 poppler 的 `pdftoppm` 轉逐頁 PNG。`deckstyle doctor` 回報這台會用哪個匯出程式、`pdftoppm` 在哪裡。
- LibreOffice 與 `pdftoppm` 去哪裡找（PATH 上的名稱、各平台安裝程式的預設位置，如 macOS 的 `LibreOffice.app`、Windows 的 Program Files 與 winget 的 Links）、各平台執行時要加的環境變數，以及缺了怎麼裝，都寫在引擎的資料檔 `deckstyle/platforms.yml`（PATH 找不到時，到各平台列的目錄找同樣的名稱；Windows 照 `PATHEXT` 試副檔名）；程式碼不寫死路徑與安裝指令，要多找一個位置改這份資料檔。
- Windows 這條路徑以單元測試鎖住送出的 PowerShell 腳本與參數，於 2026-12-01 尚未在 Windows 實機上跑過。

## 根目錄說明

每個專案根 `README.md` 的「簡報與專論」是同一份。文字由 `deckstyle readme` 產生：一個指令區塊，路徑取自 `project.render` 與每一份 `deck.yml`，產出位置只寫一次。指令依倉庫實況填：

- **渲染文件的指令**：倉庫根沒有 `_quarto.yml` 時只列簡報指令，說明裡不提 Quarto 與 XeLaTeX，產出位置寫成各簡報目錄的 `_output/`。有的話預設 `quarto render`。整個專案不能直接 `quarto render`（例如簡報目錄的 `.qmd` 會被編錯、要走自己的建置腳本）時，在專案層 `_quarto.yml` 最上層宣告一行指令；Quarto 把最上層的自訂鍵當成中繼資料，不影響渲染（1.11.9 於 2026-12-08 實測 `quarto inspect` 與 `render` 都照常）。

  ```yaml
  deckstyle:
    render-command: ./scripts/build render
  ```

- **`deckstyle` 的前綴**：每份簡報往上（到專案根）最近一份宣告 deckstyle 依賴的 `pyproject.toml`（`project.dependencies`、`[tool.uv.sources]`，或它本身就是 deckstyle）決定。它在專案根就是 `uv run`；在子目錄（如 `slides/`）就是 `uv run --project slides`，仍在倉庫根執行，簡報路徑照樣相對倉庫根。還沒有簡報時，用根目錄或倉庫裡唯一的那份。
- **佔位數字**：有 `deck.yml` 宣告 `facts` 才說明數字由它供應。

```bash
uv run deckstyle readme --write    # 寫進 README.md 的 deckstyle:readme 標記，並在 .gitignore 補上 _output/
uv run deckstyle readme --check    # 結束碼 0：說明與倉庫一致、project.output-dir 是 _output、.gitignore 有 _output/
```

引擎掛在子專案時，這兩行同樣加 `--project <子目錄>`。`--json` 另列渲染指令（`render_command`）與說明裡的每一行指令（`commands`）。

標記以外的 README 不動。標記以內只由 `--write` 更新；改了簡報目錄、`project.render`、`deckstyle.render-command`、建置環境或 `facts` 宣告之後再跑一次。`--check` 結束碼 1 是說明過期或輸出目錄還不是 `_output`，結束碼 2 是標記不成對、`deckstyle.render-command` 不是一行指令或找不到專案根。
