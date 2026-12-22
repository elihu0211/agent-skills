---
name: open-pull-request
description: "把目前工作樹帶到已開啟的 GitHub PR：分支、conventional commit、push、auto-merge，\
  並向平台查驗真實狀態。\
  用於在功能分支開 PR、把改動提交並送審、CI 通過後自動合併，或在 main 等預設分支上改了檔案要送出時。"
license: MIT
compatibility: 需要 git、uv（腳本只用 Python 3.11 以上的標準函式庫），以及已登入、能連到 GitHub 的 gh。
metadata:
  author: elihu0211
---

# 開 PR

一套流程：分支、commit、push、開啟、auto-merge、查驗。[`scripts/pr.py`](scripts/pr.py) 向 GitHub 查規定並執行，[`scripts/hook.py`](scripts/hook.py) 在指令執行前攔截違規。路徑以技能目錄為準；`pr.py` 要解析時加 `--json`。

## 先讀

- 消費端 repo 的 `AGENTS.md`：commit 格式、分支命名、必要的 trailer、合併方式、要不要開 PR，都優先於本技能。它規定直接 push 就直接 push；接了 `hook.py` 的 repo 要由使用者在 `.agents/open-pull-request.json` 寫 `{"direct_push": true}`（或設 `PR_ALLOW_DIRECT_PUSH=1`），hook 不讀 `AGENTS.md`。
- `gh` 的行為細節（合併規定、auto-merge 等什麼、刪分支、已知失敗）見 [references/github.md](references/github.md)。
- 要在各 agent harness 中攔截 `git add .`、`--no-verify` 或推上受保護分支，見 [references/integration.md](references/integration.md)。

## 步驟

1. `uv run scripts/pr.py inspect`。它先確認 `gh` 能用、再 fetch，回報分支現況、PR 範本，以及 GitHub 對目標分支的規定（預設分支、允許的合併方式、必要的 check）。以錯誤結束時先處理原因，不繼續 commit 與 push。
2. 依現況提交：
   - 在預設分支且有變更：`git switch -c type/brief-kebab-desc`，再提交。
   - 在功能分支且有未提交變更：提交。
   - 只有 commit：下一步。

   看過 `dirty_files` 再依檔名 `git add`；不屬於這次變更的檔案、`.env` 這類本機檔案留在外面並告訴使用者。不用 `.`／`-A`／`-u`／`commit -a`。訊息格式沒有規定時用 `type(scope): 祈使句摘要`。
3. `commits_behind` 大於 0 時，第一次 push 前先 `git rebase <base_ref>`，避免衝突逼出第二次 push 與重複的 CI。
4. `git push -u <遠端> <分支>`。pre-commit／pre-push 失敗就修好原因再來，不用 `--no-verify`。
5. 開 PR，還沒準備好合併就加 `--draft`：

   ```bash
   uv run scripts/pr.py create --title "<標題>" --body-file body.md
   ```

   內文沿用 repo 的範本；沒有範本時寫「摘要」（做什麼、為什麼）與「測試計畫」（實際做過的打勾，只能靠 CI 驗證的不打勾）。
6. 使用者或 `AGENTS.md` 要求自動合併時才下：

   ```bash
   uv run scripts/pr.py auto-merge [--strategy merge|rebase|squash]
   ```

   目標分支沒有必要的 check（或查不到）時它會拒絕，因為 `--auto` 不會等 CI。這時告訴使用者原因，等 `status` 顯示 checks 全過再合併；`--allow-no-required-checks` 只在使用者明說不用等時加。
7. `uv run scripts/pr.py status`，回報 `url`、`state`、`pipeline_status`、`auto_merge_active`。`failed_jobs` 有內容就列出來；已排入的 auto-merge 不會因非必要的 check 失敗而停下，要停先 `gh pr merge <編號> --disable-auto`。

## 規則

- PR 內文用檔案（`--body-file`）或加引號的 heredoc（`<<'EOF'`）；未加引號時，反引號與 `$` 會被 shell 展開。
- hook 擋下時照訊息改做法；不替使用者開放行設定，也不換寫法繞過。

## 驗證腳本

修改腳本後執行 `bash scripts/test.sh`。
