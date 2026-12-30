# 檢查項目與設定

## 指令

```bash
uv run <技能目錄>/scripts/check_docs.py [--root 專案根] [--docs-dir docs] [--index docs/README.md] [--base REF] [--limit N] [--json]
```

`--docs-dir`、`--index` 與設定檔都相對於 `--root`。只看文件目錄下的 `.md`，略過 `.` 開頭的子目錄。

問題逐筆印到 stdout，格式是 `檔案:行: [規則] 說明`；`--limit` 只截斷文字（預設 50，`0` 為全部）。`--json` 列出全部：`{"ok", "count", "findings": [{"rule", "file", "line", "message"}], "docs_dir", "index_file", "doc_count"}`。

結束碼：`0` 無問題；`1` 有問題；`2` 用法或環境錯誤（文件目錄不存在、設定檔有錯、`--base` 解析不到）。

## 規則

| 規則 | 查什麼 |
| :--- | :--- |
| `missing-index` | 索引檔不存在 |
| `unindexed-doc` | 索引裡沒有連結指到這份文件；只提到檔名的文字不算 |
| `broken-link` | 相對連結的目標不存在 |
| `accepted-adr-modified` | 已採用的決策，本文被改寫 |
| `accepted-adr-status-invalid` | 已採用的決策，狀態改成「已採用、已取代、已棄用」以外的值 |

**連結**：行內與參照式寫法都認，也認 `<含 空白.md>`、`%20` 編碼與連結標題。`/` 開頭的路徑從專案根算起，與 [GitHub](https://docs.github.com/en/get-started/writing-on-github/getting-started-with-writing-and-formatting-on-github/basic-writing-and-formatting-syntax) 相同（2026-12-22 核對）。程式碼區塊、外部網址、頁內錨點與沒被引用的定義不查。

**決策紀錄**：下列任一條件成立就當成決策紀錄：

- 位於設定的 `adr_dir`，或 `adr/`、`adrs/`、`decisions/` 目錄與其子目錄。
- 檔名有 `adr`、`decision`、`decisions` 或「決策」。

狀態可以寫成 `狀態：…` 一行、frontmatter 的 `status`，或 `## 狀態`／`## Status` 標題下的第一行。一行提到幾個狀態時，寫了已取代或已棄用就照它，其餘取最先出現的：`Rejected (not accepted)` 是已否決。已採用的決策只允許四種變更：改狀態、加空行、加一行指向取代者（`Superseded by …`、`已由 … 取代`）、更新 frontmatter 的 `date`（MADR 用它記錄決策最後更新日）。改名或刪除的檔案不比對。

**比對基準**：預設與 `HEAD` 比，只看得到還沒提交的改寫。`--base REF` 改與 `REF` 和 `HEAD` 的共同祖先比，CI 用它抓已提交的改寫。

## 設定

`.agents/structure-docs.json`，每個鍵都可省略；鍵名或型別不對時停下，不套用預設值。

| 鍵 | 預設 | 作用 |
| :--- | :--- | :--- |
| `docs_dir` | `docs` | 文件目錄 |
| `index_file` | `<docs_dir>/README.md` | 索引檔，可以放在文件目錄外 |
| `adr_dir` | 無 | 這個目錄下的文件一律視為決策紀錄 |
| `adr_statuses` | 無 | 追加專案自己的狀態寫法；代碼是 `proposed`、`accepted`、`rejected`、`gap`、`deprecated`、`superseded` |
| `ignore_files` | 無 | 不必登記在索引的文件，相對於文件目錄或專案根 |

```json
{
  "docs_dir": "documentation",
  "adr_statuses": { "accepted": ["已核准"], "superseded": ["已由新案接替"] },
  "ignore_files": ["CHANGELOG.md"]
}
```
