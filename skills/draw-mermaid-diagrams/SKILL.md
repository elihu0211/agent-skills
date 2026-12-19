---
name: draw-mermaid-diagrams
description: "在 Markdown／Quarto 文件裡撰寫與優化 Mermaid 圖表程式碼，顏色交給閱讀器主題、隨深／淺色自動切換，版面控制在閱讀欄讀得清楚的大小，並以離線 lint 腳本驗證。\
  用於新增或優化 Mermaid 流程圖、架構圖、時序圖（sequenceDiagram）、ER 圖（erDiagram）、狀態圖或類別圖，\
  圖拉得太長太寬、字太小、連線交錯要重排版面，\
  或修正 Mermaid 在暗黑模式撞色、黑字配黑底看不見與語法錯誤時。"
license: MIT
compatibility: 需要 python3（>=3.11，僅標準函式庫，亦可用 uv run 執行）；--check-mmdc 為選用，需安裝 mmdc；--check-pele 為選用，需 Node 20 以上（首次另需 npm 下載 pele）。
metadata:
  author: elihu0211
---

# 撰寫現代 Mermaid 圖表

產出支援深／淺色自動切換的 Markdown（`.md`）／Quarto（`.qmd`）Mermaid 圖表，並以離線腳本驗證每個圖表區塊。各閱讀器用自己內建的 Mermaid 版本繪圖，支援的語法與外觀以該版本為準：GitHub 可在 ` ```mermaid ` 區塊寫 `info` 查版本；Obsidian 1.15 起改用自家的 Pele 繪圖，官方稱相容 Mermaid 12.1.0 語法（2026-12-06 核對 Obsidian 1.15 changelog 與 Pele compatibility）。

## 先讀

- 消費端 repo 的 `AGENTS.md`：它的圖表規範、色票與檢查指令優先於本技能。
- 各類圖表完整範本（流程圖、時序圖、ER 圖、狀態圖、靜態雙色 `<picture>`）見 [references/patterns.md](references/patterns.md)。
- 編輯器／CI 自動檢查接線見 [references/integration.md](references/integration.md)。

## 步驟

1. **決定圖表類型與閱讀方向**：依訊息結構選型（系統分層用 `flowchart LR` 或 `TB`、呼叫流程用 `sequenceDiagram`、資料表關聯用 `erDiagram`、生命週期用 `stateDiagram-v2`、物件關係用 `classDiagram`）。水平分層架構（`flowchart LR` + `subgraph` 內 `direction TB`）不論幾層，跨層連線都連 subgraph 本身（內部節點一連到外部，該 subgraph 的 `direction` 就失效），細節與範例見 [references/patterns.md](references/patterns.md)。完成：確定每張圖的類型與主軸方向。
2. **套用 YAML frontmatter，交出主題**：以頂端 `---` `config:` 區塊宣告 `look: neo` 與間距參數，不用舊版 `%%{init: ...}%%`，不寫 `theme` 或 `themeVariables`，交給閱讀器切換深／淺色（Mermaid 的 `redux-color`、`redux`、`neo` 各有深色版，另有 `dark`；mermaid@12.3.0 `docs/config/theming.md`，2026-12-02 核對）。完成：每個區塊用 YAML frontmatter，無寫死主題或色碼。
3. **為所有 `subgraph` 加上 ID、透明底與語意邊框**：寫成 `subgraph <id>["標題"]`，並配對 `style <id> fill:transparent,stroke:<語意色>,stroke-width:1.5px`（虛線延伸加 `stroke-dasharray: 5 5`），避免只寫含空白標題造成 Mermaid 自動編號 ID 而無法套用 `style`。完成：每個 `subgraph` 都有 ID、`fill:transparent` 與語意 `stroke`。
4. **執行離線驗證腳本**：`python3 <技能目錄>/scripts/lint_mermaid.py <檔案或目錄> --require-frontmatter`（亦可用 `uv run`）；有 `mmdc` 就加 `--check-layout` 量畫出來的尺寸。完成：結束碼 `0`。
5. **Obsidian 知識庫另以 Pele 驗證語法**：加 `--check-pele <版本>`。Obsidian 不用 Mermaid.js 繪圖，`mmdc` 或 GitHub 畫得出來不代表它畫得出來。版本寫進專案的守門設定，升級 Obsidian 後一併改；查使用中的版本：Obsidian 內附 `lib/pele.min.js` 的檔頭。完成：沒有 `pele-syntax`。

## 驗證腳本

| 旗標 | 作用 |
|------|------|
| `--require-frontmatter` | Mermaid 12 起預設 neo 外觀的類型（`flowchart`／`graph`、`sequenceDiagram`、`classDiagram`、`erDiagram`、`stateDiagram`（含 `stateDiagram-v2` 前綴）、`requirementDiagram` 與幾個 beta 類型）須在 `config:` 直屬層寫 `look: neo`；`pie`、`gantt` 等預設 classic 外觀的類型不要求（mermaid@12.3.0 theming〈Per-diagram defaults〉，2026-12-02 核對）。寫明是為了讓內建較舊 Mermaid 的閱讀器也採同一外觀，前提是該版本支援 |
| `--check-mmdc` | 另外呼叫 `mmdc` 渲染每個區塊檢查語法（需安裝 `@mermaid-js/mermaid-cli`）；`.qmd` 先拿掉開頭的 `%%\|` 選項列，與 Quarto 相同 |
| `--mmdc-timeout 秒數` | 每個區塊呼叫 `mmdc` 的逾時（預設 30） |
| `--check-layout` | 用 `mmdc` 渲染後量尺寸，以約 800px 的閱讀欄估算：字小於 9px 回報 `layout-wide`，`flowchart`／`graph` 顯示高度超過 1400px 回報 `layout-tall`。同時給 `--check-pele` 時，`.md` 改量 Pele 排出的版面（Obsidian 實際畫的樣子），不需要 `mmdc` |
| `--check-pele 版本｜JS` | 用 Obsidian 的繪圖引擎 [Pele](https://github.com/obsidianmd/pele) 解析每個 `.md` 區塊，回報 `pele-syntax` 與行號。給版本號時第一次用 `npm install --ignore-scripts` 下載到使用者快取，之後離線；也可給 Pele 的 IIFE 打包檔路徑 |
| `--limit N` | 文字輸出最多列幾筆（預設 50，`0` 為全部） |
| `--json` | 印出 `{"ok", "count", "findings": [{"rule", "file", "line", "message"}], "files_checked", "blocks_checked"}`，列出全部、不受 `--limit` 截斷 |

問題逐筆印到 stdout（`檔案:行: [規則] 說明`），最後一行是 `OK：…` 或 `FAIL：…`。結束碼：`0` 無問題、`1` 有問題、`2` 用法或環境錯誤（路徑不存在、加了 `--check-mmdc` 卻找不到 `mmdc`、`--check-pele` 找不到 Node 或下載失敗）。給目錄時略過 `.git`、`node_modules`、`_output` 等產物目錄；直接指定的 `.md`／`.qmd` 檔案一律檢查（其他副檔名略過）。修改腳本後執行 `bash scripts/test.sh`。

## 規則

- **語法通過不代表讀得了**：層多或分支多的架構圖用分層帶狀（整張 `TB`、每層一個 subgraph 且 `direction LR`、跨層連線只接 subgraph；層內彼此無關的節點用 `~~~` 串起，否則會直排成一欄），範本見 [references/patterns.md](references/patterns.md)；連進內部節點會讓該層 `direction` 失效，圖拉成長條、連線繞遠。
- **禁寫死主題與填色**：不在圖表內寫 `theme`、`themeVariables`，或 `classDef`／`style` 中 `transparent`／`none` 以外的 `fill` 與任何 `color:#...`（會鎖死主題，暗黑模式下黑字配黑底），改以 `fill:transparent` 與語意 `stroke` 區分層級。
- **節點標籤含特殊字元時加雙引號**：標籤內含括號、方括號、冒號或全形符號時以 `"..."` 包裹，避免解析失敗。
- **時序圖不加零碎 `rect` 色塊**：需要步驟編號時直接加 `autonumber`，不用 `rect rgb(...)` 填色（在暗黑模式會形成破碎色塊）；分支改用原生 `alt`／`else`。
- **需要固定品牌色票時改用靜態雙圖**：若文件必須呈現精確品牌色而非跟隨主題，輸出深／淺兩張 SVG 並以 HTML `<picture>` 與 `prefers-color-scheme` 切換（見 [references/patterns.md](references/patterns.md)）。
