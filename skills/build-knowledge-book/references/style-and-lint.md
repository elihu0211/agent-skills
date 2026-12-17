# 知識筆記排版、分層、架構與內容規範及守門設定

## 目錄

- [一、排版與零異常符號](#一排版與零異常符號)
- [二、分層與標題階層](#二分層與標題階層)
- [三、架構與圖文配對](#三架構與圖文配對)
- [四、內容品質與跨宿主 Hook 整合](#四內容品質與跨宿主-hook-整合)

## 一、排版與零異常符號

中文 Markdown 筆記最常見的實機閱讀破版（在 Obsidian Reading View 直接露出原始 `**` 與錯誤文字範圍加粗）來自 CommonMark §6.2 的強調定界符（flanking delimiter）規則：

- **開頭 `**`（left-flanking）**：後方不得為空白；若後方緊接 Unicode 標點（如 `（`、`「`、`《`），前方必須是空白或標點，**不可緊貼中文字或英數字**。
- **結尾 `**`（right-flanking）**：前方不得為空白；若前方緊接 Unicode 標點（如 `）`、`」`、`。`、`：`、`%`），後方必須是空白或標點，**不可直接緊貼下一個中文字**。

| 常見問題 | 錯誤寫法（會露出 `**` 或破版） | 正確寫法 | 對應規則 |
| :--- | :--- | :--- | :--- |
| 括號英文收在粗體內後緊接中文 | `**子塊（child chunk）**小，負責被搜到` | `**子塊**（child chunk）小，負責被搜到` | `cjk-emphasis-delimiter` |
| 句號收在粗體內後緊接下文 | `**金鑰續期不等於輪替。**舊密文仍在` | `**金鑰續期不等於輪替**。舊密文仍在` | `cjk-emphasis-delimiter` |
| 行內代碼加粗後直接貼中文字 | ``**`stdio`**模式`` | ``**`stdio`** 模式`` | `cjk-emphasis-delimiter` |
| 連續多個星號遮罩碼未包反引號 | `A12******89` | `` `A12******89` `` | `unbalanced-emphasis` |
| 表格內的 Wikilink 帶未跳脫管線 | `\| [[第三章總覽|第三章]] \|` | `\| [[第三章總覽\|第三章]] \|` | `table-unescaped-pipe` |
| 表格前直接貼著文字未空行 | `說明文字\n\| 欄一 \| 欄二 \|` | 段落與表格之間留一個空白行 | `missing-blank-before-table` |
| 正文段落使用裸 HTML 標籤 | `第一行<br/>第二行` | 改用空白行分段或表格欄內單行表述 | `raw-html-in-prose` |
| 上線筆記殘留未替換模板字樣 | `回到 [[<所屬 MOC>]]。` | 換為實際目標名稱 | `leftover-placeholder` |

注意：`$` 幣值金額在同一段出現兩次（例如 `每小時 $4 美元…佔 $50%`）會被當成行內數學，書寫金額請統一用文字「美元」或寫作 `\$`；數學公式如 `$1-\alpha$` 則維持 `$...$`。

## 二、分層與標題階層

成書專論的「分層」涵蓋知識層次、目錄結構與單篇標題三層：

| 層次 | 邊界與職責 | 硬性規則 | 對應檢查 |
| :--- | :--- | :--- | :--- |
| 知識分層（4 桶） | `10 專論`（無 OS 依賴）／`20 工具`（跨平台）／`30 平台`（單機 OS）／`40 證照`（考綱對照） | 每篇知識只有唯一歸屬；工具與平台不重複抄寫專論原理 | `AGENTS.md` |
| 章節邊界（`order`） | `1–99` 總論、`N00` 章入口（`type: moc`）、`N01–N99` 章內節、`900` 術語 | 同章不可重號；每個 `N01` 必有 `N00` 入口且在 `## 筆記索引` 互相連結 | `check-orders` |
| 單篇標題階（H1–H3） | `# 檔名` 僅一個，向下依序 `##` → `###` | 不可多 H1、不可 H1 直跳 H3（`heading-level-skip`）、標題內不加 `**`（`bold-in-heading`） | `lint_notes.py` |

## 三、架構與圖文配對

1. **先圖後文，結論成對**：每張結構／流程／時序圖採用 Mermaid 12（`look: neo` ＋透明語意 `subgraph` 邊框），**圖結束後下一非空行必須是一句文字重述關鍵結論**，不能直接接到下一個標題、表格或程式碼區塊（`mermaid-missing-conclusion`）。
2. **動態底座不漏濾與不跨檔**：主入口 `moc.md` 的 Bases 必須包含 `'file.ext == "md"'` 排除 `.canvas`；章入口必須使用 `'list(topics).contains(this.file.asLink())'`。
3. **跨章全景畫布**：超過 8 篇筆記的專論另建 `<主題> 全景架構.canvas`，嚴守 `file` 上緣 `40 px` 浮動檔名與 `group` 上緣 `56 px` 標題膠囊空間。

## 四、內容品質與跨宿主 Hook 整合

- **只寫現況與原因**：不寫「本日已修正」「今天把 X 改為 Y」「接上時有 3 處問題」這類工作日誌敘述（`--check-content` 的 `changelog-prose`）；歷史理由以無時間感口吻寫成架構取捨，「查證於 YYYY-MM」僅用於會過期的外部版本與數據。
- **單一概念單一主題**：每篇筆記只講清楚一個原子概念或操作手冊；參數、選項達 3 欄以上必轉表格，不以長散文條列代替。
- **清單用簡單表格，指令用代碼區塊**：套件、工具、檔案清單用簡單表格（分類、名稱、用途這類短欄，一列一項），不放指令；可複製的指令一律放代碼區塊，同類集中、一行一條，不放進表格欄位，也不用行內代碼條列代替。bash／sh／zsh 區塊不放 `#` 註解，每條指令的用途與選項寫在區塊後的條列；範例用真實可執行的名稱，貼上就能跑。

### 跨宿主 Hook 與預檢查指令

單次執行全套檢查（文字或 `--json`）：

```bash
uv run <技能目錄>/scripts/lint_notes.py <筆記或主題目錄> --all
uv run <技能目錄>/scripts/scaffold_book.py check-notes <主題目錄> --check-architecture
```

掛接跨宿主 `PostToolUse`／`Stop` Hook（支援 `--adapter auto|claude|cursor|gemini|antigravity|plain`）：

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          {
            "type": "command",
            "command": "uv run ~/.agents/skills/build-knowledge-book/scripts/hook.py --adapter auto --check-architecture"
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run ~/.agents/skills/build-knowledge-book/scripts/hook.py --adapter auto --stop"
          }
        ]
      }
    ]
  }
}
```
