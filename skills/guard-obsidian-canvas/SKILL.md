---
name: guard-obsidian-canvas
description: "檢查並修正 Obsidian Canvas（.canvas）的版面：卡片或群組重疊、檔名與群組標題壓框、連線穿過卡片、標籤被蓋住，以及 JSON 結構錯誤或指到不存在的筆記。用於新增、修改或重排 .canvas 畫布（把筆記分組、用箭頭連起來），處理 check.py、hook 或 CI 回報的 node-overlap、group-overlap、group-containment、edge-through-node、label-on-node、label-on-label、label-wider-than-gap（包括想調門檻或旗標讓它通過），或替知識庫接上畫布檢查時。"
license: MIT
compatibility: 需要 python3（>=3.11，僅標準函式庫，亦可用 uv run 執行）；選用 Obsidian CLI 做實機 zoomToFit 截圖複核。
metadata:
  author: elihu0211
---

# Obsidian Canvas 版面守門

`scripts/check.py` 依照 JSON Canvas 1.0 規格與 Obsidian 實際渲染幾何檢查畫布。它量測每個節點**包含外部浮動標題的真實外框**、群組包覆留白、三次貝茲連線軌跡與中點標籤膠囊，抓出單靠「節點矩形不重疊」漏掉的壓疊，並以非零結束碼擋下。

## 先讀

- 消費端 repo 的 `AGENTS.md`：該庫的目錄慣例、檔案命名與稽核指令優先於本技能。
- 各規則的幾何模型與修法：[references/rules.md](references/rules.md)；數值與來源：[assets/canvas-geometry.toml](assets/canvas-geometry.toml)。
- 接上 Git pre-commit、CI 與跨宿主 hook：[references/integration.md](references/integration.md)。
- 跨筆記斷鏈、孤兒與 frontmatter 稽核交給 `audit-obsidian-vault`；單篇筆記成書範本與排版交給 `build-obsidian-book`。

## 步驟

1. **先規劃群組拓樸與走向，再程式化產生 `.canvas`**：照下一節〈怎麼畫才不會壓疊〉配好欄位、走廊與錨點；一律透過 JSON 序列化器寫檔，不手拼含 `\n` 與跳脫引號的字串。完成：初步產出 `.canvas`。
2. **執行幾何守門檢查**：`uv run <技能目錄>/scripts/check.py <檔案或目錄>`（只測純幾何可加 `--no-file-check`）。結束碼：`0` 通過、`1` 有結構或壓疊問題、`2` 路徑或參數錯誤；其他旗標見 `--help`。完成：結束碼 `0`。
3. **逐條改版面，不放寬門檻**：依 [references/rules.md](references/rules.md) 拉開間距，調整 `fromSide`/`toSide` 走群組走廊或改連群組邊界。以預設門檻重跑到結束碼 `0`，不把 `--min-gap` 或標題高度調成 `0`；另有「提示」時，大畫布全覽會更擠，能調就一起調。完成：結束碼 `0`。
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

與官方技能 `json-canvas` 並用時，JSON 格式照它，間距照本表：它建議的群組內留白 20–50 px，沒算進卡片上方的檔名。

跨群組的連線走群組之間的空走廊：主軸卡片放在靠走廊的那一側，長距離回饋改連群組邊界，不畫跨圖斜線。

修改本技能的腳本後執行 `bash scripts/test.sh`。
