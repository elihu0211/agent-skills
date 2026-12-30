---
name: guard-obsidian-canvas
description: "以純離線腳本檢查 Obsidian Canvas（.canvas）的 JSON Canvas 1.0 結構與實際渲染幾何邊界，\
  計算 file、link 卡片上方外部浮動標題、group 上方標題膠囊、三次貝茲連線與中點邊標籤的碰撞並以非零結束碼擋下；附跨宿主 hook 與 pre-commit 接法。\
  用於把筆記分組、用箭頭連成一張 .canvas 互動畫布，修改或重排畫布消除卡片重疊、解決浮動檔名或群組標題壓框、\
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
- 各規則的幾何模型與修法：[references/rules.md](references/rules.md)；數值與來源：[assets/canvas-geometry.toml](assets/canvas-geometry.toml)。
- 接上 Git pre-commit、CI 與跨宿主 hook：[references/integration.md](references/integration.md)。

## 步驟

1. **先規劃群組拓樸與走向，再程式化產生 `.canvas`**：照下一節〈怎麼畫才不會壓疊〉配好欄位、走廊與錨點；一律透過 JSON 序列化器寫檔，不手拼含 `\n` 與跳脫引號的字串。完成：初步產出 `.canvas`。
2. **執行幾何守門檢查**：`uv run <技能目錄>/scripts/check.py <檔案或目錄>`（只測純幾何可加 `--no-file-check`）。結束碼：`0` 通過、`1` 有結構或壓疊問題、`2` 路徑或參數錯誤。完成：結束碼 `0`。
3. **逐條改版面，不放寬門檻**：依 [references/rules.md](references/rules.md) 拉開間距、調整 `fromSide`/`toSide` 走群組走廊或收斂成群組連線，用預設門檻重跑到結束碼 `0`；另有「提示」時，大畫布在全覽會更擠，能調就一起調。完成：結束碼 `0`。
4. **選用實機縮放目視**：若本機開著 Obsidian 且裝有 `obsidian` CLI，把畫布縮放到全覽（`zoomToFit()`）並以 `dev:screenshot` 截圖，檢查閱讀動線與標籤擁擠度。完成：目視確認無壓疊。
5. **接上守門**（每個知識庫一次）：照 [references/integration.md](references/integration.md) 接入編輯器 hook 與 `pre-commit`。

## 怎麼畫才不會壓疊

Obsidian 把 `file`、`link` 卡片的標題與 `group` 的標題膠囊畫在**框外上方**，連線標籤畫在貝茲曲線中點；三者縮得越小，占的畫布越大，所以全覽時最擠。依下表配置（對齊 20 px 格線，標籤四周含留白，照做就會通過預設門檻）：

| 位置 | 間距 |
| :--- | :--- |
| 相鄰的卡片 | 上下：下方是 `file`／`link` 時 60 px，其他 20 px；左右 20 px |
| 群組頂邊到第一排卡片 | `file`／`link` 80 px，其他 40 px；側邊與底邊 20 px |
| 相鄰的群組 | 上下 80 px，左右 20 px |
| 水平連線有標籤 | 4 個中文字以內 180 px，6 個字 260 px；更長就先縮短標籤 |
| 垂直連線有標籤 | 下方是 `file`／`link` 時 180 px，其他 100 px，群組之間 220 px |

跨群組的連線走群組之間的空走廊：主軸卡片放在靠走廊的那一側，長距離回饋改連群組邊界，不畫跨圖斜線。

## 規則碼一覽

- **結構規則（4 條）**：`invalid-json`、`schema-error`、`broken-edge`、`missing-file`（加 `--no-file-check` 略過）。
- **幾何規則（7 條）**：`node-overlap`、`group-overlap`、`group-containment`、`edge-through-node`、`label-on-node`、`label-on-label`、`label-wider-than-gap`。

## 驗證腳本

| 旗標 | 作用 |
| :--- | :--- |
| `--vault-root 目錄` | 指定檢查 `file` 節點路徑存在性的根目錄（預設自動往上找 `.obsidian`／`.git`） |
| `--no-file-check` | 跳過 `missing-file`，只檢查 JSON 結構與版面幾何 |
| `--zoom 比例` | （hook 也收這列與下一列）以哪個縮放比例判斷標題與標籤的大小（預設見 `--help`）；輸出的「提示」說大畫布全覽時另有壓疊時，照它給的值列出是哪幾處 |
| `--file-title-height` / `--group-title-height` / `--min-gap` | 直接指定標題預留高度與最小間距，蓋過由縮放比例換算的值 |
| `--json` / `--limit N` | 輸出標準 `{ok, count, findings, files_checked, nodes_checked, edges_checked, notes}`；`--limit 0` 列全部 |

## 規則

- **修版面，不放寬門檻**：守門報錯就調整座標、縮短標籤或改走群組走廊，不把 `--min-gap` 或標題高度調成 `0` 繞過檢查。
- **不以手寫字串組 JSON**：務必用 JSON 序列化器產生 `.canvas`，避免未跳脫引號或雙反斜線導致 Obsidian 解析失敗。
- **驗證本技能的腳本**：修改腳本後執行 `bash scripts/test.sh`。
