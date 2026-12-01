# 品牌：顏色與字型從哪裡來

分層圖的顏色與字型只有一個來源：專案的 `_brand.yml`（[Quarto brand.yml](https://quarto.org/docs/authoring/brand.html)），文件、簡報與圖讀同一份。引擎裡沒有色碼、色階表或字型名稱；規格只寫色族名稱（`blue`、`gray`…），實際顏色由品牌換算。

## 找哪一份品牌

從規格所在目錄往上，用第一份 `_brand.yml`（或 `_brand/_brand.yml`），上到專案根（含 `.git` 的目錄）為止，和 Quarto 專案、`build-tech-deck` 的找法相同，所以放在專案根的那份一定找得到。專案根之外的品牌不讀，免得用到別的專案的顏色。

都找不到時才用技能附的 [`../assets/_brand.yml`](../assets/_brand.yml)：它讓技能的範例與測試在任何機器上都畫得出來，是備用的品牌檔，不是程式裡的第二套色票。專案要自己的顏色就在專案根放 `_brand.yml`，不要改技能裡這份。`draw.py --doctor [目錄]` 印出實際用的是哪一份。

## 品牌要有的色票

| 色票 | 用在哪裡 | 缺了 |
| --- | --- | --- |
| `ink` | 標題、方塊標題、結論 | 每張圖都擋下 |
| `slate` | 副標字色；`gray` 色族的基準色 | 每張圖都擋下 |
| `slate-mute` | 說明字（方塊第三行、層名面板附註） | 每張圖都擋下 |
| `white` | 畫布與方塊底色；混色的基準 | 每張圖都擋下 |
| 色族的基準色（下表） | 用到該色族的圖 | 只擋用到它的圖 |

規格的色族對到品牌色票的名稱：`gray` → `slate`，其餘同名（`rose`、`blue`、`purple`、`teal`、`yellow`、`orange`、`green`）。每個色族可另加 `<名稱>-lite`（層名面板底色）與 `<名稱>-text`（字色）；沒寫就由基準色換算。

規格用了品牌沒有的色族時以 `brand` 規則擋下，訊息點名要補的色票，例如 `補上 purple: "#RRGGBB"（可另加 purple-lite、purple-text）`。補在專案 `_brand.yml` 的 `color.palette`；也可以把規格改用品牌已有的色族。

## 色族怎麼換算

一個色族有五個角色，都由基準色 `B`（品牌的 `<名稱>`）算出，比例等同 CSS 的 `color-mix(in srgb, …)`：

| 角色 | 用在哪裡 | 算法 |
| --- | --- | --- |
| 面板 | 層名面板、條列面板的膠囊、大型箭頭 | `<名稱>-lite`；沒有就是 `B` 14%＋`white` 86% |
| 層帶 | 層帶底色、淡底節點、旁註與側欄 | 面板 50%＋`white` 50% |
| 框線 | 層帶框線、說明框、旁註與條列面板框線 | `B` 36%＋`white` 64% |
| 方塊線 | 方塊、群組與側欄框線 | `B` 50%＋`white` 50% |
| 字色 | 層名、重點字、帶色族的連線與箭頭 | `<名稱>-text`；沒有就是 `B`。對面板的對比不到 4.5:1 時，每次往 `ink` 多混 5%，直到達到 |

另有兩個不屬於色族的顏色：沒指定色族的連線與標籤字是 `ink` 50%＋`slate` 50%，標籤框用 `gray` 色族的框線。

比例取自舊版手挑色階回推的平均值：層帶淡到仍看得出色族，框線深到白底上分得出層界。層帶跟著面板走，品牌的 `-lite` 再淺，面板也一定比層帶深一階。4.5:1 是 [WCAG 2.2 成功準則 1.4.3](https://www.w3.org/TR/WCAG22/#contrast-minimum) 對一般字級的最低對比；淺色的基準色（如亮黃）會自動加深成讀得清楚的字色，品牌不必另配 `-text`。

## 字型

`typography.base` 是整張圖的字型，`typography.headings` 是圖的標題與副標（沒寫就同 `base`），`typography.monospace` 留給程式碼類的字（目前沒有元素用到）。值照 CSS `font-family` 以逗號分隔，可寫字串或 `{family: …}`，引擎轉成字型組並在最後補通用家族（`sans-serif`、`monospace`），例如 `"Source Sans 3, Noto Sans CJK TC"` 變成 `'Source Sans 3','Noto Sans CJK TC',sans-serif`。品牌沒寫字型就用瀏覽器預設的 `sans-serif`。

溢字守門的估寬只看字元類別（中日文一字寬，英數依大小寫與粗細折算），不看字型名稱，所以換字型不會讓同一份規格的版面改變。估寬是近似值：2026-12-01 以 Chrome 量技能範例與四張實際專案圖的每一行字，Source Sans 3＋Noto Sans CJK TC 最多比估寬寬約 2%，蘋方最多約 19%（粗體大寫縮寫如 `WMS`，以及被當成半形估的 `●`、`★`），都由方塊與標題列的留白吸收。

截圖時瀏覽器只用這台機器裝了的字型，沒裝就換成別的字型，畫出的 PNG 會和別台機器不同（內容指紋看的是 SVG，不會因此過期）。出圖的機器先跑 `draw.py --doctor`：品牌指名的每個字型家族都要裝好，缺了以結束碼 `1` 列出。

## 換品牌之後

顏色與字型寫在 SVG 裡，也就算進 PNG 的內容指紋：改了 `_brand.yml`，用到它的每張 PNG 都會被 `--verify-png` 判為過期。重畫整個目錄（`draw.py <目錄>`）再一起提交；Stop hook 看到品牌檔改了也會驗整個專案（見 [integration.md](integration.md)）。

## 在哪台機器上都一樣

找瀏覽器的順序是環境變數 `CHROME_PATH`（與 Google 的 chrome-launcher、Lighthouse 同名，設一次各工具都認得）、`PATH` 上的 Chrome、Chromium 與 Edge，最後是各作業系統的標準安裝位置；Windows 10、11 預設內建 Edge，通常不必另裝。各平台找的位置與 `--doctor` 掃的字型目錄都寫在 [`../assets/platforms.yml`](../assets/platforms.yml)，要加位置改那裡，不改程式。找不到時錯誤訊息逐條列出找過的地方。
