# Hook 與自動化整合（name-files，選擇性啟用）

`scripts/hook.py` 與 `scripts/lint_names.py` 採用 **opt-in（選擇性啟用）** 設計：
- **僅擋新建檔案**：`PreToolUse --guard` 預設只檢查尚不存在的新檔路徑（除非加 `--strict-existing`），編輯既有的歷史遺留檔名不會被打斷。
- **可設定例外**：可在專案 `.agents/name-files.json` 設定專案白名單：
  ```json
  {
    "allow_names": ["LegacyDoc.md"],
    "ignore_globs": ["fixtures/**"],
    "ignore_dirs": ["vendor"]
  }
  ```

> 所有腳本路徑皆相對於已安裝的技能目錄（如 `.agents/skills/name-files/scripts/hook.py`）。

## Git / CI（`.pre-commit-config.yaml`）

```yaml
repos:
  - repo: local
    hooks:
      - id: name-files-lint
        name: 可攜式檔名檢查
        entry: uv run --no-project .agents/skills/name-files/scripts/lint_names.py
        language: system
        pass_filenames: true
```

## Claude Code（`.claude/settings.json`）

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Write|Edit",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/name-files/scripts/hook.py --guard --adapter claude"
          }
        ]
      }
    ]
  }
}
```

路徑以專案安裝（`.agents/skills/name-files`）為例：`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook；全域安裝改成 `$HOME/.agents/skills/name-files`。

## Cursor（`.cursor/hooks.json`）

```json
{
  "version": 1,
  "hooks": {
    "afterFileEdit": [
      {
        "command": "uv run --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/name-files/scripts/hook.py --check --adapter cursor"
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
        "matcher": "write_file",
        "hooks": [
          {
            "name": "name-files-guard",
            "type": "command",
            "command": "uv run --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/name-files/scripts/hook.py --guard --adapter gemini"
          }
        ]
      }
    ]
  }
}
```
