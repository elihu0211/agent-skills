# 分支清理：已知會產生假結論的陷阱

以下每一條都已在 `scripts/audit.py` 內處理掉，
列出來是為了**不要**在對話裡重新發明這些判斷，也不要在改腳本時把它們改回去。

## 目錄

- [判定「貢獻是否已進 main」](#判定貢獻是否已進-main)
- [假結論陷阱](#假結論陷阱)
- [worktree 佔用：五個訊號都要看，沒有一個單獨可靠](#worktree-佔用五個訊號都要看沒有一個單獨可靠)
- [不要用 `git push --delete` 刪遠端分支](#不要用-git-push---delete-刪遠端分支)

## 判定「貢獻是否已進 main」

0. 分支 tip 落在預設主幹的 first-parent 主線上，就直接判 SAFE：分支只是主幹過去的某個狀態。
   只問 `merge-base --is-ancestor` 不夠，`merge -s ours` 或丟掉分支內容的衝突解法也會讓 tip 成為祖先。
1. PR 狀態為 merged，且有 merge commit SHA 與 head commit SHA
2. 該 merge commit 是 `origin/main` 的祖先
3. 本機比 PR head 多出的變更（`merge-base(tip, head)..tip`，tip 是 head 或其祖先時為空），每個檔案的內容與
   mode 都要和**現在的** `origin/main` 或那次合併的結果相同（含同樣不存在）。本機沒有 head commit 時抓
   `refs/pull/<編號>/head`，抓不到就交人判斷
4. 對分支 touch 的**每個檔案**，分支自己的增刪行集合 ⊆ merge 帶進來的增刪行集合
5. 第 4 點若不成立，或該檔沒有增刪行可比（binary、只改權限、空檔），就要求該檔的內容與 mode 和現在的
   `origin/main` 或那次合併的結果相同（差異來自 rebase／merge 把別人已合併的工作帶進 diff 範圍，或疊在先合併的分支上）

第 4 點只要求包含、不要求相等：main 基準較舊時後者合理地更大。判定用的任何 git 指令失敗都判 `NEEDS_HUMAN`。

**從未推上遠端的分支只認第 0 點。** 直接推上主幹的工作流（分支 rebase 後 `git push origin HEAD:main`）不推分支本身，
分支沒有 upstream，永遠等不到「upstream gone」，session 中斷就留下分支與 worktree。這類分支沒有 PR 可查，
所以只在 tip 已落在 first-parent 主線上時列為候選，其餘視為還沒合併的本機工作、不列入；不改用 patch-id 或
`git cherry` 去認「內容其實已進主幹」，理由見下方假結論陷阱。遠端只要還有同名分支（推過但沒加 `-u`），就不算
從未推上。剛建立、還沒提交的分支 tip 也在主線上，刪了不損失內容；它若有 worktree，由下方的佔用訊號擋下。

GitHub squash 合併的 `mergeCommit` 是單親 squash commit，merge commit 合併則是雙親 merge commit；兩者的 `SHA^1`
都是「合併前的 main」，所以 `diff(SHA^1, SHA)` 都成立。

## 假結論陷阱

**patch-id 比對對 squash 工作流是系統性假警報。** 舊版技能用 `git diff MB..branch | git patch-id`
對比 squash 的 patch-id。patch-id 連 context 行一起雜湊，分支基準與 squash 基準不同（別的 PR 先
進 main）就必然不同。實測一批全 merged 的分支裡有兩支報 WARN，逐一追查後都是假警報。

**增刪行子集合認不出「合併後又改過」。** 合併後只在本機拿掉幾行已合併的內容，剩下的增刪行仍是子集合；
binary、只改權限、空檔根本沒有增刪行。舊版把這些都判 `SAFE` 刪掉（2026-12-09 在合成 repo 重現），所以先拿
PR head 分出「合併後的本機變更」，那部分只認整個項目相同。

**空輸出不等於沒有差異。** 分支名同時是目錄名時 `git diff <base> <名稱>` 以 128 結束，舊版沒查結束碼，空清單
判成 `SAFE`；同名 tag 則讓指令比到 tag，名為 `origin/main` 的 tag 還會蓋過遠端追蹤分支。判定一律傳 commit SHA
與完整 ref（`refs/remotes/…`），git 失敗就交人判斷。

**rename 會讓「刪除舊路徑」逃出檢查範圍。** `git diff --name-only` 對 rename 只吐新路徑，舊路徑
不在後續 pathspec 內，於是「rename 只落地一半（新檔加了、舊檔沒刪）」完全看不見。一律加
`--no-renames`，讓 rename 拆成 delete + add。

**`comm` 依地區設定比對，排序卻常是 `LC_ALL=C`。** `LC_ALL=C sort` 排出的檔案交給在 `en_US.UTF-8`
下執行的 `comm -23`，兩邊順序不一致（C 把 `+B` 排在 `+a` 前面，en_US 相反），`comm` 會把兩份都有的行
報成只在一邊。舊版 bash 引擎因此把已落地的分支判成 NEEDS_HUMAN（2026-12-02 在 macOS 上重現；GNU
coreutils 手冊〈comm invocation〉也要求輸入依 `LC_COLLATE` 排序，同日核對）。現在用多重集合相減，與地區設定無關。

**zsh 的 `echo` 會展開跳脫序列。** `echo "$JSON" | python3` 把 GitHub 回傳的 `\n` 轉成真
換行、破壞 JSON，`json.load` 失敗被 except 吞掉，整批分支回報「查無 PR」——一個形狀合理的假
結論。JSON 一律寫檔再解析，或用 `printf '%s'`。

**`diff` 可能被別名成 delta。** `diff -q` 直接報 unknown argument，`if` 判斷落到錯的分支。腳本用
Python 直接呼叫 git，不經互動 shell 的別名；呼叫 `git diff` 時也加 `--no-color --no-ext-diff
--no-textconv`，使用者的 git 設定改不了輸出格式。

**互動 shell 的 `find`、`ls`、`diff` 可能根本是別的程式。** 別名或 shell function 會把它們換成
`bfs`、`eza`、`delta`，旗標與時間格式都不同：`find -newermt "-24 hours"` 報錯，配上 `2>/dev/null`
就成了「查無檔案」；`ls -lt` 的 `-t` 被當成 `--time <FIELD>` 整條失敗。曾據此誤判「該 worktree
24 小時內沒有檔案被寫過」，實際上 13 小時前才寫過。**這類陷阱專坑在對話裡即興下指令的人，不坑
腳本**，這也是判定該留在腳本裡的理由。診斷時不要把輸出接進 `2>/dev/null`／`| tail`，那會把失敗
細節切掉再誤歸給被查的對象。

**列 PR 清單不能當刪除依據。** `gh pr list --limit` 有上限，
打滿時漏掉更早的項目。改用 `--head` 直查單一分支。

**平台 CLI 失敗不等於查無 PR。** gh 沒登入時回錯誤並以非 0 結束；舊版把它吞成空清單，判定寫成
「查無 PR」。現在記為「查 PR 失敗」並附上錯誤訊息的第一行。

**`awk '{print $1}' | sed 's/^\*//'` 會讓分支名整個消失。** `*`／`+` 與分支名是各自獨立的欄位，
名稱在 `$2`；對 `$1` 做 sed 去前綴無效。腳本用 `git for-each-ref`，不解析 `git branch` 的輸出。

**zsh 不對未加引號的變數做 word-splitting。** `git diff ... -- $FILES` 會把整段多行字串當成單一
pathspec，diff 靜默回空。用 `-z` / `xargs -0`。

**macOS 的 grep 沒有 `-P`。** 欄位比對用 awk。

## worktree 佔用：五個訊號都要看，沒有一個單獨可靠

| 訊號 | 抓得到 | 抓不到 |
|------|--------|--------|
| `git status --porcelain --untracked-files=normal` | 寫過但未提交（含未追蹤） | 只讀著沒改的 session |
| `lsof +D` | 此刻 cwd 落在該樹的行程 | 單次快照。實測命中 0，五分鐘後同一棵是 8 |
| agent 租約 | 接了 hook 的 session（每次 shell 指令前更新心跳） | 沒接 hook 的 agent、沒給 session 識別的宿主；超過 `LEASE_TTL_SECS` 沒心跳就不算 |
| `wt` 的 🤖 標記 | agent 執行中 | Ctrl+C 中斷或 session 被砍後殘留 |
| worktree 私有 `logs/HEAD` mtime | 最近做過 git 操作 | 純輪詢／編輯中但沒下 git 指令的 session |

另外兩種情形一律擋：路徑已不存在，或目前 shell 就在那棵樹裡。

**行程層級的事實未必能證明佔用**：許多 agent session 的 cwd 是容器目錄，靠
`git -C <path>` 操作 worktree，`lsof` 看不到它。所以 `ACTIVE_WINDOW_SECS` 這個啟發式消不掉，真正的
根治是每個 session 主動聲明佔用：hook 依宿主給的 session 識別寫租約（見 [integration.md](integration.md)）。
舊版記的是 hook 父行程的 PID；宿主以 `sh -c "uv run …"` 起 hook，那個 PID 是 uv，hook 一結束就消失，
租約從來沒有擋下任何東西。

**`status.showUntrackedFiles=no` 會讓未追蹤檔隱形，`git worktree remove` 也照刪。** 佔用判定用旗標蓋過它；
`plan.sh` 用 `GIT_CONFIG_*` 環境變數蓋過，`wt remove` 再呼叫的 git 才吃得到。`git status` 本身失敗時當成佔用。

**不要為了「一次過」統一加 `--force`。** `git worktree remove` 在有未提交變更時會拒絕，那是最後
一道防線。`plan.sh` 刻意不加。

**髒檔數突然暴增，可能是另一個 session 正在刪這棵樹，不是有人在寫入。** 曾有一棵樹在稽核當下 0
髒檔、無 lsof、reflog 停在 13 小時前，一分鐘後 `plan.sh` 卻報「有 1520 個未提交變更」，再一分鐘後
整個目錄消失——那些是 `git status` 看到大量檔案被移除而記下的刪除，是清理的中間態，不是有人在編輯。擋下來的方向仍然正確（第二道防線本來就該保守），但讀報告時別據此推翻先前的殘留
判定、也別去追查「誰在寫」：先看目錄還在不在。並行 session 會同時清同一批，這是常態不是異常。

**🤖 標記過了 `STALE_MARKER_SECS`（預設 6 小時）就不再擋。** 標記在 session 正常結束時才清，被砍掉的
session 會留下它；永遠擋住的話，那棵樹會被早就死掉的 session 永久佔住。未過門檻的 🤖 仍擋（fail-safe）。
過期的標記不擋也不印理由，判定往下看 reflog；報表的「標記」欄仍顯示 🤖，確定沒有 session 時用
`wt config state marker clear --branch <分支>` 清掉。

**目錄被直接 `rm -rf` 掉的殘留註冊用 `git worktree prune --expire` 收。** 這種項目會被判「路徑已
不存在」而跳過，不另外處理就是另一個永久洩漏。`--expire` 讓正在被 `worktree move` 搬動的樹不會
被誤收。

**禁止刪掉目前視窗還開著的 worktree。** 對開著的 `*-wt` 做 remove 會留下空殼，Grok Build（原 Cursor）的
`move_agent_to_root` 會先對舊目錄 `git checkout --detach`，空殼必失敗。

**稽核之後 worktree 可能又長出 commit。** `plan.sh` 移除 worktree 前比對它的 HEAD 與稽核時相同，
否則跳過；分支本身另由 tip 比對守住。

## 不要用 `git push --delete` 刪遠端分支

本技能不刪遠端分支，候選本來就是遠端分支已不存在的本機分支。`git push --delete`、`git push <遠端> :<分支>`
會跑本機的 pre-push hook，那支 hook 檢查的是目前的工作樹，與要刪的 ref 無關，可能把整套測試拖下水，
甚至被無關的失敗擋下。遠端分支在平台上刪（PR 合併時刪除來源分支，或平台的 API）。
