---
name: draw-layered-diagrams
description: "以 YAML 規格畫分層圖並直接輸出兩倍解析度 PNG 圖檔：淡色層帶、圓角方塊、跨層直角接線與說明框由引擎排版，\
  顏色與字型讀專案的 _brand.yml，整個系列風格一致，文字溢出或版面壓疊就停。\
  用於把分層架構圖、要畫出跨層或回饋連線的系統圖、協定堆疊（如 OSI 七層）、多套系統的分層對照或願景藍圖輸出成 PNG，\
  把風格不一的示意圖重畫成同一系列，換品牌色或字型後重畫，或修正 draw.py 回報的 overflow、layout、brand 後重新出圖時。"
license: MIT
compatibility: 需要 uv（pyyaml、fonttools 由腳本的 PEP 723 宣告安裝）與 Chrome、Chromium 或 Edge（headless 截圖；Windows、macOS、Linux 皆可）；只驗規格的 --check 不需要瀏覽器。
metadata:
  author: elihu0211
---

# 畫分層架構圖

一張分層圖寫成一份 YAML 規格，由 `scripts/draw.py` 畫成固定風格的 PNG：尺寸與字級取自 [assets/design.yml](assets/design.yml)，顏色與字型讀專案的 `_brand.yml`，任何主題畫出來都像同一系列，也和同專案的文件、簡報同色同字。規格是圖的唯一來源，PNG 隨時由它重建。

## 先讀

- 消費端 repo 的 `AGENTS.md`：它的圖檔位置、命名與提交規則優先於本技能。
- 寫規格前讀 [references/spec.md](references/spec.md)：鍵、方塊上限、字數參考與色族用途。
- 專案第一次畫圖、換品牌，或 `brand` 擋下時讀 [references/brand.md](references/brand.md)：找哪一份 `_brand.yml`、要有哪些色票、色族怎麼換算、字型與 `--doctor`。
- 照最接近的範例起手，每份只示範一種畫法：[單欄層帶與方向箭頭](assets/examples/lakehouse-bands.yml)、[多欄對照](assets/examples/http2-http3-columns.yml)、[節點圖：跨層連線](assets/examples/radiology-graph.yml)、[節點圖：回饋連線](assets/examples/autoscaling-feedback-graph.yml)。

## 步驟

1. **定層與模式**：一層一條層帶，由上而下排（抽象在上、具體在下，或順著資料流）。只需要表達「誰在哪一層」用層帶模式（要對照兩三套系統時加 `columns`）；有任何一條關係不是「整層對下一層」（節點對節點、跨層、回饋）就用節點圖模式，別用說明框或文字註記代替那條線。重畫既有的圖時，先列出原圖的節點與連線清單。完成：寫得出每一層的名稱，以及每一條要畫的關係從誰到誰。
2. **查事實**：每個方塊的歸層、標準名稱、埠號、版本與發布狀態，回到一手來源（標準本文、官方登錄表、規格書）核對；協定依它自己的標準歸層，參考模型（如 OSI）只作對照。在規格檔頂端註解寫核對日期與來源。完成：每一句都追得到來源，查不到的就不寫進圖。
3. **寫規格**：照 [references/spec.md](references/spec.md) 寫 YAML，放在圖檔旁、同名 `.yml`；方塊三行分工為標題（名詞）、重點（最該記住的一點）、補充（限定或例子）。執行 `uv run <技能目錄>/scripts/draw.py <規格> --check`。完成：結束碼 `0`。
4. **輸出並目視**：在這台機器第一次出圖先跑 `uv run <技能目錄>/scripts/draw.py --doctor <規格目錄>`，品牌、瀏覽器與字型都打勾才往下。去掉 `--check` 重跑，得到同名 `.png`（或用 `-o` 指定）；打開 PNG 看一遍。完成：PNG 尺寸是畫布的兩倍，重點落在對的層與欄，每個箭頭的方向就是想說的流向；重畫既有的圖時，原圖的節點與連線逐一對得上。
5. **交付**：文件、簡報只引用 PNG；規格與 PNG 一起提交，消費端的建置說明寫上重畫指令。消費端有 pre-push 或 CI 時掛上 `draw.py --check --verify-png <目錄>`（見 [references/spec.md](references/spec.md)〈一次處理多份規格〉），不合格的規格、忘記重畫的 PNG 與引擎更新後過期的舊圖當場就擋下；編輯當下的回饋照 [references/integration.md](references/integration.md) 接上跨宿主 hook（支援 Git/CI、Claude Code、Grok Build（原 Cursor）、Gemini CLI）：改規格就跑純 CPU 版面檢查，收尾前再依 git 驗一次。完成：改圖的唯一做法是改規格，PNG 由重跑或 hook 產生。

## 規則

- **溢字就改寫字句**：引擎已先放寬畫布、斷開長標題，`overflow` 仍擋下時縮短用詞，或把內容挪到下一行（標題 → 重點 → 補充）；字級、間距與方塊高度是整個系列共用的風格，專案不另改 `design.yml`。
- **版面交給引擎**：規格只寫結構（層、列、`at`、誰連到誰、接哪一邊，必要時用 `@` 定線從哪一段出發）；畫布寬、留白、間距、走線中段、回路深度、L 形線的接點與標籤位置由引擎算，規格沒有這些鍵，寫了會以 `schema` 擋下，照訊息刪掉即可。`layout` 擋下時照 [references/spec.md](references/spec.md)〈版面守門〉的順序改結構（移動節點、換接點）。
- **色彩表達語意**：相鄰層不同色，同一個意思在系列圖裡用同一色；`dashed` 只給標準之外、延伸或願景的層；說明框只寫一句層與層之間流動的東西。規格只寫色族名稱，色碼與字型在專案的 `_brand.yml`；`brand` 擋下時照訊息在品牌補色票，不在規格或引擎裡寫色碼。
- **一張圖一句結論**：`footer` 寫讀者看完要帶走的那句話，引擎自動加 ★。
- **交付格式只有 PNG**：文件、簡報引擎與 LaTeX 都讀得了，無損壓縮讓文字與細線保持銳利；`--svg` 只供除錯，不進版控。
- **範圍是「分層的圖」**：節點分得進幾個由上而下的層才用本技能；時序圖、ER 圖、狀態圖與沒有分層的流程圖交給 Mermaid 類工具。
- 驗證本技能的腳本：`bash scripts/test.sh`。
