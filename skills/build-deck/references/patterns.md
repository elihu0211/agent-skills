# 字數上限與區塊欄位

寫 `deck.yml` 時查的表：一行放得下幾個字、每種區塊有哪些欄位、遇到特殊需求怎麼寫。用哪個區塊證明哪種結論見 [storyline.md](storyline.md)，用色與圖表寫法見 [style.md](style.md)，最上層與每頁的欄位見 [declarations.md](declarations.md)，從程式建置與新增區塊見 [engine.md](engine.md)。

每個欄位的實際用法都在圖鑑範本裡（`uv run deckstyle new <目錄> --template gallery`）；完整欄位表由 `uv run deckstyle schema spec` 輸出。

## 目錄

1. [字數上限速查表](#字數上限速查表)
2. [共通規則](#共通規則)
3. [區塊欄位速查](#區塊欄位速查)
4. [圖表](#圖表)
5. [統計圖](#統計圖)
6. [架構圖](#架構圖)
7. [流程圖與泳道圖](#流程圖與泳道圖)
8. [截圖](#截圖)
9. [表格、算式與其他](#表格算式與其他)
10. [規格範式](#規格範式)

## 字數上限速查表

單行放得下的全形字數（半形約算半個字），以範本的字級、欄寬與零折行檢查的安全係數實測；改了 `design.yml` 或品牌字型要重測。

| 版面 | 每行上限（全形） |
| :--- | :---: |
| 主標題 | 25 |
| `note` 單行 | 48 |
| `banner` 標題／內文 | 39／47 |
| `cards` 2／3／4／5 欄的內文（含條列符號） | 22／14／11／9 |
| `columns` 2／3 欄的內文 | 22／14 |
| `flow` 3／4／5／6 個節點的標題 | 12／8／7／5 |
| `flow` 3／4／5／6 個節點的內文 | 16／12／9／7 |
| `table` 3／4／5 欄的儲存格（等寬） | 15／11／8 |
| `formula` 算式／代入數字／公式名稱 | 30／40／43 |
| `formula` 3／4／5 項的符號白話 | 16／12／9 |

放不進一行就縮短，或拆成標題加說明，多的移進講稿。以 `\n` 明確換行的標題、儲存格與文字，每行各自守上限（`arch-graph` 的節點例外，見〈架構圖〉）。

## 共通規則

- 鍵與區塊名稱用 kebab-case（`col-w`、`arch-graph`）。`kind` 只寫語義名稱：`gray`、`white`、`dark`、`solid_dark`，以及 `blue`、`indigo`、`green`、`amber`、`red` 與它們的淡底版 `blue_fill` 等。
- **不寫尺寸**：高度由引擎依內容分配，寫 `h` 建置就停。內容比頁面矮時整組垂直置中，`note` 與 `source` 釘在底部。
- **放不下就停，不壓縮成看不清楚的圖**：訊息會點名占位最多的區塊或最長的一行。縮短文字、減少項目或拆頁；同一頁疊兩張圖解加卡片欄，多半要拆頁。
- **右側卡片欄**（`side`、`thesis`、`side-thesis`）依最長一行取寬，太寬時停下並點名那一行。
- **判定徽章**：卡片與右側卡片的 `badge` 放一個短判定（「未達標」），顏色跟著該則的 `kind`；說明寫在內文。
- **字級覆寫**（`tfs`、`bfs`、`size`，單位 pt）只留給改寫也省不掉的頁：拆不開的長代碼、整頁書目。先不寫，建置說放不下再縮短文字。
- 頁面的 `lede` 是標題下的一行資料列，補一句標題放不下的前提或範圍（「資料劃分：訓練 233 天＋測試 59 天」），不重述結論。

## 區塊欄位速查

標「輔助」的是文字區塊，疊在主圖旁或上下，不單獨撐一頁。

| 區塊 | 用在 | 主要欄位 |
| :--- | :--- | :--- |
| `chart` | 原生圖表 | `type`（`column`、`bar`、`line`、`pie`、`waterfall`）、`categories`、`series[{name,values,kind}]`、`title`、`fmt`、`legend`、`labels`、`vmin`、`vmax`、`highlight`、`totals`、`refs[{at,label,kind}]`、`side` |
| `bench-chart` | 幾組實測的橫條圖疊放，右側論證欄 | `groups[{title,categories,values,fmt,kind,highlight}]`、`thesis` |
| `scatter` | 散佈圖；寫 `split` 成為 2×2 矩陣 | `x-axis{title,range}`、`y-axis{title,range}`、`items[{label,x,y,kind}]`、`split`、`quadrants`、`fmt`、`side` |
| `interval-chart` | 區間圖：估計值加誤差範圍 | `items[{label,sub,est,lo,hi,kind,highlight,section}]`、`baseline`、`baseline-label`、`dir-left`、`dir-right`、`x-title`、`fmt`、`vmin`、`vmax`、`side` |
| `histogram` | 直方圖 | `edges`、`counts`、`marks[{at,label,kind}]`、`x-title`、`y-title`、`kind`、`fmt`、`side` |
| `boxplot` | 箱形圖 | `groups[{label,values,low,q1,median,q3,high,outliers,kind}]`、`refs[{at,label,kind}]`、`y-title`、`fmt`、`vmin`、`vmax`、`side` |
| `band-chart` | 折線加帶 | `x`、`series[{name,values,kind,dash}]`、`band{name,kind,lo,hi}`、`refs[{at,label,kind}]`、`annotations[{point,series,to-series,label,kind}]`、`x-title`、`y-title`、`fmt`、`vmin`、`vmax`、`side` |
| `bullet-chart` | 目標達成圖 | `items[{label,actual,target,ranges,kind}]`、`x-title`、`fmt`、`vmin`、`vmax`、`side` |
| `heatmap` | 熱圖 | `rows`、`cols`、`cells`、`scale`（`sequential`、`diverging`）、`kind`、`neg-kind`、`row-title`、`col-title`、`fmt`、`vmin`、`vmax`、`side` |
| `diagnostic-plot` | 預測對實際（`parity`）或殘差對預測（`residual`） | `type`、`x-axis{title,range}`、`y-axis{title,range}`、`points`、`baseline-label`、`kind`、`fmt`、`side` |
| `fold-timeline` | 滾動起點評估的階梯條 | `segments[{label,days,start}]`、`folds[{label,learn,exam,gap,rest,caption}]`、`unit`、`legend` |
| `table` | 比較與對照 | `rows`、`col-w`、`aligns`、`highlight` |
| `flow` | 水平流程 | `items[{kind,title,body}]`、`caption`、`numbered`、`edge-labels`、`align` |
| `flowchart` | 自動排版的流程圖 | `nodes[{id,title,shape,kind,sub,badge,rank}]`、`edges[{from,to,label,kind,arrow}]`、`groups[{title,members,kind}]`、`direction` |
| `swimlane` | 跨角色時序 | `lanes[{name,sub}]`、`steps[{lane,title,sub,kind,edge,edge-label}]`、`thesis` |
| `arch-graph` | 系統拓撲、分層架構、狀態圖、資料表結構 | `nodes[{id,col,row,col-span,row-span,kind,shape,title,en,sub,fields,badge,badges,tfs,bfs}]`、`edges[{from,to,kind,label,arrow,from-side,to-side}]`、`cols`、`rows`、`col-headers`、`zones[{col,row,col-span,row-span,kind,title,sub,dash}]`、`bands[{row,row-span,kind,title,sub,dash}]`、`gates[{above,kind,title}]`、`side-thesis`、`align`、`pyramid` |
| `layers` | 分層金字塔與每層說明 | `tiers[{name,sub,kind,title,body}]`、`left-w` |
| `timeline-diagram` | 多軌時間軸 | `tracks[{title,phases[{time,kind,title,body}]}]`、`align` |
| `shots` | 截圖列或單張大圖 | `items[{image,title,body,alt,crop,trim}]`、`side`、`cap-h`、`figure`、`cap-below` |
| `references` | 參考文獻 | `items`、`title`、`size` |
| `kpi` | 輔助：大數字列 | `items[{value,label,sub,kind}]` |
| `formula` | 輔助：算式面板 | `expr`、`title`、`plug`、`terms[{sym,means}]`、`kind` |
| `cards` | 輔助：並列的註記，語義色上緣線、不加框 | `items[{kind,title,body,badge}]`、`bullet` |
| `columns` | 輔助：頂線標題加短條列 | `cols[{title,kind,items}]` |
| `panel` | 輔助：並排的分組面板，各帶一組註記 | `panels[{title,kind,weight,items[{kind,title,body,badge}]}]`、`bullet` |
| `steps` | 輔助：大號序號的步驟或門檻數字 | `items[{num,title,body}]` |
| `banner` | 輔助：全寬的請求或主張 | `kind`、`title`、`body`、`tfs`、`bfs` |
| `note` | 輔助：頁底一行延伸影響，一頁最多一個 | `lines`、`bold`、`size` |

## 圖表

`chart` 與 `bench-chart` 是 PowerPoint 原生圖表：

- `highlight` 列出要強調的類別（直條、橫條、瀑布），其餘轉淡灰。折線圖不收 `highlight`：重點系列寫語義 `kind`，其餘寫 `gray`。
- `type: waterfall` 只收一個系列，值是起點、各項增減與總計；`totals` 列出總計的類別，第一個與最後一個必列。總計與前面累加不合就停下並寫出差額；累計值不能小於 0。
- `refs: [{at: 2, label: 門檻 2%, kind: red}]` 在橫條圖或直條圖畫一條貫穿的門檻線，須同時寫 `vmax` 把軸釘死，直條圖不能關 `labels`。數值貼近門檻時資料標籤可能壓到線，調 `vmax` 或門檻的位置。
- 直條與橫條的 `vmin` 不能大於 0；圓餅圖超過五類就停。

`scatter` 的位置全由數值算出：

- `range` 省略時從 0 到略高於最大值的整齊數字；軸名寫出單位。
- 點旁直接寫名稱，引擎避開其他的點與名稱；點太擠時改寫短名或減少點。不是重點的點寫 `kind: gray`。
- `split: [橫軸分界, 縱軸分界]` 畫十字，`quadrants` 依左上、右上、左下、右下標四格名稱。
- 兩軸同名、點或分界超出範圍、名稱重複都會停下。

## 統計圖

由引擎依數值繪製，位置不手填：

- 軸的範圍預設取整齊的刻度，要釘死就寫 `vmin`、`vmax`；資料或參考線超出範圍就停並指出是哪一筆。`fmt` 以 `+` 開頭時正數帶正號。
- `interval-chart`：`highlight: true` 標主推論，`section` 分組，`dir-left`、`dir-right` 說明無差異線兩側各代表什麼。
- `histogram`：`edges` 比 `counts` 多一個。只有原始值時，在 `facts` 函式裡用 `deckstyle.blocks.histogram.bins_of(values, bins)` 分箱。
- `boxplot`：每組寫 `values`（引擎算四分位數，超過 1.5 倍四分位距的點畫成離群點），或寫齊 `low`、`q1`、`median`、`q3`、`high`，二選一。
- `band-chart`：`null` 表示沒有資料，線在該處斷開。`annotations` 的 `point` 指一個時間點，加 `to-series` 畫兩線之間的差距；標註框自動避開線與點，放不下就縮短 `label`。
- `heatmap`：`diverging` 以 0 為中心，正值用 `kind`、負值用 `neg-kind`；格子放不下數字時減少欄數或改 `fmt`。
- `bullet-chart`：`ranges` 由低到高、最多三段，是背景的品質分級；`target` 是短垂線。
- `diagnostic-plot`：`points` 寫 `[x, y]` 或 `[x, y, kind]`；`parity` 的兩軸用同一個範圍，對角線才有意義。
- `fold-timeline`：每次評估學前 `learn` 段、考下一段；`gap` 是段界前隔離的天數，`exam` 加 `rest` 不超過考試段的天數。日期寫在 `lede` 或旁邊的卡片。

## 架構圖

先複製 `uv run deckstyle new <目錄> --template architecture` 裡最接近的一頁再換文字。`arch-graph` 只寫意圖：節點在第幾欄第幾列、誰連誰、哪幾列是一層。欄距、列距與字級由引擎依文字與高度取捨。

- **換行不手寫**：節點與層名放不下一行時，引擎在標點、空白與詞界換成寬度均衡的幾行（數字不和單位分開、不讓一個字自成一行），整行排得下就不換；換行仍放不下才換小一階字。`\n` 與 `sub` 清單只用來分開兩件事（如「未復機」與「子批未完」），不拿來湊寬度。
- **邊的 `kind`**：`forward`（預設）、`green`（確定）、`dashed`（候選）、`blocked`（攔截）。來回兩個方向寫一條邊加 `arrow: both`，不疊兩條。引擎會繞開節點與標籤；要指定從哪一邊進出才寫 `from-side`、`to-side`。
- **`bands`**：由上而下分層時，一層一條淡底層帶。`kind` 只給要凸顯的那一層，層裡的節點用 `white`。只交代脈絡、不在本圖範圍的層寫 `dash: true`，層名與節點自動退成灰與虛線。跨層的標籤放不下時寫進節點副標。
- **`gates`**：好幾筆輸入要經過同一套處理才得出下面的結果時，在 `above` 那一列之上放一條橫貫全圖的處理層，`title` 只寫一行。邊照舊從輸入連到結果；穿過它的邊只能直走，不寫標籤。
- **`zones`**：把幾格圈成一組。標題會壓到第一列節點，替它留一列；無狀態節點池這類鬆散的分組寫 `dash: true`。
- **`pyramid: [上層, 中層, 下層]`**：同一欄的節點疊成上窄下寬的金字塔。
- **`shape`**：`arrow-down`、`arrow-up` 是貫穿多列的方向箭頭，配 `row-span` 用，不接連線；`roof` 是屋型圖的屋頂；`decision` 是菱形，只用在要逐格指定位置的流程圖，其他流程圖用 `flowchart`。
- **同一格並排**：幾個節點寫同一組 `col`、`row`，在那一格左右平分，彼此不能連線。
- **寬窄節點上下相鄰**（如中介層接三套系統）：寬的寫 `col-span`，每條邊自動落在窄的那一端的中心。
- **`en`**：標題下一行小字原文，整張圖要嘛都寫、要嘛都不寫。
- **`badge`、`badges`**：`badge` 是一個徽章；一個節點要標好幾種屬性時寫 `badges: [[雲, blue], [邊, green]]`，每項最多兩個字（一個中文字畫成圓形，兩個中文字畫成膠囊），意思寫進 `legend` 或來源列。方框可以兩者並用：三個字以上的 `badge`（如「第二期」）在左上、`badges` 靠右上，排不下就停在建置時。
- **`fields`**：資料表或類別的欄位清單 `[{name, key, type, note}]`，`title` 寫白話名稱、`en` 寫表名。只留和這頁結論有關的欄位；連線由外鍵指向主鍵，標籤寫兩張表靠什麼相接。不能和 `sub`、`shape`、`badges` 並用。

## 流程圖與泳道圖

`flowchart` 的寫法比照 Mermaid flowchart：只寫節點、邊與分組，位置與連線由引擎自動排（分層、減少交叉、正交繞線）。

- **`direction`**：`TB`（預設）、`LR`、`BT`、`RL`。步驟多、每步字少用 `LR`；有判斷與回圈用 `TB`。放不下時訊息會建議改方向或拆頁。
- **`shape`**（ISO 5807 的符號）：`terminal` 開始與結束、`process` 處理（預設）、`decision` 判斷、`io` 輸入輸出、`subprocess` 子流程、`document` 文件、`database` 資料庫、`manual` 人工作業、`preparation` 準備、`connector` 接點（一兩個字的代號）。
- **判斷**：文字寫成條件短句（「文件齊備」），不寫問句；是與否寫在邊的 `label`。最多三條出邊。
- **主線**：每個節點寫在最前面的那條出邊直走。想讓哪一支直走就把它寫在前面。
- **回頭邊**：指回前面步驟的邊照常寫，引擎走在所有節點外側。不畫指回自己的邊，改經過一個「重做」節點。
- **`groups`**：同一角色或系統的節點圈成虛線框，一個節點只屬一組。
- **`rank`**：指定節點最早排在第幾層（從 0 起算），用來對齊不相連的節點；跳號時，沒有節點也沒有連線經過的層不留空。

`swimlane` 的步驟依序由左往右排，每步寫 `lane`（第幾道，從 0 起算）。`edge` 可寫 `green` 或 `blocked`，`edge-label` 寫交到這一步的是什麼；第一步沒有這兩項。

`flow` 是一排等寬方框，`numbered: true` 加序號，`edge-labels` 寫箭頭上的字（比節點少一個）。`flow`、`arch-graph`、`timeline-diagram` 的文字預設靠左；方框寬而字少時寫 `align: center`。

## 截圖

- 一般截圖列依長寬比並排縮放。`crop` 取畫面上緣的比例；`trim: [上, 下]` 依原圖高度比例裁掉上下緣，用來去掉圖檔自帶的標題與頁尾。
- 密集的大圖整頁只放一張時寫 `figure: true`：圖撐滿高度，有 `side` 時卡片欄接在圖的右緣、圖說移到卡片欄底部；想讓圖說留在圖下方加 `cap-below: true`。
- `cap-h` 只在圖說要多一行時寫。

## 表格、算式與其他

- `table`：首列是欄名，`col-w` 是欄寬比例；儲存格寫短詞，`[文字, green]` 做語義高亮，`highlight` 列出要強調的列（首列欄名是第 0 列）。數字欄自動靠右。
- `formula`：把指標怎麼算畫在用到它的那張圖下面，不藏進講稿。`expr` 寫算式，運算符號用全形（＝、＋、−、×、÷）；`plug` 把頁上看得到的數字代進去；`terms` 每項一個符號與一句白話，最多五項，縮寫第一次出現附中文名稱。`expr`、`plug` 各最多兩行。
- `cards` 與 `panel`：內文預設每行加「・」；一句話而不是條列時寫 `bullet: false`。
- `note`：`lines` 只放一項；`bold: true` 改成墨色粗體，用在這一行就是結論時。
- `references`：每筆書目一個字串，不手動斷行。字串裡有半形逗號或冒號時加引號。

## 規格範式

```yaml
slides:
  - ref: 架構
    title: 現場僅掃碼，判定與留存均在雲端
    blocks:
      - block: arch-graph
        nodes:
          - {id: scan, col: 0, row: 0, title: 掃碼站, sub: 讀取雙碼, kind: blue}
          - {id: judge, col: 1, row: 0, title: 判定服務, sub: 比對製令, kind: blue}
          - {id: store, col: 2, row: 0, title: 追溯紀錄, sub: 保存十年, kind: green}
        edges:
          - {from: scan, to: judge, label: 雙碼}
          - {from: judge, to: store, label: 結果}
      - {block: note, lines: [規則集中一處，新增產線不必更新現場設備]}
    notes: 先說明現場只留掃碼器，再講判定搬到雲端的理由。
  - ref: 成效
    title: 漏刷率逐週下降，第三週起穩定在 1% 以下
    blocks:
      - block: chart
        type: column
        title: 每週漏刷率（%）
        categories: [第 1 週, 第 2 週, 第 3 週, 第 4 週]
        series: [{name: 漏刷率, values: [6.0, 2.4, 0.9, 0.8]}]
        fmt: '0.0'
        highlight: [第 3 週, 第 4 週]
    source: 資料來源：試點產線掃碼事件，第 1–4 週的每週平均；示例數據
```
