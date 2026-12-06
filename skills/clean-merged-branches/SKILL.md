---
name: clean-merged-branches
description: >-
  刪除遠端已經消失的本機分支與 worktree；刪前確認內容已進預設分支（tip 已在主線可直接 SAFE，否則查 PR／MR 並逐檔比對）。
  用於清理或刪除舊分支與 worktree、整理工作區，
  或 branch -d 對 squash 合併的分支回報「未完全合併」時。
license: MIT
compatibility: 需要 git、uv（腳本只用 Python 3.11 以上的標準函式庫），以及已登入的 gh（GitHub）或 glab（GitLab）。有 lsof 時會使用；wt CLI 為選用。
metadata:
  author: elihu0211
---

# 清理已合併的分支

判定由內附腳本完成，不在對話裡即興：稽核唯讀，只產生計畫；計畫執行前不刪任何東西。只清本機：候選是 upstream 已不存在（遠端分支已被刪掉）的本機分支與它們的 worktree，遠端分支不在範圍內。

## 先讀

- 消費端 repo 的 `AGENTS.md`：受保護的分支名稱與 worktree 慣例優先於本技能。
- 修改任何腳本前讀 [references/traps.md](references/traps.md)。每一條都是實際踩過的假結論。
- 要把佔用租約與強刪守衛接進 agent harness 的 hook，見 [references/integration.md](references/integration.md)。

## 步驟

1. 執行稽核（路徑以技能目錄為準）：

   ```bash
   uv run scripts/audit.py [--json] [--limit N] [REPO_PATH] [OUTDIR]
   ```

   它先 `git fetch --prune origin`，再對每支候選分支判定：tip 已落在預設主幹 first-parent 主線則直接 `SAFE`，否則查 PR／MR 並逐檔比對；輸出判定（`SAFE` 或 `NEEDS_HUMAN`）與每個 worktree 的佔用訊號（髒檔、佔用行程、wt 標記、reflog、agent 租約），並寫出 `OUTDIR/plan.sh`（不執行）。
2. 向使用者列出 `SAFE` 清單（附 PR／MR 編號，若有）與每個被跳過的項目及理由；使用者已說明全刪時可直接進入下一步，否則先確認。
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
| `FORGE` | 依 origin 主機名 | `github` 或 `gitlab` |
| `DEFAULT_BRANCH` | `origin/HEAD`，再試 main、master、trunk、develop | 預設主幹 |
| `PROTECTED_BRANCHES_RE` | `main`／`master`／`develop`／`staging`／`release`（含 `release/…`、`release-…`） | 永不列入候選的分支（預設見 `audit.py` 的 `DEFAULT_PROTECTED_RE`） |
| `ACTIVE_WINDOW_SECS` | 1800 | reflog 多新算有人在動 |
| `STALE_MARKER_SECS` | 21600 | wt 的 🤖 標記多舊算死 session 的殘留 |
| `LEASE_TTL_SECS` | 21600 | agent 租約多久沒心跳算過期 |
| `MR_QUERY` | 無 | 查 PR／MR 的替代程式（離線測試用） |

## 規則

- 只刪判定為 `SAFE` 的分支（主線捷徑或逐檔驗證通過）；有開啟中 PR／MR 的分支保持原樣。
- 保護分支與預設主幹，以及有常駐用途的 worktree 保持原樣。
- 檢查與刪除分屬不同指令，中間隔著人的確認；同一次呼叫先檢查再刪除等於沒有檢查。
- squash 合併是常態：`git branch -d` 對它回報未合併，不代表分岔。
- 不用 `git branch -D`、`git worktree remove --force` 或 `git push --delete` 繞過計畫；接了 hook 時它們會被擋下。

## 驗證腳本

修改腳本後執行 `bash scripts/test.sh`。每個測試都做過突變驗證：拿掉對應的修正，它必須變紅；只有綠燈不構成證據。
