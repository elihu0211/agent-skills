---
name: draw-mermaid-diagrams
description: "在 Markdown／Quarto 文件裡撰寫與優化 Mermaid 圖表程式碼，顏色交給閱讀器主題、隨深／淺色自動切換，版面控制在閱讀欄讀得清楚的大小，並以離線 lint 腳本驗證。\
  用於新增或優化 Mermaid 流程圖、架構圖、時序圖（sequenceDiagram）、ER 圖（erDiagram）、狀態圖或類別圖，\
  圖拉得太長太寬、字太小、連線交錯或 subgraph 的 direction 沒有作用要重排版面，\
  或修正 Mermaid 在暗黑模式撞色、黑字配黑底看不見與語法錯誤時。"
license: MIT
compatibility: 需要 python3（>=3.11，僅標準函式庫，亦可用 uv run 執行）；--check-mmdc 為選用，需安裝 mmdc；--check-pele 為選用，需 Node 20 以上（首次另需 npm 下載 pele）。
metadata:
  author: elihu0211
---

# 撰寫現代 Mermaid 圖表

產出支援深／淺色自動切換的 Markdown（`.md`）／Quarto（`.qmd`）Mermaid 圖表，並以離線腳本驗證每個圖表區塊。各閱讀器用自己內建的引擎與版本繪圖，支援的語法以它為準：在那個閱讀器放一張內容只有 `info` 的 `mermaid` 圖，就會畫出引擎與版本。Obsidian 1.15 起不用 Mermaid.js，改用自家的 Pele（[Obsidian changelog](https://obsidian.md/changelog/)，2026-12-22 核對）。

## 先讀

- 消費端 repo 的 `AGENTS.md`：它的圖表規範、色票與檢查指令優先於本技能。
- 語意色票與各類圖表範本（分層、帶狀、時序圖、ER 圖、狀態圖、靜態雙圖）：[references/patterns.md](references/patterns.md)。
- 編輯器／CI 自動檢查接線：[references/integration.md](references/integration.md)。

## 步驟

1. **決定圖表類型與閱讀方向**：依訊息結構選型（系統分層用 `flowchart`、呼叫流程用 `sequenceDiagram`、資料表關聯用 `erDiagram`、生命週期用 `stateDiagram-v2`、物件關係用 `classDiagram`），從 patterns.md 最接近的範本改起。完成：每張圖的類型與主軸方向已定。
2. **顏色與外觀交給閱讀器**：不寫 `theme`、`themeVariables` 與 `look`；只有間距要調時才在頂端加 `---`／`config:` 的 YAML frontmatter。既有 `.qmd` 裡的 `look: neo` 要拿掉：Quarto 1.11.9 內建的 Mermaid 11.12.0 會把線畫得碰不到箭頭（2026-12-22 編譯確認），lint 不擋這一項。完成：圖裡沒有主題設定，也沒有填色與字色。
3. **每個 `subgraph` 加上 ID、透明底與語意邊框**：寫成 `subgraph <id>["標題"]`，並配對 `style <id> fill:transparent,stroke:<語意色>,stroke-width:1.5px`。完成：每個 `subgraph` 都能用 ID 指名，且底色透明。
4. **執行離線驗證腳本**：`python3 <技能目錄>/scripts/lint_mermaid.py <檔案或目錄>`（亦可用 `uv run`）；有 `mmdc` 就加 `--check-mmdc --check-layout` 確認畫得出來、大小讀得了。完成：結束碼 `0`。
5. **Obsidian 知識庫改用 Pele 驗證**：加 `--check-pele <版本>`，`mmdc` 或 GitHub 畫得出來不代表 Obsidian 畫得出來。版本寫進專案的守門設定，升級 Obsidian 後一併改。完成：沒有 `pele-syntax`。

## 驗證腳本

不加旗標時只做靜態規則（主題、填色、`subgraph` 底色與 ID、`%%{init}%%`、時序圖色塊）。以下旗標各管一件事，可以併用：

| 旗標 | 作用 |
|------|------|
| `--check-mmdc` | 用 `mmdc`（`@mermaid-js/mermaid-cli`）渲染每個區塊，確認 Mermaid.js 畫得出來；`.qmd` 先拿掉開頭的 `%%\|` 選項列，與 Quarto 相同 |
| `--check-pele 版本｜JS` | 用 [Pele](https://github.com/obsidianmd/pele) 解析每個 `.md` 區塊，確認 Obsidian 畫得出來，回報 `pele-syntax`。給版本號時第一次用 `npm install --ignore-scripts` 下載到使用者快取，之後離線；也可給 Pele 的 IIFE 打包檔路徑 |
| `--check-layout` | 量畫出來的尺寸：縮到閱讀欄後字太小回報 `layout-wide`，流程圖太高回報 `layout-tall`（門檻見 `--help`）。由畫這份文件的引擎量：給了 `--check-pele` 時 `.md` 用 Pele，其餘用 `mmdc` |
| `--column-px N` | `--check-layout` 用的閱讀欄寬。預設跟著引擎：Pele 用 Obsidian 的 700px，`mmdc` 用 800px；讀者看到的欄寬不同時才給 |
| `--mmdc-timeout 秒數` | 每個區塊呼叫 `mmdc` 的逾時 |
| `--limit N` | 文字輸出最多列幾筆（`0` 為全部） |
| `--json` | 印出 `{"ok", "count", "findings": [{"rule", "file", "line", "message"}], "files_checked", "blocks_checked"}`，不受 `--limit` 截斷 |

問題逐筆印到 stdout（`檔案:行: [規則] 說明`），最後一行是 `OK：…` 或 `FAIL：…`。結束碼：`0` 無問題、`1` 有問題、`2` 用法或環境錯誤（路徑不存在、找不到要用的 `mmdc` 或 Node、Pele 下載失敗）。給目錄時略過 `.git`、`node_modules`、`_output` 等產物目錄；直接指定的 `.md`／`.qmd` 檔案一律檢查。修改腳本後執行 `bash scripts/test.sh`。

## 規則

- **跨層連線接 subgraph，不接裡面的節點**：內部節點一連到外部，該 `subgraph` 的 `direction` 就失效，圖拉成長條、連線繞遠。層多或分支多時用分層帶狀（整張 `TB`、每層一個 `direction LR` 的 subgraph），仍放不下就拆成兩張圖。
- **禁寫死主題與填色**：`classDef`／`style` 不寫 `transparent`／`none` 以外的 `fill`，也不寫任何 `color:`；寫死的一邊在另一個主題會變成黑字配黑底。層級改用語意 `stroke` 區分，且邊框色在深、淺底上都要看得見（見 patterns.md〈語意邊框色票〉）。
- **節點標籤含特殊字元時加雙引號**：標籤含括號、方括號、冒號或全形符號時以 `"..."` 包裹，避免解析失敗。
- **時序圖不加 `rect` 色塊**：`rect rgb(...)` 在暗黑模式會形成破碎色塊；步驟編號用 `autonumber`，分支用 `alt`／`else`。
- **需要固定品牌色票時改用靜態雙圖**：文件必須呈現精確品牌色而非跟隨主題時，輸出深／淺兩張 SVG，以 `<picture>` 與 `prefers-color-scheme` 切換（見 patterns.md）。
