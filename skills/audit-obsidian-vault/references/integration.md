# 接上自動稽核

只在收尾或提交時檢查，不在每次編輯單篇筆記時觸發：搬遷與多筆記重構途中必然短暫出現未閉合的連結或孤兒。

**前提：設定檔已寫 `layout`，而且 `audit.py . --strict` 已通過。** 兩種接法都適用。

## Agent 收尾時

接線交給 `dispatch-skill-hooks` 技能：裝進專案後，取得使用者同意再執行它的 `scripts/hook.py --install`，每個宿主的設定檔、事件名與輸出格式都由它處理。本技能要在哪些時機檢查，宣告在 [`../host-hook.json`](../host-hook.json)。

專案根必須就是 vault 根：專案根沒有 `.obsidian/` 也沒有設定檔時直接放行、沒有任何訊息。vault 放在子目錄時改用下面的 pre-commit，把 `entry` 裡的 `.` 換成 vault 路徑。

稽核有發現就交給 agent 修；沒有設定檔或設定檔格式錯誤只提醒、不擋。直接執行 `hook.py --adapter plain --stop --strict` 時，前者結束碼是 `1`，後者是 `2`。

## pre-commit

技能要裝在專案層（`.agents/skills/`）。每次提交都稽核整庫，才擋得到刪筆記造成的斷鏈；沒先修到通過，不動筆記的提交也會被擋。

```yaml
repos:
  - repo: local
    hooks:
      - id: obsidian-vault-audit
        name: Obsidian 知識庫健康稽核
        entry: uv run --quiet --no-project .agents/skills/audit-obsidian-vault/scripts/audit.py . --strict --limit 20
        language: system
        pass_filenames: false
        always_run: true
```

結束碼 `1` 擋下提交，`2` 表示要先修環境或設定。
