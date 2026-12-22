# Mermaid 現代圖表範本與語意邊框參考

範本都不寫主題、填色與字色，只替 `subgraph` 設透明底與語意色邊框。

## 目錄

- [語意邊框色票](#語意邊框色票)
- [分層系統架構圖（flowchart LR）](#分層系統架構圖flowchart-lr)
- [分層帶狀（flowchart TB、層內 LR）](#分層帶狀flowchart-tb層內-lr)
- [端對端時序圖（sequenceDiagram）](#端對端時序圖sequencediagram)
- [實體關聯圖（erDiagram）](#實體關聯圖erdiagram)
- [狀態機圖（stateDiagram-v2）](#狀態機圖statediagram-v2)
- [品牌靜態雙圖切換（HTML picture）](#品牌靜態雙圖切換html-picture)

## 語意邊框色票

專案有 `_brand.yml` 就取 `color.palette` 的對應色票（專案命名不同時取語意相同的那個），沒有才用下表的預設值。色碼只用在 `stroke`，而且對白底 `#ffffff` 與深底 `#0d1117`（GitHub 深色主題的底色）的對比都要在 3:1 以上（[WCAG 2.2 SC 1.4.11](https://www.w3.org/TR/WCAG22/#non-text-contrast) 對圖形的下限）；品牌色太深或太淺時改取同色系的中間明度。

| 用在 | 品牌色票 | 預設值 |
| --- | --- | --- |
| 外部來源、閘道、邊緣設備、警告 | `amber` | `#D97706` |
| API、接入層、核心儲存 | `blue` | `#2563EB` |
| 推論、領域邏輯 | `purple` | `#7C3AED` |
| 協同服務、輸出、通過狀態 | `green` | `#059669` |
| 既有系統、規劃中的項目（加 `stroke-dasharray: 5 5`） | `slate` | `#64748B` |

預設值是 [Tailwind CSS v3 色票](https://v3.tailwindcss.com/docs/customizing-colors)的 amber-600、blue-600、violet-600、emerald-600 與 slate-500（2026-12-22 核對）。

## 分層系統架構圖（flowchart LR）

各層內部由上而下排，層與層之間由左而右。三件事決定層內排不排得出想要的方向（[Mermaid flowchart〈Direction in subgraphs〉](https://mermaid.js.org/syntax/flowchart.html#direction-in-subgraphs)；2026-12-22 以 Mermaid 11.12、12.3、13.0 與 Pele 1.13.0 實際繪製確認）：

- 跨層連線接 subgraph 本身（`Sources --> Ingress`）。連進內部節點，該層的 `direction` 就失效。
- 每個 subgraph 都寫明 `direction`。沒寫時的預設方向各版本不同。
- 層內彼此沒有連線的節點不照 `direction` 排（多數版本排成與它垂直的一列）；用不可見的 `~~~` 串起來，方向與順序就固定。

frontmatter 只在預設間距太鬆或太擠時才加，這張圖示範寫法。

```mermaid
---
config:
  flowchart:
    nodeSpacing: 28
    rankSpacing: 46
---
flowchart LR
    subgraph Sources["來源層"]
        direction TB
        App["企業系統（REST）"] ~~~ Edge["邊緣閘道（MQTT）"]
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

```mermaid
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
stateDiagram-v2
    [*] --> Pending: 接收事件
    Pending --> Persisted: 檢核通過
    Pending --> Blocked: 檢核失敗
    Persisted --> [*]
    Blocked --> [*]
```

## 品牌靜態雙圖切換（HTML picture）

圖表必須呈現精確品牌色、不能跟隨主題時，輸出深／淺兩張 SVG，以 `<picture>` 切換：

```html
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg">
  <img alt="系統架構圖" src="assets/architecture-light.svg">
</picture>
```
