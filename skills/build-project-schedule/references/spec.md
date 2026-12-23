# `schedule.yml` 欄位

`uv run schedulestyle schema` 印出 JSON Schema，可讓編輯器即時標錯。沒列在這裡的鍵一律報錯。

## 最上層

| 欄位 | 必填 | 說明 |
| :--- | :--- | :--- |
| `title` | 是 | 專案名稱，四張工作表的標題 |
| `as-of` | 是 | 狀態的基準日 |
| `outputs` | 是 | `xlsx` 必填、`markdown` 選填；路徑相對規格所在目錄 |
| `week-label` | 否 | 週次用週幾標示：`mon` 到 `fri`，預設 `thu` |
| `note` | 否 | 標題下的說明，預設不顯示 |
| `decider` | 否 | 進度總覽列出這個角色的待決事項，預設「主管」；空字串就不出現這一區 |
| `milestones` | 是 | 依日期排列 |
| `tasks` | 是 | 甘特圖的工作項目 |
| `holidays`、`weeks`、`decisions` | 否 | 假期、每週計畫、待定案事項 |

## 清單項目

| 清單 | 欄位 |
| :--- | :--- |
| `milestones` | `id`、`title`、`stream`（要有工作使用）、`date`、`outcome`；選填 `owner`、`done` |
| `tasks` | `stream`、`title`、`owner`、`start`、`end` |
| `holidays` | `title`、`start`、`end` |
| `weeks` | `week`（該週任一天）；選填 `work`（清單）、`deliver`、`needs`、`status`、`note` |
| `decisions` | `title`、`due`、`owner`；選填 `kind`、`suggestion`、`impact`、`result` |

`holidays` 只用來跳過放假日，產物不列出：週次日期碰到假日改用同週的工作日，整週放假的週不出現。\n\n`needs` 整份都沒填時，每週計畫不出現「需要誰配合」欄。

`status` 是 `未開始`、`進行中`、`完成`、`落後`。沒寫的週照樣列出，狀態是 `未開始`。

## 里程碑狀態怎麼算

依序判斷：`done` → 完成；日期已過 → 逾期；上一個里程碑之後到本里程碑那週有任何一週 `落後` → 落後；有 `進行中` 或 `完成` → 進行中；否則未開始。

Excel 的「還有幾天」與「逾期」用 `TODAY()`，開檔當天自己更新；其餘內容以建置時的規格為準。Markdown 的狀態是 `as-of` 當天的值。
