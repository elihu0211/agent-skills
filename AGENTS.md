# AGENTS.md

跨專案共用技能的唯一來源。結構、安裝、新增技能與發布步驟：[`README.md`](README.md)。

開 PR 前，`uv run scripts/sync_shared.py --check`、`uv run scripts/validate.py`（規格、marketplace 登記、evals 數量、連結、共用同步）與 `uv run scripts/check_descriptions.py --strict` 必須全數通過。

## 技能內容

- **規格與統一配置**：遵循 [Agent Skills 規格](https://agentskills.io/specification)；`description` 先寫做什麼，再寫「用於…」的觸發時機。Frontmatter 欄位固定順序為 `name` → `description` → `license` → `compatibility`（含 `scripts/` 時必填）→ `metadata.author`；H1 標題不重複附加技能代稱。`README.md` 技能表與 `.claude-plugin/marketplace.json` 的 `plugins` 依技能名稱字母排序，由 `scripts/validate.py` 強制檢查。
- **漸進揭露與共用模組**：`SKILL.md` 放步驟與規則；細節放 `references/`，由 `SKILL.md` 直接連結、只深一層；agent 執行的程式碼放 `scripts/`；範本與資料放 `assets/`。跨技能共用的核心模組維護在 [`lib/`](lib/)，並以 `uv run scripts/sync_shared.py` 單向同步至各技能內的 `_*.py` 副本（禁止在執行期匯入 repo 根目錄）。
- **腳本與跨宿主 Hook**：腳本非互動執行、提供 `--help`、失敗時 stderr 說明原因、輸出長度可控、需解析時給 `--json`；相依以 PEP 723 inline 宣告（`uv run`）。提供主動／防呆檢查的技能應附 `scripts/hook.py`（使用共用 `_hook_runtime.py`，支援 `--adapter auto|claude|cursor|gemini|plain`）。測試入口固定為 `scripts/test.sh`，CI 只跑這個檔名。
- **通用且可公開**：指令、路徑與技術棧交給消費端 repo 的 `AGENTS.md`，技能本文只寫通用流程，不出現本 repo 名稱（消費端經 `skills-lock.json` 找到來源）。內容限於可公開的知識，不含機密、內部網址、客戶或專案細節。
- **事實先核對**：法規、標準、論文回到原始來源，記錄核對程度（全文、摘要、書目）與日期；會漂移的值（版本、筆數、修正日期）寫成「於某日核對」並附可重查的來源。
- **繁體中文**：本文、參考文件、評估與文件皆用繁體中文；指令、程式碼識別字與技術名詞保留原文。

## 發布與合併

- **CI 範本是公開介面**：`ci/` 與 `.github/workflows/skills-update.yml` 以 `v1` 標籤被消費端引用，變更保持向後相容；破壞性變更改發 `v2`（見 README → 發布）。
- **分支落地**：變更經 PR squash 合併進 `main`。session 結束時，分支已合併且 worktree 與本機分支已移除，或已推上並開 draft PR、寫明卡點。
