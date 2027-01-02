# 寫作排版模板

封面版型由專案的 `doc-template.layout.cover-style` 決定（見 [setup.md](setup.md)）；規格書專案建議用 `spec`。

| 文件類型 | 模板 | 骨架重點 |
| :--- | :--- | :--- |
| API 參考 | [reference.qmd](../assets/templates/reference.qmd) | 總覽 → 快速開始 → 端點 → 資料格式 → 錯誤處理 |
| 業務規格（精煉 DDD／契約） | [business-spec.qmd](../assets/templates/business-spec.qmd) | 範圍與領域邊界 → 角色與決策權 → 狀態機與業務流程 → 業務規則與不變式 → 例外、降級與限制 → 驗收準則 → 業務迭代與待確認事項 |
| 架構規格（arc42／ADR） | [architecture-spec.qmd](../assets/templates/architecture-spec.qmd) | 讀者與範圍 → 結論與關鍵取捨 → 脈絡與邊界 → 元件切分與介面契約 → 資料與執行期設計 → 品質與風險 → 決策紀錄 → 未決事項 |

## 寫作

- 每章第一句就是結論或讀者要做的事，不寫「本章將介紹」。
- 並列的事實放表格；有先後的步驟放編號清單；指令與回應放程式碼區塊，要能直接複製。
- 一件事只寫一處，其他地方指過去。
- 業務規格寫清「不變式」與可驗證的「Given—When—Then 驗收準則」；錯誤表寫到「呼叫端怎麼做」，不只解釋錯在哪。
- 規則與決策的編號一經討論不重用；變更時補進迭代紀錄或新增一筆決策。

## 排版

- 全部靠左，不置中、不用左右對齊硬撐字距。
- 不用色塊與膠囊標籤；層次靠字級、字重、`0.4pt` 細線與留白。跨載體的編輯排版與反 AI 味審查見 `design-editorial-visuals`。
- 規則識別碼用 `\SpecRule{ID}`，低調重點區塊用 `\begin{speccallout}[標題]...\end{speccallout}`。
- 表格欄位建議控制在四欄以內（狀態轉移與驗收準則等必要欄位除外），長字串（網址、路徑）放獨立一欄或改用程式碼區塊。
