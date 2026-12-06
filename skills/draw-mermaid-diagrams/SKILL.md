---
name: draw-mermaid-diagrams
description: >-
  在 Markdown 文件撰寫與優化支援深／淺色主題自動切換的 Mermaid 圖表（frontmatter look: neo、subgraph 以 fill:transparent 配語意邊框、零寫死字色與背景色），並附離線 lint 腳本驗證。
  用於新增或優化 Mermaid 架構圖、時序圖（sequenceDiagram）、ER 圖（erDiagram）、狀態圖（stateDiagram／stateDiagram-v2）與類別圖，或修正 Mermaid 在暗黑模式紫底藍字撞色、黑字配黑底看不見與語法錯誤時。
license: MIT
compatibility: 需要 python3（>=3.11，僅標準函式庫，亦可用 uv run 執行）；--check-mmdc 為選用，需安裝 mmdc。
metadata:
  author: elihu0211
---

# 撰寫現代 Mermaid 圖表

產出不寫死色碼、把深／淺色交給閱讀器主題的 Mermaid 圖表，並以離線腳本驗證每個圖表區塊。各閱讀器用自己內建的 Mermaid 版本繪圖，支援的語法與外觀以該版本為準：GitHub 可在 ` ```mermaid ` 區塊寫 `info` 查版本；Obsidian 1.15 起改用自家的 Pele 繪圖，官方稱相容 Mermaid 12.1.0 語法（2026-12-02 核對 GitHub〈Creating diagrams〉與 Obsidian 1.15 changelog）。

## 先讀

- 消費端 repo 的 `AGENTS.md`：它的圖表規範、色票與檢查指令優先於本技能。
- 需要各類圖表完整範本（流程圖、時序圖、ER 圖、狀態圖、靜態雙色 `<picture>`）時，讀 [references/patterns.md](references/patterns.md)。
- 要在編輯器或 CI 自動攔截寫死色碼／舊版 init，接線方式見 [references/integration.md](references/integration.md)。

## 步驟

1. **決定圖表類型與閱讀方向**：依訊息結構選型（系統分層用 `flowchart LR` 或 `TB`、呼叫流程用 `sequenceDiagram`、資料表關聯用 `erDiagram`、生命週期用 `stateDiagram-v2`、物件關係用 `classDiagram`）。超過三層的分層架構可用水平 `flowchart LR` 並在各 `subgraph` 內設 `direction TB`，但 subgraph 裡只要有節點連到外部，這個 `direction` 就失效、改沿用外層方向；跨層連線改連 subgraph 本身（`Sources --> Ingress`），不要連進內部節點（Mermaid flowchart 文件〈Direction in subgraphs〉Limitation，2026-12-02 核對）。完成：確定每張圖的類型與主軸方向。
2. **套用 YAML frontmatter，不寫死主題**：以 `---` 包裹的 `config:` 宣告 `look: neo` 與間距參數，不寫 `theme` 或 `themeVariables`，主題留給閱讀器依深／淺色模式決定（Mermaid 的 `redux-color`、`redux`、`neo` 各有官方深色版 `redux-dark-color`、`redux-dark`、`neo-dark`，另有供深色模式用的 `dark`；mermaid@12.3.0 `docs/config/theming.md`，2026-12-02 核對）。完成：每個圖表區塊都用 YAML frontmatter，沒有寫死的 `theme` 或文字／背景色碼。
3. **為所有 `subgraph` 加上 ID、透明底與語意邊框**：寫成 `subgraph <id>["標題"]`，並配對 `style <id> fill:transparent,stroke:<語意色>,stroke-width:1.5px`（延伸或虛線項目可加 `stroke-dasharray: 5 5`），消除暗黑模式預設紫色底與藍字標題撞色。只寫含空白的標題（`subgraph "來源 層"`）時 Mermaid 會自動編號 ID，`style` 指不到它。完成：每個 `subgraph` 都有 ID 與對應的透明底色及語意邊框。
4. **執行離線驗證腳本**：`python3 <技能目錄>/scripts/lint_mermaid.py <檔案或目錄> --require-frontmatter`（亦可用 `uv run`）。建議依 [references/integration.md](references/integration.md) 接上跨宿主 hook，每次編輯立即驗證。完成：結束碼 `0`。

## 驗證腳本

| 旗標 | 作用 |
|------|------|
| `--require-frontmatter` | Mermaid 12 起預設 neo 外觀的類型（`flowchart`／`graph`、`sequenceDiagram`、`classDiagram`、`erDiagram`、`stateDiagram`（含 `stateDiagram-v2` 前綴）、`requirementDiagram` 與幾個 beta 類型）須在 `config:` 直屬層寫 `look: neo`；`pie`、`gantt` 等預設 classic 外觀的類型不要求（mermaid@12.3.0 theming〈Per-diagram defaults〉，2026-12-02 核對）。寫明是為了讓內建較舊 Mermaid 的閱讀器也採同一外觀，前提是該版本支援 |
| `--check-mmdc` | 另外呼叫 `mmdc` 渲染每個區塊檢查語法（需安裝 `@mermaid-js/mermaid-cli`） |
| `--mmdc-timeout 秒數` | 每個區塊呼叫 `mmdc` 的逾時（預設 30） |
| `--json` | 印出 `{"ok", "count", "findings": [{"rule", "file", "line", "message"}], "files_checked", "blocks_checked"}` |

問題逐筆印到 stdout，報在出問題的那一行（`檔案:行: [規則] 說明`），最後一行是 `OK：…` 或 `FAIL：…`。結束碼：`0` 無問題、`1` 有問題、`2` 用法或環境錯誤（路徑不存在、加了 `--check-mmdc` 卻找不到 `mmdc`）。給目錄時會略過其下的 `.git`、`node_modules`、`_output` 等產物目錄；直接指定的路徑一律檢查。修改腳本後執行 `bash scripts/test.sh`。

## 規則

- **主題交給閱讀器**：不在圖表內寫死 `theme: 'base'`、`themeVariables` 色碼、`classDef`／`style` 的固定 `fill:#...` 或 `color:#...`（會鎖死主題，暗黑模式下黑字配黑底），改以 `fill:transparent` 與語意 `stroke` 區分層級。
- **使用 YAML frontmatter 取代舊指令**：版面與外觀設定一律寫在頂端 `---` `config:` 區塊（如 `look: neo`、`flowchart.curve: basis`），不用已過時的 `%%{init: ...}%%`。
- **節點標籤含特殊字元時加雙引號**：標籤內含括號、方括號、冒號或全形符號時以 `"..."` 包裹，避免解析失敗。
- **時序圖不加零碎 `rect` 色塊**：需要步驟編號時直接加 `autonumber`，不用 `rect rgb(...)` 填色（在暗黑模式會形成破碎色塊）；分支改用原生 `alt`／`else`。
- **需要固定品牌色票時改用靜態雙圖**：若文件必須呈現精確品牌色而非跟隨主題，輸出深／淺兩張 SVG 並以 HTML `<picture>` 與 `prefers-color-scheme` 切換（見 [references/patterns.md](references/patterns.md)）。
