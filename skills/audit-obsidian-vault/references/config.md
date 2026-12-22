# 設定檔

依序找知識庫根目錄的 `.obsidian-audit.json`、`.agents/audit.json`，只讀第一個存在的；`--config` 指定時只讀那一份。JSON 格式錯誤、鍵名打錯或型別不對都以結束碼 `2` 停下。

## 目錄

- [版面與檔名](#版面與檔名)
- [欄位](#欄位)
- [正文骨架](#正文骨架)
- [template 版面的鍵](#template-版面的鍵)
- [graph 版面的鍵](#graph-版面的鍵)
- [範例](#範例)

「預設」欄空白表示不設就不查。每個鍵對應的規則見 [rules.md](rules.md)。

## 版面與檔名

| 鍵 | 型別 | 預設 | 作用 |
|---|---|---|---|
| `layout` | `"template"`／`"graph"` | `"template"` | 版面 |
| `index` | 字串 | `"Index.md"` | 總入口 |
| `theme_home` | 字串 | `"庫首頁.md"` | template：主題首頁 |
| `overview_dir` | 字串 | `"00 總論"` | template：總論資料夾 |
| `chapter_home` | 字串 | `"0 章首.md"` | template：章首 |
| `ignored_dirs` | 字串陣列 | `[]` | 不當筆記檢查、也不當主題的資料夾名（任何深度）；graph 另固定略過 `_templates`、`_assets` |
| `doc_files` | 字串陣列 | `[]` | 不當筆記的說明檔名，加在 `README.md`、`AGENTS.md`、`CLAUDE.md` 之外 |

命令列的 `--layout`、`--index`、`--theme-home`、`--overview-dir`、`--chapter-home` 蓋過設定檔。

## 欄位

| 鍵 | 型別 | 作用 |
|---|---|---|
| `types` | 字串陣列 | `type` 的詞彙 |
| `allowed_keys` | 字串陣列 | 允許的欄位 |
| `required_keys` | 字串陣列 | 每篇筆記必填的欄位 |
| `required_keys_by_glob` | `{"glob": [鍵]}` | 相對路徑符合 glob 的筆記另須有的欄位；以 `fnmatch` 比對，`*` 也跨 `/` |
| `integer_keys` | 字串陣列 | 出現時須為整數的欄位，如排序用的 `order` |
| `enum_keys` | `{"鍵": [值]}` | 自訂欄位的詞彙，清單逐項比對 |

## 正文骨架

| 鍵 | 型別 | 作用 |
|---|---|---|
| `h1_matches_filename` | 布林 | H1 與檔名相同 |
| `required_sections` | 字串陣列 | 必備的 H2，前綴比對 |
| `required_sections_types` | 字串陣列 | `required_sections` 只查這些 `type`；空的表示全部 |
| `tail_sections` | 字串陣列 | 結尾 H2 的固定順序 |

## template 版面的鍵

| 鍵 | 型別 | 作用 |
|---|---|---|
| `home_keys` | 字串陣列 | 主題首頁必備的欄位 |
| `require_topic_tag` | 布林 | 筆記帶所屬主題名的標籤 |
| `min_tag_uses` | 整數 | 標籤至少幾篇使用 |

## graph 版面的鍵

| 鍵 | 型別 | 作用 |
|---|---|---|
| `forbidden_filenames` | 字串陣列 | 禁用的檔名 |
| `max_depth` | 整數或 `null` | 路徑段數上限（含檔名）；`null` 是 3，`0` 不限 |
| `base_view_types` | 字串陣列 | 外掛提供的 view 類型，加在內建類型之外 |
| `statuses`、`layers`、`platforms_values` | 字串陣列 | `status`、`layer`、`platforms` 的詞彙 |
| `require_platforms_layers`、`forbid_platforms_layers` | 字串陣列 | 這些層的頂層資料夾必填、或不放 `platforms`；資料夾屬於哪一層由底下主題 MOC 的 `layer` 推得 |
| `require_platforms_folders`、`forbid_platforms_folders` | 字串陣列 | 同上，直接寫頂層資料夾名，給沒有 `layer` 的知識庫 |
| `lead_links_topic` | 布林 | 首段先連回 `topics` 第一項 |
| `forbid_topic_tag` | 布林 | `tags` 不重複主題名或 `moc` |
| `order_key` | 字串 | 閱讀順序欄位，預設 `"order"` |
| `chapter_step` | 整數或 `null` | 章號步長，如 `100`；`null` 與 `0` 不查，負數是用法錯誤 |
| `chapter_name_pattern` | 字串 | 章入口檔名（不含 `.md`）的正規式，完整比對；`{topic}` 代入主題資料夾名。需要同時設 `chapter_step` |
| `chapter_index` | 布林 | 父 MOC 連到每一篇子筆記；同時設 `chapter_step` 時，帶章內序號的筆記不直接掛在主題 MOC 下 |

## 範例

template 版面，改用英文檔名：

```json
{
  "index": "Home.md",
  "theme_home": "Overview.md",
  "overview_dir": "00 Introduction",
  "chapter_home": "Chapter.md",
  "ignored_dirs": ["scripts"]
}
```

graph 版面，章號以 100 為步長：

```json
{
  "layout": "graph",
  "types": ["moc", "concept", "guide", "reference", "postmortem"],
  "statuses": ["seed", "active", "evergreen", "deprecated"],
  "layers": ["專論", "工具"],
  "platforms_values": ["macOS", "Windows", "Linux"],
  "require_platforms_layers": ["工具"],
  "forbid_platforms_layers": ["專論"],
  "required_keys": ["order"],
  "integer_keys": ["order"],
  "h1_matches_filename": true,
  "lead_links_topic": true,
  "forbid_topic_tag": true,
  "tail_sections": ["待確認事項", "參考來源"],
  "chapter_step": 100,
  "chapter_name_pattern": "{topic} .+總覽",
  "chapter_index": true
}
```
