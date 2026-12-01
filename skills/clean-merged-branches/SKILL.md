---
name: clean-merged-branches
description: >-
  稽核並刪除 GitHub 或 GitLab 上 PR／MR 已合併的遠端分支、失效的本機追蹤分支與各分支的 git worktree，
  並逐檔驗證內容確實進了預設分支。用於清理或刪除舊分支與 worktree、整理工作區，
  或 git branch -d 對 squash 合併的分支回報「未完全合併」時。
license: MIT
compatibility: 需要 git、python3，以及已登入的 gh（GitHub）或 glab（GitLab）。有 lsof 時會使用；wt CLI 為選用。
metadata:
  author: elihu0211
---

# 清理已合併的分支

判定由內附腳本完成，不在對話裡即興：稽核唯讀，只產生計畫；計畫執行前不刪任何東西。

## 先讀

- 消費端 repo 的 `AGENTS.md`：受保護的分支名稱與 worktree 慣例優先於本技能。
- 修改任何腳本前讀 [references/traps.md](references/traps.md)。每一條都是實際踩過的假結論。
- 若需將佔用租約與強刪守衛接入 agent harness 或 hook，見 [references/integration.md](references/integration.md)。

## 步驟

1. 執行稽核。平台由 `origin` URL 自動判斷，可用 `FORGE=github` 或 `FORGE=gitlab` 覆寫；預設主幹由 `origin/HEAD` 偵測，亦可用 `DEFAULT_BRANCH` 覆寫：

   ```bash
   bash scripts/audit.sh [--json] [--limit N] [REPO_PATH] [OUTDIR]
   ```

   輸出逐分支判定（`SAFE` 或 `NEEDS_HUMAN`）與每個 worktree 的佔用訊號（含 `.git/agent-leases/*.json` 的活躍 PID 租約），並寫出 `OUTDIR/plan.sh`（不執行）。
2. 向使用者列出 `SAFE` 清單（附 PR／MR 編號）與每個被跳過的項目及理由；使用者已說明全刪時可直接進入下一步，否則先確認。
3. 執行計畫：

   ```bash
   bash "$OUTDIR/plan.sh"
   ```

   計畫在移除每個 worktree 前重查佔用，並跳過稽核後頂端已移動的分支；它是快照，不是授權。
4. 回報刪了哪些（附編號）、清了哪些 worktree、跳過哪些及理由。

## 規則

- 只刪「已合併」**且**逐檔驗證內容已進預設分支的分支；有開啟中 PR／MR 的分支保持原樣。
- 預設保護分支（`main`、`master`、`develop`、`staging`、`release*`，可用 `PROTECTED_BRANCHES_RE` 調整）與預設主幹及有常駐用途的 worktree 保持原樣。
- 檢查與刪除分屬不同指令，中間隔著人的確認；同一次呼叫先檢查再刪除等於沒有檢查。
- squash 合併是常態：`git branch -d` 對它回報未合併，不代表分岔。
- 遠端分支走平台 API 刪（`scripts/forge-*.sh`）；`git push --delete` 會觸發無關的 pre-push hook。

## 驗證腳本

修改腳本後執行 `bash scripts/test.sh`。每個測試都做過突變驗證：拿掉對應的修正，它必須變紅；只有綠燈不構成證據。
