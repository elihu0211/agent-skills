# 簡報內容：`deck.yml`

- **最上層**：`title`、`subtitle`、`category`、`short-title`、`slides` 必填。選填 `output-file`、`meta`（封面左下署名，每行一段；預設印作者姓名與單位；對外簡報不署名寫 `meta: ""`）、`notes`（封面講稿）、`facts`、`cover-figure`、`legend`；`author`、`date`、`lang`、`lint` 可來自分層設定（[declarations.md](declarations.md)）。
- **每頁**：內容頁收 `title`、`blocks`（必填）與 `ref`、`lede`、`source`、`notes`，區塊寫成 `{block: 名稱, ...欄位}`（[patterns.md](patterns.md)）。`type: divider` 收 `title`、`ref`、`sub`、`notes`；`type: closing` 收 `title`、`sub`、`meta`、`notes`。寫了別的欄位建置就停。
- **YAML 的布林與數字照 1.2 的核心結構**（[規格 10.3.2 節](https://yaml.org/spec/1.2.2/#1032-tag-resolution)）：`no`、`on` 是字串，`9:30` 是字串，`010` 是 10。
- **圖片路徑**相對於簡報目錄，缺檔就停。
- **編輯器補全**：在 `deck.yml` 檔頭加 `# yaml-language-server: $schema=spec.schema.json`，這份 Schema 怎麼產生見 [SKILL.md](../SKILL.md)〈除錯〉。

## 程式供應的數字：`facts`

會變動的數字寫成 `{名稱}` 佔位，最上層宣告供值的函式：

```yaml
facts: values.py:values        # 相對簡報目錄的檔案；也可寫「套件.模組:函式」
title: 試點攔下全部 {blocked} 次撞單
```

函式不帶參數，回傳 `{名稱: 文字}`。引擎解析 YAML 前先代換，所以文字也可以是一段 YAML（如一串表格列）；規格用到卻沒供應、供應了卻沒用到都停下。`{名稱}` 只認小寫英數與底線。建置會執行這個函式，只在信任的專案使用。

## 圖例：`legend`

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

## 分割封面：`cover-figure`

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
