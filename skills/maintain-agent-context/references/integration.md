# Hook 與自動化整合

`scripts/hook.py`（底層檢查為 `scripts/guard.py`）有兩種模式：`--guard` 在寫入、編輯檔案的工具執行前（`PreToolUse`）把關單一檔案；`--stop` 在 agent 收尾時（`Stop`）檢查逐技能軟連結。

## 目錄

1. [寫入前（`--guard`）](#寫入前--guard)
2. [逐技能軟連結（`--stop` 與命令列）](#逐技能軟連結--stop-與命令列)
3. [Claude Code](#claude-codeclaudesettingsjson)
4. [Grok Build（原 Cursor）](#grok-buildcursorhooksjson)
5. [Gemini CLI](#gemini-cligeminisettingsjson)
6. [Antigravity CLI](#antigravity-cliagentshooksjson)
7. [獨立 CLI 與 CI](#獨立-cli-與-ci)

## 寫入前（`--guard`）

1. **保護下游安裝副本**：目標在 `.agents/skills/<name>/` 且 `<name>` 列在專案根 `skills-lock.json` 的 `skills` 時擋下，提示回到 `source` repo 修改。
2. **一律擋下** `.cursorrules`（舊制）與 `CLAUDE.local.md`（個人覆寫放 `~/.claude/CLAUDE.md`），不論專案有沒有 `AGENTS.md`。
3. **有 `AGENTS.md` 時才擋** `CLAUDE.md`、`.claude/CLAUDE.md`：該檔所在目錄往上到專案根有 `AGENTS.md` 才算。以下情形放行：
   - 第一個非空行是匯入那份 `AGENTS.md` 的 `@路徑`（轉接檔；路徑相對於該檔，根目錄寫 `@AGENTS.md`，`.claude/CLAUDE.md` 寫 `@../AGENTS.md`）。新建時看 Write 工具要寫的內容，編輯既有檔時看磁碟上的現況。
   - `.agents/maintain-agent-context.json` 寫 `{"allow_claude_md": true}`，或環境變數 `ALLOW_CLAUDE_MD=1`。這兩者只放行 `CLAUDE.md` 與 `.claude/CLAUDE.md`，不放行 `CLAUDE.local.md`。

專案根以外的檔案（如 `~/.claude/CLAUDE.md`）一律放行。專案根在 Antigravity 取輸入的 `workspacePaths`；其他宿主是帶入的 `$CLAUDE_PROJECT_DIR` 等變數，沒有時是 hook 輸入的 `cwd`，再沒有時是目前目錄所在的 git repo 根。

## 逐技能軟連結（`--stop` 與命令列）

專案根有 `.agents/skills/` 時，檢查磁碟現況（[`../SKILL.md`](../SKILL.md) 規則 4）：

| 代碼 | 情形 |
|------|------|
| `missing-skill-link` | 有 `.agents/skills/<name>/SKILL.md`，卻沒有 `.claude/skills/<name>` |
| `wrong-skill-link` | `.claude/skills/<name>` 是實體副本，或不是指向 `../../.agents/skills/<name>` 的相對連結（含絕對路徑） |
| `whole-skills-dir-link` | `.claude/skills` 本身是軟連結（整體連結 `skills/`） |
| `dangling-skill-link` | `.claude/skills/` 底下的連結指向不存在的路徑（常見於移除技能後） |
| `ignored-skill-link` | 連結正確但被 git 忽略且未追蹤（如全域 ignore 的 `.claude/`），不會進版控；以 `git add -f` 加入後放行 |

**沒收拾的技能更新**（只給 `Stop`，只提醒使用者、不要求 agent 續跑）：主工作目錄停在遠端預設分支，卻有未提交的 `skills-lock.json` 或其中列出的副本，提示跑 [`../scripts/update_skills.py`](../scripts/update_skills.py)。連結 worktree、功能分支、沒有遠端的專案不提醒；`.agents/maintain-agent-context.json` 寫 `{"skill_update_residue": false}` 可關閉。

沒有 `SKILL.md` 的目錄不算技能。專案不用 Claude Code 時，在 `.agents/maintain-agent-context.json` 寫 `{"claude_skill_links": false}` 關閉這項檢查。

**不接在 `PreToolUse`**：寫新技能的 `SKILL.md` 時連結還不可能存在，寫入前檢查只會擋住建立技能本身。改在兩處把關：

- **`Stop`（`hook.py --stop`）**：每輪收尾掃一次（只看 `.agents/skills/` 與 `.claude/skills/`），漏建的連結在同一輪補上；技能在這一輪已提交也抓得到。違規時要求 agent 續跑修正；已續跑過一次仍沒過就改成提醒，不卡在宿主的續跑上限。
- **CI（`guard.py --root .`，見下方「獨立 CLI 與 CI」）**：乾淨 clone 裡只有版控內容，本機有、版控裡沒有的連結在這裡現形，是最後一道關。

全域安裝時也可以只在 `~/.claude/settings.json` 接一次 `Stop`（指令路徑改 `$HOME/.agents/skills/…`），所有專案都生效；沒有 `.agents/skills/` 的專案直接放行。

> 所有腳本路徑皆相對於已安裝的技能目錄（如專案安裝 `.agents/skills/maintain-agent-context/scripts/hook.py`；全域安裝改 `$HOME/.agents/skills/maintain-agent-context/scripts/hook.py`）。`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook。

## Claude Code（`.claude/settings.json`）

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Write|Edit|MultiEdit",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --guard --adapter claude"
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --stop --adapter claude"
          }
        ]
      }
    ]
  }
}
```

核對（2026-12-09）：設定格式、`$CLAUDE_PROJECT_DIR`、`~/.claude/settings.json` 套用本機所有專案見 [Hooks](https://code.claude.com/docs/en/hooks) 與 [Settings](https://code.claude.com/docs/en/settings)；寫檔工具 `Write`、`Edit` 見 [Tools reference](https://code.claude.com/docs/en/tools-reference)，該頁未列 `MultiEdit`（matcher 多列它不影響另兩個）。`Stop` 的輸入欄位與續跑上限只讀到摘要。

## Grok Build（`.cursor/hooks.json`）

```json
{
  "version": 1,
  "hooks": {
    "preToolUse": [
      {
        "matcher": "Write",
        "command": "uv run --quiet --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --guard --adapter cursor"
      }
    ],
    "stop": [
      {
        "command": "uv run --quiet --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --stop --adapter cursor"
      }
    ]
  }
}
```

`hooks.json` 用 `version: 1`，`preToolUse` 的 matcher 可用 `Write`，輸出以 `permission: "allow"|"deny"` 決定放行；`beforeShellExecution` 的輸入是最上層的 `command`、`cwd`、`sandbox`，沒有檔案路徑，接在那裡永遠不會擋；`$CURSOR_PROJECT_DIR` 是專案根；`afterFileEdit` 的 `file_path` 在最上層（[Grok Build hooks](https://docs.grok.com/build/agents-window/hooks)，2026-12-09 核對；`cursor.com/docs/agent/hooks` 轉到這一頁）。未核對到：`preToolUse` 寫檔時的 `tool_input.file_path`、`beforeReadFile` 的欄位。守衛取檔案路徑的欄位是這兩者與最上層的 `file_path`；`path`、`TargetFile`、`file` 這些別名不讀，對不上就沒有路徑，守衛放行。接上後先試建一份 `.cursorrules` 確認會被擋。

**`Stop` 的更新殘留提醒要接在每個用到的宿主上**：它只在該宿主的 agent 收尾時才跑。只接了 Claude Code，在 Grok Build 的 session 裡手動 `npx skills update` 留下的未提交變更就不會被提醒。使用者層級要涵蓋全部專案時，在 `~/.cursor/hooks.json` 加 `stop`，指令改用 `"$HOME"/.agents/skills/maintain-agent-context/scripts/hook.py --stop --adapter cursor`（全域安裝的路徑；`~/.claude/settings.json` 同理）。

## Gemini CLI（`.gemini/settings.json`）

```json
{
  "hooks": {
    "BeforeTool": [
      {
        "matcher": "write_file|edit_file|replace",
        "hooks": [
          {
            "name": "agent-context-guard",
            "type": "command",
            "command": "uv run --quiet --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --guard --adapter gemini"
          }
        ]
      }
    ],
    "AfterAgent": [
      {
        "hooks": [
          {
            "name": "agent-context-skill-links",
            "type": "command",
            "command": "uv run --quiet --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/maintain-agent-context/scripts/hook.py --stop --adapter gemini"
          }
        ]
      }
    ]
  }
}
```

核對（2026-12-09）：設定格式與 `$GEMINI_PROJECT_DIR` 見 [Hooks](https://geminicli.com/docs/hooks/)；`BeforeTool` 的 `deny` 擋下工具、`AfterAgent` 的 `deny` 要求重答見 [Hooks reference](https://geminicli.com/docs/hooks/reference/)；寫檔工具 `write_file`、`replace` 見 [File system tools](https://geminicli.com/docs/tools/file-system/)，該頁未列 `edit_file`（matcher 多列它不影響另兩個）。

**Gemini CLI**：免費與 Google AI Pro／Ultra 使用者自 2026-06-18 起改由 Antigravity CLI 提供服務，Gemini Code Assist Standard／Enterprise 授權與付費 API key 不受影響（[公告](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)）。[Antigravity 的 hooks](https://antigravity.google/docs/hooks/) 用另外的設定檔（如 `.agents/hooks.json`）與事件名稱，接線見本頁的 Antigravity CLI 段落。

## Antigravity CLI（`.agents/hooks.json`）

指令的工作目錄是 `hooks.json` 所在的 `.agents/`，路徑從那裡起算；全域設定 `~/.gemini/config/hooks.json` 改寫 `"$HOME"/.agents/skills/maintain-agent-context/scripts/hook.py`。最上層鍵是 hook 的名稱，多個技能可併在同一個檔案。`timeout` 以秒計、預設 30。hook 跑不起來（找不到指令、逾時、非零結束碼）時 Antigravity 一律放行。`PreToolUse` 擋下時回 `decision: deny`；放行時不輸出任何內容（回 `{}` 會被 Antigravity 當成拒絕），不會替你核准工具。`Stop` 沒過時以 `decision: continue` 要 agent 續跑；已續跑過一次、使用者取消、出錯或超過上限時不阻擋。一個 hook 要求續跑後，排在它後面的 `Stop` hook 這次不執行；續跑後各檢查只寫到 stderr、不再阻擋。格式依 [Antigravity hooks](https://antigravity.google/docs/hooks/) 與 CLI 1.5.25 內附文件，並以 `agy -p`（1.5.27）實跑核對（2026-12-09）。

```json
{
  "maintain-agent-context": {
    "PreToolUse": [
      {
        "matcher": "write_file|edit_file",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project skills/maintain-agent-context/scripts/hook.py --guard --adapter antigravity",
            "timeout": 60
          }
        ]
      }
    ],
    "Stop": [
      {
        "type": "command",
        "command": "uv run --quiet --no-project skills/maintain-agent-context/scripts/hook.py --stop --adapter antigravity",
        "timeout": 60
      }
    ]
  }
}
```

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

