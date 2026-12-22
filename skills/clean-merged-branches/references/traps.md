# 分支清理：判定規則與理由

改 `scripts/` 前先讀；每條規則都有對應的測試（`tests/`）。這些判斷不要在對話裡用即興指令重做。git 的行為以 2.56.1 於 2026-12-22 實測。

## 目錄

- [貢獻是否已進預設分支](#貢獻是否已進預設分支)
- [為什麼不用較簡單的判法](#為什麼不用較簡單的判法)
- [worktree 佔用](#worktree-佔用)
- [計畫執行時](#計畫執行時)
- [不碰遠端分支](#不碰遠端分支)

## 貢獻是否已進預設分支

`SAFE` 只有兩條路，其餘（含任何 git 指令或查詢失敗）都是 `NEEDS_HUMAN`：

1. **tip 落在預設分支的 first-parent 主線上**：分支只是主幹過去的某個狀態，不必查 PR。
2. **PR 已合併，且逐檔比對通過**，依序要求：
   1. PR 回報 merge commit 與 head commit，且 merge commit 在預設分支歷史內。
   2. 本機比 PR head 多出的變更，每個檔案的內容與 mode 都和**現在的**預設分支或那次合併的結果相同（含同樣不存在）。本機沒有 head commit 時抓 `refs/pull/<編號>/head`，抓不到就交給人；GitHub 文件沒有保證這個 ref 會永久保留。
   3. 分支改過的每個檔案，增刪行 ⊆ 合併帶進來的增刪行（`merge^1..merge`；squash commit 與雙親 merge commit 的 `^1` 都是合併前的主幹），少了檔尾換行的行視為不同的行；分支改過 mode（含刪檔、改型別）時，合併結果的 mode 也要相同，檔案在不在也要一致。不成立、或沒有增刪行可比（binary、只改權限、空檔）時，改要求該檔的內容與 mode 和現在的預設分支或合併結果相同。

本機落後 PR head（PR 上後來有機器人或別人的 commit，本機沒拉）時，第 3 步不比檔尾換行與 mode：機器人補一個換行就會不同。增刪行照樣要在：後來的 commit 改寫、或解衝突時弄丟的本機內容，仍交給人看。

增刪行不比位置：同一行落在檔案的別處仍算進去了。要合併結果和 PR 內容不同才會發生，正常的 squash 碰不到。

比對用的 git 呼叫都經 `git_exact`：輸出逐位元組讀，不讓 Python 把 CR 轉成 LF；並關掉 `core.precomposeunicode`，否則 macOS 會把 NFD 檔名（多半是在 Linux 上提交的）改寫成 NFC，兩邊都「查無此檔」就成了相同。

第 3 步只要求包含：合併時的主幹比分支基準新，帶進來的合理地更多。改要求「整檔相同」的情形來自分支同步過主幹（diff 範圍含別人的工作），或疊在先合併的分支上。

**從未推上遠端的分支只認第 1 條。** 直接推上主幹的工作流（`git push origin HEAD:main`）不推分支本身，分支永遠等不到 upstream 消失。這類分支沒有 PR 可查，tip 不在主線上的一律視為還沒合併的本機工作、不列入候選。遠端還有同名分支（推過但沒加 `-u`）時不算從未推上。

**預設分支向遠端問**（`git ls-remote --symref`），不猜名稱。本機的 `refs/remotes/origin/HEAD` 只在它不存在時由 fetch 補上，遠端改了預設分支不會更新（`fetch.followRemoteHEAD` 預設 `create`）。

## 為什麼不用較簡單的判法

| 判法 | 錯在哪裡 |
|------|----------|
| `git branch -d`、`git branch --merged` | squash 合併的分支 tip 不在主幹歷史裡，一律回報未合併 |
| `git merge-base --is-ancestor` | `merge -s ours`、丟掉分支內容的衝突解法也會讓 tip 成為祖先，內容卻沒進去 |
| `git patch-id`、`git cherry` | 連 context 行一起雜湊；分支基準與 squash 基準不同就不同，對 squash 工作流是系統性假警報 |
| `git branch --delete-merged` | 只處理 upstream 還存在、且 tip 可由它到達的分支；遠端已刪與 squash 合併的都不在範圍 |
| 只比增刪行的子集合 | 合併後在本機拿掉幾行已合併的內容，剩下的仍是子集合；binary、改權限、空檔沒有增刪行；內容和權限一起改時，只看得到內容 |
| `gh pr list` 列出已合併的再找 | 有筆數上限，打滿時漏掉更早的項目；所以用 `--head` 逐支直查 |
| 把 gh 失敗當成「查無 PR」 | 沒登入、斷網都會變成形狀合理的假結論；失敗另記原因 |

比對用的 git 指令還要避開：

- **名稱歧義**：分支可能與目錄或 tag 同名，名為 `origin/main` 的 tag 會蓋過遠端追蹤分支。一律傳 commit SHA 或完整 ref。
- **空輸出不等於沒有差異**：指令失敗時輸出也是空的，結束碼非 0 就交給人。
- **rename 偵測**：`--name-only` 只列新路徑，「新檔加了、舊檔沒刪」就看不見；加 `--no-renames`。
- **使用者的 diff 設定**：加 `--no-ext-diff --no-textconv --no-color`；腳本直接執行 git、不經 shell，別名與 `echo` 的跳脫展開都影響不到。

## worktree 佔用

五個訊號都要看，沒有一個單獨可靠：

| 訊號 | 抓得到 | 抓不到 |
|------|--------|--------|
| `git status`（含未追蹤） | 寫過但未提交 | 只讀著沒改的 session |
| `lsof +D` | 此刻 cwd 或開啟的檔案在樹裡的行程 | 單次快照；以 `git -C <路徑>` 操作、cwd 在別處的 agent |
| agent 租約 | 接了 hook 的 session（每次 shell 指令前更新心跳） | 沒接 hook、沒給 session 識別的宿主；超過 `LEASE_TTL_SECS` 沒心跳就不算 |
| `wt` 的 🤖 標記 | agent 執行中 | session 被砍後會殘留，所以超過 `STALE_MARKER_SECS` 就不再擋 |
| worktree 自己的 `logs/HEAD` 時間 | 最近做過 git 操作 | 編輯中但沒下 git 指令的 session |

另外，路徑不存在、目前 shell 就在樹裡、`git status` 本身失敗，一律當成佔用。

- **未追蹤檔要強制顯示**：使用者設了 `status.showUntrackedFiles=no` 時，`git status` 看不到未追蹤檔，`git worktree remove` 也照刪。判定用旗標蓋過；`plan.sh` 用 `GIT_CONFIG_*` 環境變數蓋過，`wt` 再呼叫的 git 才吃得到。
- **被忽略的檔案 git 不會擋**：`git worktree remove` 不加 `--force` 也會刪掉 `.env` 這類忽略檔。它們不算佔用（多半是可重建的產物），但報表與 `plan.sh` 會逐棵列出，執行前要看過。
- **髒檔數突然暴增**可能是另一個 session 正在刪這棵樹，不是有人在寫：先看目錄還在不在。
- 確定沒有 session、只剩標記時，用 `wt config state marker clear --branch <分支>` 清掉。

## 計畫執行時

`plan.sh` 是稽核當下的快照，每一步執行前重查：

- **只有明確回報「沒有佔用」才動手**：`audit.py --busy` 用專屬的結束碼表示沒有佔用。判定程式崩潰、找不到直譯器、設定值寫錯都當成佔用；不能用結束碼 1 代表放行，Python 例外的結束碼就是 1。
- **HEAD 與 tip 都要和稽核時相同**，否則跳過。
- **不加 `--force`**：判定之後才出現的未提交變更，靠 `git worktree remove` 自己拒絕，這是最後一道防線。
- **目錄被直接刪掉的殘留註冊**用 `git worktree prune --expire` 收；`--expire` 讓正在 `worktree move` 的樹不被誤收。
- 產生的 bash 要在 macOS 內建的 3.2 上安全：變數寫成 `${RC}`，緊接在後的全形標點才不會被併進變數名。

## 不碰遠端分支

候選本來就是遠端分支已不存在的本機分支。`git push --delete` 會跑本機的 pre-push hook，它檢查的是目前的工作樹，與要刪的 ref 無關。遠端分支在平台上刪（合併時刪除來源分支、repo 設定的自動刪除，或平台 API）。
