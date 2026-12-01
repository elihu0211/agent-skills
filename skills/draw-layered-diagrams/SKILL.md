---
name: draw-layered-diagrams
description: >-
  以 YAML 宣告畫分層圖並直接輸出兩倍解析度 PNG：淡色層帶、左側層名面板、圓角方塊、層間說明框或跨層的直角接線與 ★ 結論，整個系列風格一致，文字溢出或版面壓疊就停。
  用於畫分層架構圖、有跨層與回饋關係的分層系統圖、協定堆疊（如 OSI 七層）、多套系統的分層對照或願景藍圖等文件與報告插圖，把風格不一的示意圖重畫成同一系列，或修正 draw.py 回報的 overflow、layout 後重新出圖時。
license: MIT
compatibility: 需要 uv（pyyaml 由腳本的 PEP 723 宣告安裝）與 Google Chrome 或 Chromium（headless 截圖）；只驗規格的 --check 不需要 Chrome。
metadata:
  author: elihu0211
---

# 畫分層架構圖

一張分層圖寫成一份 YAML 規格，由 `scripts/draw.py` 畫成固定風格的 PNG：色票、版面與字級都在引擎裡，任何主題畫出來都像同一系列。規格是圖的唯一來源，PNG 隨時由它重建。

## 先讀

- 消費端 repo 的 `AGENTS.md`：它的圖檔位置、命名與提交規則優先於本技能。
- 寫規格前讀 [references/spec.md](references/spec.md)：鍵、方塊上限、字數參考與色票用途。
- 照範例起手：[兩欄對照、虛線層與說明框](assets/examples/osi-bms-iiot.yml)、[單欄與方向箭頭](assets/examples/three-tier-web.yml)、[節點圖：跨層連線、群組、旁註與回饋線](assets/examples/order-fulfilment-graph.yml)、[節點圖：跨層側欄、條列面板與大型箭頭](assets/examples/edge-cloud-loop-graph.yml)。

## 步驟

1. **定層與模式**：一層一條層帶，由上而下排（抽象在上、具體在下，或順著資料流）。只需要表達「誰在哪一層」用層帶模式（要對照兩三套系統時加 `columns`）；有任何一條關係不是「整層對下一層」（節點對節點、跨層、回饋）就用節點圖模式，別用說明框或文字註記代替那條線。重畫既有的圖時，先列出原圖的節點與連線清單。完成：寫得出每一層的名稱，以及每一條要畫的關係從誰到誰。
2. **查事實**：每個方塊的歸層、標準名稱、埠號、版本與發布狀態，回到一手來源（標準本文、官方登錄表、規格書）核對；協定依它自己的標準歸層，參考模型（如 OSI）只作對照。在規格檔頂端註解寫核對日期與來源。完成：每一句都追得到來源，查不到的就不寫進圖。
3. **寫規格**：照 [references/spec.md](references/spec.md) 寫 YAML，放在圖檔旁、同名 `.yml`；方塊三行分工為標題（名詞）、重點（最該記住的一點）、補充（限定或例子）。執行 `uv run <技能目錄>/scripts/draw.py <規格> --check`。完成：結束碼 `0`。
4. **輸出並目視**：去掉 `--check` 重跑，得到同名 `.png`（或用 `-o` 指定）；打開 PNG 看一遍。完成：PNG 尺寸是畫布的兩倍，重點落在對的層與欄，每個箭頭的方向就是想說的流向；重畫既有的圖時，原圖的節點與連線逐一對得上。
5. **交付**：文件、簡報只引用 PNG；規格與 PNG 一起提交，消費端的建置說明寫上重畫指令。消費端有 pre-push 或 CI 時掛上 `draw.py --check --verify-png <目錄>`（見 [references/spec.md](references/spec.md)〈一次處理多份規格〉），不合格的規格、忘記重畫的 PNG 與引擎更新後過期的舊圖當場就擋下；編輯當下的回饋照 [references/integration.md](references/integration.md) 在提交進 repo 的 `.claude/settings.json` 接 `scripts/hook.py`：改了規格就重畫 PNG 並跑版面守門，收尾前再依 git 驗一次。完成：改圖的唯一做法是改規格，PNG 由 hook 或重跑產生。

## 規則

- **溢字就改寫字句**：`overflow` 擋下時縮短用詞，或把內容挪到下一行（標題 → 重點 → 補充）；字級、間距與方塊高度是風格本身，保持引擎預設。
- **版面擋下就改走線**：`layout` 擋下時照 [references/spec.md](references/spec.md)〈版面守門〉的順序調整，讓每條線和每個標籤都看得清楚。
- **色彩表達語意**：相鄰層不同色，同一個意思在系列圖裡用同一色；`dashed` 只給標準之外、延伸或願景的層；說明框只寫一句層與層之間流動的東西。
- **一張圖一句結論**：`footer` 寫讀者看完要帶走的那句話，引擎自動加 ★。
- **交付格式只有 PNG**：文件、簡報引擎與 LaTeX 都讀得了，無損壓縮讓文字與細線保持銳利；`--svg` 只供除錯，不進版控。
- **範圍是「分層的圖」**：節點分得進幾個由上而下的層才用本技能；時序圖、ER 圖、狀態圖與沒有分層的流程圖交給 Mermaid 類工具。
