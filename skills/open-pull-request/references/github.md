# GitHub

需要先 `gh auth login`。gh 在 repo 內依 git remote 決定主機（GHE 也一樣）。

## 開啟

```bash
gh pr create --title "<type(scope): 摘要>" --body-file body.md
```

`body.md` 含「摘要」（做什麼、為什麼）與「測試計畫」檢核表。合併策略與是否刪分支在 auto-merge 時才決定，開 PR 時不用給。

## auto-merge

```bash
gh pr merge <編號> --auto --squash --delete-branch --match-head-commit "$(git rev-parse HEAD)"
```

`--match-head-commit` 只在下指令的當下比對：PR head 不是這個 SHA 就拒絕。它不鎖住之後的 PR：auto-merge 排入佇列後，有寫入權限者再推的 commit 會一起合併；沒有寫入權限的人推新 commit、或有人切換 base 分支時，GitHub 才停用 auto-merge。還有不想自動合併的 commit 要推，先 `gh pr merge <編號> --disable-auto`。

`--auto` 只等必要條件（必要的 review 與 status check）。下指令前確認 base 分支有必要 check，ruleset 與傳統分支保護分開查，兩個都是空的就是沒有：

```bash
gh api "repos/{owner}/{repo}/rules/branches/<base>" --jq '[.[] | select(.type=="required_status_checks") | .parameters.required_status_checks[].context]'
gh api "repos/{owner}/{repo}/branches/<base>" --jq '.protection.required_status_checks.contexts'
```

PR 當下就能合併（`mergeStateStatus` 為 `CLEAN`、`HAS_HOOKS` 或 `UNSTABLE`）時，`--auto` 會直接合併而不是排隊，`--delete-branch` 也在這時刪掉本機與遠端分支。`UNSTABLE` 是「可合併但有沒通過的 check」，所以非必要的 check 失敗或還在跑擋不住這次合併。排入佇列的 auto-merge 則不刪：gh 在 auto-merge 時直接跳過刪分支，合併後遠端分支是否刪除只看 repo 的「Automatically delete head branches」設定（Settings → General → Pull Requests）。

CI 尚未啟動時，等幾秒再重試一次。

## 查驗

```bash
gh pr view <編號> --json state,autoMergeRequest,mergeStateStatus
gh pr checks <編號> --json name,state,bucket,link
```

`autoMergeRequest: null` 代表 auto-merge **沒有**排入佇列。已知兩種原因：repo 關閉了 auto-merge（`gh api repos/{owner}/{repo} --jq .allow_auto_merge`），或 PR 當下就能合併、`--auto` 已直接合併（`state` 會是 `MERGED`）。不要假設指令成功，先查 repo 設定。

`gh pr checks --json` 的 `bucket` 把狀態歸成 `pass`、`fail`、`pending`、`skipping`、`cancel`；`pr.py status` 的 `pipeline_status` 取其中最嚴重的一個，`failed_jobs` 列出 `fail` 的 check。PR 沒有任何 check 時，gh 以錯誤結束並印出 `no checks reported`，`pr.py` 把它當成 `none`。

## 要能辨識的失敗

- 每個 job 都因帳號帳務或額度上限而無法啟動：這是帳號層級問題，與變更無關。說明後停止，不要反覆重試合併。

## 核對紀錄

2026-12-02 以 `gh 2.106.0` 核對：

- `pr create --help`、`pr merge --help`、`pr checks --help` 的旗標與 `--json` 欄位（`bucket` 的五個值、等待中結束碼 8）。
- `gh help environment`：`GH_HOST` 只在 repo 推不出主機時才用。
- 原始碼 [cli/cli v2.106.0](https://github.com/cli/cli/tree/v2.106.0)：`pkg/cmd/pr/merge/merge.go` 的 `deleteRemoteBranch` 在 auto-merge 時直接返回，`isImmediatelyMergeable` 認定 `CLEAN`、`HAS_HOOKS`、`UNSTABLE` 可直接合併；`pkg/cmd/pr/checks/checks.go` 在沒有 check 時回傳 `no checks reported` 錯誤。
- 2026-12-09 以 [cli/cli v2.106.1](https://github.com/cli/cli/tree/v2.106.1) 原始碼核對：`pkg/cmd/pr/merge/merge.go` 只在 `--auto` 且 `isImmediatelyMergeable` 不成立時排入 auto-merge；`--match-head-commit` 是該次呼叫的 `expectedHeadOid`（`pkg/cmd/pr/merge/http.go`）。
- 2026-12-09 讀 GitHub 文件〈[Automatically merging a pull request](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/incorporating-changes-from-a-pull-request/automatically-merging-a-pull-request)〉（auto-merge 等什麼、何時被停用）、REST〈[Get rules for a branch](https://docs.github.com/en/rest/repos/rules)〉與〈[Get a branch](https://docs.github.com/en/rest/branches/branches)〉（兩個查詢的欄位）。未對真實 PR 實測合併行為。
- 設定名稱見 GitHub 文件〈[Managing the automatic deletion of branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-the-automatic-deletion-of-branches)〉。
