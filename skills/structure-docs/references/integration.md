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

宿主現況（2026-12-09 核對）：

- **Grok Build（原 Cursor）**：改名公告見官網 [changelog](https://cursor.com/changelog) 頁首；`cursor.com/docs/agent/hooks` 轉到 [Grok Build 的 hooks 文件](https://docs.grok.com/build/agents-window/hooks)；設定檔仍是 `.cursor/hooks.json`。
- **Gemini CLI**：免費與 Google AI Pro／Ultra 使用者自 2026-06-18 起改由 Antigravity CLI 提供服務，Gemini Code Assist Standard／Enterprise 授權與付費 API key 不受影響（[公告](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)）。[Antigravity 的 hooks](https://antigravity.google/docs/hooks/) 用另外的設定檔（如 `.agents/hooks.json`）與事件名稱，接線見本頁的 Antigravity CLI 段落。

本頁 Grok Build、Gemini CLI 用到的事件名稱、設定檔位置與專案根環境變數同日核對過；Claude Code 的部分這次沒有重新核對。

## 目錄

- Git / CI
- Claude Code（`.claude/settings.json`）
- Grok Build（`.cursor/hooks.json`）
- Gemini CLI（`.gemini/settings.json`）
- Antigravity CLI（`.agents/hooks.json`）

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

## Grok Build（`.cursor/hooks.json`）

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

## Antigravity CLI（`.agents/hooks.json`）

指令的工作目錄是 `hooks.json` 所在的 `.agents/`，路徑從那裡起算；全域設定 `~/.gemini/config/hooks.json` 改寫 `"$HOME"/.agents/skills/structure-docs/scripts/hook.py`。最上層鍵是 hook 的名稱，多個技能可併在同一個檔案。`timeout` 以秒計、預設 30。hook 跑不起來（找不到指令、逾時、非零結束碼）時 Antigravity 一律放行。`Stop` 沒過時以 `decision: continue` 要 agent 續跑；已續跑過一次、使用者取消、出錯或超過上限時不阻擋。一個 hook 要求續跑後，排在它後面的 `Stop` hook 這次不執行；續跑後各檢查只寫到 stderr、不再阻擋。格式依 [Antigravity hooks](https://antigravity.google/docs/hooks/) 與 CLI 1.5.25 內附文件，並以 `agy -p`（1.5.27）實跑核對（2026-12-09）。

```json
{
  "structure-docs": {
    "Stop": [
      {
        "type": "command",
        "command": "uv run --quiet --no-project skills/structure-docs/scripts/hook.py --stop --adapter antigravity",
        "timeout": 60
      }
    ]
  }
}
```
