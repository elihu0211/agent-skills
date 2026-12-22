# 接上畫布檢查

## 編輯與收尾時

接線交給 `dispatch-skill-hooks` 技能：裝進專案後，取得使用者同意再執行它的 `scripts/hook.py --install`，每個宿主的設定檔、事件名與輸出格式都由它處理。本技能要在哪些時機檢查，宣告在 [`../host-hook.json`](../host-hook.json)。

## pre-commit 與 CI

```yaml
repos:
  - repo: local
    hooks:
      - id: obsidian-canvas-guard
        name: Obsidian Canvas 版面幾何檢查
        entry: uv run --quiet --no-project .agents/skills/guard-obsidian-canvas/scripts/check.py
        language: system
        files: \.canvas$
```

## 結束碼

`hook.py --adapter plain --files`：`0` 通過（含略過不存在或非 `.canvas` 的路徑）、`1` 有問題、`2` 無法讀取檔案或輸入錯誤。`check.py` 對不存在的路徑回 `2`。
