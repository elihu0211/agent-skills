# Mermaid 現代圖表範本與語意邊框參考

本檔收錄符合深／淺色原生主題切換的各類 Mermaid 範本。所有範本均不使用寫死的背景填色或字色，僅於 `subgraph` 採透明底（`fill:transparent`）搭配語意色邊框。

## 目錄

- [建議語意邊框色票](#建議語意邊框色票)
- [分層系統架構圖（flowchart LR）](#分層系統架構圖flowchart-lr)
- [分層帶狀（flowchart TB、層內 LR）](#分層帶狀flowchart-tb層內-lr)
- [端對端時序圖（sequenceDiagram）](#端對端時序圖sequencediagram)
- [實體關聯圖（erDiagram）](#實體關聯圖erdiagram)
- [狀態機圖（stateDiagram-v2）](#狀態機圖statediagram-v2)
- [品牌靜態雙圖切換（HTML picture）](#品牌靜態雙圖切換html-picture)

## 建議語意邊框色票

若專案已定義 `_brand.yml`（例如與文件／簡報共用），優先取其 `color.palette` 的對應語意主色；未定義品牌時，用以下中等明度的語意色，僅用於 `stroke` 邊框；它們對白底 `#ffffff` 與深底 `#0d1117` 的對比都在 3:1 以上（依 WCAG 相對亮度公式計算，2026-12-02）：

| 語意層級 | 色碼 | 適用場景 |
| --- | --- | --- |
| 琥珀（Amber） | `#D97706` | 外部來源、閘道、邊緣設備、警告 |
| 藍（Blue） | `#2563EB` | API 介面、接入層、核心關聯儲存 |
| 紫（Violet） | `#7C3AED` | 語意引擎、推論核心、領域邏輯 |
| 綠（Emerald） | `#059669` | 協同服務、知識輸出、通過狀態 |
| 灰（Slate） | `#64748B` | 保留原庫、延伸未實作項目（搭 `stroke-dasharray: 5 5`） |

## 分層系統架構圖（flowchart LR）

各層內部由上而下排（`direction TB`），層與層之間由左而右。subgraph 的 `direction` 只在它的節點都沒有連到外部時生效，所以跨層連線連 subgraph 本身（`Sources --> Ingress`），不連進內部節點（Mermaid flowchart 文件〈Direction in subgraphs〉Limitation，2026-12-06 核對；以 mmdc 12.2.0 繪製本範例確認）。

```mermaid
---
config:
  look: neo
  flowchart:
    curve: basis
    nodeSpacing: 28
    rankSpacing: 46
---
flowchart LR
    subgraph Sources["來源層"]
        direction TB
        App["企業系統（REST）"]
        Edge["邊緣閘道（MQTT）"]
    end

    subgraph Ingress["接入層"]
        direction TB
        API["API 服務（FastAPI）"]
        DB[("狀態與佇列（PostgreSQL）")]
        API <-->|"落盤"| DB
    end

    subgraph Core["核心層"]
        direction TB
        Worker["背景處理引擎"]
        Future["延伸模組（規劃中）"]
        Worker -.->|"後續延伸"| Future
    end

    Sources -->|"JSON"| Ingress
    Ingress -->|"非同步消費"| Core

    style Sources fill:transparent,stroke:#D97706,stroke-width:1.5px
    style Ingress fill:transparent,stroke:#2563EB,stroke-width:1.5px
    style Core fill:transparent,stroke:#059669,stroke-width:1.5px
    style Future stroke-dasharray: 5 5
```

## 分層帶狀（flowchart TB、層內 LR）

處理流程有多個階段或分支時用這個版面：階段由上而下疊，階段內由左而右，寬高都落在一個閱讀欄讀得了的範圍。分支寫成不同的 subgraph，跨階段的連線一律接 subgraph；要在階段內分流時，把分流的兩端都留在同一個 subgraph 裡。

層內要橫排，節點之間要有連線（實線，或不可見的 `~~~`）再設 `direction LR`。彼此沒有連線的節點只寫 `direction LR`，Mermaid.js（mmdc 12.2.0）與 Pele 1.13.0 都會把它們直排成一欄，圖因此拉高；`~~~` 同時固定左右順序（2026-12-19 實測）。

```mermaid
---
config:
  look: neo
---
flowchart TB
    subgraph Entry["入口"]
        direction LR
        Client["呼叫端"] --> Gate["閘道"]
    end

    subgraph Read["逐筆處理"]
        direction LR
        Split["切分"] --> Model["辨識"]
        Model --> Judge{"仲裁"}
    end

    subgraph Direct["整批處理"]
        direction LR
        Whole["整份讀取"]
    end

    subgraph Keep["保存"]
        direction LR
        Db[("資料庫")] ~~~ Files["原始檔"] ~~~ Keys["密鑰"]
    end

    Out["回應"]

    Entry --> Read
    Entry --> Direct
    Read --> Out
    Direct --> Out
    Out --> Keep

    style Entry fill:transparent,stroke:#2563EB,stroke-width:1.5px
    style Read fill:transparent,stroke:#D97706,stroke-width:1.5px
    style Direct fill:transparent,stroke:#7C3AED,stroke-width:1.5px
    style Keep fill:transparent,stroke:#059669,stroke-width:1.5px
```

## 端對端時序圖（sequenceDiagram）

```mermaid
---
config:
  look: neo
---
sequenceDiagram
    autonumber
    participant Client as 來源端
    participant API as 接入服務
    participant Store as 資料庫

    Client->>API: 送出請求
    API->>Store: 驗證並落盤

    alt 驗證通過
        Store-->>API: 寫入成功
        API-->>Client: 回傳 200 OK
    else 驗證失敗
        API-->>Client: 回傳違規明細
    end
```

## 實體關聯圖（erDiagram）

```mermaid
---
config:
  look: neo
---
erDiagram
    identities ||--o{ events : "關聯事件"

    identities {
        text shared_id PK "共享代號"
        text display_name "顯示名稱"
    }

    events {
        uuid event_id PK "事件編號"
        text shared_id FK "對應共享代號"
        timestamptz received_at "接收時間"
    }
```

## 狀態機圖（stateDiagram-v2）

```mermaid
---
config:
  look: neo
---
stateDiagram-v2
    [*] --> Pending: 接收事件
    Pending --> Persisted: 檢核通過
    Pending --> Blocked: 檢核失敗
    Persisted --> [*]
    Blocked --> [*]
```

## 品牌靜態雙圖切換（HTML picture）

若圖表需要固定品牌色票而非跟隨主題，於 GitHub Markdown 使用標準 `<picture>` 搭配 `prefers-color-scheme`：

```html
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg">
  <img alt="系統架構圖" src="assets/architecture-light.svg">
</picture>
```
