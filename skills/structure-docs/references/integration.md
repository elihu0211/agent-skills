# Hook 與自動化整合（structure-docs）

`scripts/hook.py` 與 `scripts/check_docs.py` 只檢查機械性不變量（不做主觀的 Diátaxis 文體分類）：
1. 文件目錄（預設 `docs/`）下的每份 `.md` 是否皆已登記在索引（預設 `docs/README.md`）。
2. 相對 Markdown 連結目標是否存在（略過 fenced code blocks 與外部網址）。
3. 狀態為 `已採用`／`Accepted` 的決策紀錄（ADR）是否僅追加或標記為 `已取代`／`Superseded`，未直接改寫既有本文。

可在 `.agents/structure-docs.json` 自訂目錄與忽略清單：

```json
{
  "docs_dir": "docs",
  "index_file": "docs/README.md",
  "adr_dir": "docs/adr",
  "ignore_files": ["CHANGELOG.md"]
}
```

> 所有腳本路徑皆相對於已安裝的技能目錄（如 `.agents/skills/structure-docs/scripts/hook.py`）。

## Git / CI

```yaml
- name: Docs check
  run: uv run --no-project .agents/skills/structure-docs/scripts/check_docs.py --json
```

## Claude Code（`.claude/settings.json`）

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "uv run --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/structure-docs/scripts/hook.py --stop --adapter claude"
          }
        ]
      }
    ]
  }
}
```

路徑以專案安裝（`.agents/skills/structure-docs`）為例：`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook；全域安裝改成 `$HOME/.agents/skills/structure-docs`。

## Cursor（`.cursor/hooks.json`）

```json
{
  "version": 1,
  "hooks": {
    "stop": [
      {
        "command": "uv run --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/structure-docs/scripts/hook.py --stop --adapter cursor"
      }
    ]
  }
}
```

## Gemini CLI（`.gemini/settings.json`）

```json
{
  "hooks": {
    "AfterAgent": [
      {
        "hooks": [
          {
            "name": "structure-docs-stop",
            "type": "command",
            "command": "uv run --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/structure-docs/scripts/hook.py --stop --adapter gemini"
          }
        ]
      }
    ]
  }
}
```
