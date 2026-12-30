---
name: name-files
description: "讓檔案與目錄命名可攜，並規劃文件為主的 repo 結構（論文、報告、共用資源）。\
  用於替檔案或目錄取名或改名（把含空白、大寫、版本字樣或中文的檔名改成符合慣例的名稱），\
  統一命名慣例（含判斷 README.md、Dockerfile 等工具規定名稱能不能改），決定文件、論文或報告該放哪裡，\
  把 repo 從非 ASCII 或含空白的路徑遷移出來，或在 PR 中審查命名時。"
license: MIT
compatibility: 需要 uv（或 python3 ≥ 3.11）。
metadata:
  author: elihu0211
---

# 檔案與目錄命名

路徑給機器看，標題給人看。

消費端 repo 的 `AGENTS.md` 與 `.agents/name-files.json` 自訂的規則與例外優先。Obsidian 知識庫的筆記檔名就是標題與連結，不套規則 1，在這個 JSON 設 `"ignore_globs": ["*.md", "*.canvas", "*.base"]`；這些檔案會整個不查，規則 7 要自己看，知識庫在子目錄時樣式寫成 `<知識庫>/*.md`。

## 規則

1. **小寫 ASCII kebab-case**：只用 `a-z`、`0-9`、`-`，副檔名用 `.`。中文檔名取意思翻成英文，不用拼音。
2. **用字描述內容**：寫 `pending-source-integration`，不寫 `part-2`。版本交給 git，結尾不帶 `-final`、`-v3`、`-copy`、`-old`、`-bak`。日期就是身分時才放進檔名，用 ISO 8601：`2026-10-23-incident.md`。
3. **順序重要才加編號**：用補零的數字前綴 `01-`、`02-`，讓檔案列表照閱讀順序排。巢狀系列重複上層編號：`03-corpus/03-05-source-integration.qmd`。
4. **標題放中繼資料**：front matter 的 `title:`、LaTeX 的 `\title{}`，或第一個標題。改檔名時把原本的中文標題留在這裡。
5. **工具規定的名稱優先**：`README.md`、`Dockerfile`、`CITATION.cff` 這類名稱照工具要求的大小寫。開頭的 `_` 保留工具含義（Quarto 的 include 片段、`_quarto.yml`），其後照規則 1。
6. **原始碼照語言慣例**：Python 模組與 Dart 檔案用 `snake_case`，Vue、Svelte 元件用 `PascalCase`；放原始碼的目錄也可用 `snake_case`。Markdown、LaTeX、Shell 腳本不算，照規則 1。
7. **在 Windows 上也要能用**：不用 `CON`、`NUL`、`COM1` 這類裝置名稱（加副檔名也不行），不以空白或句點結尾，同目錄不放只差大小寫的名稱，路徑不要太長。

## 檢查

```bash
uv run <技能目錄>/scripts/lint_names.py [路徑 ...] --root <專案根>
```

不給路徑時檢查整棵樹。它查規則 1、5、6、7，以及規則 2 的結尾字樣；名稱是否說得出內容、編號對不對、標題有沒有留在中繼資料，要自己看。規則代號、專案設定與結束碼見 [references/checks.md](references/checks.md)；要在新建檔案時自動擋下，見 [references/integration.md](references/integration.md)。

## 改名與搬移

1. 用 `git ls-files` 列出受追蹤的檔案，建立「舊 → 新」對照表。新名稱彼此不能重複（不分大小寫），也不能蓋掉既有檔案。把對照表給使用者確認後才搬。
2. 用 `git mv` 搬。只改大小寫時，macOS 與 Windows 的檔案系統分不出差別，Git 也偵測不到在檔案管理員改的名：檔案一定要用 `git mv`，目錄先搬到暫時的名稱再搬成新名稱。
3. 在同一個 commit 更新相對連結、include、建置設定、書目路徑與列出這些路徑的索引，讓每個 commit 都建得起來。其他內容修改另開 commit：Git 靠內容相似度認出改名，一次改太多，`git log --follow` 就接不上舊歷史。
4. 搜尋殘留的舊路徑，包括連結裡 `%20` 這類編碼過的寫法。
5. 跑本技能的檢查與 repo 自己的檢查、建置；比對搬移前後的連結數與輸出檔數。

## 文件為主的 repo 放哪裡

論文、研究報告、技術文件集這類 repo 還沒有結構時，用這張表當起點；已有結構就照原本的。依據見 [references/sources.md](references/sources.md)。

| 路徑 | 放什麼 |
| :--- | :--- |
| `docs/` | 關於專案本身的文件：怎麼用、怎麼維運、怎麼決策；分類交給 `structure-docs` |
| `papers/` | 獨立的文章或專著，一份一個檔案；數量多時分成編號的卷 |
| `reports/<name>/` | 一份報告一個目錄，之後多一份報告不必重整 |
| `shared/` | 超過一處共用的資源：LaTeX 序言、樣式、CSL。只留一份，不複製進各報告 |
| `references.bib` | 唯一的書目，放在根目錄 |
| `_output/` | 渲染產物，git 忽略 |

修改本技能的腳本後執行 `bash scripts/test.sh`。
