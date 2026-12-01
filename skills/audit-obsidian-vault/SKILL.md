---
name: audit-obsidian-vault
description: >-
  唯讀稽核 Obsidian 技術知識庫：支援傳統章節模板（template）與現代平桶圖譜（graph：唯一檔名、Properties、原生 Bases 與圖譜連通），檢查斷鏈、孤兒筆記、Frontmatter 與 aliases 撞名，輸出文字或 JSON 健康報告與修復順序。
  用於檢查、診斷、修復知識庫結構，或健檢誤報 wikilink（如程式碼區塊裡的 `[[ ]]`）、搬移筆記後連結失效、驗證內嵌 Bases 語法時。
license: MIT
compatibility: 需要 uv（pyyaml 由腳本的 PEP 723 宣告安裝）；搬移檔案修復時需要 git。
metadata:
  author: elihu0211
---

# 稽核 Obsidian 知識庫

維持 Markdown 知識庫的結構與圖譜健康度。腳本唯讀，修復由你依下方流程手動做。

支援兩種版面模式（由消費端 `.obsidian-audit.json`／`.agents/audit.json` 的 `layout` 或 `--layout` 切換）：
- **`template`（預設）**：傳統章節模板（`庫首頁.md` ＋ `00 總論/0 章首.md` ＋ `01..XX/0 章首.md`）。
- **`graph`**：現代穩定度平桶 ＋ 全域唯一語意檔名 ＋ 本體化 Properties ＋ 原生 Bases。

## 稽核維度

### 模式 A：`template`（預設）

1. **章節模板**：根目錄有 `Index.md`；每個主題目錄有 `庫首頁.md` 與 `00 總論/0 章首.md`；其餘章節目錄採二位數序號（`01 <名詞>`），各含 `0 章首.md`。根目錄子資料夾若無 `庫首頁.md` 但其子資料夾有，視為分區資料夾。
2. **連結與孤兒**：檢查 `[[wikilink]]` 目標存在（支援尾綴解析），未被引用的檔案回報為孤兒。
3. **Frontmatter 與詞彙**：ISO `updated`、MOC 標記、`aliases` 撞名，以及選用的 `types`、`allowed_keys`、`min_tag_uses`、`require_topic_tag`、`home_keys`。

### 模式 B：`graph`（`layout: "graph"`）

1. **結構與命名（Hard fail）**：`Index.md` 存在、禁止舊式同名殼檔（`forbidden_filenames`，如 `庫首頁.md`／`0 章首.md`）、全域唯一檔名、限制目錄最大深度（`max_depth`，預設 `3`，消滅章節子目錄）。
2. **連結與 Bases 語法（Hard fail）**：掃描正文與 YAML `topics` 內的 `[[wikilink]]`；檢查內嵌 ` ```base ` 區塊含 `views:`、合法 view type、`direction` 為 `ASC`/`DESC`、`properties:` 欄位加 `note.`／`file.`／`formula.` 前綴。
3. **圖譜連通與 Schema（Strict fail）**：非 `Index.md` 筆記須宣告有效 `topics` 指向 `type: moc` 筆記，且所有 MOC 可從 `Index.md` 到達；檢查 `updated`、`type`、`status`、`allowed_keys`、`platforms`、`layer` 與 `aliases` 撞名。

## 執行

```bash
uv run scripts/audit.py [vault-path] [--layout template|graph] [--json] [--limit N] [--strict]
```

路徑相對於本技能目錄。`--help` 列出全部旗標。建議依 [references/integration.md](references/integration.md) 接上 `Stop`／`pre-commit` hook，在多筆記重構收尾時自動驗證。

| 旗標 | 作用 |
|------|------|
| `--layout` | 覆寫版面模式（`template` 或 `graph`；預設讀 `.agents/audit.json`） |
| `--json` | 輸出結構化結果（全部列出，不截斷），給程式解析 |
| `--limit N` | 文字輸出每類最多列 N 筆（預設 20，`0` 為全部），超過會註明剩餘數量 |
| `--strict` | 孤兒／圖譜連通、Frontmatter 缺漏與 aliases 撞名也算失敗 |
| `--index` `--theme-home` `--overview-dir` `--chapter-home` | `template` 模式下覆寫預設檔名 |

結束碼：`0` 通過；`1` 有結構缺漏、Bases 錯誤或斷鏈（加 `--strict` 時含警告類）；`2` 用法錯誤。

掃描連結前先剝除 fenced code（` ``` `、`~~~`）與 inline code，所以程式碼裡的 `[[ -t 1 ]]` 不計為斷鏈；帶副檔名的附件嵌入（`![[diagram.png]]`）以檔案是否存在判斷。忽略目錄以相對於 vault 根的路徑比對，因此 vault 本身放在 `.claude/worktrees/` 底下仍會被完整掃描。

## 詞彙與版面設定（`.obsidian-audit.json`／`.agents/audit.json`）

`graph` 模式建議設定範例：

```json
{
  "layout": "graph",
  "types": ["moc", "concept", "guide", "reference", "postmortem"],
  "statuses": ["seed", "active", "evergreen", "deprecated"],
  "layers": ["專論", "工具", "平台"],
  "platforms_values": ["macOS", "Windows", "Linux"],
  "require_platforms_folders": ["20 工具", "30 平台"],
  "allowed_keys": ["type", "topics", "platforms", "layer", "status", "updated", "aliases", "tags"],
  "forbidden_filenames": ["庫首頁.md", "0 章首.md"],
  "max_depth": 3
}
```

## 修復順序

1. **結構與檔名**：依版面模式補齊目錄／移除禁用殼檔、確保檔名全域唯一；搬移筆記一律 `git mv` 保留歷史。
2. **連結與 Bases**：批次更新搬移／改名後的 `[[wikilink]]`，修正內嵌 `base` 區塊縮排與 `note.` 前綴。
3. **圖譜與元數據**：補齊 `topics`、`platforms`、`updated` 與 `type`/`status`；撞名的 `aliases` 改成唯一。
4. **重跑腳本**：所有錯誤與警告為 0 才算完成。

## 規則

- 腳本不改檔；不要為了讓報告通過而刪掉有內容的孤兒筆記，先補連結或 `topics`。
- 驗證本技能的腳本：`bash scripts/test.sh`。
