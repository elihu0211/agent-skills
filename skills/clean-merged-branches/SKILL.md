---
name: clean-merged-branches
description: "刪除遠端已經消失、或從未推上遠端的本機分支與 worktree；刪前以主線歷史或 PR 逐檔比對，確認內容已進預設分支。\
  用於清理已合併的舊分支與 worktree（含直接推上主幹後留下的），或 branch -d 對 squash 合併的分支回報「未完全合併」時。"
license: MIT
compatibility: 需要 git、uv（腳本只用 Python 3.11 以上的標準函式庫），以及已登入的 gh。有 lsof 時會使用；wt CLI 為選用。
metadata:
  author: elihu0211
---

# 清理已合併的分支

判定由內附腳本唯讀完成，不在對話裡即興：只清本機分支與其 worktree（遠端分支不在範圍內），計畫執行前不刪任何東西。候選有兩類：upstream 已不存在的分支，以及從未推上遠端、tip 已落在預設主幹 first-parent 主線上的分支（直接 `git push origin HEAD:main` 的工作流留下的）。

## 先讀

- 消費端 repo 的 `AGENTS.md`：受保護的分支名稱與 worktree 慣例優先於本技能。
- 修改任何腳本前讀 [references/traps.md](references/traps.md)。每一條都是實際踩過的假結論。
- 要把佔用租約與強刪守衛接進 agent harness 的 hook，見 [references/integration.md](references/integration.md)。

## 步驟

1. 執行稽核（路徑以技能目錄為準）：

   ```bash
   uv run scripts/audit.py [--json] [--limit N] [REPO_PATH] [OUTDIR]
   ```

   它先 `git fetch --prune origin`，再對每支 upstream 已消失的候選分支查 PR 中繼資料後判定（從未推上的分支不查，tip 在主線上即 `SAFE`）：tip 已落在預設主幹 first-parent 主線即採 `SAFE` 捷徑（忽略查詢失敗、不逐檔比對），否則依 PR head 與 merge commit 逐檔比對（PR 合併後本機又多出的變更只認原封不動進主幹的）；輸出判定（`SAFE` 或 `NEEDS_HUMAN`）與每個 worktree 的五項佔用訊號，並寫出 `OUTDIR/plan.sh`（不執行）。有分支要靠 PR 判定、而 `gh` 沒裝、沒登入或遠端不是 GitHub 時，以錯誤結束、不寫 `plan.sh`。
2. 向使用者列出 `SAFE` 清單（附 PR 編號，若有）與每個被跳過的項目及理由；使用者已說明全刪時可直接進入下一步，否則先確認。
3. 執行計畫：

   ```bash
   bash "$OUTDIR/plan.sh"
   ```

   計畫在移除每個 worktree 與刪每支分支前重查佔用，並跳過稽核後 HEAD 或 tip 已移動的項目；它是快照，不是授權。
4. 回報刪了哪些（附編號）、清了哪些 worktree、跳過哪些及理由。

## 設定

以環境變數調整（`uv run scripts/audit.py --help` 有完整說明）：

| 變數 | 預設 | 作用 |
|------|------|------|
| `DEFAULT_BRANCH` | `origin/HEAD`，再試 main、master、trunk、develop | 預設主幹 |
| `PROTECTED_BRANCHES_RE` | `main`／`master`／`develop`／`staging`／`release`（含 `release/…`、`release-…`） | 永不列入候選的分支（預設見 `audit.py` 的 `DEFAULT_PROTECTED_RE`） |
| `ACTIVE_WINDOW_SECS` | 1800 | reflog 多新算有人在動 |
| `STALE_MARKER_SECS` | 21600 | wt 的 🤖 標記多舊算死 session 的殘留 |
| `LEASE_TTL_SECS` | 21600 | agent 租約多久沒心跳算過期 |
| `PR_QUERY` | 無 | 查 PR 的替代程式（離線測試用） |

## 規則

- 只刪判定為 `SAFE` 的分支，與停在這些分支上、沒有佔用訊號的 worktree；有開啟中 PR 的分支、保護分支與預設主幹保持原樣。
- 沒有「常駐 worktree」的設定：要長期保留的，讓它停在保護分支或 detached HEAD，或把它的分支寫進 `PROTECTED_BRANCHES_RE`（取代預設值，要連預設的名稱一起寫）。
- 從未推上遠端、指向主幹舊 commit 的書籤分支同樣判 `SAFE`（內容都在主幹）；列清單給使用者確認時標出這類分支。
- 檢查與刪除分屬不同指令，中間隔著人的確認；同一次呼叫先檢查再刪除等於沒有檢查。
- squash 合併是常態：`git branch -d` 對它回報未合併，不代表分岔。
- 不用 `git branch -D`、`git worktree remove --force` 或 `git push --delete` 繞過計畫；接了 hook 時它們會被擋下。

## 驗證腳本

修改腳本後執行 `bash scripts/test.sh`。每個測試都做過突變驗證：拿掉對應的修正，它必須變紅；只有綠燈不構成證據。
