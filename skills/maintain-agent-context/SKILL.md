---
name: maintain-agent-context
description: "決定 agent 指示檔放哪裡並維護它們：專案規範放與廠商無關的 AGENTS.md，個人偏好放 ~/.claude/CLAUDE.md，\
  專案技能放 .agents/skills 並逐一軟連結到 .claude/skills，已安裝的技能回到來源修改。\
  用於要把給 agent 的指令、專案規範或個人偏好寫進 CLAUDE.md、CLAUDE.local.md、AGENTS.md、.cursorrules 或 .cursor/rules，\
  新增、搬移或整理這些 agent 指示檔，在 .agents/skills 新增、移除專案技能，建立或修正 .claude/skills 的逐技能軟連結\
  （Claude Code 找不到專案技能、懸空連結、missing-skill-link），\
  修正 .agents/skills 下已安裝的技能（含錯字、skills-lock.json 登記的技能），\
  更新專案的已安裝技能（npx skills update），或技能更新後 git pull／快轉被本機變更擋住時。"
license: MIT
compatibility: 需要 uv（腳本只用 Python 3.11 以上的標準函式庫）；hook 的專案根退路與 update_skills.py 使用 git（2.31 以上）；選用 npx skills 管理已安裝技能（update_skills.py 預設呼叫它）；預設分支只接受 PR 的 repo 要 gh（已登入）才能由 update_skills.py 開 PR。
metadata:
  author: elihu0211
---

# 維護 agent 脈絡

以與廠商無關的 `AGENTS.md` 作為單一來源，並透過 [`scripts/guard.py`](scripts/guard.py)／[`scripts/hook.py`](scripts/hook.py) 自動阻止廠商設定分裂、誤改已安裝的技能副本，以及漏建或漏進版控的逐技能連結。

## 參考文件

- 技能規格：[Agent Skills 規格](https://agentskills.io/specification)。
- 各 harness（Claude Code、Grok Build（原 Cursor）、Gemini CLI、Codex、Copilot；Antigravity 行為尚未核對）對照表與軟連結規則：[references/harnesses.md](references/harnesses.md)。
- 在編輯器或 CI 中啟用自動攔截與 CLI 合約：[references/integration.md](references/integration.md)。

## 規則

1. **`AGENTS.md` 是單一基準，預設不建專屬檔。** 專案共用的建置、測試、規範與套件層級覆寫都寫在根目錄或巢狀 `AGENTS.md`；任何其他規則或技能只連結它，不複製內容。
2. **避免蓋過 `AGENTS.md` 與舊制設定。** 工作目錄或上層有 `CLAUDE.md`、`.claude/CLAUDE.md`、`CLAUDE.local.md` 時，Claude Code 就不讀 `AGENTS.md`（除非 `/config` 設為 `claude-md-and-agents-md`）；`.cursorrules` 則是 Grok Build 的舊制。確有必要才寫廠商專屬檔（如帶 `globs:` 且 `alwaysApply: false` 的 `.cursor/rules/*.mdc`，或第一行只寫匯入 `AGENTS.md` 的 `@路徑` 的轉接檔）。各工具的行為與來源見 [references/harnesses.md](references/harnesses.md)。
3. **個人覆寫不入庫**，改放使用者全域設定（如 `~/.claude/CLAUDE.md`、`~/.codex/AGENTS.md`、`~/.gemini/`）或 repo 內不進版控的本機設定（如 `.claude/settings.local.json`）。
4. **技能實檔只存在 `.agents/skills/<name>/`**（該 repo 專屬的流程寫在這裡）；若工具僅掃 `.claude/skills/` 等特定路徑，改建「逐技能」軟連結（`.claude/skills/<name>` → `../../.agents/skills/<name>`），不整體連結 `skills/` 目錄。新增技能時一併建連結並確認進了版控：`.claude/` 被全域 git ignore 時要 `git add -f`；移除技能時一併刪連結。
5. **共用技能預設全域安裝，改來源不改副本。** 單人本機用 `npx skills add <來源> --skill <name> -g -y`；僅團隊共用或雲端環境無法讀全域目錄時才裝進 `.agents/skills/` 並以 `skills-lock.json` 追蹤來源。列於 `skills-lock.json` 的副本必須回 `source` 修改再更新。
6. **合併技能更新前審 diff**：技能以 agent 的完整權限執行。更新工具不會自行併入預設主幹：排程 workflow 只開 PR，本機 `update_skills.py` 只提交到 worktree 分支，人在終端機看過變更回答 `y` 才併入（使用者以 `--trust` 指名的來源例外，見下節）；併入方式依遠端規則：預設分支只接受 PR 就開 PR，否則直推。怎麼合併 PR 由該 repo 的 `AGENTS.md` 決定。
7. **專案技能不在主工作目錄跑 `npx skills update`**：留下的未提交變更，在同一批更新由別處併入後會擋住快轉（內容相同 git 也拒絕）。照下節做；漏掉時 `Stop` hook 會提醒（hook 要接在使用的宿主上，見 [references/integration.md](references/integration.md)）。
8. **一個專案只留一條更新路徑**：`AGENTS.md` 寫了本機流程，就不再並存排程 PR；兩條路徑各釘一個版本，後併入的會把前者降版。repo 的 `AGENTS.md` 與本技能不一致時，以修正 `AGENTS.md` 為準，不在使用時各自繞過。

## 更新專案技能

在 `skills-lock.json` 所在目錄執行（`<本技能>` 是本檔所在目錄）：

1. `uv run <本技能>/scripts/update_skills.py start`：從最新的遠端預設分支開 worktree，更新並提交；主工作目錄不動。
2. 審 diff 並併入預設分支。在終端機執行時，`start`／`finish` 會列出變更並詢問：遠端規則（GitHub ruleset 的 `pull_request`、`required_status_checks`、`merge_queue`）只接受 PR 時問「開 PR」，回答 `y` 就推更新分支並開 PR（不下 auto-merge，依該 repo 的 `AGENTS.md` 合併，PR 還開著時 `finish` 只列出網址、不重開）；否則問「直推」，回答 `y` 就推送、接著做完第 3 步。直接 Enter 略過、改手動併入。沒有終端機時腳本不推送，只印出該走哪條路的指令。查不到規則（沒有 gh、私人 repo 的方案不開放規則 API、classic branch protection）時當作可直推，被擋下就列出直推與開 PR 兩種指令。
3. `uv run <本技能>/scripts/update_skills.py finish`：移除併入完成的 worktree，主工作目錄快轉。

**受信任來源自動併入**：`start`／`finish` 加 `--trust <owner>/<repo>`（可重複）。以下全部成立才不詢問直接併入，有沒有終端機都一樣：鎖定檔變動的項目新舊來源都在信任清單且沒有技能增刪、改到的檔案只有 `skills-lock.json` 與這些技能的目錄、更新 worktree 沒有未提交的東西、repo 有可執行的 `pre-push` hook。任一項不符就印出原因並照原流程問。守門沒過時保留 worktree、結束碼 1。只用在使用者自己維護、且合併前已審過的來源；這是使用者替自己的自動化開的開關，agent 不自行加上。

上一份更新還沒併入時，`start` 不會再開第二份。那份 worktree 乾淨、沒有開著 PR 時，`start` 先在裡面接著更新（rebase 後疊一個 commit），上游修好守門問題就照上面的規則併入，不必先捨棄；仍併不進去才印出審 diff、併入、`finish` 與捨棄指令。

已經手動跑過、`git pull` 被本機變更擋住時直接跑 `finish`：和遠端相同的改動會丟掉並快轉；有任何不同就列出來、一個檔都不動，改走上面三步。固定 CLI 版本：`start -- npx --yes skills@<版本> update -p -y`。

## 驗證腳本

修改腳本後執行 `bash scripts/test.sh`。
