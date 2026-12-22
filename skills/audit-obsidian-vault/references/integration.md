# 接上自動稽核

只在收尾或提交時檢查，不在每次編輯單篇筆記時觸發：搬遷與多筆記重構途中必然短暫出現未閉合的連結或孤兒。

## Agent 收尾時

接線交給 `dispatch-skill-hooks` 技能：裝進專案後，取得使用者同意再執行它的 `scripts/hook.py --install`，每個宿主的設定檔、事件名與輸出格式都由它處理。本技能要在哪些時機檢查，宣告在 [`../host-hook.json`](../host-hook.json)。

**前提：專案根就是 vault 根。** hook 只在專案根有 `.obsidian/`、`.obsidian-audit.json` 或 `.agents/audit.json` 時檢查，其他情況直接放行、沒有任何訊息。vault 放在子目錄時改用下面的 pre-commit，把 `entry` 裡的 `.` 換成 vault 路徑。

稽核有發現（`audit.py` 結束碼 `1`）就交給 agent 修；目錄不存在或設定檔格式錯誤（`2`）只提醒、不擋。直接執行 `hook.py --adapter plain --stop --strict` 時結束碼相同。

## pre-commit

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

`.base` 檔只有 `graph` 模式會檢查；`template` 模式下它的變更只會讓稽核重跑一次。結束碼 `1` 擋下提交，`2` 表示要先修環境或設定。
