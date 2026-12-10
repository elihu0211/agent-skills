---
type: postmortem
topics:
  - "[[主題或章入口名稱]]"
order: 0
status: active
updated: YYYY-MM-DD
aliases: []
tags: []
---

# 事故或異常檢討名稱

回到 [[主題或章入口名稱]]。以純事實摘要事件影響範圍、時間窗口、根因與可驗證的防呆機制，不歸咎個人、不寫流水帳。發生／查證於 YYYY-MM-DD。

## 1. 事件時間軸與傳染路徑

```mermaid
---
config:
  look: neo
---
sequenceDiagram
  autonumber
  participant SRC as 觸發來源
  participant SYS as 系統元件
  participant OBS as 監控／使用者

  SRC->>SYS: 異常輸入或組態變更
  SYS-->>OBS: 產生錯誤現象或靜默失效
  OBS->>SYS: 偵測告警並執行回滾／止血
```

交代事件如何從觸發點傳播至可觀測症狀，以及止血的時間順序。

## 2. 影響、根因與防呆對策

| 面向 | 事實說明 |
| :--- | :--- |
| 影響範圍 | |
| 觸發條件 | |
| 根本原因 | |
| 偵測落差 | |

| 行動類型 | 具體對策（自動化檢查／架構隔離／手冊） | 負責歸屬筆記 | 狀態 |
| :--- | :--- | :--- | :--- |
| 預防 | | | |
| 偵測 | | | |

## 待確認事項

（目前無。）

## 參考來源

（可選。相關 PR、issue 或外部標準連結。）
