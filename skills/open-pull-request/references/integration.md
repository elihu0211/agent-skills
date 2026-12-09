# Hook 與自動化整合

`scripts/hook.py` 是 shell 指令執行前（`PreToolUse`）的守衛。它把整行指令拆成逐段的簡單指令再檢查，`bash -c "…"`、`command git …`、`env X=1 git …`、`$(…)`、`git -C <路徑> …` 也看得到；heredoc 內文與引號裡的字串是資料，不當成指令，但結束字未加引號時，內文裡的 `$(…)` 與反引號會執行，照樣檢查。擋下的情形：

- 整批加入（防止帶入 `.env` 或憑證）：`git add`（含同義的 `git stage`）的 `-A`／`--all`、`--no-ignore-removal`、`-u`／`--update`，與 `.`、`./`、`..`、`:/`、`*`、`./*`、`**` 等涵蓋整棵樹的 pathspec；`git commit -a`／`-am`／`--all`。
- `git commit -n`／`--no-verify`、`git push --no-verify`（`git push -n` 是 `--dry-run`，放行）。
- 上述與下面的長選項寫成縮寫（`--no-verif`、`--mirr`）一樣擋下。
- 在受保護分支上 `git commit`（例外見下）；`git push` 的目的地是受保護分支（`git push origin HEAD:refs/heads/main`、`heads/main`、`+main`、在受保護分支上裸推或推 `HEAD`／`@`），以及 `--all`、`--mirror`、`:`（matching）與萬用字元的分支 refspec。推別的分支與 `git push --tags` 放行。
- `gh pr create` 的指令裡有未加引號的 heredoc（`<<EOF`），應改用 `<<'EOF'` 或 `--body-file`。

在受保護分支上，`git switch -c <新分支> && git commit …`（或 `checkout -b`）放行：切換失敗時 commit 不會執行。條件是兩者之間全用 `&&` 串接（`;`、換行、`||`、`|`、括號都不算），中間只夾 `add`、`rm`、`mv`、`status`、`diff`、`log`、`show`、`commit` 這些 git 子指令，兩邊字面寫 `git`（可帶相同的 `-C`，不帶環境變數或其他全域選項），分支名是字面值。同一行的 `git push` 仍以下指令時的目前分支判斷，所以推新分支要寫出分支名，不要寫 `HEAD`。

刻意放行或看不到的寫法（hook 只看指令字面，不是安全邊界）：

- 指明目錄或樣式的 pathspec（`git add src/`、`'*.md'`、`.*`）：範圍由呼叫者指定。
- 不經 `--no-verify` 關掉 git hook（`git -c core.hooksPath=…`、各 hook 工具自己的環境變數）。
- git alias、shell 別名與函式、變數展開出來的指令或參數。

受保護分支＝`origin/HEAD` 指向的預設分支，加上分支名符合 `PROTECTED_BRANCHES_RE` 的分支。

- `PROTECTED_BRANCHES_RE`：受保護分支的 Python 正規表示式（`re.search`），預設 `^(main|master|develop|staging|release(/.*|-.*)?)$`；預設分支不論是否符合都受保護。
- `.agents/open-pull-request.json` 寫 `{"direct_push": true}`（放在宿主帶入的專案根），或環境變數 `PR_ALLOW_DIRECT_PUSH=1`：repo 允許直接提交與推上受保護分支。
- `ALLOW_NO_VERIFY=1`：放行 `--no-verify`／`commit -n`。

hook 不讀 `AGENTS.md`：repo 的 `AGENTS.md` 寫了可以直接推，也要設上面其中一項才會放行。

> 所有腳本路徑皆相對於已安裝的技能目錄（專案安裝 `.agents/skills/open-pull-request/scripts/hook.py`；全域安裝改 `$HOME/.agents/skills/open-pull-request/scripts/hook.py`）。`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook。

宿主現況（2026-12-09 核對）：

- **Grok Build（原 Cursor）**：改名公告見官網 [changelog](https://cursor.com/changelog) 頁首；`cursor.com/docs/agent/hooks` 轉到 [Grok Build 的 hooks 文件](https://docs.grok.com/build/agents-window/hooks)；設定檔仍是 `.cursor/hooks.json`。
- **Gemini CLI**：免費與 Google AI Pro／Ultra 使用者自 2026-06-18 起改由 Antigravity CLI 提供服務，Gemini Code Assist Standard／Enterprise 授權與付費 API key 不受影響（[公告](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)）。[Antigravity 的 hooks](https://antigravity.google/docs/hooks/) 用另外的設定檔（如 `.agents/hooks.json`）與事件名稱，接線見本頁的 Antigravity CLI 段落。

本頁 Grok Build、Gemini CLI 用到的事件名稱、設定檔位置與專案根環境變數同日核對過；Claude Code 的部分這次沒有重新核對。

## 目錄

- Claude Code（`.claude/settings.json`）
- Grok Build（`.cursor/hooks.json`）
- Gemini CLI（`.gemini/settings.json`）
- Antigravity CLI（`.agents/hooks.json`）
- 獨立 CLI

## Claude Code（`.claude/settings.json`）

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/open-pull-request/scripts/hook.py --guard --adapter claude"
          }
        ]
      }
    ]
  }
}
```

## Grok Build（`.cursor/hooks.json`）

```json
{
  "version": 1,
  "hooks": {
    "beforeShellExecution": [
      {
        "command": "uv run --quiet --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/open-pull-request/scripts/hook.py --guard --adapter cursor"
      }
    ]
  }
}
```

## Gemini CLI（`.gemini/settings.json`）

```json
{
  "hooks": {
    "BeforeTool": [
      {
        "matcher": "run_shell_command",
        "hooks": [
          {
            "name": "open-pr-guard",
            "type": "command",
            "command": "uv run --quiet --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/open-pull-request/scripts/hook.py --guard --adapter gemini"
          }
        ]
      }
    ]
  }
}
```

## Antigravity CLI（`.agents/hooks.json`）

指令的工作目錄是 `hooks.json` 所在的 `.agents/`，路徑從那裡起算；全域設定 `~/.gemini/config/hooks.json` 改寫 `"$HOME"/.agents/skills/open-pull-request/scripts/hook.py`。最上層鍵是 hook 的名稱，多個技能可併在同一個檔案。`timeout` 以秒計、預設 30。hook 跑不起來（找不到指令、逾時、非零結束碼）時 Antigravity 一律放行。`PreToolUse` 擋下時回 `decision: deny`；放行時不輸出任何內容（回 `{}` 會被 Antigravity 當成拒絕），不會替你核准工具。格式依 [Antigravity hooks](https://antigravity.google/docs/hooks/) 與 CLI 1.5.25 內附文件，並以 `agy -p`（1.5.27）實跑核對（2026-12-09）。

```json
{
  "open-pull-request": {
    "PreToolUse": [
      {
        "matcher": "run_command",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project skills/open-pull-request/scripts/hook.py --guard --adapter antigravity",
            "timeout": 60
          }
        ]
      }
    ]
  }
}
```

## 獨立 CLI

```bash
uv run --quiet --no-project scripts/hook.py --guard --adapter plain --command "git add ."
```

`plain` 模式下被攔截時結束碼為 `1`，合規為 `0`。

