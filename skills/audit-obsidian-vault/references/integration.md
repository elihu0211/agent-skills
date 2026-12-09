# 跨宿主整合與環境接線

`audit-obsidian-vault` 建議只在「收尾（`Stop`）」或 `pre-commit` 時檢查，不在每次編輯單篇筆記時觸發（搬遷與多筆記重構途中必然短暫出現未閉合的連結或孤兒）。

## 方式一：Git `pre-commit`（與 AI 宿主無關）

```yaml
repos:
  - repo: local
    hooks:
      - id: obsidian-vault-audit
        name: Obsidian 知識庫健康稽核
        entry: uv run --quiet --no-project .agents/skills/audit-obsidian-vault/scripts/audit.py . --strict --limit 20
        language: system
        pass_filenames: false
        files: \.(md|base)$|\.obsidian-audit\.json$|\.agents/audit\.json$
```

全域安裝（技能只在家目錄）時，pre-commit 不經過 shell、不展開 `$HOME`，`entry` 改由 Python 展開家目錄；這個寫法不讀腳本裡的相依宣告，所以要自己帶 `--with`：

```yaml
        entry: 'uv run --quiet --no-project --python ">=3.11" --with "pyyaml>=6" python -c "import os, runpy; runpy.run_path(os.path.expanduser(''~/.agents/skills/audit-obsidian-vault/scripts/audit.py''), run_name=''__main__'')" . --strict --limit 20'
```

`.base` 檔只有 `graph` 模式會檢查；`template` 模式下它的變更只會讓稽核重跑一次。`audit.py` 結束碼 `1` 擋下提交，`2`（目錄不存在、設定檔格式錯誤）表示要先修環境或設定。

## 方式二：AI 編輯器 Stop Hook（Claude Code / Cursor / Gemini CLI）

- **Claude Code（`.claude/settings.json`）**：`Stop` 呼叫 `uv run --quiet --no-project "$CLAUDE_PROJECT_DIR"/.agents/skills/audit-obsidian-vault/scripts/hook.py --adapter claude --stop --strict`
- **Cursor（`.cursor/hooks.json`）**：`stop` 呼叫 `uv run --quiet --no-project "$CURSOR_PROJECT_DIR"/.agents/skills/audit-obsidian-vault/scripts/hook.py --adapter cursor --stop --strict`
- **Gemini CLI（`.gemini/settings.json`）**：`AfterAgent` 呼叫 `uv run --quiet --no-project "$GEMINI_PROJECT_DIR"/.agents/skills/audit-obsidian-vault/scripts/hook.py --adapter gemini --stop --strict`

**前提：專案根就是 vault 根。** hook 只在專案根有 `.obsidian/`、`.obsidian-audit.json` 或 `.agents/audit.json` 時檢查，其他情況直接放行、沒有任何訊息。vault 放在子目錄時改用方式一，把 `entry` 裡的 `.` 換成 vault 路徑。

hook 的結束碼：`audit.py` 回傳 `1` 時交給 agent 修（plain 模式結束碼 `1`），回傳 `2` 時只提醒、不擋（plain 模式結束碼 `2`）。

路徑以專案安裝（`.agents/skills/audit-obsidian-vault`）為例：`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook；全域安裝時，上列指令的路徑改成 `$HOME/.agents/skills/audit-obsidian-vault`（pre-commit 見方式一）。
