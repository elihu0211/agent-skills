---
name: dispatch-skill-hooks
description: "一個事件只接一條宿主掛鉤，由派發器讀各 host-hook.json 分派檢查，掛鉤有增減時宿主設定不用跟著改。用於把逐條接的舊掛鉤遷移或整併成單一派發器、用派發器停用某事件的掛鉤，或掛鉤重複觸發、沒有觸發時。"
license: MIT
compatibility: 需要 uv（Python 3.11+）。派發器裝在專案的 .agents/skills/。
metadata:
  author: elihu0211
---

# 派發技能掛鉤

宿主設定裡每個事件只留一條指向 [`scripts/hook.py`](scripts/hook.py) 的掛鉤。它讀同一個技能目錄下各技能的 `host-hook.json`，依事件、工具名與檔案類型挑出適用的技能掛鉤平行執行，任一個阻擋就阻擋，訊息一起交給 agent。支援 Claude Code、Grok Build、Gemini CLI，以及舊版 `.cursor/hooks.json` 的遷移。

## 接上或遷移

改宿主設定前先取得使用者同意。

1. 專案裡的技能副本先更新到最新（舊副本的宣告可能缺參數，那條會原樣保留、不遷移）。
2. 裝本技能到專案層：`npx skills add <來源> --skill dispatch-skill-hooks -a universal -y`。
3. 預覽：`uv run .agents/skills/dispatch-skill-hooks/scripts/hook.py --install --dry-run`。
4. 去掉 `--dry-run` 寫入。原本沒接的技能、事件、宿主會寫進 `.agents/dispatch-hooks.json` 的 `skip`，行為照舊；帶自訂參數的指令原樣保留。
5. `--status` 確認沒有「還沒接」，提交改動。

## 日常

- **新增、移除、升級技能**：不用改宿主設定。技能宣告了原本沒有的事件或工具名時，`--status` 會指出，再跑一次 `--install`。
- **啟用或停用**：改 `.agents/dispatch-hooks.json` 的 `skip`，條目是 `技能`、`技能:事件` 或 `技能:事件:宿主`。刪掉條目就啟用。
- **代價**：符合工具名的每次操作都會啟動派發器一次，不相關的檔案不啟動任何技能掛鉤。
- **Grok Build**：它也讀 `.claude/settings.json`，兩邊都有接線時只跑 `.grok/hooks/` 那一條；工作階段結束時補送的 `Stop`（`reason` 不是 `end_turn`）不分派。專案層掛鉤要先授信資料夾（`/hooks-trust`）才會執行；帶 `if` 的 Claude 掛鉤它整條略過。

## 驗證

修改腳本後執行 `bash scripts/test.sh`。
