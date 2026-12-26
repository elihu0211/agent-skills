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
compatibility: 需要 uv（腳本只用 Python 3.11 以上的標準函式庫）；hook 的專案根退路與 update_skills.py 使用 git（2.31 以上）；選用 npx skills 管理已安裝技能（update_skills.py 預設呼叫它）；預設分支只接受 PR 的 repo 要 gh（已登入）才能由 update_skills.py 開 PR 並併入。
metadata:
  author: elihu0211
---

# 維護 agent 脈絡

以與廠商無關的 `AGENTS.md` 作為單一來源，並透過 [`scripts/guard.py`](scripts/guard.py)／[`scripts/hook.py`](scripts/hook.py) 自動阻止廠商設定分裂、誤改已安裝的技能副本，以及漏建或漏進版控的逐技能連結。

## 參考文件

- 技能規格：[Agent Skills 規格](https://agentskills.io/specification)。
- 各 harness 讀哪些指示檔、技能目錄與個人設定：[references/harnesses.md](references/harnesses.md)。
- 在編輯器或 CI 中啟用自動攔截與 CLI 合約：[references/integration.md](references/integration.md)。

## 規則

1. **`AGENTS.md` 是單一基準，預設不建專屬檔。** 專案共用的建置、測試、規範與套件層級覆寫都寫在根目錄或巢狀 `AGENTS.md`；其他規則或技能只連結它，不複製內容。
2. **不建會蓋過 `AGENTS.md` 的檔案。** `CLAUDE.md`、`.claude/CLAUDE.md`、`CLAUDE.local.md` 任一存在，Claude Code 就停讀 `AGENTS.md`；`.cursorrules` 是舊制。確有 Claude 專屬內容時，`CLAUDE.md` 第一行寫匯入 `AGENTS.md` 的 `@路徑`；只適用部分路徑的規則用巢狀 `AGENTS.md`，或帶 `globs:` 且 `alwaysApply: false` 的 `.cursor/rules/*.mdc`。
3. **個人覆寫不入庫**：放使用者全域設定（如 `~/.claude/CLAUDE.md`、`~/.codex/AGENTS.md`）或 repo 內不進版控的本機設定（如 `.claude/settings.local.json`）。
4. **技能實檔只存在 `.agents/skills/<name>/`**（該 repo 專屬的流程寫在這裡）。Claude Code 只掃 `.claude/skills/`，為每個技能建連結（`.claude/skills/<name>` → `../../.agents/skills/<name>`），不整體連結 `skills/` 目錄。新增技能時一併建連結並確認進了版控：`.claude/` 被 git ignore 時要 `git add -f`；移除技能時一併刪連結。
5. **已安裝的技能改來源不改副本。** 單人本機預設全域安裝（`npx skills add <來源> --skill <name> -g -y`）；團隊共用或雲端環境讀不到全域目錄時才裝進 `.agents/skills/`，由 `skills-lock.json` 記錄來源。列在裡面的副本回 `source` 修改再更新。
6. **合併技能更新前審 diff**：技能以 agent 的完整權限執行。併入由人決定，agent 不替使用者回答 `y`、不自行加 `--trust`。
7. **專案技能不在主工作目錄跑 `npx skills update`**：留下的未提交變更，在同一批更新由別處併入後會擋住快轉（內容相同 git 也拒絕）。照下節做。
8. **一個專案只留一條更新路徑**：本機流程與排程 PR 並存時各釘一個版本，後併入的會把前者降版。repo 的 `AGENTS.md` 與本技能不一致時修正 `AGENTS.md`，不在使用時各自繞過。

## 更新專案技能

在 `skills-lock.json` 所在目錄執行（`<本技能>` 是本檔所在目錄）：

1. `uv run <本技能>/scripts/update_skills.py start`：從最新的遠端預設分支開 worktree，更新並提交；主工作目錄不動。裝了 worktrunk 時樹照使用者的 `worktree-path` 設定放，否則和主工作目錄同層；`--worktree-dir` 指定則優先。
2. 把 diff 給使用者審，照輸出列的指令併入。遠端規則只接受 PR 時走 PR，否則可直推；PR 怎麼合併由該 repo 的 `AGENTS.md` 決定。使用者自己在終端機執行時，腳本會列出變更並詢問，回答 `y` 才推送或開 PR。開出的 PR 由腳本等檢查全過後併入並收尾（不必再跑第 3 步）；併不了（檢查沒過、要 review、衝突、draft、逾時）就留著 PR 並印原因。已開著的更新 PR，下次在終端機執行（或 `--trust` 條件仍成立）時接著併入。
3. `uv run <本技能>/scripts/update_skills.py finish`：移除併入完成的 worktree，主工作目錄快轉。

- **技能帶 Python 套件**：專案的 `uv.lock` 以 path 依賴引用到技能目錄（含經連結）時，過期的鎖定檔由 `start` 用 `uv lock` 重鎖、和技能放同一個 commit，`--trust` 視為技能更新的一部分。自己跑 `skills update` 的腳本在提交前跑 `update_skills.py relock`，`relock --check` 只列出過期的。守門用 `uv run --locked`：鎖定檔過期就直接說明；`--frozen` 不檢查，要到匯入失敗才發現。
- **上一份更新還沒併入**：`start` 不開第二份。那份 worktree 乾淨、沒有開著的 PR 時，在裡面接著更新；併不進去就印出審 diff、併入與捨棄的指令。
- **更新 worktree 的目錄被手動刪掉**：下次執行清掉 git 裡的登記、分支保留；那個分支還有開著的 PR 會一併列出。被 `git worktree lock` 鎖住時停下並印出解鎖指令。
- **`git pull` 被手動更新擋住**：直接跑 `finish`。和遠端相同的改動會丟掉並快轉；有任何不同就列出來、一個檔都不動，改走上面三步。
- **固定 CLI 版本**：`start -- npx --yes skills@<版本> update -p -y`。
- **`--trust <owner>/<repo>`**（可重複）：使用者替自己的自動化開的開關，只用在自己維護、合併前已審過的來源。更新只動到這些來源的技能、沒有增刪技能、worktree 乾淨、repo 有可執行的 `pre-push` hook，全部成立才不詢問直接併入；任一項不符就印出原因並照原流程。守門沒過時保留 worktree、結束碼 1。

## 驗證腳本

修改腳本後執行 `bash scripts/test.sh`。
