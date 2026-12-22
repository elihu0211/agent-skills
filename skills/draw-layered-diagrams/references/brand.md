# 品牌：顏色與字型從哪裡來

分層圖的顏色與字型只有一個來源：專案的 `_brand.yml`（[Quarto brand.yml](https://quarto.org/docs/authoring/brand.html)），文件、簡報與圖讀同一份。引擎裡沒有色碼、色階表或字型名稱；規格只寫色族名稱（`blue`、`gray`…），實際顏色由品牌換算。

## 找哪一份品牌

從規格所在目錄往上，用第一份 `_brand.yml`（或 `_brand.yaml`、`_brand/_brand.yml`、`_brand/_brand.yaml`），上到專案根（含 `.git` 的目錄）為止；`build-tech-deck` 也這樣找。Quarto 自己只認專案根（`_quarto.yml` 旁）那一份，或 `brand:` 指定的路徑，不往上也不往下找（[Quarto brand 文件](https://quarto.org/docs/authoring/brand.html)，2026-12-02 核對）。所以品牌只放在專案根時，三者讀到同一份；子目錄另放 `_brand.yml` 時，分層圖會用子目錄那份、Quarto 不會。專案根之外的品牌不讀，免得用到別的專案的顏色。

都找不到時才用技能附的 [`../assets/_brand.yml`](../assets/_brand.yml)：它讓技能的範例與測試在任何機器上都畫得出來，是備用的品牌檔，不是程式裡的第二套色票。專案要自己的顏色就在專案根放 `_brand.yml`，不要改技能裡這份。`draw.py --doctor [目錄]` 印出實際用的是哪一份。

## 品牌要有的色票

| 色票 | 用在哪裡 | 缺了 |
| --- | --- | --- |
| `ink` | 標題、方塊標題、結論 | 每張圖都擋下 |
| `slate` | 副標字色；`gray` 色族的基準色 | 每張圖都擋下 |
| `slate-mute` | 說明字（方塊第三行、層名面板附註） | 由 `slate` 與 `white` 混出 |
| `white` | 畫布與方塊底色；混色的基準 | 每張圖都擋下 |
| 色族的基準色（下表） | 用到該色族的圖 | 只擋用到它的圖 |

規格的色族對到品牌色票的名稱：`gray` → `slate`，其餘同名（`rose`、`blue`、`purple`、`teal`、`yellow`、`orange`、`green`）。品牌沒有同名色票時退到相近的色票：`purple` 退到 `indigo`，`yellow` 與 `orange` 都退到 `amber`，所以只有 `amber` 的品牌裡 `yellow` 與 `orange` 是同一色。相鄰兩層換算成同一色就分不出層界：因為退到同一色票以 `brand` 擋下（補上缺的色票，或換色族），規格本身寫了同一個色族以 `layout` 擋下。每個色族可另加 `<名稱>-lite`（層名面板底色）與 `<名稱>-text`（字色）；沒寫就由基準色換算。

規格用了品牌沒有的色族（連退路的色票也沒有）時以 `brand` 規則擋下，訊息點名要補的色票，例如 `補上 purple: "#RRGGBB"（可另加 purple-lite、purple-text）`。補在專案 `_brand.yml` 的 `color.palette`；也可以把規格改用品牌已有的色族。

## 色族怎麼換算

一個色族有五個角色，都由基準色 `B`（品牌的 `<名稱>`）算出，算法等同 CSS 的 `color-mix(in srgb, …)`；`B` 占的比例寫在 [`../assets/design.yml`](../assets/design.yml) 的 `color`，下表的 `panel`、`fill` 等就是那裡的鍵：

| 角色 | 用在哪裡 | 算法 |
| --- | --- | --- |
| 面板 | 層名面板、條列面板的膠囊、大型箭頭 | `<名稱>-lite`；沒有就是 `B` 混 `white`（`panel`） |
| 層帶 | 層帶底色、淡底節點、旁註與側欄 | 面板混 `white`（`fill`） |
| 框線 | 層帶框線、說明框、旁註與條列面板框線 | `B` 混 `white`（`border`） |
| 方塊線 | 方塊、群組與側欄框線 | `B` 混 `white`（`line`） |
| 字色 | 層名、重點字、帶色族的連線與箭頭 | `<名稱>-text`；沒有就是 `B`。對面板的對比不到 `text_contrast` 時逐級往 `ink` 混（每級 `text_step`），直到達到 |

另有兩個不屬於色族的顏色：沒指定色族的連線與標籤字由 `ink` 與 `slate` 混出（`edge`），標籤框用 `gray` 色族的框線。

混色比例是看圖調出來的經驗值，標準是層帶淡到仍看得出色族、框線深到白底上分得出層界。層帶跟著面板走，品牌的 `-lite` 再淺，面板也一定比層帶深一階。`text_contrast` 的 4.5:1 是 [WCAG 2.2 成功準則 1.4.3](https://www.w3.org/TR/WCAG22/#contrast-minimum) 對一般字級的最低對比（2026-12-09 以 [Understanding 1.4.3](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) 收錄的準則原文核對）；淺色的基準色（如亮黃）會自動加深成讀得清楚的字色，品牌不必另配 `-text`。

## 字型

`typography.base` 是整張圖的字型，`typography.headings` 是圖的標題與副標（沒寫就同 `base`）；`typography.monospace` 不讀，圖裡沒有程式碼類的字。值照 CSS `font-family` 以逗號分隔，可寫字串或 `{family: …}`，引擎轉成字型組並在最後補通用家族 `sans-serif`，例如 `"Source Sans 3, Noto Sans CJK TC"` 變成 `'Source Sans 3','Noto Sans CJK TC',sans-serif`。品牌沒寫字型就用瀏覽器預設的 `sans-serif`。

溢字守門的估寬只看字元類別（中日文一字寬，英數依大小寫與粗細折算），不看字型名稱，所以換字型不會讓同一份規格的版面改變。估寬是近似值：2026-12-02 以 Chrome 量技能範例（Source Sans 3＋Noto Sans CJK TC）與另外四張只用 Noto Sans CJK TC 的圖的每一行字，前者最多比估寬寬 6%（都是大標題，字距不算進估寬），後者約 17%，同樣的圖改用蘋方約 19%；最寬的都是粗體大寫縮寫（如 `WMS`）。差距多半落在短字串，字句緊貼上限時出圖後要目視。

截圖時瀏覽器只用這台機器裝了的字型，沒裝就換成別的字型，畫出的 PNG 會和別台機器不同（內容指紋看的是 SVG，不會因此過期）。出圖的機器先跑 `draw.py --doctor`：品牌 `base` 與 `headings` 指名的每個字型家族都要裝好，缺了以結束碼 `1` 列出；比對的是字型檔 name 表裡的家族名稱（CSS `font-family` 比的就是它）。

## 換品牌之後

顏色與字型寫在 SVG 裡，也就算進 PNG 的內容指紋：改了 `_brand.yml`，用到它的每張 PNG 都會被 `--verify-png` 判為過期。重畫整個目錄（`draw.py <目錄>`）再一起提交；Stop hook 看到品牌檔改了也會驗整個專案（見 [integration.md](integration.md)）。

## 在哪台機器上都一樣

找瀏覽器的順序是環境變數 `CHROME_PATH`（與 Google 的 [chrome-launcher](https://github.com/GoogleChrome/chrome-launcher)、[Lighthouse](https://github.com/GoogleChrome/lighthouse) 同名，設一次各工具都認得；兩者 README 於 2026-12-09 核對）、`PATH` 上的 Chrome、Chromium 與 Edge，最後是各作業系統的標準安裝位置；Windows 通常內建 Edge，不必另裝（Windows 10 依 [Microsoft 支援文章](https://support.microsoft.com/en-us/Edge/why-can-t-i-uninstall-microsoft-edge) 於 2026-12-09 核對；Windows 11 未查到官方明文）。各平台找瀏覽器的目錄寫在 [`../assets/platforms.yml`](../assets/platforms.yml)，要加位置改那裡，不改程式；`--doctor` 掃的系統字型目錄與其他技能共用，寫在 [`../scripts/_machine.toml`](../scripts/_machine.toml)（共用副本，不在這裡改）。找不到時錯誤訊息逐條列出找過的地方。
