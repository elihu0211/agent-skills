# 接上指示檔守衛與連結檢查

接線交給 `dispatch-skill-hooks` 技能：裝進專案後，取得使用者同意再執行它的 `scripts/hook.py --install`，每個宿主的設定檔、事件名與輸出格式都由它處理。本技能要在哪些時機檢查，宣告在 [`../host-hook.json`](../host-hook.json)。`scripts/hook.py`（底層檢查為 `scripts/guard.py`）有兩種模式：`--guard` 在寫入、編輯檔案前把關單一檔案；`--stop` 在 agent 收尾時檢查逐技能軟連結。接上後試建一份 `.cursorrules`，確認會被擋。

## 目錄

1. [寫入前（`--guard`）](#寫入前--guard)
2. [逐技能軟連結（`--stop` 與命令列）](#逐技能軟連結--stop-與命令列)
3. [獨立 CLI 與 CI](#獨立-cli-與-ci)

## 寫入前（`--guard`）

1. **保護下游安裝副本**：目標在 `.agents/skills/<name>/` 且 `<name>` 列在專案根 `skills-lock.json` 的 `skills` 時擋下，提示回到 `source` repo 修改。
2. **一律擋下** `.cursorrules`（舊制）與 `CLAUDE.local.md`（個人覆寫放 `~/.claude/CLAUDE.md`），不論專案有沒有 `AGENTS.md`。
3. **有 `AGENTS.md` 時才擋** `CLAUDE.md`、`.claude/CLAUDE.md`：該檔所在目錄往上到專案根有 `AGENTS.md` 才算。以下情形放行：
   - 第一個非空行是匯入那份 `AGENTS.md` 的 `@路徑`（轉接檔；路徑相對於該檔，根目錄寫 `@AGENTS.md`，`.claude/CLAUDE.md` 寫 `@../AGENTS.md`）。新建時看 Write 工具要寫的內容，編輯既有檔時看磁碟上的現況。
   - `.agents/maintain-agent-context.json` 寫 `{"allow_claude_md": true}`，或環境變數 `ALLOW_CLAUDE_MD=1`。這兩者只放行 `CLAUDE.md` 與 `.claude/CLAUDE.md`，不放行 `CLAUDE.local.md`。

專案根以外的檔案（如 `~/.claude/CLAUDE.md`）一律放行。專案根在 Antigravity 取輸入的 `workspacePaths`；其他宿主取它帶入的專案根變數，沒有時是 hook 輸入的 `cwd`，再沒有時是目前目錄所在的 git repo 根。

## 逐技能軟連結（`--stop` 與命令列）

專案根有 `.agents/skills/` 時，檢查磁碟現況（[`../SKILL.md`](../SKILL.md) 規則 4）：

| 代碼 | 情形 |
|------|------|
| `missing-skill-link` | 有 `.agents/skills/<name>/SKILL.md`，卻沒有 `.claude/skills/<name>` |
| `wrong-skill-link` | `.claude/skills/<name>` 是實體副本，或不是指向 `../../.agents/skills/<name>` 的相對連結（含絕對路徑） |
| `whole-skills-dir-link` | `.claude/skills` 本身是軟連結（整體連結 `skills/`） |
| `dangling-skill-link` | `.claude/skills/` 底下的連結指向不存在的路徑（常見於移除技能後） |
| `ignored-skill-link` | 連結正確但被 git 忽略且未追蹤（如全域 ignore 的 `.claude/`），不會進版控；以 `git add -f` 加入後放行 |

**沒收拾的技能更新**（只在收尾時檢查，只提醒使用者、不要求 agent 續跑）：主工作目錄停在遠端預設分支，卻有未提交的 `skills-lock.json` 或其中列出的副本，提示跑 [`../scripts/update_skills.py`](../scripts/update_skills.py)。連結 worktree、功能分支、沒有遠端的專案不提醒；`.agents/maintain-agent-context.json` 寫 `{"skill_update_residue": false}` 可關閉。

沒有 `SKILL.md` 的目錄不算技能。專案不用 Claude Code 時，在 `.agents/maintain-agent-context.json` 寫 `{"claude_skill_links": false}` 關閉這項檢查。

**不在寫入前檢查**：寫新技能的 `SKILL.md` 時連結還不可能存在，寫入前檢查只會擋住建立技能本身。改在兩處把關：

- **收尾（`hook.py --stop`）**：每輪收尾掃一次（只看 `.agents/skills/` 與 `.claude/skills/`），漏建的連結在同一輪補上；技能在這一輪已提交也抓得到。違規時要求 agent 續跑修正；已續跑過一次仍沒過就改成提醒，不卡在宿主的續跑上限。
- **CI（`guard.py --root .`，見下方「獨立 CLI 與 CI」）**：乾淨 clone 裡只有版控內容，本機有、版控裡沒有的連結在這裡現形，是最後一道關。

技能裝在家目錄時，派發器的 `--install --user` 只接這一項，所有專案都生效；沒有 `.agents/skills/` 的專案直接放行。

## 獨立 CLI 與 CI

CI 在專案根執行（技能須裝在專案裡）：

```bash
guard=.agents/skills/maintain-agent-context/scripts/guard.py
uv run --quiet --no-project "$guard" --root .
git ls-files -z -- '*CLAUDE.md' '*CLAUDE.local.md' '*.cursorrules' ':!.agents/skills' | xargs -0 uv run --quiet --no-project "$guard" --root .
```

第一個 `guard.py` 檢查逐技能軟連結；第二個再對版控裡實際存在的指示檔逐一做寫入前的檢查。不要寫死檔名：列出的檔案不存在時，檢查的是「建立它會不會違規」，所以只有 `AGENTS.md` 的專案列了 `CLAUDE.md` 也會失敗。

寫入前想先問某個路徑能不能建，才直接列它：

```bash
uv run --quiet --no-project .agents/skills/maintain-agent-context/scripts/guard.py --json --root . CLAUDE.md
```

不論有沒有列檔案，都會檢查整個專案的逐技能軟連結。結束碼：`0` 無違規、`1` 有違規（預設文字印到 stderr）、`2` 鎖定檔或設定檔 JSON 無法解析。`--json` 印出 `{"ok", "issues": [{"code", "path", "message"}]}`。命令列檢查的是磁碟上的現況，不知道將要寫入的內容。
