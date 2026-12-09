---
name: open-pull-request
description: "把目前工作樹帶到已開啟的 GitHub PR：分支、conventional commit、push、squash auto-merge，\
  並向平台查驗真實狀態。\
  用於在功能分支開 PR、把改動提交並送審、CI 通過後自動合併，或在 main 等預設分支上改了檔案要送出時。"
license: MIT
compatibility: 需要 git、uv（腳本只用 Python 3.11 以上的標準函式庫），以及已登入、能連到 GitHub 的 gh。
metadata:
  author: elihu0211
---

# 開 PR

一套流程：分支、commit、push、開啟、啟用 auto-merge、查驗。[`scripts/pr.py`](scripts/pr.py) 負責偵測、建立、auto-merge 與查驗；[`scripts/hook.py`](scripts/hook.py) 在指令執行前攔截違規。`pr.py` 預設輸出「鍵: 值」文字，要解析時加 `--json`；路徑以技能目錄為準。

## 先讀

- 消費端 repo 的 `AGENTS.md`：commit 格式、分支命名、必要的 trailer、合併策略（預設 `squash`，可改為 `merge` 或 `rebase`）、預設分支是否受保護，都優先於本技能。它規定直接 push 就直接 push；接了 `hook.py` 的 repo 還要在 `.agents/open-pull-request.json` 寫 `{"direct_push": true}`（或設 `PR_ALLOW_DIRECT_PUSH=1`），hook 只看這兩處，不讀 `AGENTS.md`。
- `gh` 的行為細節（auto-merge、刪分支、查驗、已知失敗）見 [references/github.md](references/github.md)。
- 要在各 agent harness 中攔截 `git add .`、`--no-verify` 或推上受保護分支，見 [references/integration.md](references/integration.md)。

## 步驟

1. 檢視狀態：`uv run scripts/pr.py inspect`（或 `git branch --show-current`、`git status --short`、`git fetch`、`git log origin/<預設分支>..HEAD --oneline`）。它偵測預設主幹與 PR 範本，並先確認 `gh` 查得到這個 repo：沒裝或沒登入 `gh`、遠端不是 GitHub 時在這裡停下，不繼續 commit 與 push。
2. 決定起點：
   - 在預設分支且有變更：分支命名 `type/brief-kebab-desc`，`git switch -c`，依檔名 `git add`（不用 `.`／`-A`／`-u`，也不用 `commit -a`），commit。
   - 在功能分支且有未提交變更：先 commit。
   - 在功能分支且只有 commit：繼續。

   commit 訊息：`type(scope): 祈使句摘要`，type 為 fix、feat、chore、refactor、docs、test、ci。只加 repo 或環境要求的 trailer。
3. 第一次 push 前由你（不是 `pr.py`）rebase `origin/<預設分支>`，避免衝突逼出第二次 push 與重複的 pipeline。
4. `git push -u origin <分支>`。hook 失敗就修好原因再重新 commit，禁用 `--no-verify`／`-n`。
5. 開 PR：`uv run scripts/pr.py create --title "<標題>" --body-file body.md`（草稿加 `--draft`）。內文含「摘要」（做什麼、為什麼）與「測試計畫」（已做的打勾，只能靠 CI 驗證的不打勾），有範本時沿用範本結構。
6. 先確認預設分支有必要的 status check（查法見 [references/github.md](references/github.md)）。`--auto` 只等必要條件：沒有必要 check 時可能不等 CI 就合併，非必要的 check 失敗或還沒跑完也照樣合併。
   - 有：`uv run scripts/pr.py auto-merge`（預設 `--strategy squash`，依 `AGENTS.md` 調整）。之後有寫入權限者推的 commit 會一起合併。排入佇列的 auto-merge 不執行 `--delete-branch`，合併後要刪來源分支須靠 repo 的「Automatically delete head branches」。
   - 沒有：不下 auto-merge。告訴使用者原因，等 `uv run scripts/pr.py status` 顯示 checks 全過再合併。
7. 向 GitHub 查詢真實狀態（CLI 印出的文字不算）：`uv run scripts/pr.py status`，回報 `url`、`pipeline_status`、`auto_merge_active`。`failed_jobs` 不是空的就列出這些 job 名稱，等修好再合併；已排入的 auto-merge 不會因非必要 check 失敗而停下，先 `gh pr merge <編號> --disable-auto`。

## 規則

- PR 內文用加引號的 heredoc（`<<'EOF'`）或檔案（`--body-file`）；未加引號的字串裡，反引號與 `$` 會被 shell 展開。

## 驗證腳本

修改腳本後執行 `bash scripts/test.sh`。
