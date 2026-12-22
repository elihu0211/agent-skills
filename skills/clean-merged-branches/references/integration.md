# 接上租約與強刪守衛

接線交給 `dispatch-skill-hooks` 技能：裝進專案後，取得使用者同意再執行它的 `scripts/hook.py --install`，每個宿主的設定檔、事件名與輸出格式都由它處理。本技能要在哪些時機檢查，宣告在 [`../host-hook.json`](../host-hook.json)。

`scripts/hook.py` 的三種模式擇一（必填）：

1. **`--session-start`**：在 `<git-common-dir>/agent-leases/` 寫一份租約，記下這個 session 正在用目前的 worktree，並清掉過期的租約。
2. **`--guard`**（shell 指令執行前）：更新這個 session 在目前 worktree 的租約時間（心跳；還沒有租約就寫一份），並擋下未經 `audit.py`／`plan.sh` 的高風險指令：
   - 強刪分支：`git branch -D`、`--delete --force`、`git update-ref -d refs/heads/…`、`wt remove -D`
   - 強制移除 worktree：`git worktree remove --force`、`wt remove --force`
   - 以 push 刪遠端分支：`git push --delete`、`git push <遠端> :<分支>`、`--prune`、`--mirror`

   指令先拆成逐段的簡單指令再檢查，`bash -c "…"`、`command git …`、`env X=1 git …`、`$(…)`、`git -C <路徑> …` 也看得到；`bash plan.sh` 不受影響。
3. **`--session-end`**：刪掉這個 session 在本 repo 的所有租約，並清掉過期的。

## 租約什麼時候失效

`audit.py` 把未過期的租約當成佔用：租約檔的修改時間距今不超過 `LEASE_TTL_SECS`（預設 21600 秒）。沒跑到 `--session-end` 時（session 被砍掉，或宿主沒有工作階段結束事件，如 Antigravity CLI），租約在最後一次心跳後 `LEASE_TTL_SECS` 秒失效。

session 識別取宿主輸入的 `session_id`；Grok Build 桌面版取 `conversation_id`、Antigravity CLI 取 `conversationId`，因為只有這兩個欄位每個事件都帶。宿主沒給識別時不寫租約，守衛照常運作。

## 命令列

```bash
uv run --quiet --no-project scripts/hook.py --guard --adapter plain --command "git branch -D feat/x"
```

擋下時結束碼 `1`、理由在 stderr，合規則為 `0`。不經宿主時沒有 session 識別，只做守衛、不寫租約。
