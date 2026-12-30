# 宣告：品牌、作者、簡報內容與設計參數

簡報由四份宣告決定外觀與內容，各管一件事。前兩份沿用 Quarto 的官方格式，Quarto 文件與簡報讀同一份，顏色、字型與署名不必維護兩套。

## 目錄

1. [四份宣告](#四份宣告)
2. [品牌：`_brand.yml`](#品牌_brandyml)
3. [作者與中繼資料：`_quarto.yml`、`_metadata.yml`](#作者與中繼資料_quartoyml_metadatayml)
4. [簡報內容：`deck.yml`](#簡報內容deckyml)
5. [設計參數：`design.yml`](#設計參數designyml)
6. [匯出 PDF](#匯出-pdf)
7. [根目錄說明](#根目錄說明)

## 四份宣告

| 要宣告什麼 | 檔案 | 格式 |
| :--- | :--- | :--- |
| 品牌：色票、語義色、字型 | 專案根的 `_brand.yml` | Quarto 的 [brand.yml](https://quarto.org/docs/authoring/brand.html) |
| 作者、日期、語言、lint 名單 | 專案根的 `_quarto.yml`，往下各層的 `_metadata.yml` | Quarto 的專案中繼資料，分層合併（與 Quarto 的差別見下） |
| 簡報內容 | 簡報目錄的 `deck.yml` | YAML，鍵用 kebab-case，附 JSON Schema |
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

## 簡報內容：`deck.yml`

- **最上層**：`title`、`subtitle`、`category`、`short-title`、`slides` 必填。選填 `output-file`、`meta`（封面左下署名，每行一段；預設印作者姓名與單位；對外簡報不署名寫 `meta: ""`）、`notes`（封面講稿）、`facts`、`cover-figure`、`legend`；`author`、`date`、`lang`、`lint` 可來自分層設定。
- **每頁**：內容頁收 `title`、`blocks`（必填）與 `ref`、`lede`、`source`、`notes`，區塊寫成 `{block: 名稱, ...欄位}`（[patterns.md](patterns.md)）。`type: divider` 收 `title`、`ref`、`sub`、`notes`；`type: closing` 收 `title`、`sub`、`meta`、`notes`。寫了別的欄位建置就停。
- **YAML 的布林與數字照 1.2 的核心結構**（[規格 10.3.2 節](https://yaml.org/spec/1.2.2/#1032-tag-resolution)）：`no`、`on` 是字串，`9:30` 是字串，`010` 是 10。
- **圖片路徑**相對於簡報目錄，缺檔就停。
- **編輯器補全**：`uv run deckstyle schema spec -o spec.schema.json`，在 `deck.yml` 檔頭加 `# yaml-language-server: $schema=spec.schema.json`。

### 程式供應的數字：`facts`

會變動的數字寫成 `{名稱}` 佔位，最上層宣告供值的函式：

```yaml
facts: values.py:values        # 相對簡報目錄的檔案；也可寫「套件.模組:函式」
title: 試點攔下全部 {blocked} 次撞單
```

函式不帶參數，回傳 `{名稱: 文字}`。引擎解析 YAML 前先代換，所以文字也可以是一段 YAML（如一串表格列）；規格用到卻沒供應、供應了卻沒用到都停下。`{名稱}` 只認小寫英數與底線。建置會執行這個函式，只在信任的專案使用。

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
- 同一頁的兩種方框太像也停：主色是深藍的品牌，`blue` 的框線和 `dark` 分不出來，其中一種改用淡底 `blue_fill`。

### 分割封面：`cover-figure`

宣告 `cover-figure` 時，封面的文字留在左側，右側淡底面板畫一張架構縮影。版型由 `layout` 選：`layers`（預設，由上而下分層）或 `mapping`（左右兩欄的欄位對照）。面板窄，流程用分層加 `link: down` 由上而下表達，橫向流程放內容頁。

```yaml
cover-figure:
  layers:                                      # 由上而下，至少兩層
    - {tag: L4, note: 雲端, title: 工單與主檔, sub: 全廠僅一份}
    - {title: 工業安全隔離區, style: boundary}
    - tag: L3 / L2
      note: 廠內邊緣
      title: 斷網也能過站
      style: focus
      items: [{title: 過站判定, sub: 恢復後補送}, {title: 外掛模組, sub: 依產線擴充}]
    - {tag: L1 / L0, title: PLC 與產線設備}
```

- `tag` 寫層級代號，`note`、`sub` 與 `caption`（右下的圖說）補標題沒說的事，不寫標題的英文翻譯與圖號。有 `note` 或 `sub` 的層分兩排，只有 `tag` 與 `title` 的層壓成一列。
- `style: focus` 是焦點層，墨色反白，可帶 `items` 子方塊；並排放不下就改成直排（標題兩格並排最多九個中文字，三格五個）。
- `style: boundary` 是虛線框的邊界，標題置中。
- 相鄰兩層預設畫雙向箭頭。`link: both｜down｜up｜none` 寫在 `cover-figure` 是整張圖的預設，寫在某一層只改它與下一層之間。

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

- 每列 `left`、`right` 必填，一格最多七個中文字；`left-sub`、`right-sub` 是第二行小字。
- 箭頭預設向右；`link: right｜left｜both｜none` 寫在 `cover-figure` 或單列。

圖只用墨色與中性灰，不用語義色。放不下時引擎先縮間距，仍放不下就停：減少層數、子方塊或列數。左側只剩六成寬，標題與副標更容易超過一行，縮短或用明確換行斷句。

## 設計參數：`design.yml`

版心、字級表、間距、線寬、區塊高度上限、圖解與統計圖的佈局、連線樣式、轉場、頁尾與 lint 門檻，每個值的意義寫在旁邊的註解。載入時逐項驗證，缺鍵、未知鍵、型別或版面關係不合就停下並指出位置。

它在引擎裡，改這裡就改全部簡報，而且技能更新會覆蓋：專案要自己的版面就複製一份引擎再改。改完跑 `uv run deckstyle theme`、重建要交付的簡報，並重測字數上限（[patterns.md](patterns.md)〈字數上限速查表〉）。

## 匯出 PDF

`deckstyle build --pdf` 與 `deckstyle preview` 先選定一個匯出程式，只跑它一次：有桌面版 PowerPoint 就用它，與投影所見一致；沒有才用 LibreOffice。環境變數 `DECKSTYLE_PDF_BACKEND`（`auto`｜`powerpoint`｜`libreoffice`）可指定。

| 匯出程式 | 平台與驅動方式 |
| :--- | :--- |
| PowerPoint | macOS 用 AppleScript，第一次執行時系統會詢問是否允許控制 PowerPoint；Windows 用 PowerShell 的 COM 自動化，另存格式是 [`ppSaveAsPDF`](https://learn.microsoft.com/en-us/office/vba/api/powerpoint.ppsaveasfiletype)。網頁版不能自動化 |
| LibreOffice | 任何平台，`soffice --headless --convert-to pdf`，另用一份暫存的使用者設定檔 |

- **不動使用者開著的簡報**：在簡報旁複製一份唯一檔名的副本，只開、只轉這份再刪掉；多個行程以檔案鎖輪流。匯出被強制中止留下的副本，下次匯出時清掉。
- **失敗就停，不換另一個程式**：PowerPoint 裝了卻匯出失敗（卡在對話框、檔案壞掉）時帶著它的錯誤停下，不默默改用 LibreOffice 產出另一種樣子的 PDF；要改用就自己指定環境變數。`.pptx` 照常產出。
- **Windows 的 CFF 字型**：PowerPoint for Windows 匯出 PDF 時用不了 CFF 外框的 `.otf`（如 Noto Sans CJK TC 官方版），引擎會轉出 TrueType 版（家族名加「TT」、放在 `%LOCALAPPDATA%/deckstyle/fonts`、登錄成使用者字型），只有匯出用的副本改指它，交付的 `.pptx` 不變；第一次匯出多花約一分鐘。
- **確認字型真的內嵌**：投影片上的文字實際套用的字型（含從版面、母片與佈景主題繼承的，依字元分英數與中日韓）沒出現在 PDF 裡，代表匯出程式換了別的字型；此時刪掉那份 PDF 並點名缺的字型。
- **瘦身內嵌字型**：PowerPoint for Mac 把 OpenType（CFF）字型的共用字形程式整套嵌進每一頁的子集，引擎匯出後只留用到的輪廓，畫面不變、檔案小很多。
- `preview` 另需 poppler 的 `pdftoppm`。各平台到哪裡找外部工具、執行時要加什麼環境變數、缺了怎麼裝，都寫在引擎的 `deckstyle/platforms.yml`，要多找一個位置改這份資料檔。

驗證狀態：macOS 的 PowerPoint 路徑於 2026-12-22 實測（品牌字型內嵌）。LibreOffice 路徑最後一次實測是 2026-12-08（26.8，macOS），2026-12-22 這台機器沒有安裝、未重測。Windows 路徑只有單元測試鎖住送出的指令，沒有在實機跑過。

## 根目錄說明

每個專案根 `README.md` 的「簡報與專論」是同一份。文字由 `deckstyle readme` 產生：一個指令區塊，路徑取自 `project.render` 與每一份 `deck.yml`，產出位置只寫一次。指令依倉庫實況填：

- **渲染文件的指令**：有 Quarto 文件（根目錄的 `_quarto.yml` 宣告了 `project.render` 或 `deckstyle.render-command`，或倉庫裡找得到 `.qmd`）才列，預設 `quarto render`；沒有文件時只列簡報指令，不提 Quarto 與 XeLaTeX。專案要走自己的建置腳本時，在專案層 `_quarto.yml` 最上層宣告一行指令；Quarto 把最上層的自訂鍵當成中繼資料，不影響渲染（2026-12-08 以 1.11.9 實測）。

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
