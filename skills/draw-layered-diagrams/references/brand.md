# 品牌：顏色與字型從哪裡來

分層圖的顏色與字型只有一個來源：專案的 `_brand.yml`（[Quarto brand.yml](https://quarto.org/docs/authoring/brand.html)），文件、簡報與圖讀同一份。引擎裡沒有色碼、色階表或字型名稱；規格只寫色族名稱（`blue`、`gray`…），實際顏色由品牌換算。

## 找哪一份品牌

從規格所在目錄往上，用第一份 `_brand.yml`（或 `_brand.yaml`、`_brand/_brand.yml`、`_brand/_brand.yaml`），上到專案根（含 `.git` 的目錄）為止；`build-deck` 也這樣找。Quarto 自己只認專案根（`_quarto.yml` 旁）那一份，或 `brand:` 指定的路徑，不往上也不往下找（[Quarto brand 文件](https://quarto.org/docs/authoring/brand.html)，2026-12-02 核對）。所以品牌只放在專案根時，三者讀到同一份；子目錄另放 `_brand.yml` 時，分層圖會用子目錄那份、Quarto 不會。專案根之外的品牌不讀，免得用到別的專案的顏色。

都找不到時才用技能附的 [`../assets/_brand.yml`](../assets/_brand.yml)：它讓技能的範例與測試在任何機器上都畫得出來，是備用的品牌檔，不是程式裡的第二套色票。專案要自己的顏色就在專案根放 `_brand.yml`，不要改技能裡這份。`draw.py --doctor [目錄]` 印出實際用的是哪一份。

## 品牌要有的色票

| 色票 | 用在哪裡 | 缺了 |
| --- | --- | --- |
| `ink` | 標題、方塊標題、結論 | 每張圖都擋下 |
| `slate` | 副標字色；`gray` 色族的基準色 | 每張圖都擋下 |
| `slate-mute` | 說明字（方塊第三行、層名面板附註） | 由 `slate` 與 `white` 混出 |
| `white` | 畫布與方塊底色；混色的基準 | 每張圖都擋下 |
| 色族的基準色（下表） | 用到該色族的圖 | 只擋用到它的圖 |

規格的色族對到品牌色票的名稱：`gray` → `slate`，其餘同名（`rose`、`blue`、`purple`、`teal`、`yellow`、`orange`、`green`）。品牌沒有同名色票時退到相近的色票：`purple` 退到 `indigo`，`yellow` 與 `orange` 都退到 `amber`，所以只有 `amber` 的品牌裡 `yellow` 與 `orange` 是同一色。相鄰兩層換算成同一色就分不出層界：因為退到同一色票以 `brand` 擋下（補上缺的色票，或換色族），規格本身寫了同一個色族以 `layout` 擋下。每個色族可另加 `<名稱>-lite`（層名面板底色）與 `<名稱>-text`（字色）。

規格用了品牌沒有的色族（連退路的色票也沒有）時以 `brand` 規則擋下，訊息點名要補的色票，例如 `補上 purple: "#RRGGBB"（可另加 purple-lite、purple-text）`。補在專案 `_brand.yml` 的 `color.palette`；也可以把規格改用品牌已有的色族。

## 色族怎麼換算

品牌沒寫 `<名稱>-lite`、`<名稱>-text` 時由基準色換算，字色對面板底色的對比不足會自動加深，所以亮黃這類淺色不必另配 `-text`。各角色與比例見 [`../assets/design.yml`](../assets/design.yml) 的 `color`。

## 字型

`typography.base` 是整張圖的字型，`typography.headings` 是圖的標題與副標（沒寫就同 `base`）；`typography.monospace` 不讀，圖裡沒有程式碼類的字。值照 CSS `font-family` 以逗號分隔，可寫字串或 `{family: …}`，引擎轉成字型組並在最後補通用家族 `sans-serif`，例如 `"Source Sans 3, Noto Sans CJK TC"` 變成 `'Source Sans 3','Noto Sans CJK TC',sans-serif`。品牌沒寫字型就用瀏覽器預設的 `sans-serif`。

溢字守門的估寬只看字元類別，換字型不改版面；字句緊貼上限時出圖後要目視。

截圖時瀏覽器只用這台機器裝了的字型，沒裝就換成別的字型，畫出的 PNG 會和別台機器不同（內容指紋看的是 SVG，不會因此過期）。出圖的機器先跑 `draw.py --doctor`：品牌 `base` 與 `headings` 指名的每個字型家族都要裝好，缺了以結束碼 `1` 列出；比對的是字型檔 name 表裡的家族名稱（CSS `font-family` 比的就是它）。

## 換品牌之後

顏色與字型寫在 SVG 裡，也就算進 PNG 的內容指紋：改了 `_brand.yml`，用到它的每張 PNG 都會被 `--verify-png` 判為過期。重畫整個目錄（`draw.py <目錄>`）再一起提交；收尾檢查看到品牌檔改了也會驗整個專案（見 [integration.md](integration.md)）。

## 在哪台機器上都一樣

找瀏覽器的順序是環境變數 `CHROME_PATH`、`PATH` 上的 Chrome、Chromium 與 Edge，最後是各作業系統的標準安裝位置（寫在 [`../assets/platforms.yml`](../assets/platforms.yml)，要加位置改那裡，不改程式）。
