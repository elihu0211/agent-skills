# GitLab

需要先 `glab auth login`。`glab api` 在 git 目錄內打該 repo 已認證的主機，在 git 目錄外才預設 gitlab.com；命令可能從 repo 外執行時帶 `--hostname <host>`，否則打錯主機回來的 404 看起來像認證失敗。用 `:id`，不要寫死專案路徑。

先確認身分：`glab auth status --hostname <host>`。只綁單一專案 bot 的 token，即使 SSH push 可用，也不能呼叫其他專案的 API（404／401）；請改用個人或群組 token 登入。

## 開啟

沒有 TTY 時 `glab mr create` 可能卡住；自動化直接用 [`scripts/pr.py`](../scripts/pr.py)：它關掉 stdin、帶 `GLAB_NO_PROMPT=1`，逾時（`--timeout`，預設 60 秒）就先查 MR 是否已建好，沒有才改走下方的 API。

```bash
uv run scripts/pr.py create --title "<type(scope): 摘要>" --body-file body.md
```

若手動呼叫 `glab mr create`：

```bash
GLAB_NO_PROMPT=1 glab mr create \
  --source-branch <分支> --target-branch <預設分支> \
  --squash-before-merge --remove-source-branch \
  --title "<type(scope): 摘要>" --description-file body.md --yes </dev/null
```

逾時就先列出 MR：MR 可能已經建好。沒有的話改用 API，不要重試指令：

```bash
glab api --hostname <host> -X POST "projects/:id/merge_requests" \
  -f source_branch=<分支> -f target_branch=<預設分支> -f squash=true \
  -f remove_source_branch=true -f "title=<標題>" -F "description=@body.md"
```

建立 MR 的 API 沒有草稿參數；要開草稿就在標題前加 `Draft:`。

## auto-merge

用 API，結果可預期。`glab mr merge` 在 pipeline 執行中預設就是設 auto-merge（`--auto-merge` 預設 true，另有 `--sha`、`--squash`、`--remove-source-branch`），但可能印出成功訊息卻只是排入佇列；要求「必須通過 pipeline」的專案在 pipeline 失敗或尚未建立時，底層 API 回 405。上游 issue [#7243](https://gitlab.com/gitlab-org/cli/-/work_items/7243) 於 2025-01 關閉，只是把 405 改成友善錯誤訊息，API 行為沒變。要用 CLI 時加 `--sha "$(git rev-parse HEAD)"`，並照下方「查驗」確認真實狀態：

```bash
glab api --hostname <host> -X PUT "projects/:id/merge_requests/<iid>/merge" \
  -f auto_merge=true -f squash=true -f should_remove_source_branch=true \
  -f sha="$(git rev-parse HEAD)"
```

一律帶 `sha`：給了就必須等於來源分支的 HEAD，不符時回 409（`SHA does not match HEAD of source branch`），所以只會合併你剛 push 的那個 commit；群組或實例開了「Require a commit SHA on the merge requests API」（GitLab 19.2 起）時，沒帶 `sha` 直接回 400。`merge_when_pipeline_succeeds` 在 GitLab 17.11 標為淘汰、改用 `auto_merge`；不接受 `auto_merge` 的舊實例改用 `pr.py auto-merge --legacy-mwps`。

合併 API 只能選要不要 squash；產生 merge commit、半線性或 fast-forward 由專案的合併方式決定，沒有逐 MR 的 rebase 合併，所以 `pr.py` 在 GitLab 上拒絕 `--strategy rebase`。

## 查驗

```bash
uv run scripts/pr.py status        # 或手動：
glab api --hostname <host> "projects/:id/merge_requests/<iid>" \
  | python3 -c 'import json,sys;d=json.load(sys.stdin);print(d["state"],bool(d.get("auto_merge") or d.get("merge_when_pipeline_succeeds")),d["detailed_merge_status"],d.get("squash_commit_sha"))'
glab api --hostname <host> "projects/:id/pipelines/<head_pipeline.id>/jobs?scope[]=failed"
```

- `merged`：完成。專案採 fast-forward 合併方式時不產生 merge commit，落地的 commit 讀 `squash_commit_sha`。
- `opened`、true、`ci_still_running` 或 `approvals_syncing`：已正確排入佇列。
- `opened`、false：沒有設定成功。原因：pipeline 失敗、討論串未解決，或較新的 push 重置了旗標。
- pipeline 失敗時，jobs API 的 `scope[]=failed` 列出失敗的 job（`pr.py status` 的 `failed_jobs`）。

## 對同一個 MR 再 push 之後

旗標會重置。專案的 CI/CD 設定沒開「Auto-cancel redundant pipelines」（或 job 標了 `interruptible: false`）時，仍在跑的舊 pipeline 不會自動取消。用新的 `sha` 重新設定 auto-merge，並用 `uv run scripts/pr.py cancel-stale`（`POST projects/:id/pipelines/<id>/cancel`）取消過期的 pipeline。使用 merged-results pipeline 時，pipeline 的 `sha` 是暫時的 merge commit，絕不要拿來和 `HEAD` 比對；保留 `head_pipeline.id` 與最新的 pipeline，只取消其他的。

## 永遠不會成功的 pipeline

job 指向不存在的 runner 時，pipeline 會一直是 `running`，排隊中的 auto-merge 會永遠等下去。先讀 job 清單確認，檢查專案設定的 `only_allow_merge_if_pipeline_succeeds` 是 false，取消該 pipeline，再不帶 `auto_merge` 直接合併。

## push 選項（API 不可用時）

```bash
git push -u origin HEAD -o merge_request.create -o merge_request.target=<預設分支> \
  -o merge_request.remove_source_branch -o merge_request.squash \
  -o merge_request.title="<標題>" -o merge_request.description="第一行%0A第二行"
```

描述不能含真正的換行；用 `%0A`。

## 核對紀錄

- 2026-12-02 以 `glab 1.133.0` 核對：`api --help`（`--hostname` 預設為目前 git 目錄已認證的主機，目錄外才是 gitlab.com）、`mr create --help` 與 `mr merge --help` 的旗標（`--description-file`、`--squash-before-merge`、`--remove-source-branch`、`--draft`、`--auto-merge` 預設 true、`--sha`）。
- 2026-12-02 讀 GitLab 文件原始檔（gitlab-org/gitlab `master` 的 `doc/`）：`api/merge_requests.md`（合併 API 的參數表、`sha` 為條件必填與 400／409 的訊息、建立 API 沒有草稿參數）、`api/jobs.md`（`GET /projects/:id/pipelines/:pipeline_id/jobs` 的 `scope`）、`ci/pipelines/settings.md`（Auto-cancel redundant pipelines 與 `interruptible`）、`user/project/merge_requests/methods/_index.md`（squash 搭配 merge commit 方式會同時產生 squash commit 與 merge commit；fast-forward 不產生 merge commit）、`user/project/merge_requests/drafts.md`（標題前綴 `Draft:`）。
- issue #7243 的狀態於 2026-11-16 讀過，之後未重查；API 欄位未在每個版本的實例上逐一重測。
