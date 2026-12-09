# Hook 與自動化整合（選擇性啟用）

`scripts/hook.py` 與 `scripts/lint_names.py` 採用 **opt-in（選擇性啟用）** 設計：
- **僅擋新建檔案**：`PreToolUse --guard` 預設只檢查尚不存在的新檔路徑（除非加 `--strict-existing`），編輯既有的歷史遺留檔名不會被打斷。`--check`（編輯後）新舊檔案都查；`--files`（pre-commit、命令列）也一律連既有檔一起查。
- **可設定例外**：專案 `.agents/name-files.json` 追加到技能內建的 `assets/naming-rules.json`：
  ```json
  {
    "allow_names": ["LegacyDoc.md"],
    "ignore_globs": ["fixtures/**"],
    "ignore_dirs": ["vendor"],
    "max_path_length": 180
  }
  ```
  `allow_names` 追加工具規定名稱、`ignore_dirs` 追加略過的目錄名稱（任何深度）、`ignore_globs` 以相對專案根的路徑或檔名比對、`max_path_length` 取代預設的路徑長度上限。只接受這四個鍵；JSON 格式錯誤、鍵名打錯或型別不對時，`lint_names.py` 以結束碼 `2` 停下，hook 改成提醒、不擋。
- **結束碼**：hook 在 plain 模式（`--files`）與 `lint_names.py` 相同：`0` 通過、`1` 有問題、`2` 輸入或設定錯誤。

> 所有腳本路徑皆相對於已安裝的技能目錄（專案安裝 `.agents/skills/name-files/scripts/hook.py`；全域安裝時，下列 AI 宿主的指令改寫 `$HOME/.agents/skills/name-files/scripts/hook.py`，pre-commit 另見下節）。`$CLAUDE_PROJECT_DIR`、`$CURSOR_PROJECT_DIR`、`$GEMINI_PROJECT_DIR` 由宿主帶入專案根目錄，agent 切到子目錄也找得到 hook。

宿主現況（2026-12-09 核對）：

- **Grok Build（原 Cursor）**：改名公告見官網 [changelog](https://cursor.com/changelog) 頁首；`cursor.com/docs/agent/hooks` 轉到 [Grok Build 的 hooks 文件](https://docs.grok.com/build/agents-window/hooks)；設定檔仍是 `.cursor/hooks.json`。
- **Gemini CLI**：免費與 Google AI Pro／Ultra 使用者自 2026-06-18 起改由 Antigravity CLI 提供服務，Gemini Code Assist Standard／Enterprise 授權與付費 API key 不受影響（[公告](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)）。[Antigravity 的 hooks](https://antigravity.google/docs/hooks/) 用另外的設定檔（如 `.agents/hooks.json`）與事件名稱，接線見本頁的 Antigravity CLI 段落。

本頁 Grok Build、Gemini CLI 用到的事件名稱、設定檔位置與專案根環境變數同日核對過；Claude Code 的部分這次沒有重新核對。

## 目錄

- Git / CI（`.pre-commit-config.yaml`）
- Claude Code（`.claude/settings.json`）
- Grok Build（`.cursor/hooks.json`）
- Gemini CLI（`.gemini/settings.json`）
- Antigravity CLI（`.agents/hooks.json`）

## Git / CI（`.pre-commit-config.yaml`）

```yaml
repos:
  - repo: local
    hooks:
      - id: name-files-lint
        name: 可攜式檔名檢查
        entry: uv run --quiet --no-project .agents/skills/name-files/scripts/lint_names.py
        language: system
        pass_filenames: true
```

全域安裝（技能只在家目錄）時，pre-commit 不經過 shell、不展開 `$HOME`，`entry` 改由 Python 展開家目錄：

```yaml
        entry: 'uv run --quiet --no-project --python ">=3.11" python -c "import os, runpy; runpy.run_path(os.path.expanduser(''~/.agents/skills/name-files/scripts/lint_names.py''), run_name=''__main__'')"'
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
            "command": "uv run --quiet --no-project \"$CLAUDE_PROJECT_DIR\"/.agents/skills/name-files/scripts/hook.py --guard --adapter claude"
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
    "preToolUse": [
      {
        "matcher": "Write",
        "command": "uv run --quiet --no-project \"$CURSOR_PROJECT_DIR\"/.agents/skills/name-files/scripts/hook.py --guard --adapter cursor"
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
            "command": "uv run --quiet --no-project \"$GEMINI_PROJECT_DIR\"/.agents/skills/name-files/scripts/hook.py --guard --adapter gemini"
          }
        ]
      }
    ]
  }
}
```

## Antigravity CLI（`.agents/hooks.json`）

指令的工作目錄是 `hooks.json` 所在的 `.agents/`，路徑從那裡起算；全域設定 `~/.gemini/config/hooks.json` 改寫 `"$HOME"/.agents/skills/name-files/scripts/hook.py`。最上層鍵是 hook 的名稱，多個技能可併在同一個檔案。`timeout` 以秒計、預設 30。hook 跑不起來（找不到指令、逾時、非零結束碼）時 Antigravity 一律放行。`PreToolUse` 擋下時回 `decision: deny`；放行時不輸出任何內容（回 `{}` 會被 Antigravity 當成拒絕），不會替你核准工具。格式依 [Antigravity hooks](https://antigravity.google/docs/hooks/) 與 CLI 1.5.25 內附文件，並以 `agy -p`（1.5.27）實跑核對（2026-12-09）。

```json
{
  "name-files": {
    "PreToolUse": [
      {
        "matcher": "write_file",
        "hooks": [
          {
            "type": "command",
            "command": "uv run --quiet --no-project skills/name-files/scripts/hook.py --guard --adapter antigravity",
            "timeout": 60
          }
        ]
      }
    ]
  }
}
```
