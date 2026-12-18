# 版面字數上限、區塊欄位與擴充守則

可執行的程式碼在 [`assets/deck-template/`](../assets/deck-template)，本檔只放數值、欄位與擴充規則。四份宣告見 [declarations.md](declarations.md)，版面與配色見 [style.md](style.md)。

## 目錄

1. [字數上限速查表](#字數上限速查表)
2. [區塊欄位速查](#區塊欄位速查)
3. [規格撰寫範式](#規格撰寫範式)
4. [引擎分層](#引擎分層)
5. [範本：佈景主題、母片、版面](#範本佈景主題母片版面)
6. [擴充區塊的守則](#擴充區塊的守則)

## 字數上限速查表

數值由零折行 lint 以預設安全係數 0.8 實測（全形 1.0 em、半形 0.55 em、粗體多估 5%），對象是範本引擎的預設邊距與字級；每格是「單行放得進去的全形字數」。範本的 `tests/test_limits.py` 逐格驗證「上限放得進、多一字被抓到」，改了字級、邊距或欄寬會失敗，提醒同步更新本表。

| 版面 | 每行上限（全形） | 超過的後果 |
| :--- | :---: | :--- |
| 主標題 | 25 | 折行或壓到版心外 |
| `note` 單行 | 48 | 壓迫頁尾 |
| `banner` 標題／內文 | 39／47 | 折行 |
| `cards` 2 欄（含條列符號） | 22 | 長句破壞整齊 |
| `cards` 3 欄 | 14 | 末尾 1–4 字落單成孤字 |
| `cards` 4 欄 | 11 | 多行破碎 |
| `cards` 5 欄 | 9 | 多行破碎 |
| `columns` 2 欄／3 欄 | 22／14 | 長句自然斷開 |
| `flow` 3／4／5／6 個節點的標題 | 12／8／7／5 | 標題折行 |
| `flow` 3／4／5／6 個節點的內文 | 16／12／9／7 | 內文折行 |
| `table` 3／4／5 欄的儲存格 | 15／11／8 | 儲存格折行，列高被撐開 |
| `formula` 算式／代入數字／公式名稱 | 30／40／43 | 折行，算式斷在符號中間 |
| `formula` 3／4／5 項的符號白話 | 16／12／9 | 白話折行，下方項目錯位 |

內文放不進一行時，先縮短文字或拆成「標籤＋說明」，不是調小字級；多的移進講稿備註。標題以明確換行排成兩行時，各行分開估寬，每行各自守上限；表格儲存格與文字框裡以 `\n` 分行的文字也一樣，各行各自守上限。

## 區塊欄位速查

鍵用 kebab-case（`col-w`、`arch-graph`）。每頁的區塊是 `{block: 名稱, ...欄位}`。`kind` 只用語義名稱（`gray`、`white`、`blue`、`indigo`、`green`、`amber`、`red`、`dark`、`solid_dark`，語義色另有 `_fill` 淡底版），不寫色碼。高度由引擎依內容決定，規格不寫 `h`（寫了建置就停下）：`flow` 的方框、`cards` 的註記依字最多的那格取高度（上限 `flow-max-h`、`card-max-h`），`kpi` 依大數字、標題與最多行的副說明取高度，表格一行字的列最高 `row-max-h`、多行的列撐到放得下，`steps`、`columns`、`chart`、`scatter` 到各自的上限，`flowchart` 取排版算出的圖高；這些區塊拿走需要的量後，剩下的高度給 `arch-graph`、`timeline-diagram`、`swimlane`、`shots`，其中 `arch-graph` 的列高也不超過字最多的節點所需（節點少、字少的圖不撐成大方塊）。`banner` 一行主張固定一行高、帶內文就加高到放得下。整頁內容畫完比可用高度矮時，整組垂直置中；`note` 釘在底部。放不下時減少區塊或內容，不靠手調高度。

| 區塊 | 用在 | 主要欄位 |
| :--- | :--- | :--- |
| `banner` | 輔助：全寬的請求或核心問題 | `kind`、`title`、`body`、`tfs`、`bfs` |
| `cards` | 輔助：並列的論證註記（語義色上緣線，不加框） | `items[{kind,title,body,badge}]`、`bullet` |
| `kpi` | 輔助：大數字列 | `items[{value,label,sub,kind}]` |
| `formula` | 輔助：置中的算式面板，附代入數字與符號白話 | `expr`、`title`、`plug`、`terms[{sym,means}]`、`kind` |
| `chart` | 原生圖表（可在 PowerPoint 編輯資料） | `type`（`column`、`bar`、`line`、`pie`、`waterfall`）、`categories`、`series[{name,values,kind}]`、`title`、`fmt`、`legend`、`labels`、`vmin`、`vmax`、`highlight`、`totals`、`refs[{at,label,kind}]`、`side` |
| `scatter` | 散佈圖；寫 `split` 成為 2×2 矩陣 | `x-axis{title,range}`、`y-axis{title,range}`、`items[{label,x,y,kind}]`、`split`、`quadrants`、`fmt`、`side` |
| `interval_chart` | 區間圖（森林圖）：估計值加信賴區間，可高亮主推論、分區對照與標示方向 | `items[{label,sub,est,lo,hi,kind,highlight,section}]`、`baseline`、`baseline-label`、`dir-left`、`dir-right`、`x-title`、`fmt`、`vmin`、`vmax`、`side` |
| `histogram` | 直方圖：一組數值的分布，可標中位數、門檻 | `edges`、`counts`（`bins_of` 可由原始值算出）、`marks[{at,label,kind}]`、`x-title`、`y-title`、`kind`、`fmt`、`side` |
| `boxplot` | 箱形圖：幾組分布的中位數、四分位距與離群點 | `groups[{label,values 或 low、q1、median、q3、high,outliers,kind}]`、`refs[{at,label,kind}]`、`y-title`、`fmt`、`vmin`、`vmax`、`side` |
| `band_chart` | 折線加帶：預測與信賴帶、實際對預測，可畫門檻線與點／差距標註 | `x`、`series[{name,values,kind,dash}]`、`band{name,kind,lo,hi}`、`refs`、`annotations[{point,series,to-series,label,kind}]`、`x-title`、`y-title`、`fmt`、`vmin`、`vmax`、`side` |
| `bullet_chart` | 目標達成圖：實際值、目標刻度與優良中差背景帶 | `items[{label,actual,target,ranges,kind}]`、`x-title`、`fmt`、`vmin`、`vmax`、`side` |
| `fold_timeline` | 滾動起點評估階梯條：訓練期切段，每次模擬考學前幾段、隔離幾天、考下一段 | `segments[{label,days,start}]`、`folds[{label,learn,exam,gap,rest,caption}]`、`unit`、`legend` |
| `heatmap` | 熱圖：相關矩陣、混淆矩陣、星期乘時段 | `rows`、`cols`、`cells`、`scale`（`sequential`、`diverging`）、`kind`、`neg-kind`、`row-title`、`col-title`、`fmt`、`vmin`、`vmax`、`side` |
| `diagnostic_plot` | 診斷散佈圖：預測對實際（`parity`，畫 y = x）或殘差對預測（`residual`，畫 y = 0） | `type`、`x-axis{title,range}`、`y-axis{title,range}`、`points[[x,y] 或 [x,y,kind]]`、`baseline-label`、`kind`、`fmt`、`side` |
| `steps` | 輔助：大號序號的步驟或門檻數字 | `items[{num,title,body}]` |
| `columns` | 輔助：頂線標題加短條列（取捨、對比） | `cols[{title,kind,items}]` |
| `panel` | 輔助：並排的分組面板，各帶標題與一組註記（左右兩組各三點的對照） | `panels[{title,kind,weight,items[{kind,title,body,badge}]}]`、`bullet` |
| `flow` | 水平流程與管線 | `items[{kind,title,body}]`、`caption`、`numbered`、`edge-labels`、`align` |
| `swimlane` | 跨角色時序 | `lanes[{name,sub}]`、`steps[{lane,title,sub,kind,edge,edge-label}]`、`thesis` |
| `flowchart` | 自動排版的流程圖：判斷、回圈、分岔匯流、分組 | `nodes[{id,title,shape,kind,sub,badge,rank}]`、`edges[{from,to,label,kind,arrow}]`、`groups[{title,members,kind}]`、`direction` |
| `arch-graph` | 系統拓撲、狀態圖、資料表的 ER 圖與類別圖、要逐格指定位置的流程圖 | `nodes[{id,col,row,col-span,row-span,kind,shape,title,en,sub,fields[{key,name,type,note}],badge,badges,tfs,bfs}]`、`edges[{from,to,kind,label,arrow,from-side,to-side}]`、`cols`、`rows`、`col-headers`、`zones[{col,row,col-span,row-span,kind,title,sub,dash}]`、`bands[{row,row-span,kind,title,sub,dash}]`、`gates[{above,kind,title}]`、`side-thesis`、`align`、`pyramid` |
| `timeline-diagram` | 多軌時間軸 | `tracks[{title,phases[{time,kind,title,body}]}]`、`align` |
| `bench-chart` | 幾組實測的原生橫條圖疊放，右側論證欄 | `groups[{title,categories,values,fmt,kind,highlight}]`（欄位同 `chart`）、`thesis` |
| `table` | 比較與對照 | `rows`、`col-w`、`aligns`（省略時數字欄靠右）、`highlight`；儲存格可寫 `[文字, green]` |
| `layers` | 分層金字塔（責任分界） | `tiers[{name,sub,kind,title,body}]`、`left-w` |
| `shots` | 實際畫面截圖列；`figure: true` 放單張大圖 | `items[{image,title,body,alt,crop,trim}]`、`side`、`cap-h`、`figure`、`cap-below` |
| `references` | 參考文獻（書目自動折行、懸掛縮排） | `items`（每筆一個字串）、`title`、`size` |
| `note` | 輔助：底部一行延伸影響（這個發現對建議的意義、對策或取捨）；一頁最多一個 | `lines`（只放一項）、`bold`、`size` |

標「輔助」的是文字區塊，疊在一個圖、表或圖解的主圖旁或下方，不單獨撐一頁；一頁只有它們時 `outline --titles` 會標 ⚠（[storyline.md](storyline.md)〈不放鋪陳頁〉）。

邊的 `kind`：`forward`（一般，預設）、`green`（確定）、`dashed`（候選）、`blocked`（攔截，帶 ✕）。同一對節點之間有來回兩個方向時寫一條邊加 `arrow: both`（雙向箭頭），不要疊兩條。節點可用 `row-span` 跨列（如代表整台主機的高方框）：它和左右鄰居的邊畫在鄰居的中心高度，每個鄰居一條水平線。`zones` 的標題會壓到第一列節點，自己留一列。節點的 `en` 是標題下一行小字英文（中英並列的專有名詞），整張圖要嘛每個節點都寫、要嘛都不寫；有 `en` 的節點副標寫一行。節點的 `badge` 壓在卡片上緣：文字離上緣太近時引擎會把整塊文字往下推到徽章下方。一個節點要標好幾種屬性（如部署位置：雲端、邊緣、兩端都有）時改寫 `badges: [[雲, blue], [邊, green]]`：每項一個圓形徽章，由左往右排在左上角，`[文字, kind]` 取該 kind 的線色、只寫文字的沿用節點顏色，每個徽章帶白色外圈，深色徽章壓在深底卡片上也分得開；每項最多兩個字，與 `badge` 擇一，代號的意思寫在備註或圖例。流程圖 `numbered` 與泳道圖的序號圓點同樣處理。

`arch-graph` 的尺寸全由引擎依「要放的東西」與配到的高度算（`blocks/_arch_layout.py`），規格不調尺寸：

- 高度夠時每列等高、列距一致，用不完的高度讓給同頁其他區塊。不夠時依序讓步：方框上下留白、沒有連線與標籤經過的列距、各列改依自己的字取高度、`en` 併到標題同一行，最後才整張圖一起改用小一階的字；跨列的大方框放得下就維持原字級。
- 欄距放得下橫向邊的標籤；字會折行時先縮沒有標籤的欄距，再換小一階的字。直向 `blocked` 邊經過的列距放得下「✕」與箭頭。
- 貼著圖左右緣的 `zones`，網格往內縮，框不突出版心。同一頁疊兩張圖解，中間的間距不小於圖內的列距。
- 全部用上仍放不下，建置停下並說出差幾吋、哪個節點的字最多：縮短文字、合併或減少幾列、拆頁；把顏色與線條的說明從 `note` 移到頁面的 `source`，也能多出約半吋。
- 兩條不相干的連線不共用一段路：會重疊時，引擎改從方框邊上的四分之一處進出，或走欄距與列距繞開，也避開其他邊的標籤。

架構圖先複製 `deckstyle new --template architecture` 裡最接近的一頁再換文字：整體分層架構、分層金字塔、屋型圖、樞紐整合、資料表結構、跨角色交接各一頁。規格只寫意圖，不寫寬度、比例、色碼或線寬：

- `bands`：整體架構圖由上而下分層時，一層一條淡底層帶，層名寫在 `title`、補充寫在 `sub`，引擎排在左欄並依字數取寬；一層佔多列寫 `row-span`，`kind` 只給要凸顯的那一層（`gray` 或語義色）。層帶裡的節點用 `white`。只交代脈絡、不在本圖系統範圍的層（示意的設備端、這次不實作的部分）寫 `dash: true`，不另在頁尾或備註解釋哪幾層是示意：引擎不畫這層的層帶（整層虛線框會和跨層的線與標籤疊在一起），層名退成灰，層內節點改虛線灰框、灰字，接到這層節點、沒寫 `kind` 的邊畫成虛線；`dash` 不和 `kind` 並用。跨層的邊不寫出入邊，引擎從上下進出，收進或發自同一節點的幾條邊在層間併成一軌；標籤會被併線劃過時，引擎先讓那條線改走別處，讓不開才停下，改寫進節點副標。
- `gates`：好幾筆輸入要經過同一套處理（推論、規則、比對）才得出下面的結果時，在兩列之間放一條橫貫整圖的處理層，`above` 寫它下面那一列、`title` 只寫一行名稱，不加節點、不加說明。邊照舊從輸入連到結果，不必連到處理層：引擎讓線在上緣收箭頭，通往同一個節點的幾條邊出來後併成一支。穿過它的邊只能直走，不寫標籤、雙向與 `blocked`。
- 上下相鄰、一寬一窄的兩個節點（如 `col-span: 3` 的中介層接上面三套系統）：每條邊都是一條垂直線，落在窄的那一端的中心，不必把寬節點拆開。
- `pyramid: [上層, 中層, 下層]`：由上而下列出同一欄的節點 id，引擎疊成上窄下寬、置中的金字塔；最上層的字較長時整座自動加寬。
- 幾個節點寫同一組 `col`、`row`（跨欄跨列也相同）：在那一格裡左右平分並排，彼此不能拉連線。
- `shape: arrow-down`／`arrow-up`：貫穿多列的方向箭頭，字只放在箭桿，配 `row-span` 用；本身就表示流向，不接連線、不放徽章。`shape: roof`：屋頂，放屋型圖最上面的目標。
- `swimlane` 步驟的 `edge-label`：寫在進到這一步的箭頭上，說明交出去的是什麼；第一步沒有，放不下時建置停下。
- 數值集中在 `design.yml`：`diagram` 放佈局（欄距、列距、金字塔斜度、並排間距）、外形（箭桿、箭頭、屋頂）與標籤留白，`edges` 放每種邊的顏色角色與虛實。改一處，每份簡報的圖一起變；色碼仍只在 `_brand.yml`。

流程圖用 `flowchart`：寫法比照 Mermaid flowchart，只寫節點、邊與分組，位置與連線由引擎照 Graphviz dot、dagre 的分層法自動排（分層、減少交叉、對齊主線、正交繞線）。

- `direction`：`TB`（預設，由上往下）、`LR`、`BT`、`RL`。步驟多、每步字少用 `LR`；有判斷與回圈用 `TB`。圖比版面寬或高時建置停下，訊息會建議改另一個方向或拆頁。
- `shape`（ISO 5807 符號，畫成 PowerPoint 內建的流程圖圖案）：`terminal` 開始與結束、`process` 處理（預設）、`decision` 判斷、`io` 輸入輸出、`subprocess` 已定義的子流程、`document` 文件、`database` 資料庫、`manual` 人工作業、`preparation` 準備或分派、`connector` 接點（一兩個字的代號，接到別頁）。字放在符號的內框，零折行檢查量的就是內框寬；節點寬依各自最長一行，同一張圖的方框類同高。
- 主線：每個節點寫在最前面的那條出邊排成直線；判斷的第一條出邊直走，其他分支從左右頂點開出（最多三條出邊）。想讓哪一支直走就把它寫在前面。三條以上奇數條的分岔與匯流對齊中間那條，分岔的邊共用同一個出口、在層間通道同一軌散開，匯進同一節點的邊也併成一軌。
- 指回前面步驟的邊（補件後重審）是回頭邊：引擎試過兩側與各種進出法，取最短、交叉最少的一條，走在所有節點外側，從終點側邊進或繞到終點上方與其他入邊會合；首尾的通道只在回頭邊用到時才留。不畫指回自己的邊，改經過一個「重做」節點。
- 邊的 `label` 寫分支條件，先找出口第一段旁的空位，沒有就沿路線往後找，碰到節點、其他連線、分組框或其他標籤都不放；整條路線都放不下才報錯。`kind` 同其他圖，`blocked` 在最長的一段畫 ✕。
- `groups` 是 Mermaid 的 subgraph：同一角色或系統的節點圈成虛線框加標題（`kind` 取框色，預設 `gray`），一個節點只屬一組；組內節點排在一起，框會圈到組外節點時報錯。標題靠左，被連線穿過就改靠右或置中。
- `rank` 指定節點最早排在第幾層（從 0 起算），用來讓不相連的節點對齊同一層。

`arch-graph` 也畫得出流程圖，只用在要逐格指定位置的圖（與架構圖並排、或位置本身有意義），寫法比照 Mermaid flowchart 與 Graphviz：判斷節點寫 `shape: decision` 畫成菱形，文字只能用菱形寬的六成、高的四成，寫成條件短句（「面積達五百平方公尺」），不寫問句，是與否寫在連線標籤；菱形不跨列，徽章放在外框左上角，不擋頂點進出的連線。邊寫 `from-side`、`to-side`（`top`、`right`、`bottom`、`left`）指定從哪一邊出、從哪一邊進，例如「否」從菱形下方頂點往下；沒寫時照預設畫水平、垂直或 L 型。指定了出入邊，或預設路線會穿過其他節點時，引擎改走欄距與列距的中線繞過去（正交繞線），取長度、轉角、交叉與重疊加總最少的一條，標籤寫在出口第一段旁；繞線不出圖面，怎麼繞都會穿過節點就在建置時報錯，調整節點位置或出入邊。分支多的流程把主線排成一列、例外與結果排在下一列或右欄，繞線才有通道可走。

資料表的 ER 圖、本體或程式的類別圖，節點寫 `fields`：`title` 寫白話名稱、`en` 寫表名或類別名，`fields` 一列一個欄位，`name` 必填，`key`（PK、FK）、`type`、`note`（白話說明）用到才寫。引擎畫成「名稱列＋欄位清單」並把各欄對齊；欄位太多、名稱太寬就停在建置，只留和這一頁結論有關的欄位。連線由外鍵指向主鍵，標籤寫兩張表靠什麼相接。表名與欄名是讀者要看的內容，寫在 `en` 與 `fields` 裡不算代碼名稱；寫在其他文字裡照樣會被標出。`fields` 不能和 `sub`、`shape`、`badges` 並用，來源系統之類的標記用 `badge`。

少數欄位改的是預設外觀，用到才寫：

- `cards` 的 `bullet`：預設每行內文前加「・」條列符號；內文是一句話而不是條列時寫 `bullet: false`。
- 節點與 `zones` 的 `col-span`、`row-span`：橫跨幾欄、幾列（預設 1）。
- `zones` 的 `dash: true`：外框改虛線，用於無狀態節點池這類分組框；`kind: gray` 的分組只有淡底、不畫框，寫了 `dash` 才畫出較深的虛線框。
- `note` 的 `bold: true`：結論改成墨色粗體，與一般的輔助灰總結區分。
- 字級覆寫：`banner` 與 `arch-graph` 節點的 `tfs`／`bfs`（標題／內文 pt）、`note` 與 `references` 的 `size`（pt）。預設字級由引擎依區塊、欄數與高度決定；`arch-graph` 放不下時會自己換小一階，先不寫覆寫建一次，引擎說放不下再縮短文字或拆頁。覆寫只留給內容本身就密、改寫也省不掉的頁：六列以上的完整架構圖、拆不開的長代碼、整頁書目、一句拆不開的結論。零折行檢查照實際字級量，覆寫了仍要通過；橫幅、節點與書目的高度照覆寫後的字級估，`note` 固定一行高。

頁面層級的 `lede`（內容頁選填）是標題下的一行資料列：輔助灰小字，補一句前提或範圍（如「資料劃分：日報 292 天 ＝ 訓練 233 天＋測試 59 天」），須一行放得下（零折行檢查照量）；寫了它，內容區上緣下移 `layout.lede-h`，程式自己畫圖要算尺寸時用 `figure_slot(..., lede=True)`。標題才是結論，`lede` 只放標題裡放不下的前提，不重述結論。

頁面層級的 `source`（內容頁選填）是資料來源：一行輔助灰小字，釘在內容區最下緣，每頁同一位置；寫了它，內容區與 `note` 一起上移 `layout.source-h`。有 `chart`、`scatter`、`kpi`、`bench-chart` 這類數據區塊的頁都寫，格式見 [style.md](style.md)〈讓視線落在論點上〉。

`chart` 的三個選填欄位：

- `highlight`：列出要強調的類別（`column`、`bar`、`waterfall`），其餘長條轉淡灰。
- `type: waterfall`：只收一個系列，值是起點、各項增減與總計；`totals` 列出總計的類別，第一個與最後一個必列。建置時驗算每個總計等於前面累加，不合就停下並寫出差額；累計值須保持 ≥ 0。總計長條用墨色，增減用系列色，資料標籤印總計值與帶正負號的增減。
- 折線圖不收 `highlight`：要突顯的系列寫語義 `kind`，其餘寫 `kind: gray`。

`scatter` 的位置全由數值算出：

- 軸名寫出單位；`range` 省略時從 0 到不小於最大值 1.1 倍的好讀上限（1、2、2.5、5 乘 10 的次方）。
- 點旁直接寫名稱，`kind: gray` 的點淡化。
- `split: [橫軸分界, 縱軸分界]` 畫虛線十字，`quadrants` 依左上、右上、左下、右下標四格名稱。
- 建置時擋下：兩軸同名、點超出範圍、名稱重複、分界落在範圍外、只有一個點。

同頁疊放的區塊搶高度時，引擎給每個區塊 `max(下限, 水位下畫得出的高度)`，各區塊取同一個水位，加起來剛好用完可用高度（二分法求解，解唯一）。依內容取高度的區塊（表格、流程、卡片、公式…）水位夠高時只拿自己要的，其餘讓給撐滿配額的圖表、截圖與架構圖；水位低於內容時拿下限，所以內容取高度的區塊不會被均分壓成放不下，撐得開的區塊也不會在別人用不完時空著。沒有區塊宣告下限且都撐滿配額時就是均分。

下限（`Block.floor`）是區塊與引擎之間的契約：區塊畫在那麼矮的高度裡一定放得下、不壓到別人。右側卡片欄疊起來的高度、`columns` 與 `steps` 的條列放得下的高度、表格與卡片放得下內容的最矮高度（第二階字級）、流程、大數字列、流程圖、公式與參考文獻的內容高度，都是下限。撐滿配額的圖解（`swimlane`、`timeline_diagram`、`layers`）、橫幅與頁底註記不宣告。`Block.height` 隨配到的份額單調不減。測試（`tests/test_layout_floors.py`）對範本裡每一種有下限的區塊驗證三條，新區塊照樣被驗：畫在下限高度裡版面檢查（`lint_overlap`）乾淨且字沒畫出區塊底邊（夠）；再矮 0.25 吋就放不下（小，下限不是保守估計，同頁才放得下最多內容）；高度隨份額單調不減。圖與卡片欄並排時，圖自己的最矮高度也算進下限（直方圖的標線標籤列數、診斷圖縱軸每個刻度要有一行字、架構圖各列節點含徽章壓到最矮加列距）。擠的時候壓縮的是留白（方框上下 `BOX_AIR`、公式面板內距、大數字列下方空白），不是字級。

圖以讀得清楚為先，引擎用兩條硬限制守住（`design.yml` 的 `limits`），不靠逐頁目測：

- **圖的最矮高度**：橫條圖每根長條至少 `chart-min-row-h`（0.34 吋，多系列每多一條再加 0.24 吋），直條、折線、瀑布、圓餅與散佈圖的繪圖區至少 `chart-min-plot-h`（1.6 吋），統計圖（區間、折線帶、直方、箱形、熱圖…）的繪圖區同樣不低於它。與同頁其他區塊搶不到這個高度時停在建置並點名圖，不畫出壓成幾條細線、資料標籤互壓的圖；改法是拿掉或縮短同頁其他區塊、把圖與圖解拆成兩頁，或減少類別。
- **卡片欄最寬 `side-max-frac`**（內容寬的 40%）：圖至少拿到其餘六成。卡片文字長到需要更寬時停下並點名決定欄寬的那一行；縮短它，或把說明移到講稿備註。

一頁以圖為主：圖與圖解各要自己的最矮高度，同頁再疊一張圖解、卡片欄與註記通常放不下，就拆頁，不縮圖。

放不下有兩層，各自說出改法：單一區塊的下限比整頁可用高度（`Context.avail`）還高，由區塊自己的下限函式拋出（卡片疊不下、流程圖太高…，與畫圖時同一句）；各區塊的下限加起來放不下，由引擎點名占高度的區塊與各自最矮多少並停在建置。畫出來仍比可用範圍高時，同樣點名各區塊畫了多高、哪些比配到的還高。卡片之間最小距離 0.12 吋，再擠就停，不畫出互相壓到的卡片；建好後 `lint_overlap` 再量一次字有沒有互相壓到、有沒有高出自己的方框。

`formula` 把指標怎麼算畫在用到它的那張圖下面，不藏進講稿，也不用 `note` 的一行粗體字代替：

- `expr` 寫算式（最多兩行，兩式並列或分段時用），運算符號用全形（＝、＋、−、×、÷），正負號用 −（U+2212）與 +。
- `plug` 把頁上看得到的數字代進去（最多兩行），算式與結果要對得上圖表與備註。
- `terms` 每項一個符號與一句白話（最多 5 項）；縮寫與英文指標第一次出現就附中文名稱（平均絕對誤差 MAE）。
- `title` 是公式名稱，`kind` 選面板的語義色（預設 `gray`，要淡底加色寫 `blue_fill`）。
- 面板與版心等寬、一律置中，高度依內容；放不下一行就縮短，或把 `expr` 寫成兩行，不調字級。字數上限見〈字數上限速查表〉。
- 面板上下各留 0.08 吋，只包住算式，不做成和第二張主圖一樣高的方塊；頁面擠的時候收到 0.04 吋，字級不動。多出來的高度讓給同頁的主圖。程式畫的大圖要先知道格子，用 `shots.figure_slot(theme, formula={"expr": ...})`：寬是版心，高是內容區扣掉公式面板、區塊間距與一行圖說。頁面寫了 `lede` 時加 `lede=True`，高度再扣一行資料列。程式自己用 matplotlib 畫圖、要確認字放得進格子時，用 `deckstyle.measure.require_fit(text, size, avail_in, what)`（字寬用實際字型量，與零折行檢查同一套 `text_width_in`）：放不下拋 `FitError`（`SpecError` 的子類），訊息寫出文字、實際寬、空位與建議改法，圖端不必自己手寫量字與判斷。

`flow`、`arch-graph`、`timeline-diagram` 的方框文字預設靠左；`align: center` 讓整個區塊的節點改為置中（`arch-graph` 的 `zones` 與 `side-thesis` 不受影響）。等寬方框、每行字少時置中，不然方框右半留白；長句的圖維持靠左。

`shots` 的圖依長寬比縮放、靠左；寬度沒用完時右邊留白。密集的架構圖或流程圖整頁只放一張時寫 `figure: true`：圖撐滿區塊高度，有 `side` 時卡片欄接在圖的右緣、延伸到內容區右緣，圖說（標題一行、說明一行）移到卡片欄底部、與圖底對齊（與最後一張卡片之間固定多留一行，才不會被讀成卡片的內文），卡片欄的寬度由引擎依卡片與圖說最長一行算出（照零折行檢查的估寬），大圖拿走其餘，寬圖因此放得最大，規格不寫 `side-w`；沒有 `side` 時圖水平置中、圖說在圖下，圖說只留一行（12 pt 加與圖的 0.08 吋間距）；要更高才寫 `cap-h`。一般截圖列與 `chart` 的右側卡片欄同樣依文字取寬度，同一頁疊放的這類區塊共用最寬的一欄，卡片左緣上下對齊；橫條圖（`type: bar`）的繪圖區由引擎釘位：左側類別標籤欄依最長標籤取寬、同頁疊放的橫條圖共用最寬者，長條起點上下對齊，右側留資料標籤的寬度；`arch-graph` 的論證欄以 `layout.side-w` 為準，文字放不下時才加寬。`figure` 只收一張圖；卡片欄寬由引擎依圖的長寬比算，換圖不必重調。圖檔自帶標題、副標或頁尾結論，又和投影片標題重複時，寫 `trim: [上, 下]` 依原圖高度比例裁掉上下緣（如 `[0.08, 0.04]`）：只裁投影片上的圖、不另存圖檔，文件照樣引用完整的圖，裁掉的高度讓給圖本身放大。

有卡片欄的大圖想讓圖說像沒有卡片欄時一樣放在圖正下方置中，寫 `cap-below: true`（只配 `figure` 與 `side`）：圖少一行高，卡片欄與圖等高、不再為圖說讓寬。

### 統計圖

`interval_chart`、`histogram`、`boxplot`、`band_chart`、`bullet_chart`、`heatmap`、`diagnostic_plot` 與 `scatter` 一樣由引擎依數值繪製（PowerPoint 沒有這些圖，或原生圖在 LibreOffice 渲染不一致），位置全由資料換算，不手填座標：

- 軸的範圍預設由資料取整齊的刻度（1、2、5 倍數），要釘死就寫 `vmin`、`vmax`；軸寫了而資料或參考線超出範圍，建置就停下並說出超出哪一筆。
- 數字的負號印成「−」；`fmt` 以 `+` 開頭（如 `+#,##0;−#,##0`）時正數帶 `+`。橫軸名稱以繪圖區中心置中，列名與數字欄占掉繪圖區時也不折行。
- 圖由內容決定高度，並與 `chart` 一樣可帶右側論證欄 `side`（卡片可寫 `badge`）；圖的標籤與軸字級取自 `design.yml` 的 `scale.stat`，不在規格調字級。
- `histogram` 的 `edges` 比 `counts` 多一個；原始值用 `deckstyle.blocks.histogram.bins_of(values, bins)` 在 `facts` 函式裡分箱，組界取整齊的數。`boxplot` 的每一組寫 `values`（引擎用內含法算四分位數，超過 1.5 倍 IQR 的點畫成離群點）或寫齊 `low`、`q1`、`median`、`q3`、`high`，二選一。
- `band_chart` 的序列值寫 `null` 表示該點沒有資料，線在該處斷開；線尾的名稱標籤由引擎錯開，靠太近時補細導線連回線尾，不互壓。`band` 是以 `lo`、`hi` 夾出的淡色區域。`annotations` 在指定 `point`（整數索引或 `x` 名稱）加單點標註，或寫 `to-series` 畫兩線間的雙向差距箭頭，標註框由引擎自動避開資料線、色帶與其他標註，一定留在繪圖區內、不蓋住它指的點；沒寫 `vmax` 時，引擎依需要加高縱軸替標註框留白。框比繪圖區大，或寫了 `vmax` 而沒有不蓋點的位置時，建置停下：`label` 縮短或換行。`series[].kind` 支援 `dark`（墨色實線）呈現實際值。
- `heatmap` 的文字色依格底的明度自動選墨色或反白，維持對比；`diverging` 以 0 為中心（資料要跨過 0），正值用 `kind`、負值用 `neg-kind`（預設 `red`）；格子窄到放不下數字時建置停下，改減少欄數或 `fmt`。
- `bullet_chart` 的 `ranges` 由低到高、最多三段，是背景的品質分級；`target` 畫成短垂線。
- `fold_timeline` 的 `segments` 依 `days` 比例畫段落條，每次模擬考學前 `learn` 段、考緊接著的下一段：學習條在段界前 `gap` 天結束（斜線是隔離），考試條從段界起 `exam` 天，之後 `rest` 天不出題；`exam`＋`rest` 不得超過考試段的天數。條上的字放不下時建置停下，改縮短段名或減少段數。每列可寫一句 `caption`，畫在該列條右側、階梯留出的空位（單行；放不下建置停下，下面幾列空位少，說明寫在上面幾列）。位置全由天數換算，日期寫在 `lede` 或旁邊的卡片。
- `panel` 的 `weight` 決定面板相對寬度（預設等寬）；外框只有細線、方角，上緣一條語義色線。面板高度依字最多的那個面板、最多再鬆 0.4 吋；標題放不下時建置停下。
- `diagnostic_plot` 的兩軸範圍相同時對角線才有意義；`residual` 型的零線置中，殘差軸自動對稱。

橫條圖與直條圖要標出門檻、目標或平均時寫 `refs: [{at: 1792, label: "及格門檻 1,792", kind: red}]`（標籤含逗號要加引號）：在該數值畫一條貫穿全部長條的虛線。橫條圖是垂直線、標籤同色印在線頂（靠近圖框邊緣時往內縮）；直條圖是水平線、線的右端接一枚同色判定徽章寫標籤，圖右側留出徽章的寬度。繪圖區位置由引擎釘死，線才對得準長條，因此數值軸也要釘死：必寫 `vmax`（`vmin` 省略時為 0），`at` 須在軸範圍內，只用在 `type: bar`、`column`（直條圖不可關 `labels`）；`kind` 省略時是 `red`。資料標籤印在長條外側，數值貼近參考線的長條，標籤可能壓到線，建置後看成品，必要時調 `vmax`。

卡片（`cards` 的 `items`，以及 `chart`、`scatter`、`shots`、`bench-chart`、`arch-graph`、`swimlane` 的右側論證欄）可寫 `badge: 未達標`：標題右側的判定徽章，顏色跟著該則的 `kind`，與標題第一行置中、靠卡片右緣。標題的折行寬度先扣掉徽章，兩者不會互壓；右側論證欄的欄寬也把徽章算進去。徽章只放一個短判定（建議 6 字內，如「未達標」「通過」「偏高：占 43%」），不放說明。

表格列高依內容估算：首列（欄名）緊湊，只留字高加少許上下空白；內容列單行的等高，儲存格以 `\n` 分成兩三行的列自動撐高，總高照實際列高加總，置中與結論列位置都算得準；放不進可用高度時建置報錯，不會壓到結論列。`references` 的書目照原文寫成一整行，不要手動斷行：折在哪裡交給 PowerPoint，零折行檢查不管這個區塊；字串裡有半形逗號，YAML 要用 `- "..."` 逐行寫或整段加引號，不要寫進方括號清單。完整欄位表在各區塊的模組（`deckstyle/blocks/<區塊>.py` 的 `BLOCK.fields`），`deckstyle schema spec` 輸出同一份的 JSON Schema。

## 規格撰寫範式

```yaml
slides:
  - ref: 02 架構
    title: 三層架構：現場掃碼、雲端判定、資料留存
    blocks:
      - {block: arch-graph, cols: 3, rows: 2, nodes: [...], edges: [...]}
      - {block: note, lines: [規則僅存雲端一份]}
    notes: 講稿
  - ref: 成效
    title: 漏刷率逐週下降，第三週起穩定在 1% 以下
    blocks:
      - {block: chart, type: column, categories: [...], series: [...], highlight: [第 3 週, 第 4 週]}
    source: 資料來源：試點產線掃碼事件，第 1–4 週的每週平均；示例數據
  - ref: 下一步
    title: 五個月分三波上線：試點、校準、全廠推廣
    blocks:
      - {block: timeline-diagram, tracks: [...]}
      - {block: banner, kind: green, title: 核准試點預算，兩週內開始單線驗證}
```

最後一頁就是請求（時程加一條請求橫幅），不另加「謝謝」結語頁；段落靠 `ref`，不加分隔頁。引擎仍支援 `{type: divider, ...}` 與 `{type: closing, ...}`，故事線會標 ⚠。

- 卡片與右側註記：標題寫一句短結論，帶數字更好（「工時誤報 96 件」），內文一兩行寫成因或對策。同頁多段「**標籤**：說明」是生成式條列的套路，改成表格（標籤一欄、說明一欄），lint 會標出。
- 表格首列是欄名；儲存格只寫短詞，需要高亮才用 `[文字, kind]`。
- 一頁一個結論：主標題寫行動標題（結論句），不寫主題名；一頁一張主圖（[storyline.md](storyline.md)〈一頁的結構〉）。
- `note` 寫延伸影響，一行結束；多的話進講稿備註。有數據就寫 `source`。
- 圖說用白話描述畫面，不寫路徑與代號；數字標明是實測、示例或估算，未驗證的部分也要寫出來。

## 引擎分層

用語：規格裡的 `{block: …}` 叫**區塊**（`blocks/` 套件，每種一個模組）；`draw.py` 的文字、線、卡片這些繪製動作叫**繪圖原語**。繪圖函式與區塊的第一個參數都是 `t: Theme`，沒有模組層級的全域設定。

| 檔案 | 職責 | 何時改 |
| :--- | :--- | :--- |
| `brand.py`、`design.py`、`design.yml` | 讀品牌（`_brand.yml`）與設計參數並驗證 | 改約定的色票名稱、版面或字級 |
| `theme.py` | 品牌加設計參數組成不可變的 `Theme`（色、卡片樣式、線寬） | 新增 `kind` |
| `draw.py` | 繪圖原語：文字、線、圓角卡片、徽章、表格框線 | 新的畫法 |
| `blocks/` | 每種區塊一個模組，模組裡的 `BLOCK` 宣告欄位表、繪圖、大綱、額外驗證、高度估算與卡片欄寬；`REGISTRY` 收齊 | 新增或改區塊 |
| `template.py` | 由 `Theme` 產生真正的 PPTX 範本：佈景主題、母片、七個具名版面 | 新增版面、換母片結構 |
| `cover.py` | 分割封面右側的架構縮影（`cover-figure`）：驗證、依內容排版與大綱 | 縮影的版型或層型變動 |
| `legend.py` | 每頁右上的圖例：看方框的 `kind` 決定列哪幾項、沒說明或太像就停 | 圖例的位置或規則變動 |
| `engine.py` | 逐頁版面配置（`Deck`）與由規格產出整份簡報（`render`、`build`） | 版型變動 |
| `pipeline.py` | 建置＋零折行與白話命名檢查＋與交付檔比對，回傳 `Result`；`deckstyle build` 與專案自己的建置腳本共用 | 檢查流程變動 |
| `spec.py`、`schema.py` | 頁面與最上層的欄位、依區塊的欄位表驗證、由同一份欄位表產生 JSON Schema | 頁面或最上層欄位變動 |
| `config.py`、`yamlio.py` | 讀 `_quarto.yml`／`_metadata.yml` 的分層合併；布林與數字照 YAML 1.2 核心結構載入 | 分層規則變動 |
| `lint.py`、`outline.py`、`preview.py`、`export.py`、`pdffonts.py`、`cli.py` | 零折行、文字互壓與白話命名、規格轉 Markdown 大綱與只列標題的故事線（`outline --titles`）、逐頁預覽與監看、PDF 匯出、PDF 內嵌字型瘦身、命令列 | 工具變動 |

`spec.py`、`design.py`、`config.py`、`yamlio.py`、`facts.py`、`outline.py`、`schema.py` 匯入時不載入 python-pptx（測試會檢查）：只讀設定與作者的工具不必帶簡報套件。驗證區塊、輸出大綱與 schema 要讀區塊登記表，登記表和繪圖程式在一起，真正呼叫時才載入 python-pptx。

專案自己的建置腳本（在程式裡組規格、或要一次建好幾份）用 `deckstyle.pipeline`：`build(spec, out, base)` 建置並檢查，`check(spec, 交付檔, base)` 另比對交付檔，回傳的 `Result` 有違規清單、`ok`、`issues()`（每處一行）與 `summary()`；規格先以 `config.resolve` 分層合併。不另把引擎與 lint 組一遍：檢查項目（折行、白話命名、文字互壓…）只在 `pipeline` 接線，自己呼叫 `engine.build` 再逐項呼叫 `lint` 的建置腳本，之後新增的檢查就不會跑到。

## 範本：佈景主題、母片、版面

與 Quarto、pandoc 的 `reference-doc` 同一個模型：範本是一份 `.pptx`，版面以名稱找，內容放進版面的佔位符。標題、章節標籤、頁尾與頁碼是佔位符，不是文字方塊，所以大綱檢視、閱讀順序、「重設投影片」與換佈景主題都照 PowerPoint 的規矩運作；頁碼是欄位，換頁序自動更新。

| 版面 | 佔位符 idx | 說明 |
| :--- | :--- | :--- |
| `Title Slide` | 標題 0、副標 1、類別 13、底部說明 14 | 封面，沒有頁尾；底部說明預設印作者 |
| `Split Cover` | 同 `Title Slide` | 分割封面（`cover-figure`）：佔位符只佔左側，右側淡底面板是版面的一部分，架構縮影由 `cover.py` 畫 |
| `Title Only` | 標題 0、章節標籤 13、頁尾 11、頁碼 12 | 內容頁；內容區是自由畫布，區塊畫在上面 |
| `Section Header` | 標題 0、說明 1、章節標籤 13、頁尾與頁碼 | 章節分隔頁（`type: divider`；相容舊規格，新簡報不用） |
| `Closing` | 標題 0、副標 1、底部說明 14 | 結語頁（`type: closing`；相容舊規格，新簡報不用） |
| `Title and Content`、`Blank` | Office 慣例 | 名稱與 Quarto、pandoc 查的相同，範本可直接當它們的 `reference-doc`，也供在 PowerPoint 手工加頁 |

- 配色與字型進佈景主題的槽（見 [declarations.md](declarations.md)「品牌」），在 PowerPoint 新增形狀與圖表也用這組色；文字不在每個 run 寫字型名稱，由佈景主題決定；唯一例外是架構縮影的等寬小字（佈景主題沒有等寬字型的槽，值取自品牌）。
- 換外觀：改 `_brand.yml`（顏色與字型）或 `design.yml`（版面）；或 `uv run deckstyle template -o 範本.pptx` 匯出空範本在 PowerPoint 手工做頁面。
- 零折行 lint 會解析佔位符從版面與母片繼承的字級、粗體與內距，標題也檢查。
- 無障礙：每頁標題是標題佔位符；圖片、圖表與表格有替代文字；文字標 `lang`。

## 擴充區塊的守則

引擎目前的區塊如上表。要加新的區塊，在 `deckstyle/blocks/` 加一個模組、登記進 `REGISTRY`，再在範例加一頁示範；驗證、JSON Schema、大綱與版面配置都讀登記表，不必改別處。測試會檢查每個區塊的宣告齊全、範例用到每個區塊、大綱每個區塊都有輸出。模組裡的 `BLOCK = Block(...)`（定義在 `blocks/_base.py`）：

1. `fields`：欄位表（`req` 必填、`opt` 選填、`lists` 元素的欄位表、`kinds` 值須為 kind、`enums` 列舉），建置的驗證與 JSON Schema 都讀它；`types` 補本區塊欄位的 JSON 型別（沒補只是編輯器不檢查該欄型別）。
2. `draw`：簽章 `(t, slide, y, height, ctx, *, 欄位…) -> 實際佔用的高度`；`height` 是頁面配給它的高度上限，`ctx`（`Context`）帶簡報目錄 `assets` 與同頁共用的卡片欄寬 `side_min`、類別標籤欄寬 `label_min`，規格不寫。
3. `outline`：這個區塊在 Markdown 大綱裡的一段。
4. 需要時：`check`（欄位表以外的驗證，如表格形狀）、`height`（配到某個高度時實際畫多高；不給就撐滿配額）、`side`（右側卡片欄要多寬）、`floor`（最矮能畫到多高而不壓疊、不截字，如右側卡片欄疊起來的高度；引擎先保證它，下限比整頁還高時由它自己拋出改法，見〈區塊欄位速查〉的配高段；測試對範本裡的每種區塊驗證畫得進下限）、`label`（橫條圖類別標籤欄寬）、`placement`（`fixed` 先拿自己的高度，`bottom` 釘在頁底）、`data`（畫的是量測或統計數據：故事線會標出沒寫 `source` 的頁）、`exhibit`（圖、表或圖解，能當一頁的主圖；文字區塊不設，只有文字區塊的頁故事線會標出）。
5. 在 `deckstyle/templates/` 加示範：核心用法放 `default/deck.yml`，選填欄位與列舉值放 `gallery/deck.yml`，架構圖的畫法放 `architecture/deck.yml`。`tests/test_template_coverage.py` 要求內建範本聯集用到每個區塊的每個選填欄位與每個非顏色列舉值，漏了會列出缺哪個；確實不適合示範的寫進該測試的 `EXEMPT` 並註明理由。

其餘規則：

- 顏色、字型、圓角、線寬一律取自 `Theme`（品牌來自 `_brand.yml`，其餘來自 `design.yml`），不在區塊內寫死色碼（測試會擋）；圖解的佈局、外形與線條樣式取自 `design.yml` 的 `diagram` 與 `edges`，新的圖解數值加在那裡，不在模組另設常數；連線標籤的文字框透明，直角連線。
- 圖片放在消費端專案，引擎只收路徑，不內嵌二進位資料；缺檔要在建置時停下。
- 改了引擎行為就跑 `tests/test_limits.py`，字數上限表跟著更新。
- 改執行期依賴前，先想用到這個引擎的專案的鎖定檔會跟著變。
