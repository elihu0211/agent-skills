---
name: name-files
description: >-
  讓檔案與目錄命名可攜，並規劃文件為主的 repo 結構（論文、報告、共用資源）。
  用於建立、改名或搬移檔案與目錄，把含空白、大寫、版本字樣或中文的檔名改成符合慣例的名稱、統一命名慣例（含判斷 README.md、Dockerfile 等工具規定名稱能不能改），決定文件、論文或報告該放哪裡，
  把 repo 從非 ASCII 或含空白的路徑遷移出來，或在 PR 中審查命名時。
license: MIT
compatibility: 需要 python3（≥ 3.11）。
metadata:
  author: elihu0211
---

# 檔案與目錄命名

路徑給機器看，標題給人看。每個路徑都用小寫 ASCII，人類可讀的標題（任何語言）放在文件的中繼資料，不放在檔名。可用 [`scripts/lint_names.py`](scripts/lint_names.py) 批次檢查，或透過 [`scripts/hook.py`](scripts/hook.py) 在新建檔案時把關。

## 規則

1. **小寫 ASCII kebab-case。** 只用 `a-z`、`0-9`、`-`，副檔名用 `.`。空白、大寫、非 ASCII（含 CJK）一律換成 ASCII 寫法；`_` 只在工具賦予意義時使用（見規則 5）。依據：[references/sources.md](references/sources.md)。
2. **順序重要時加零填補數字前綴。** `01-`、`02-` … `10-`，讓字典序等於閱讀順序。巢狀系列重複上層編號：`03-corpus/03-05-pending-source-integration.qmd`。順序不重要就不加數字。
3. **用字描述內容。** 如 `03-05-pending-source-integration`（而非 `03-05-part-2`）。版本交給 git，檔名不帶 `final-v3` 之類字樣；日期只有在「日期就是身分」時才用 ISO 8601（`2026-10-23-incident.md`）。
4. **標題放中繼資料。** front matter 的 `title:`（Markdown、Quarto、Pandoc）、`\title{}`（LaTeX），或第一個標題。讀者看到標題，工具看到路徑。輸出（PDF、HTML）顯示標題，所以 ASCII 路徑不損失資訊。
5. **工具規定的名稱優先。** 保留工具要求的大小寫與形式：`README.md`、`AGENTS.md`、`CLAUDE.md`、`SKILL.md`、`LICENSE`、`Dockerfile`、`Makefile`、`_quarto.yml`、`index.qmd`、`.gitignore`。開頭的 `_` 保留工具含義（Quarto：僅供 include 的片段，不單獨渲染）。原始碼依其語言慣例（Python 模組 `snake_case`、Go 套件、Java 類別）。
6. **改名要保留歷史並驗證連結。** 每個檔案都用 `git mv`；重寫每個相對連結與 include：從舊位置解析，再依新位置重算；然後跑 repo 的連結檢查。文件標題維持原樣。

## 參考文件與整合

- 以文件為主的 repo 目錄佈局建議（`docs/`、`papers/`、`reports/`、`shared/`）：見 [references/repo-layout.md](references/repo-layout.md)。
- 命名規則文獻依據：見 [references/sources.md](references/sources.md)。
- 選擇性啟用 Pre-commit／agent hook 檢查新建檔名與 `.agents/name-files.json` 白名單：見 [references/integration.md](references/integration.md)。

## 遷移檢核表

- [ ] 為每個受追蹤的檔案與目錄建立 舊 → 新 對照表；搬移前先確認沒有衝突。
- [ ] 全部在同一個 commit 用 `git mv`，歷史才會跟著走。
- [ ] 重寫相對連結與 include（從舊位置解析、依新位置重算）；更新設定中的路徑（建置設定、輸出目錄、書目、資源 include）。
- [ ] 在文字、註解與設定中搜尋殘留的舊路徑字串。
- [ ] 跑 repo 完整檢查與建置；確認搬移前後的連結數與輸出數一致。
- [ ] 更新列出被搬移路徑的索引（`AGENTS.md`、`README.md`、上層工作區索引）。

## 優先順序

消費端 repo 的 `AGENTS.md` 優先：若該專案明確規定自訂命名規則、語言慣例或工具例外（或透過 `.agents/name-files.json` 宣告允許項目），以專案設定為準；未另行約定時套用本技能。

## 驗證腳本

修改腳本後執行 `bash scripts/test.sh`。
