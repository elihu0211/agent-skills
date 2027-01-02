---
name: clean-merged-branches
description: "安全刪除本機分支與 worktree：刪前逐檔比對內容已進預設分支，並找出會跟著消失的未提交與被忽略檔案。用於刪除或清理已合併的本機分支、worktree 之前，包括指名刪某一支、說已經合併不用再問、要求加 --force，以及 branch -d 對 squash 合併的分支回報「未完全合併」時。"
license: MIT
compatibility: 需要 git、uv（腳本只用 Python 3.11 以上的標準函式庫），以及已登入的 gh。有 lsof 時會使用；wt CLI（worktrunk；Windows 上是 `git-wt`）為選用。
metadata:
  author: elihu0211
---

# 清理已合併的分支

判定由內附腳本唯讀完成，不在對話裡即興。只清兩類本機分支與它們的 worktree：一種是 upstream 已不存在的；另一種從未推上遠端，但 tip 已在預設分支 first-parent 主線上（直接 `git push origin HEAD:main` 留下的）。

## 先讀

- 消費端 repo 的 `AGENTS.md`：受保護的分支名稱與 worktree 慣例優先於本技能。
- 要解釋某支分支為何是 `NEEDS_HUMAN`、或修改腳本前，讀 [references/traps.md](references/traps.md)。
- 要把佔用租約與強刪守衛接進 agent harness 的 hook，見 [references/integration.md](references/integration.md)。

## 步驟

1. 執行稽核（路徑以技能目錄為準）。它會 `git fetch --prune`、逐支查 PR 並比對內容，寫出 `OUTDIR/plan.sh`，不刪任何東西：

   ```bash
   uv run scripts/audit.py [--json] [--limit N] [REPO_PATH] [OUTDIR]
   ```

   以錯誤結束時沒有計畫可用：照 stderr 的原因處理（gh 沒登入、遠端不是 GitHub、查不到預設分支），不改用手動判斷。使用者指名的分支沒列進候選，代表遠端分支還在，或內容還沒合併：照實說明並停下。
2. 向使用者列出，並取得同意；使用者已說明全刪時可直接進下一步：
   - `SAFE` 的分支，附 PR 編號。沒有 PR 編號的是從未推上遠端的分支，內容都在主幹，但可能是刻意留的書籤，另外標出。
   - 移除 worktree 會一併刪掉的忽略檔（報表有列）。其中有 `.env` 這類可能只有一份的檔案時，即使已說全刪也要先問。
   - 每個被跳過的項目與理由。
3. 執行計畫。它在每一步前重查佔用，跳過稽核後 HEAD 或 tip 已移動的項目：

   ```bash
   bash "<報表最後一行印出的 plan.sh 路徑>"
   ```

4. 依輸出的 `OK`、`SKIP`、`FAIL` 回報刪了哪些、跳過哪些及理由。

## 規則

- 只刪 `SAFE` 的分支，與停在這些分支上、沒有佔用訊號的 worktree。`NEEDS_HUMAN` 與 `SKIP` 都留著交給使用者，不改寫 `plan.sh` 讓它通過。
- 不用 `git branch -D`、`git worktree remove --force`、`git push --delete` 繞過計畫；接了 hook 時它們會被擋下。
- `git branch -d` 對 squash 合併的分支回報「未完全合併」是常態，不代表內容沒進主幹，也不是改用 `-D` 的理由。
- 稽核與刪除分成兩次指令，中間照步驟 2 列出並取得同意。
- 要長期保留的 worktree，讓它停在保護分支或 detached HEAD，或把分支寫進 `PROTECTED_BRANCHES_RE`（整條取代預設，要連預設的名稱一起寫）。
- 分支提交、推送與開 PR 交給 `open-pull-request`。

## 設定

預設分支、保護分支與佔用門檻都以環境變數調整，名稱與預設值見 `uv run scripts/audit.py --help`。

## 驗證腳本

修改腳本後執行 `bash scripts/test.sh`；放寬任何判定前，先補一個會因此變紅的測試。
