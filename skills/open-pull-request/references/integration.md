# Hook 與自動化整合（open-pull-request）

`scripts/hook.py` 透過共用的 `_hook_runtime.py` 提供 `PreToolUse` 守衛，在 shell 指令執行前攔截常見錯誤：

- `git add .` / `git add -A` / `git add --all`（防止帶入 `.env` 或憑證）
- `git commit -n` / `--no-verify`（禁止繞過 pre-commit / pre-push hook；必要時須人工設定 `ALLOW_NO_VERIFY=1`）
- 在受保護的預設主幹直接 `git commit` 或 `git push`（若專案允許直接推主幹，可在 `.agents/open-pull-request.json` 設定 `{"direct_push": true}` 或環境變數 `PR_ALLOW_DIRECT_PUSH=1`）
- 在 `gh pr create` / `glab mr create` 中使用未加引號的 heredoc `<<EOF`（應改用 `<<'EOF'` 或 `--body-file`）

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
            "command": "uv run --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/open-pull-request/scripts/hook.py --guard --adapter claude"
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
        "command": "uv run --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/open-pull-request/scripts/hook.py --guard --adapter cursor"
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
            "command": "uv run --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/open-pull-request/scripts/hook.py --guard --adapter gemini"
          }
        ]
      }
    ]
  }
}
```

## 獨立 CLI

```bash
uv run --no-project scripts/hook.py --guard --adapter plain --command "git add ."
```
