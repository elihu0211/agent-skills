# 跨宿主整合與環境接線

`audit-obsidian-vault` 建議只在「收尾（`Stop`）」或 `pre-commit` 時檢查，不在每次編輯單篇筆記時觸發（搬遷與多筆記重構途中必然短暫出現未閉合的連結或孤兒）。

宿主現況（2026-12-09 核對）：

- **Grok Build（原 Cursor）**：改名公告見官網 [changelog](https://cursor.com/changelog) 頁首；`cursor.com/docs/agent/hooks` 轉到 [Grok Build 的 hooks 文件](https://docs.grok.com/build/agents-window/hooks)；設定檔仍是 `.cursor/hooks.json`。
- **Gemini CLI**：免費與 Google AI Pro／Ultra 使用者自 2026-06-18 起改由 Antigravity CLI 提供服務，Gemini Code Assist Standard／Enterprise 授權與付費 API key 不受影響（[公告](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)）。[Antigravity 的 hooks](https://antigravity.google/docs/hooks/) 用另外的設定檔（如 `.agents/hooks.json`）與事件名稱，接線見本頁的 Antigravity CLI 段落。

本頁 Grok Build、Gemini CLI 用到的事件名稱、設定檔位置與專案根環境變數同日核對過；Claude Code 的部分這次沒有重新核對。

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

## 方式二：AI 編輯器 Stop Hook（Claude Code / Grok Build / Gemini CLI）

- **Claude Code（`.claude/settings.json`）**：`Stop` 呼叫 `uv run --quiet --no-project "$CLAUDE_PROJECT_DIR"/.agents/skills/audit-obsidian-vault/scripts/hook.py --adapter claude --stop --strict`
- **Grok Build（`.cursor/hooks.json`）**：`stop` 呼叫 `uv run --quiet --no-project "$CURSOR_PROJECT_DIR"/.agents/skills/audit-obsidian-vault/scripts/hook.py --adapter cursor --stop --strict`
- **Gemini CLI（`.gemini/settings.json`）**：`AfterAgent` 呼叫 `uv run --quiet --no-project "$GEMINI_PROJECT_DIR"/.agents/skills/audit-obsidian-vault/scripts/hook.py --adapter gemini --stop --strict`

**前提：專案根就是 vault 根。** hook 只在專案根有 `.obsidian/`、`.obsidian-audit.json` 或 `.agents/audit.json` 時檢查，其他情況直接放行、沒有任何訊息。vault 放在子目錄時改用方式一，把 `entry` 裡的 `.` 換成 vault 路徑。

hook 的結束碼：`audit.py` 回傳 `1` 時交給 agent 修（plain 模式結束碼 `1`），回傳 `2` 時只提醒、不擋（plain 模式結束碼 `2`）。

路徑以專案安裝（`.agents/skills/audit-obsidian-vault`）為例：`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook；全域安裝時，上列指令的路徑改成 `$HOME/.agents/skills/audit-obsidian-vault`（pre-commit 見方式一）。

## 方式三：Antigravity CLI（`.agents/hooks.json`）

指令的工作目錄是 `hooks.json` 所在的 `.agents/`，路徑從那裡起算；全域設定 `~/.gemini/config/hooks.json` 改寫 `"$HOME"/.agents/skills/audit-obsidian-vault/scripts/hook.py`。最上層鍵是 hook 的名稱，多個技能可併在同一個檔案。`timeout` 以秒計、預設 30。hook 跑不起來（找不到指令、逾時、非零結束碼）時 Antigravity 一律放行。`Stop` 沒過時以 `decision: continue` 要 agent 續跑；已續跑過一次、使用者取消、出錯或超過上限時不阻擋。一個 hook 要求續跑後，排在它後面的 `Stop` hook 這次不執行；續跑後各檢查只寫到 stderr、不再阻擋。格式依 [Antigravity hooks](https://antigravity.google/docs/hooks/) 與 CLI 1.5.25 內附文件，並以 `agy -p`（1.5.27）實跑核對（2026-12-09）。

```json
{
  "audit-obsidian-vault": {
    "Stop": [
      {
        "type": "command",
        "command": "uv run --quiet --no-project skills/audit-obsidian-vault/scripts/hook.py --adapter antigravity --stop --strict",
        "timeout": 120
      }
    ]
  }
}
```
