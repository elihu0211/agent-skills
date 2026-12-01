# 文件為主的 Repo 結構參考

本表適用於論文、研究報告、技術文件集等以文件產出為主的 repo；軟體專案或單一語言函式庫若已有慣例，以消費端 repo 的 `AGENTS.md` 為準。

| 路徑 | 放什麼 | 備註 |
|------|--------|------|
| `docs/` | 關於專案的文件（怎麼用、怎麼維運、怎麼決策） | 適用 Diátaxis：見 `structure-docs` 技能 |
| `papers/` | 獨立的文章或專著，一份一個檔案 | 數量多時分成編號的卷 |
| `reports/<name>/` | 一份報告一個目錄（Quarto 專案、LaTeX 專案…） | 上層用複數，之後多一份報告不必重整 |
| `shared/` | 超過一處共用的資源（LaTeX 序言、樣式、CSL） | 只留一份；不要複製進各個函式庫 |
| `references.bib` | 唯一的書目 | 多個函式庫引用時放在根目錄 |
| `_output/` | 渲染產物 | git 忽略；鏡射原始碼結構 |

`docs/` 在整個生態系都指「專案文件」（GitHub Pages、MkDocs、Cookiecutter Data Science）；研究論文與報告放 `papers/`、`reports/`。依據見 [sources.md](sources.md)。
