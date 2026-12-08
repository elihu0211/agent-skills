---
name: skill-name
description: >-
  一句話說明技能做什麼。用於「應該觸發它的情境、檔案類型或使用者說法」。
license: MIT
# compatibility: 含 scripts/ 或外部工具依賴時必填（例如：需要 python3 >= 3.11 與 git）。
metadata:
  author: <author>
---

# 技能名稱

一段話：這個技能產出什麼結果、封裝了哪些判斷。

## 先讀

- 消費端 repo 的 `AGENTS.md`：它的指令、結構與慣例優先於本技能。
- 條件成立時讀 [references/REFERENCE.md](references/REFERENCE.md)。技能不需要參考檔時，刪掉這一行。
- 若提供自動檢查 hook（建議以 `_hook_runtime.py` 實作跨宿主 `scripts/hook.py`），在 `references/integration.md` 說明各宿主接線與停用方式；不需要時刪掉這一行。

## 步驟

1. ... 完成：可檢查的一句話（例如「每個修改過的檔案都列在清單裡」）。
2. ... 完成：...

## 規則

- 規則寫成要做的事，每條附理由；只有擋不住就會出事的才用禁止句，並同時寫出該做什麼。
- 自由度依步驟的脆弱度給：錯一步就壞、或結果必須一致的，寫成精確指令或交給 `scripts/`；可依情境判斷的，只給原則與理由。

## 常見陷阱

- 在這個領域裡 agent 容易做錯的具體情況，配上正確做法。沒有實際踩過的陷阱就刪掉這一節，不要預先臆測。
