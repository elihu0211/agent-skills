# 宣告：品牌、作者與設計參數

簡報由四份宣告決定外觀與內容，各管一件事。前兩份沿用 Quarto 的官方格式，Quarto 文件與簡報讀同一份，顏色、字型與署名不必維護兩套。

## 目錄

1. [四份宣告](#四份宣告)
2. [品牌：`_brand.yml`](#品牌_brandyml)
3. [作者與中繼資料：`_quarto.yml`、`_metadata.yml`](#作者與中繼資料_quartoyml_metadatayml)
4. [設計參數：`design.yml`](#設計參數designyml)
5. [匯出 PDF](#匯出-pdf)
6. [根目錄說明](#根目錄說明)

## 四份宣告

| 要宣告什麼 | 檔案 | 格式 |
| :--- | :--- | :--- |
| 品牌：色票、語義色、字型 | 專案根的 `_brand.yml` | Quarto 的 [brand.yml](https://quarto.org/docs/authoring/brand.html) |
| 作者、日期、語言、lint 名單 | 專案根的 `_quarto.yml`，往下各層的 `_metadata.yml` | Quarto 的專案中繼資料，分層合併（與 Quarto 的差別見下） |
| 簡報內容 | 簡報目錄的 `deck.yml`（[deck-yml.md](deck-yml.md)） | YAML，鍵用 kebab-case，附 JSON Schema |
| 版面、字級、區塊高度、lint 門檻 | 引擎內的 `deckstyle/design.yml` | YAML，載入時逐項驗證 |

## 品牌：`_brand.yml`

找法：從簡報目錄往上取最近的一份 `_brand.yml`（或 `_brand.yaml`、`_brand/_brand.yml`、`_brand/_brand.yaml`），到含 `.git` 的專案根為止；找不到就報錯。子目錄另放一份時簡報用近的那份；Quarto 讀的是專案根的 `_brand.yml` 或 `brand:` 鍵指定的路徑（[brand.yml 文件](https://quarto.org/docs/authoring/brand.html)，2026-12-22 核對），所以只在根目錄放一份時兩者一致。

色票與語義色：

- **必填七個基準色**：`color.palette` 的 `ink`、`white`、`slate`、`blue`、`green`、`amber`、`rose`，值寫 `"#RRGGBB"`（或 `#RGB`），缺了載入時就擋。沒寫 `amber` 時依序借用 `orange`、`yellow` 的值。
- **`indigo`（認證／安全）選填**：沒寫時依序借用 `purple`、`blue`，順序與 `build-quarto-docs` 的 `tikz-styles.tex` 相同。
- **其餘色階沒寫就推導**，寫了就用寫的：`paper`（投影片底色）、`slate-lite`／`-rule`／`-wash`（淺底與細線）、`slate-mute`（輔助小字）、`slate-dim`（圖表裡淡化的資料），以及每個語義色的 `-lite`（淡底）與 `-text`（白底小字）。推導時由淺往深調到對比達標；混色比例在 `deckstyle/brand.py`，結果用 `uv run deckstyle theme` 看。
- **語義色**：`foreground`、`background`、`primary`、`secondary`、`tertiary`、`success`、`warning`、`danger`、`light`、`dark`、`link`，寫色票名稱或 `#RRGGBB`；沒寫的依序取 `ink`、`white`、`blue`、`slate`、`slate-lite`、`green`、`amber`、`rose`、`slate-wash`、`ink`、`blue-text`。`background` 是 Quarto 文件的紙張底色（Typst 拿它填整頁），投影片另用色票 `paper`。
- `typography`：字型分角色宣告，見下方〈字型角色〉。

引擎畫投影片時讀色票的色族，`kind` 與色族同名，只有 `red` 對到 `rose`。語義色只寫進佈景主題的槽（[engine.md](engine.md)〈PPTX 範本〉）：把 `danger` 改成別的色碼，PowerPoint 的色票變了，`kind: red` 的卡片不變；要改卡片就改 `rose`。

### 字型角色

| 角色 | 鍵 | 用在哪裡 | 沒寫時 |
| :--- | :--- | :--- | :--- |
| 標題 | `typography.headings` | 佈景主題的 major 字型：投影片標題、封面、分隔頁與結語頁的大標 | 同 `base` |
| 內文 | `typography.base`（必填） | minor 字型：其餘所有文字，含表格與圖表 | 載入時報錯 |
| 等寬 | `typography.monospace` | 封面架構縮影的層級代號與圖說（佈景主題沒有等寬字型，寫在文字上） | 內文的英數字型 |

- 標題與內文寫「英數字型, 中文字型」（如 `Source Sans 3, Noto Sans CJK TC`）：第一個用在英數、第二個用在中文，只寫一個就共用。只看位置，不從字型名稱猜哪個是中文，與 `build-quarto-docs` 的品牌濾鏡同一條規則。也可照 brand.yml 寫成 `{family: ..., weight: ...}`。等寬只取第一個家族。
- `typography.fonts` 列出用到的家族（系統安裝的寫 `source: system`）；Quarto 文件據此載入字型，`deckstyle doctor` 也一併檢查。
- 邏輯與集合符號（∀、∃、∧、≡ 等）品牌字型大多沒有：引擎存檔前把它們指名為 Cambria Math（隨 Office 安裝）。要換一套，在 `typography.fonts` 加一套名稱以 Math 結尾的字型（如 `STIX Two Math`）。
- **PPTX 不內嵌字型**：`.pptx` 只記字型家族名稱，檢視、投影與匯出的機器都要裝同一套；沒裝的會被換成替代字型，字寬一變，折行檢查的結論就失準。要給沒裝字型的人看，給匯出的 PDF（字型內嵌在 PDF 裡）。PowerPoint 自己的內嵌選項是使用者存檔時的設定（[Microsoft 說明](https://support.microsoft.com/en-us/office/fonts/benefits-of-embedding-custom-fonts)，2026-12-22 核對），引擎不替你開。
- `uv run deckstyle doctor` 比對上面每個角色與 `typography.fonts` 的每個家族是否已安裝，並回報會用哪個程式匯出 PDF、能不能預覽；缺字型時列出裝法並以結束碼 1 結束，`--json` 給程式讀。

## 作者與中繼資料：`_quarto.yml`、`_metadata.yml`

越靠近文件的優先；物件逐鍵合併、陣列串接、純量由較近的一層覆蓋。和 Quarto 的差別（[Quarto 專案文件](https://quarto.org/docs/projects/quarto-projects.html)，2026-12-22 核對）：Quarto 串接陣列時去掉重複項，純量併進陣列時加進那個陣列；這裡只串接、純量一律覆蓋，作者另依姓名合併成一位。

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

- 簡報讀 `author`、`date`、`lang`、`lint` 與 `project.output-dir`；其餘的鍵與作者的其他欄位（`email`、`orcid`…）忽略。
- 搜尋範圍是簡報目錄往上到含 `.git` 的目錄；沒有 `.git` 就只看簡報目錄自己。
- 陣列是串接不是取代：下層加一位作者是在上層作者後面加人（小組報告用），同名的作者合併成一位。大綱與 `{{< meta author >}}` 排成一行時，相鄰且單位相同的作者併成一組：`範例單位 作者甲　作者乙`。
- `lang` 預設 `zh-TW`，標在所有文字與文件屬性。`lint.deny`／`lint.allow` 是白話命名檢查的專案專屬名單，也可以放在這幾層。
- 輸出位置預設在簡報旁（`<簡報目錄>/_output/`）。在 `_quarto.yml` 的 `project:` 底下寫 `output-dir: _output`，就改放到 `<專案根>/_output/<簡報目錄的相對路徑>/`，與 Quarto 文件的產出放在一起。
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

## 設計參數：`design.yml`

版心、字級表、間距、線寬、區塊高度上限、圖解與統計圖的佈局、連線樣式、轉場、頁尾與 lint 門檻，每個值的意義寫在旁邊的註解。載入時逐項驗證，缺鍵、未知鍵、型別或版面關係不合就停下並指出位置。

它在引擎裡，改這裡就改全部簡報，而且技能更新會覆蓋：專案要自己的版面就複製一份引擎再改。改完跑 `uv run deckstyle theme`、重建要交付的簡報，並重測字數上限（[patterns.md](patterns.md)〈字數上限速查表〉）。

## 匯出 PDF

`deckstyle build --pdf` 與 `deckstyle preview` 先選定一個匯出程式，只跑它一次：有桌面版 PowerPoint 就用它，與投影所見一致；沒有才用 LibreOffice。環境變數 `DECKSTYLE_PDF_BACKEND`（`auto`｜`powerpoint`｜`libreoffice`）可指定。

| 匯出程式 | 平台與驅動方式 |
| :--- | :--- |
| PowerPoint | macOS 用 AppleScript，第一次執行時系統會詢問是否允許控制 PowerPoint；Windows 用 PowerShell 的 COM 自動化，另存格式是 [`ppSaveAsPDF`](https://learn.microsoft.com/en-us/office/vba/api/powerpoint.ppsaveasfiletype)。網頁版不能自動化 |
| LibreOffice | 任何平台，`soffice --headless --convert-to pdf`，另用一份暫存的使用者設定檔 |

- **失敗就停，不換另一個程式**：PowerPoint 裝了卻匯出失敗（卡在對話框、檔案壞掉）時帶著它的錯誤停下，不默默改用 LibreOffice 產出另一種樣子的 PDF；要改用就自己指定環境變數。`.pptx` 照常產出。
- **Windows 的 CFF 字型**：PowerPoint for Windows 匯出 PDF 時用不了 CFF 外框的 `.otf`（如 Noto Sans CJK TC 官方版），引擎會轉出 TrueType 版（家族名加「TT」、放在 `%LOCALAPPDATA%/deckstyle/fonts`、登錄成使用者字型），只有匯出用的副本改指它，交付的 `.pptx` 不變；第一次匯出多花約一分鐘。
- **確認字型真的內嵌**：投影片上的文字實際套用的字型（含從版面、母片與佈景主題繼承的，依字元分英數與中日韓）沒出現在 PDF 裡，代表匯出程式換了別的字型；此時刪掉那份 PDF 並點名缺的字型。
- `preview` 另需 poppler 的 `pdftoppm`。各平台到哪裡找外部工具、執行時要加什麼環境變數、缺了怎麼裝，都寫在引擎的 `deckstyle/platforms.yml`，要多找一個位置改這份資料檔。

實測：macOS PowerPoint 2026-12-22；Windows PowerPoint 2026-12-26（Microsoft 365 版本 16.0.17932），只實測字型內嵌；LibreOffice 2026-12-08（26.8，macOS）。

## 根目錄說明

`deckstyle readme` 依倉庫現況產生根 `README.md` 的「簡報與專論」說明；增刪簡報目錄或改了渲染設定就再跑一次，選項見 `deckstyle readme --help`。

```bash
uv run deckstyle readme --write    # 寫進 README.md 的 deckstyle:readme 標記（標記以外不動），並在 .gitignore 補上 _output/
uv run deckstyle readme --check    # 核對說明有沒有過期
```

有 Quarto 文件（根目錄的 `_quarto.yml` 宣告了 `project.render`、`deckstyle.render-command`、`format` 或 `default` 以外的 `project.type`，或倉庫裡找得到 `.qmd`）才列渲染指令，預設 `quarto render`；專案要走自己的建置腳本時，在 `_quarto.yml` 最上層宣告：

```yaml
deckstyle:
  render-command: ./scripts/build render
```
