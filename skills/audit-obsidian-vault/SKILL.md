---
name: audit-obsidian-vault
description: "以腳本唯讀稽核 Obsidian 知識庫的結構與圖譜：支援章節模板（template）與平桶圖譜（graph：唯一檔名、Properties、原生 Bases）兩種版面，\
  檢查斷鏈、孤兒筆記、Frontmatter 與 aliases 撞名，輸出文字或 JSON 健康報告與修復順序。\
  用於健檢或修復知識庫結構，程式碼區塊裡的 `[[ ]]` 被誤報成斷鏈、搬移筆記後連結失效，或驗證內嵌 Bases 語法時。"
license: MIT
compatibility: 需要 uv（pyyaml 由腳本的 PEP 723 宣告安裝）。稽核腳本唯讀；Stop hook 與人工搬移修復時需要 git。
metadata:
  author: elihu0211
---

# 稽核 Obsidian 知識庫

維持 Markdown 知識庫的結構與圖譜健康度。腳本唯讀，修復由你依下方流程手動做。

支援兩種版面模式（由設定檔的 `layout` 或 `--layout` 切換）：
- **`template`（預設）**：傳統章節模板（`庫首頁.md` ＋ `00 總論/0 章首.md` ＋ `01..XX/0 章首.md`）。
- **`graph`**：現代穩定度平桶 ＋ 全域唯一語意檔名 ＋ 本體化 Properties ＋ 原生 Bases。

## 稽核維度

每項標為「錯誤」（一律失敗）或「警告」（加 `--strict` 才失敗）。

### 兩種模式共用

- **錯誤**：總入口 `Index.md` 存在；`[[wikilink]]` 找得到目標；筆記能以 UTF-8 讀取；frontmatter 解析得出來（YAML 1.2、鍵不重複、是「鍵: 值」）。
- **屬性型別（警告）**：照 Obsidian 的判定，沒有要列的鍵名。屬性值只能是文字、數字、核取方塊或文字清單，巢狀對應與巢狀清單會被標出（常見成因是含「: 」的文字或 `[[連結]]` 沒加引號）；有指定型別的屬性值要相符，`aliases`、`cssclasses`、`tags` 是 app 固定的文字清單，其餘讀 `.obsidian/types.json`（在 Obsidian 改屬性型別時寫入，提交它就在各處一併檢查）。
- **壞了不會提示的內容（警告）**：`[[筆記#標題]]`、`[[#標題]]`、`[[筆記#^區塊]]` 找得到標題或區塊（比對方式照 Obsidian）；程式碼區塊與 `%%` 註解有收尾。
- **警告**：`updated` 是存在的 ISO 日期；`aliases` 不與其他別名或檔名撞名；依設定檔檢查 `types`、`allowed_keys`、`required_keys`（總入口不檢查）、`integer_keys`，以及 `required_keys_by_glob`（只對相對路徑符合 glob 的筆記要求額外的鍵）與 `enum_keys`（自訂屬性的受控詞彙，清單逐項比對）。
- **正文骨架（警告，設了才查；總入口不查）**：`h1_matches_filename` 要求第一個 H1 與檔名相同；`required_sections` 列必有的 H2，`required_sections_types` 限定只查哪些 `type`；`tail_sections` 是結尾 H2 的固定順序，第一個結尾章節出現後，後面只能接清單裡排在它之後的章節。H2 以前綴比對，`查證補記` 對得到 `查證補記（2026-12-01）`；程式碼區塊裡的 `#` 不算標題。

### 模式 A：`template`（預設）

1. **章節模板（錯誤）**：每個主題目錄有 `庫首頁.md` 與 `00 總論/0 章首.md`；其餘章節目錄（如 `01 <名詞>`）各含 `0 章首.md`。根目錄子資料夾若無 `庫首頁.md` 但其子資料夾有，視為分區資料夾。不是主題的根目錄子資料夾（如 `scripts/`）要列進 `ignored_dirs`。
2. **孤兒（警告）**：沒有任何筆記連到的筆記；總入口、主題首頁、章首與說明檔（`doc_files`）不算。
3. **MOC 與標籤（警告）**：`Index.md`、`庫首頁.md` 要有 `type: moc` 與 `tags: [moc]`；選用的 `min_tag_uses`、`require_topic_tag`、`home_keys`。

### 模式 B：`graph`（`layout: "graph"`）

1. **結構與命名（錯誤）**：禁止舊式殼檔（`forbidden_filenames`，如 `庫首頁.md`／`0 章首.md`）、全域唯一檔名（不分大小寫）、路徑段數（含檔名）不超過 `max_depth`（預設 `3`，`0` 不限）。
2. **Bases 語法（錯誤）**：內嵌 ` ```base ` 區塊與獨立 `.base` 檔要能解析成 YAML、含 `views:`，且至少一個 view 是內建類型（`table`、`cards`、`list`、`map`、`kanban`；外掛可另加類型）；`groupBy.direction` 須為 `ASC` 或 `DESC`。`properties:` 的鍵可寫 `note.status` 或省略前綴寫 `status`。語法頁沒有列出 view 層級的 `sort`（排序用 `order`）；若寫 `groupBy.direction`，只接受 `ASC`／`DESC`（https://obsidian.md/help/bases/syntax 與 /bases/views，2026-12-06 核對；方向值以語法頁範例為準）。
3. **圖譜連通與 Schema（警告）**：非 `Index.md` 筆記的 `topics` 要有一個 Wikilink 指向 `type: moc` 筆記（找不到目標的 topics 只報一次斷鏈），且所有 MOC 可從 `Index.md` 經連結到達；檢查 `status`、`platforms`（`require_platforms_folders` 下的筆記必填，`forbid_platforms_folders` 下的筆記不放）與 `layer`。`layers` 只給頂層主題 MOC：位於 `<分區>/<主題>/<主題>.md`、檔名與所在資料夾同名的 MOC；其他筆記帶 `layer` 也報。
4. **首段、標籤與閱讀順序（警告，設了才查）**：
   - `lead_links_topic`：H1 後第一段的第一個 Wikilink 指向 `topics` 第一項（H1 後緊接標題或程式碼區塊視為沒有首段）。
   - `forbid_topic_tag`：`tags` 不重複所屬主題資料夾名或 `moc`。
   - `chapter_step`（如 `100`）：以 `topics` 第一項把筆記歸到父 MOC。頂層主題 MOC 與總入口以外的父 MOC 是章入口，它的 `order_key`（預設 `order`）須為步長的倍數，子筆記落在 `章號+1`–`章號+步長−1`；同一父 MOC 的子筆記不得重號（總入口底下不比）。直接掛在頂層主題 MOC 下的筆記只比重號，不比區間。
   - `chapter_name_pattern`：章入口檔名（不含 `.md`）的完整比對正規式，`{topic}` 代入主題資料夾名，例如 `{topic} .+總覽`；要同時設正整數的 `chapter_step`，否則以結束碼 `2` 停下。

### 連結怎麼解析

- 先剝除 fenced code（` ``` `、`~~~`，含清單裡縮排的區塊）與 inline code，所以程式碼裡的 `[[ -t 1 ]]` 不計為斷鏈。斷鏈掃描會涵蓋 Frontmatter 區的 wikilink；同一行沒有收尾的 `[[` 另報 `unclosed-block`（警告）。`graph` 模式下 `topics` 另以 YAML 清單做連通驗證（找不到目標只報一次）。
- 依路徑尾綴解析（`[[主題/筆記]]` 對得到 `分區/主題/筆記.md`），不分大小寫，與重複檔名的判定一致。Obsidian 說明頁沒有寫明連結是否分大小寫（help.obsidian.md/links，2026-12-02 核對），所以這是本腳本的取捨。
- 帶副檔名的附件嵌入（`![[diagram.png]]`）以檔案是否存在判斷；附件不套 `ignored_dirs`，`_assets/` 裡的圖片照樣算數。說明檔與忽略目錄裡的 `.md` 也是有效目標，只是不當筆記檢查。
- 相對路徑的 Markdown 連結與嵌入也查（`broken-link`，警告）：依序找筆記所在資料夾、vault 根與路徑尾綴。網址、頁內錨點、`$…$` 數學式裡的字串，以及沒有副檔名也沒有 `/` 的目的地不查。
- 只略過 `.` 開頭的目錄（`.git`、`.obsidian`…）與 `node_modules`，以相對 vault 根的路徑比對，所以 vault 本身放在 `.claude/worktrees/` 底下仍會被完整掃描。

## 執行

```bash
uv run scripts/audit.py [vault-path] [--layout template|graph] [--config 檔案] [--json] [--limit N] [--strict]
```

路徑相對於本技能目錄。`--help` 列出全部旗標。建議依 [references/integration.md](references/integration.md) 接上 `Stop`／`pre-commit` hook，在多筆記重構收尾時自動驗證。

| 旗標 | 作用 |
|------|------|
| `--layout` | 覆寫版面模式（預設讀設定檔，沒有就是 `template`） |
| `--config 檔案` | 指定設定檔（不存在時結束碼 `2`）；不給就讀 vault 內的設定檔 |
| `--json` | 印出 `{"ok", "count", "findings": [{"rule", "file", "line", "message", "level"}], "layout", "vault", "notes", …}`，全部列出、不截斷；`level` 是 `error` 或 `warning` |
| `--limit N` | 文字輸出每類最多列 N 筆（預設 20，`0` 為全部），超過會註明剩餘數量 |
| `--strict` | 警告也算失敗（`ok` 與結束碼一起變） |
| `--index` | 總入口檔名（預設 `Index.md`，兩種模式都用） |
| `--theme-home` `--overview-dir` `--chapter-home` | `template` 模式下覆寫預設檔名 |

文字報告印到 stdout，逐類列出 `[ok]`／`[FAIL]`（錯誤）／`[warn]`（警告）與 `檔案:行：說明`，最後一行是 `結果：通過` 或 `結果：需要修復`。結束碼：`0` 通過；`1` 有錯誤（加 `--strict` 時含警告）；`2` 用法或環境錯誤（目錄不存在、設定檔不存在或格式錯誤）。

## 設定（`.obsidian-audit.json`／`.agents/audit.json`）

依序找 vault 根的 `.obsidian-audit.json`、`.agents/audit.json`，用第一個存在的（兩個都在時只讀前者）；`--config` 指定時只讀那一份。JSON 格式錯誤、鍵名打錯、型別或 `layout` 值不對都以結束碼 `2` 停下，不會默默改用預設。

| 鍵 | 模式 | 作用 |
|----|------|------|
| `layout` | 共用 | `"template"` 或 `"graph"` |
| `types`、`allowed_keys` | 共用 | `type` 詞彙；允許的 frontmatter 鍵 |
| `required_keys`、`integer_keys` | 共用 | 每篇筆記必填的鍵（總入口除外）；出現時值須為整數的鍵，如排序用的 `order` |
| `required_keys_by_glob`、`enum_keys` | 共用 | `{"glob": [鍵]}`：相對路徑以 `fnmatch` 符合的筆記另須有的鍵（`*` 也跨 `/`）；`{"鍵": [值]}`：出現時每個值都須在詞彙內，讓 Bases 依屬性篩選時不漏筆記 |
| `ignored_dirs` | 共用 | 不當筆記檢查、也不當主題的目錄名稱（任何深度）；`graph` 模式另外固定略過 `_templates`、`_assets` |
| `doc_files` | 共用 | 不當筆記的說明檔名，加在 `README.md`、`AGENTS.md`、`CLAUDE.md` 之外 |
| `min_tag_uses`、`require_topic_tag`、`home_keys` | template | 標籤至少幾篇使用；筆記要帶所屬主題標籤；主題首頁必備欄位 |
| `statuses`、`layers`、`platforms_values`、`require_platforms_folders` | graph | `status`／`layer`／`platforms` 詞彙；必填 `platforms` 的頂層資料夾 |
| `forbidden_filenames`、`max_depth` | graph | 禁用殼檔名；路徑段數上限（`null` 為預設 3，`0` 不限） |
| `h1_matches_filename`、`required_sections`、`required_sections_types`、`tail_sections` | 共用 | 正文骨架，預設不查（見稽核維度） |
| `forbid_platforms_folders`、`require_platforms_layers`、`forbid_platforms_layers`、`lead_links_topic`、`forbid_topic_tag` | graph | 不放 `platforms` 的頂層資料夾；依主題 MOC 的 `layer` 要求或禁止 `platforms`；首段連回所屬 MOC；`tags` 不重複主題名，預設不查 |
| `order_key`、`chapter_step`、`chapter_name_pattern` | graph | 閱讀順序欄位（預設 `order`）；章號步長（`null` 或 `0` 不查，負數結束碼 `2`）；章入口檔名正規式（無效或缺 `chapter_step` 時結束碼 `2`） |

`graph` 模式建議設定範例（頂層資料夾屬於哪一層，由底下主題 MOC 的 `layer` 推得，所以用 `*_platforms_layers` 寫層名，設定不必列資料夾名；`*_platforms_folders` 仍可用，給沒有 `layer` 的 vault）：

```json
{
  "layout": "graph",
  "types": ["moc", "concept", "guide", "reference", "postmortem"],
  "statuses": ["seed", "active", "evergreen", "deprecated"],
  "layers": ["專論", "工具", "平台"],
  "platforms_values": ["macOS", "Windows", "Linux"],
  "require_platforms_layers": ["工具", "平台"],
  "forbid_platforms_layers": ["專論"],
  "allowed_keys": ["type", "topics", "platforms", "layer", "order", "status", "updated", "aliases", "tags"],
  "required_keys": ["order"],
  "integer_keys": ["order"],
  "forbidden_filenames": ["庫首頁.md", "0 章首.md"],
  "max_depth": 3,
  "h1_matches_filename": true,
  "lead_links_topic": true,
  "forbid_topic_tag": true,
  "required_sections": ["待確認事項"],
  "required_sections_types": ["moc", "concept", "guide", "reference"],
  "tail_sections": ["待確認事項", "參考來源"],
  "chapter_step": 100,
  "chapter_name_pattern": "{topic} .+總覽"
}
```

## 修復順序

1. **結構與檔名**：依版面模式補齊目錄／移除禁用殼檔、確保檔名全域唯一；搬移筆記一律 `git mv` 保留歷史。
2. **連結與 Bases**：批次更新搬移／改名後的 `[[wikilink]]`，修正 Bases 的縮排、view 類型與大寫 `ASC`／`DESC`。
3. **圖譜與元數據**：補齊 `topics`、`platforms`、`updated`、`type`/`status` 與 `required_keys` 列出的欄位；撞名的 `aliases` 改成唯一。
4. **正文與順序**：H1 對齊檔名、首段先連回 `topics` 第一項、補必有章節並依 `tail_sections` 排好結尾；`order` 落出章號區間或重號時，順延同章後續筆記，不改章入口。
5. **重跑腳本**：所有錯誤與警告為 0 才算完成。

## 規則

- 腳本不改檔；不要為了讓報告通過而刪掉有內容的孤兒筆記。孤兒看的是有沒有被連到：從相關筆記（如所屬章首或庫首頁）加一個指向它的 `[[連結]]`，在孤兒自己身上加連結或 `topics` 不會消除。
- 驗證本技能的腳本：`bash scripts/test.sh`。
