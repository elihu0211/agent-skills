# GitHub 的行為細節

`scripts/pr.py` 已照這裡的規則處理；要直接下 `gh`、或解讀 `pr.py` 的結果時讀這份。

## 目錄

- [合併規定從哪裡查](#合併規定從哪裡查)
- [auto-merge 等什麼](#auto-merge-等什麼)
- [合併後的分支](#合併後的分支)
- [查驗](#查驗)
- [要能辨識的失敗](#要能辨識的失敗)
- [來源與核對日期](#來源與核對日期)

## 合併規定從哪裡查

`pr.py inspect` 合併下列查詢；`-`（JSON 的 `null`）代表查不到，不是沒有規定：

| 欄位 | 來源 |
|------|------|
| `default_branch`、`delete_branch_on_merge` | `gh repo view --json defaultBranchRef,deleteBranchOnMerge` |
| `merge_methods` | `gh repo view` 的 `squashMergeAllowed` 等三個欄位，再扣掉 ruleset 的 `allowed_merge_methods` 與 `required_linear_history` 不允許的 |
| `required_checks` | ruleset（`gh api repos/{owner}/{repo}/rules/branches/<分支>`）加上傳統分支保護（`gh api repos/{owner}/{repo}/branches/<分支>` 的 `.protection.required_status_checks`），兩邊要分開查 |
| `merge_queue` | 同一份 ruleset 有沒有 `merge_queue` 規則 |
| `auto_merge_allowed` | `gh api repos/{owner}/{repo}` 的 `allow_auto_merge`；權限不足時 API 不回這個欄位 |

## auto-merge 等什麼

```bash
gh pr merge <編號> --auto --squash --match-head-commit "$(git rev-parse HEAD)"
```

- **只等必要條件**：必要的 review 與 status check。PR 當下就能合併（`mergeStateStatus` 為 `CLEAN`、`HAS_HOOKS` 或 `UNSTABLE`）時，`--auto` 直接合併而不是排隊；`UNSTABLE` 是「有非必要的 check 沒過或還在跑」，擋不住合併。所以沒有必要 check 的分支不下 `--auto`。
- **`--match-head-commit` 只比對下指令的當下**，不鎖住之後的 PR：排入佇列後，有寫入權限的人再推的 commit 會一起合併。沒有寫入權限的人推 commit、或有人切換 base 分支時，GitHub 才停用 auto-merge。還有不想自動合併的 commit 要推，先 `gh pr merge <編號> --disable-auto`。
- **merge queue**：分支要求 merge queue 時不指定合併方式，由佇列的設定決定；check 都過了就進佇列，還沒過則先啟用 auto-merge。

## 合併後的分支

- 遠端分支交給 repo 的「Automatically delete head branches」（Settings → General → Pull Requests）刪；`delete_branch_on_merge` 是目前的設定。
- 不加 `--delete-branch`：排入 auto-merge 時 gh 不執行它；立刻合併時它除了遠端分支，還會刪本機分支，並可能移除簽出該分支的另一棵 worktree、或把主工作目錄切回 base 分支。

## 查驗

```bash
gh pr view <編號> --json state,autoMergeRequest,mergeStateStatus
gh pr checks <編號> --json name,state,bucket,link
```

- `autoMergeRequest` 是 `null`：auto-merge 沒有在等。可能已經直接合併（`state` 是 `MERGED`）、已進 merge queue，或 repo 沒開放 auto-merge。
- `bucket` 有 `pass`、`fail`、`pending`、`skipping`、`cancel`；`pr.py status` 的 `pipeline_status` 依序取 `fail`、`pending`、`cancel`，都沒有才是 `pass`。
- 剛 push 完還沒有任何 check 時，gh 以錯誤結束並印出 `no checks reported`；`pr.py` 回報 `none`，隔幾秒再查一次。

## 要能辨識的失敗

- 每個 job 都因帳務或額度上限無法啟動：帳號層級的問題，與變更無關。說明後停止，不反覆重試。

## 來源與核對日期

2026-12-22 以 gh 2.108.0 核對。未對真實 PR 實測合併。

- 旗標與 `--json` 欄位：`gh pr create`、`gh pr merge`、`gh pr checks`、`gh repo view` 的 `--help`。
- 直接合併的條件、`--delete-branch` 對本機分支與 worktree 的動作、沒有 check 時的錯誤：原始碼 [cli/cli v2.108.0](https://github.com/cli/cli/tree/v2.108.0) 的 `pkg/cmd/pr/merge/merge.go` 與 `pkg/cmd/pr/checks/checks.go`。
- auto-merge 等什麼、何時停用：〈[Automatically merging a pull request](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/incorporating-changes-from-a-pull-request/automatically-merging-a-pull-request)〉；merge queue：〈[Merging a pull request with a merge queue](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/merging-a-pull-request-with-a-merge-queue)〉。
- 查詢的欄位：REST〈[Rules](https://docs.github.com/en/rest/repos/rules)〉、〈[Branches](https://docs.github.com/en/rest/branches/branches)〉、〈[Repositories](https://docs.github.com/en/rest/repos/repos)〉。
