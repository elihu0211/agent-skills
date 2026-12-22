# 稽核規則

`--json` 的 `rule` 就是下表的規則名。「錯誤」一律失敗，「警告」加 `--strict` 才失敗。「設定」欄有鍵名的規則，設了那個鍵才查；鍵的寫法見 [config.md](config.md)。

## 目錄

- [兩種版面共用](#兩種版面共用)
- [template 版面](#template-版面)
- [graph 版面](#graph-版面)
- [連結怎麼解析](#連結怎麼解析)
- [屬性怎麼判定](#屬性怎麼判定)
- [Bases 怎麼判定](#bases-怎麼判定)

Obsidian 的行為以官方說明為準；說明沒寫的，以桌面版 1.15.1 實測（2026-12-22），下文標「實測」。

## 兩種版面共用

| 規則 | 級別 | 查什麼 | 設定 |
|---|---|---|---|
| `missing-index` | 錯誤 | 知識庫根目錄有總入口 | |
| `unreadable` | 錯誤 | 筆記與 `.base` 檔能以 UTF-8 讀取 | |
| `bad-yaml` | 錯誤 | frontmatter 解析得出來；解析失敗時 Obsidian 不顯示任何屬性 | |
| `broken-link` | 錯誤／警告 | `[[wikilink]]`（錯誤）與相對路徑的 Markdown 連結（警告）找得到目標 | |
| `broken-anchor` | 警告 | `[[筆記#標題]]`、`[[#標題]]`、`[[筆記#^區塊]]` 的標題或區塊存在；不存在時 Obsidian 只開檔、不提示 | |
| `unclosed-block` | 警告 | 程式碼區塊、`%%` 註解與同一行的 `[[` 有收尾 | |
| `bad-property` | 警告 | 屬性值符合型別，沒有巢狀值 | |
| `missing-updated` | 警告 | `updated` 是存在的 ISO 日期 | |
| `alias-conflict` | 警告 | `aliases` 不與其他筆記的別名或檔名相同 | |
| `bad-type` | 警告 | `type` 在詞彙內 | `types` |
| `bad-keys` | 警告 | 只用允許的欄位 | `allowed_keys` |
| `missing-keys` | 警告 | 必填欄位有值；總入口不查 | `required_keys`、`required_keys_by_glob` |
| `non-integer` | 警告 | 出現的欄位值是整數 | `integer_keys` |
| `bad-enum` | 警告 | 欄位的每個值都在詞彙內 | `enum_keys` |
| `h1-mismatch` | 警告 | 第一個 H1 與檔名相同；總入口不查 | `h1_matches_filename` |
| `missing-section` | 警告 | 有必備的 H2；總入口不查 | `required_sections` |
| `section-order` | 警告 | 第一個結尾章節之後，只接清單裡排在它後面的章節；總入口不查 | `tail_sections` |

H2 以前綴比對，`查證補記` 對得到 `查證補記（2026-12-01）`。程式碼區塊裡的 `#` 不算標題。

## template 版面

每個主題資料夾放一份主題首頁，底下依章分資料夾。檔名都能在設定檔改，下例是預設值：

```text
Index.md                    總入口
網路/                       主題
├── 庫首頁.md               主題首頁
├── 00 總論/0 章首.md
└── 01 定址/0 章首.md
```

根目錄的子資料夾沒有主題首頁、但它的子資料夾有，就視為分區，主題往下一層找。

| 規則 | 級別 | 查什麼 | 設定 |
|---|---|---|---|
| `structure` | 錯誤 | 主題有首頁與總論章首，每章有章首；不是主題的資料夾（如 `scripts/`）列進 `ignored_dirs` | |
| `orphan` | 警告 | 至少有一篇筆記連到它；總入口、主題首頁與章首不算 | |
| `missing-moc` | 警告 | 總入口與主題首頁有 `type: moc` 與 `tags: [moc]` | |
| `missing-home-keys` | 警告 | 主題首頁有必備欄位 | `home_keys` |
| `missing-topic-tag` | 警告 | 筆記帶所屬主題資料夾名的標籤 | `require_topic_tag` |
| `lone-tag` | 警告 | 標籤的使用篇數達到下限；`moc` 與主題名不算 | `min_tag_uses` |

## graph 版面

筆記平放在 `<分區>/<主題>/`，以 `topics` 指向所屬 MOC（`type: moc` 的筆記），清單交給 Bases。

| 規則 | 級別 | 查什麼 | 設定 |
|---|---|---|---|
| `duplicate-name` | 錯誤 | 檔名全庫唯一（不分大小寫） | |
| `deep-nesting` | 錯誤 | 相對路徑的段數（含檔名）不超過上限 | `max_depth`（預設 3） |
| `base-error` | 錯誤 | 內嵌 `base` 區塊與 `.base` 檔的語法 | |
| `forbidden-shell` | 錯誤 | 不用禁用的檔名 | `forbidden_filenames` |
| `unreachable-moc` | 警告 | 每個 MOC 都能從總入口沿連結走到 | |
| `missing-topics` | 警告 | `topics` 都是 wikilink，且有一項指向 MOC；找不到目標的只報 `broken-link` | |
| `bad-status` | 警告 | `status` 在詞彙內 | `statuses` |
| `bad-platforms` | 警告 | `platforms` 在詞彙內；該填的有填，不該放的沒放 | `platforms_values`、`*_platforms_folders`、`*_platforms_layers` |
| `missing-layer`、`stray-layer` | 警告 | 主題 MOC 有詞彙內的 `layer`；其他筆記沒有 `layer` | `layers` |
| `lead-link` | 警告 | H1 後第一段的第一個 wikilink 指向 `topics` 第一項；H1 後緊接標題或程式碼區塊視為沒有首段 | `lead_links_topic` |
| `topic-tag` | 警告 | `tags` 不重複主題資料夾名或 `moc` | `forbid_topic_tag` |
| `order-mismatch` | 警告 | 閱讀順序與章號一致（見下） | `chapter_step` |
| `unlisted-note` | 警告 | 所屬 MOC 的內文連到這篇；Bases 的查詢結果不算連結 | `chapter_index` |
| `chapter-name` | 警告 | 章入口的檔名符合規則 | `chapter_name_pattern` |

主題 MOC 是檔名與所在資料夾同名的 MOC：`<分區>/[分類/]<主題>/<主題>.md`。

閱讀順序以 `topics` 第一項把筆記歸到父 MOC：

- 總入口與主題 MOC 以外的父 MOC 是章入口。直接掛在主題 MOC 下、還沒有子筆記的 MOC，順序值是步長倍數時也算；沒分章的主題照 1、2、3 排，不受影響。
- 章入口的順序值是步長的倍數；子筆記落在 `章號+1` 到 `章號+步長−1`。
- 順序值不可為負。
- 同一父 MOC 的子筆記不重號；總入口底下不比。
- 直接掛在主題 MOC 下的筆記只比重號；設了 `chapter_index` 時，順序值大於步長的還須是步長倍數，否則就是缺了那一章的入口。

## 連結怎麼解析

- 先去掉程式碼區塊與行內程式碼，所以 `[[ -t 1 ]]` 這類 shell 條件式不會算成斷鏈。frontmatter 裡的 wikilink 照查。
- `[[a/b]]` 比對路徑尾綴，`[[/a]]` 從知識庫根目錄、`[[./a]]` 與 `[[../a]]` 從本篇所在資料夾算完整路徑（實測）。官方說明只寫資料夾路徑從根目錄起算（[Internal links](https://obsidian.md/help/links)）。
- 不分大小寫（實測，官方說明沒寫）。尾綴以整段資料夾名比對；app 連 `題A/筆記` 也對得到 `主題A/筆記`，本檢查當成斷鏈。
- 名稱含 `.` 且庫裡有同名檔案時照原樣比對，其餘一律補上 `.md` 再找。所以 `[[LICENSE]]` 與 `[[LICENSE.md]]` 都連不到沒有副檔名的 `LICENSE`（讀自桌面版 1.15.1 的程式，2026-12-22）。
- 附件要寫副檔名，路徑也要對：`![[錯的資料夾/圖.png]]` 在 app 裡開不到，即使別處有同名的圖（實測）。
- 說明檔與忽略資料夾裡的檔案也是有效目標，只是不當筆記檢查。
- Markdown 連結依序找筆記所在資料夾、知識庫根目錄與路徑尾綴。網址、頁內錨點、`$…$` 裡的字串，以及沒有副檔名也沒有 `/` 的目的地不查。
- 標題比對前把標點換成空白、不分大小寫，`#甲#乙` 依序找層級越來越深的標題（實測）。引言裡的標題 app 不收，本檢查寬鬆放行。
- `.` 開頭的資料夾與 `node_modules` 完全略過，以相對知識庫根目錄的路徑判斷。

## 屬性怎麼判定

- frontmatter 以 YAML 1.2 讀，`yes`、`on`、日期與 `1:30` 都是文字；鍵重複時 app 整份讀不出來（實測）。
- 值只能是文字、數字、核取方塊或文字清單。巢狀值官方不支援（[Properties](https://obsidian.md/help/properties)），常見成因是含「: 」的文字或 `[[連結]]` 沒加引號。
- 清單裡放數字：官方說明寫可以，桌面版卻把整個屬性判成未知型別、只顯示原始 JSON（實測），所以照樣警告；加引號即可。
- `aliases`、`cssclasses`、`tags` 固定是文字清單，其他屬性的型別讀 `.obsidian/types.json`（在 Obsidian 改屬性型別時寫入），提交它就在各處一併檢查。

## Bases 怎麼判定

語法依 [Bases syntax](https://obsidian.md/help/bases/syntax) 與 [Views](https://obsidian.md/help/bases/views)。下列寫法會讓整張表空白，app 不顯示錯誤（實測）：

- YAML 解析失敗或鍵重複。
- 任何一個 view 缺 `type` 或 `name`，或 `name` 是沒加引號的數字。
- `groupBy` 沒有同時寫 `property` 與 `direction`。
- `order` 不是屬性名清單；`summaries` 的值或 `formulas` 的值不是文字。
- `filters` 不是運算式，也不是「只有 `and`、`or`、`not` 其中一個鍵、值為清單」的對應表。

另外查三項：

- 至少一個 view 是已知類型。官方文件列 `table`、`cards`、`list`、`kanban` 與 `map`，其中 `map` 要另裝 Maps 外掛；其他外掛的類型列進 `base_view_types`。
- `direction` 只能是大寫 `ASC` 或 `DESC`，寫錯時 app 直接忽略。
- 要有 `views`；省略時 app 改用預設表格，通常不是本意。

`order` 是要顯示的欄位與順序。資料列排序用 view 的 `sort`（`property` 加 `direction`）：語法頁沒有列，但 app 介面設定排序時就寫這個鍵（實測）。
