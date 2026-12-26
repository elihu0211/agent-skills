# AGENTS.md

跨專案共用技能的唯一來源。結構、安裝、新增技能與發布步驟：[`README.md`](README.md)。

開 PR 前，`uv run scripts/validate.py`（規格、Claude 平台限制、evals、連結、共用副本與 marketplace.json 是否最新）與 `uv run scripts/check_descriptions.py --strict` 必須全數通過；改了 `lib/` 或任何 `SKILL.md` 的 `description` 先跑 `uv run scripts/sync.py`。

## 技能內容

- **規格與統一配置**：遵循 [Agent Skills 規格](https://agentskills.io/specification)；`description` 先寫做什麼，再寫「用於…」的觸發時機。Frontmatter 只用規格欄位，固定順序為 `name` → `description` → `license` → `compatibility`（含 `scripts/` 時必填）→ `metadata.author`；H1 標題不重複附加技能代稱。`README.md` 技能表依技能名稱字母排序；`.claude-plugin/marketplace.json` 由 `scripts/sync.py` 從各 `SKILL.md` 產生，不手改。
- **漸進揭露與共用模組**：`SKILL.md` 放步驟與規則；細節放 `references/`，由 `SKILL.md` 直接連結、只深一層；agent 執行的程式碼放 `scripts/`；範本與資料放 `assets/`。跨技能共用的執行期模組只在 [`lib/`](lib/) 維護；技能內的 `_<名稱>.py` 是它的副本，模組讀的同名資料檔（如 `lib/machine.toml`）跟著放成 `_<名稱>.toml`，都由 `uv run scripts/sync.py` 單向覆寫（技能執行期不匯入 repo 根目錄，validate 會在只含單一技能的暫存目錄跑 hook 驗證）。lib 模組只用標準函式庫（資料檔因此用 TOML），第三方套件用到時才載入、由技能宣告相依。repo 維護腳本共用的函式在 `scripts/_repo.py`。
- **腳本與跨宿主 Hook**：腳本非互動執行、提供 `--help`、失敗時 stderr 說明原因、輸出長度可控、需解析時給 `--json`；相依以 PEP 723 inline 宣告（`uv run`）。支援的最低 Python 版本只宣告在 `scripts/_repo.py`（`MIN_PYTHON`），`requires-python` 由 `validate.py` 核對，CI 以它和預設版本各跑一輪測試。提供主動／防呆檢查的技能只寫兩樣：`scripts/hook.py`（匯入共用 `_hook_runtime.py`，以 `add_host_args` 宣告參數、以 `emit_*` 回報結果）與 `host-hook.json`（事件、工具種類、檔名、參數、秒數；格式見 [`dispatch-skill-hooks`](skills/dispatch-skill-hooks/scripts/hook.py) 開頭）。兩者都不寫宿主：宿主的設定檔、事件與工具名、逾時單位只在 [`lib/hook_runtime.toml`](lib/hook_runtime.toml)，輸出與結束碼只在 `lib/hook_runtime.py`，接線只由 `dispatch-skill-hooks` 安裝，技能文件不附各宿主的設定 JSON；`hook.py` 的說明用「寫入前、編輯後、收尾」，不寫宿主的事件名。時限只宣告在 `host-hook.json` 的 `timeout_seconds`：`hook.py` 以 `budget()` 取得、以 `run_uv()` 執行檢查腳本，不另寫一個秒數或 uv 的路徑（`validate.py` 會擋）。測試入口固定為 `scripts/test.sh`，CI 只跑這個檔名。
- **通用且可公開**：指令、路徑與技術棧交給消費端 repo 的 `AGENTS.md`，技能本文只寫通用流程，不出現本 repo 名稱（消費端經 `skills-lock.json` 找到來源）。內容限於可公開的知識，不含機密、內部網址、客戶或專案細節。本 repo 的帳號與名稱只宣告在 `scripts/_repo.py`（`OWNER`、`REPO_NAME`）：marketplace 由它產生，作者欄位與 README、workflow 範本裡給人複製的指令由 `validate.py` 核對，不在別處寫死。
- **評估先行**：新技能或大改先寫 `evals/`，對照沒有技能時的表現，再寫最少的指示；context 是所有技能共用的預算，模型已經知道的不寫（[Anthropic 技能撰寫建議](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices)、[agentskills.io 評估指南](https://agentskills.io/skill-creation/evaluating-skills)，2026-12-08 核對）。
- **事實先核對**：法規、標準、論文回到原始來源，記錄核對程度（全文、摘要、書目）與日期；會漂移的值（版本、筆數、修正日期）寫成「於某日核對」並附可重查的來源。
- **繁體中文**：本文、參考文件、評估與文件皆用繁體中文；指令、程式碼識別字與技術名詞保留原文。
- **路徑與平台**：寫進腳本與設定的路徑用相對路徑與 `/`，不寫磁碟代號或家目錄；指令與腳本要能在 Windows、macOS、Linux 上跑。

## 發布與合併

- **CI 範本是公開介面**：`.github/workflows/skills-update.yml` 以 `v2` 標籤被消費端引用，變更保持向後相容；破壞性變更改發下一個主版本標籤。`v1` 凍結不移動（見 README → 發布）。
- **分支落地**：變更經 PR squash 合併進 `main`。session 結束時，分支已合併且 worktree 與本機分支已移除，或已推上並開 draft PR、寫明卡點。
