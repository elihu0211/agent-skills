---
name: guard-obsidian-canvas
description: "以純離線腳本檢查 Obsidian Canvas（.canvas）的 JSON Canvas 1.0 結構與實際渲染幾何邊界，\
  計算 file 卡片上方外部浮動檔名、group 上方標題膠囊、三次貝茲連線與中點邊標籤的碰撞並以非零結束碼擋下；附跨宿主 hook 與 pre-commit 接法。\
  用於建立或修改 .canvas 互動畫布、重排畫布消除卡片重疊、解決浮動檔名或群組標題壓框、\
  修正 check.py 或 hook 回報的 node-overlap、group-overlap、group-containment、edge-through-node、label-on-node、label-on-label、label-wider-than-gap 問題，\
  或替知識庫接上 Obsidian Canvas 版面檢查時。"
license: MIT
compatibility: 需要 python3（>=3.11，僅標準函式庫，亦可用 uv run 執行）；選用 Obsidian CLI 做實機 zoomToFit 截圖複核。
metadata:
  author: elihu0211
---

# Obsidian Canvas 版面守門

`scripts/check.py` 依照 JSON Canvas 1.0 規格與 Obsidian 實際渲染幾何，量測每個節點**包含外部浮動標題的真實外框**、群組包覆留白、三次貝茲連線軌跡與中點標籤膠囊，抓出單靠「節點矩形不重疊」漏掉的壓疊並以非零結束碼擋下。

## 先讀

- 消費端 repo 的 `AGENTS.md`：該庫的目錄慣例、檔案命名與稽核指令優先於本技能。
- 各規則的幾何模型、預設常數與修法範例：[references/rules.md](references/rules.md)。
- 接上 Git pre-commit、CI 與跨宿主 hook（Claude Code、Grok Build、Gemini CLI、Antigravity CLI）：[references/integration.md](references/integration.md)。

## 步驟

1. **先規劃群組拓樸與走向，再程式化產生 `.canvas`**：照下一節〈怎麼畫才不會壓疊〉配好欄位、走廊與錨點；一律透過 JSON 序列化器寫檔，不手拼含 `\n` 與跳脫引號的字串。完成：初步產出 `.canvas`。
2. **執行幾何守門檢查**：`uv run <技能目錄>/scripts/check.py <檔案或目錄>`（只測純幾何可加 `--no-file-check`）。結束碼：`0` 通過、`1` 有結構或壓疊問題、`2` 路徑或參數錯誤。完成：結束碼 `0`。
3. **逐條改版面，不放寬門檻**：依 [references/rules.md](references/rules.md) 拉開間距、調整 `fromSide`/`toSide` 走群組走廊或收斂成群組連線，保持預設 `--file-title-height`／`--group-title-height`／`--min-gap` 重跑到結束碼 `0`。完成：結束碼 `0`。
4. **選用實機縮放目視**：若本機開著 Obsidian 且裝有 `obsidian` CLI，於畫布執行 `zoomToFit()` 並以 `dev:screenshot` 截圖檢查閱讀動線與高縮放比下的標籤擁擠度。完成：目視確認無壓疊。
5. **接上守門**（每個知識庫一次）：照 [references/integration.md](references/integration.md) 接入編輯器 hook 與 `pre-commit`。

## 怎麼畫才不會壓疊

Obsidian 會在 `file` 卡片**框外上方**繪製檔名、在 `group` **框外上方**繪製標題膠囊，且連線標籤固定畫在貝茲曲線中點、不隨卡片縮小。佈局遵守下列幾何下限（皆對齊 20 px 格線）：

| 對象／位置 | 建議尺寸與間距 | 原因 |
| :--- | :--- | :--- |
| `file` 卡片上方空間 | 預留 `>= 40 px`（加 `--min-gap` 20 px = 同欄距 `>= 60 px`） | Obsidian 在 `y` 上方渲染浮動檔名 |
| `group` 上方與內部頂距 | 框外上方預留 `>= 56 px`；框內頂邊距子卡片 `>= 80 px` | 容納群組標題膠囊與第一排子卡片的浮動檔名 |
| 有標籤連線之水平間距 | 相鄰卡片水平距 `>= 220 px`（短標籤）；長標籤字數減至 2–6 字 | 確保中點標籤膠囊不壓到兩端卡片外框 |
| 有標籤連線之垂直間距 | 同欄卡片垂直距 `>= 130 px` | 容納 `40 px` 檔名 ＋ `34 px` 標籤 ＋ 安全留白 |
| 群組之間走廊 | 水平或垂直走廊 `>= 220 px`（有標籤連線建議 `240–300 px`） | 讓跨平面連線與標籤集中走在空走廊，避免壓到群組膠囊 |
| 跨群組連線方向 | 主軸節點靠向走廊側；長距離回饋改連群組邊界而非跨圖斜線 | 防止三次貝茲弧線穿過第三張卡片 |

## 規則碼一覽

- **結構規則（4 條）**：`invalid-json`、`schema-error`、`broken-edge`、`missing-file`（加 `--no-file-check` 略過）。
- **幾何規則（7 條）**：`node-overlap`、`group-overlap`、`group-containment`、`edge-through-node`、`label-on-node`、`label-on-label`、`label-wider-than-gap`。

## 驗證腳本

| 旗標 | 作用 |
| :--- | :--- |
| `--vault-root 目錄` | 指定檢查 `file` 節點路徑存在性的根目錄（預設自動往上找 `.obsidian`／`.git`） |
| `--no-file-check` | 跳過 `missing-file`，只檢查 JSON 結構與版面幾何 |
| `--file-title-height` / `--group-title-height` / `--min-gap` | 預設分別為 `40`、`56`、`20`（單位 px；修圖為主，勿隨意調低） |
| `--json` / `--limit N` | 輸出標準 `{ok, count, findings, files_checked, nodes_checked, edges_checked}`；`--limit 0` 列全部 |

## 規則

- **修版面，不放寬門檻**：守門報錯就調整座標、縮短標籤或改走群組走廊，不把 `--min-gap` 或標題高度調成 `0` 繞過檢查。
- **不以手寫字串組 JSON**：務必用 JSON 序列化器產生 `.canvas`，避免未跳脫引號或雙反斜線導致 Obsidian 解析失敗。
- **驗證本技能的腳本**：修改腳本後執行 `bash scripts/test.sh`。
