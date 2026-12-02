# Hook 與自動化整合（open-pull-request）

`scripts/hook.py` 是 shell 指令執行前（`PreToolUse`）的守衛。它把整行指令拆成逐段的簡單指令再檢查，`bash -c "…"`、`command git …`、`env X=1 git …`、`$(…)`、`git -C <路徑> …` 也看得到；heredoc 內文與引號裡的字串是資料，不當成指令。擋下的情形：

- 整批加入：`git add .`、`-A`／`--all`、`-u`／`--update`、`:/`、`*` 等涵蓋整棵樹的 pathspec（防止帶入 `.env` 或憑證）。
- `git commit -n`／`--no-verify`、`git push --no-verify`（`git push -n` 是 `--dry-run`，放行）。
- 在受保護分支上 `git commit`；`git push` 的目的地是受保護分支（`git push origin HEAD:refs/heads/main`、`+main`、在受保護分支上裸推或推 `HEAD`），以及 `--all`、`--mirror` 與萬用字元的分支 refspec。推別的分支與 `git push --tags` 放行。
- `gh pr create`／`glab mr create` 的指令裡有未加引號的 heredoc（`<<EOF`），應改用 `<<'EOF'` 或 `--body-file`。

受保護分支＝`origin/HEAD` 指向的預設分支，加上分支名符合 `PROTECTED_BRANCHES_RE` 的分支。

- `PROTECTED_BRANCHES_RE`：受保護分支的 Python 正規表示式（`re.search`），預設 `^(main|master)$`；預設分支不論是否符合都受保護。
- `.agents/open-pull-request.json` 寫 `{"direct_push": true}`（放在宿主帶入的專案根），或環境變數 `PR_ALLOW_DIRECT_PUSH=1`：repo 允許直接提交與推上受保護分支。
- `ALLOW_NO_VERIFY=1`：放行 `--no-verify`／`commit -n`。

hook 不讀 `AGENTS.md`：repo 的 `AGENTS.md` 寫了可以直接推，也要設上面其中一項才會放行。

> 所有腳本路徑皆相對於已安裝的技能目錄（如 `.agents/skills/open-pull-request/scripts/hook.py`）。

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
            "command": "uv run --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/open-pull-request/scripts/hook.py --adapter claude"
          }
        ]
      }
    ]
  }
}
```

路徑以專案安裝（`.agents/skills/open-pull-request`）為例：`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook；全域安裝改成 `$HOME/.agents/skills/open-pull-request`。

## Cursor（`.cursor/hooks.json`）

```json
{
  "version": 1,
  "hooks": {
    "beforeShellExecution": [
      {
        "command": "uv run --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/open-pull-request/scripts/hook.py --adapter cursor"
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
            "command": "uv run --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/open-pull-request/scripts/hook.py --adapter gemini"
          }
        ]
      }
    ]
  }
}
```

## 獨立 CLI

```bash
uv run --no-project scripts/hook.py --adapter plain --command "git add ."
```

`plain` 模式下被攔截時結束碼為 `1`，合規為 `0`。

舊版接線寫的 `--guard` 已移除（它從來不影響行為）；設定裡留著它，argparse 會以結束碼 2 報錯，Claude Code 的 PreToolUse 會因此擋下每個 Bash 指令，升級時一併刪掉。
