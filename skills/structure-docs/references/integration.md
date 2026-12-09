# Hook 與自動化整合

`scripts/hook.py` 與 `scripts/check_docs.py` 只檢查機械性不變量（不做主觀的 Diátaxis 文體分類），三項規則見 [`../SKILL.md`](../SKILL.md)。

可在 `.agents/structure-docs.json` 自訂目錄與忽略清單（只接受下列鍵；JSON 格式錯誤、鍵名打錯或型別不對時，`check_docs.py` 以結束碼 `2` 停下，hook 改成提醒、不擋）：

```json
{
  "docs_dir": "docs",
  "index_file": "docs/README.md",
  "adr_dir": "docs/adr",
  "ignore_files": ["CHANGELOG.md"]
}
```

`ignore_files` 列不必登記在索引的文件（相對文件目錄或專案根）；`adr_dir` 底下的文件一律視為 ADR。

hook 預設是 `--stop`：只在工作樹改過（含刪除）文件目錄或索引時檢查；`--check` 不看 git 直接檢查；`--files <路徑>…`（pre-commit 用）只在清單裡有文件目錄或索引時檢查。plain 模式的結束碼與 `check_docs.py` 相同。

> 所有腳本路徑皆相對於已安裝的技能目錄（專案安裝 `.agents/skills/structure-docs/scripts/hook.py`；全域安裝改 `$HOME/.agents/skills/structure-docs/scripts/hook.py`）。`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook。

## Git / CI

在 `pull_request` workflow 用 `--base` 指向目標分支；只比 `HEAD` 時，CI 看不到已提交的 ADR 改寫。比對需要歷史，checkout 要設 `fetch-depth: 0`（淺層 clone 找不到 merge-base 時以結束碼 `2` 停下）。

```yaml
# 前一步的 actions/checkout 加上 with: { fetch-depth: 0 }
- name: Docs check
  env:
    BASE_REF: ${{ github.base_ref }}
  run: uv run --quiet --no-project .agents/skills/structure-docs/scripts/check_docs.py --base "origin/$BASE_REF" --json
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
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/structure-docs/scripts/hook.py --stop --adapter claude"
          }
        ]
      }
    ]
  }
}
```

## Cursor（`.cursor/hooks.json`）

```json
{
  "version": 1,
  "hooks": {
    "stop": [
      {
        "command": "uv run --quiet --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/structure-docs/scripts/hook.py --stop --adapter cursor"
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
            "command": "uv run --quiet --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/structure-docs/scripts/hook.py --stop --adapter gemini"
          }
        ]
      }
    ]
  }
}
```
