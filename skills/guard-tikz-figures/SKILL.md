---
name: guard-tikz-figures
description: "把 .qmd／.tex 裡的每張 TikZ 圖單獨編譯（Quarto 專案沿用它的 LaTeX 前置），從 PDF 量出節點、連線與標籤的實際位置，\
  遇到壓疊就列出位置與修法並以非零結束碼擋下；附跨宿主 hook 與建置、pre-push 接法。\
  用於畫或修改 TikZ 的流程圖、狀態與序列圖（標籤壓到菱形或方框、連線穿過方框），\
  修正 check.py 或 hook 回報的 node-overlap、edge-through-node、label-on-node、label-on-arrow、text-overflow 等問題，\
  把每張 TikZ 圖的寬度限制在版心或雙欄的一欄之內，或替用 TikZ 的 LaTeX／Quarto 文件專案接上圖版面檢查時。"
license: MIT
compatibility: 需要 uv（pymupdf、shapely、pyyaml 由腳本的 PEP 723 宣告安裝）與 TeX（xelatex 等，TeX Live、TinyTeX 或 MiKTeX；macOS、Linux、Windows 皆可）；quarto 模式另需 Quarto。
metadata:
  author: elihu0211
---

# TikZ 圖版面守門

`scripts/check.py` 把每張 `tikzpicture` 抽出來單獨編譯，量的是 PDF 裡真正畫出來的方框、線、箭頭和字，所以抓得到原始碼看不出的壓疊；另讀原始碼擋下絕對座標、落在箭頭上的 `pos` 與寫錯的放行註記。守門是畫圖的回饋迴圈，每改一次圖就跑一次。工具自稱 `tikz-guard`：放行註記、快取目錄與暫存檔都用這個名字。

## 先讀

- 消費端 repo 的 `AGENTS.md`：它的建置指令、前置檔與圖的慣例優先於本技能。
- 各規則的量法、例外與修法：[references/rules.md](references/rules.md)；每種壓疊與修法成對的 TikZ 範例：[assets/fixtures/rules.tex](assets/fixtures/rules.tex)。
- 接上建置檢查、pre-push、跨宿主 hook，或需要 CLI 旗標與 JSON 合約：[references/integration.md](references/integration.md)。

## 步驟

1. **照版面原則畫**：照下一節〈怎麼畫才不會壓疊〉寫圖。完成：每個節點都以相對定位或 `fit` 放置，每條線的走向都寫得出從哪個錨點到哪個錨點。
2. **檢查**：`uv run <技能目錄>/scripts/check.py <檔案或目錄>`（純 LaTeX 專案裡沒有自己 `\documentclass` 的 `.tex` 片段加 `--preamble <前置檔>`；無 TeX 環境先跑 `--static-only`）。結束碼：`0` 通過、`1` 圖有問題（訊息含檔案、行號、`\label`、相關節點與修法）、`2` 環境問題（缺 TeX／Quarto 或前置編譯失敗，先修工具鏈，不要改圖硬過）。完成：結束碼 `0`。
3. **逐條修**：依 [references/rules.md](references/rules.md) 改圖的版面，容差保持不動，重跑到結束碼 `0` 且沒有為了過關新增 `% tikz-guard: allow`。完成：結束碼 `0`。
4. **目視**：結束碼 `0` 只代表沒有壓疊；打開建置出的 PDF 看一遍閱讀順序與箭頭方向。完成：每張改過的圖都看過。
5. **接上守門**（每個 repo 一次）：建置檢查、pre-push 與跨宿主 hook 照 [references/integration.md](references/integration.md) 接。完成：故意把一張圖的兩個節點疊在一起，三處都擋得下。

## 怎麼畫才不會壓疊

- **相對定位**：節點用 `positioning`（`below=of a`、`right=8mm of a`），間距集中在 `node distance`；不寫絕對座標。外框用 `fit` 包住所有成員，成員以外的節點放到外框外。`\resizebox` 只做最後縮放，縮放不會讓重疊消失（守門量的是原尺寸）。
- **連線繞開節點**：直線只接相鄰的節點；中間隔著別的節點就用 `-|`／`|-` 經轉折點走外側，例如 `(a.north) -- ++(0,4mm) -| (c.north)`。曲線（`to[out=…,in=…]`、`bend left`）要確認整條弧都不經過第三個節點。兩條線要錯開接點（`.north east`、`.south west`）或轉折位置，不共用同一條通道；從同一個錨點分岔、匯入同一個錨點的共用線段是刻意的，不算疊。
- **標籤放置**：線上的字一律用帶白底的標籤樣式，放在夠長的線段中段（直線 `pos=0.5`；`-|`、`|-` 的 `0.5` 是轉角，用 `0.25` 或 `0.75`），線段長度至少是「標籤寬 ＋ 箭頭長 ＋ 兩側留白」，不夠就拉開節點，不縮字。上下堆疊的節點之間，標籤放線的一側（`right`）並讓垂直段夠長。標籤寫的是目標節點的身分時（角色名、分支名），改成節點的粗體標題，連線不帶字。
- **字放得下**：長句加 `text width` 並以 `\\` 換行；菱形可用的寬度只有外框的一半左右，用 `aspect=2.4` 起跳並保留正的 `inner sep`，判斷句太長就改成兩行。

## 規則碼一覽

量法與修法見 [references/rules.md](references/rules.md)：

- **PDF 量測規則**：`node-overlap`、`edge-through-node`、`label-on-node`、`label-on-label`、`label-on-arrow`、`text-overflow`、`edge-overlap`、`figure-width`（有給寬度上限才查）、`compile`（單獨編譯失敗）。
- **原始碼靜態規則（`--static-only` 可單獨跑）**：`abs-coord`、`pos-near-arrow`、`invalid-allow`。

## 規則

- **修圖，不放寬容差**：守門擋下就改圖。容差與依據在 [assets/tolerances.yml](assets/tolerances.yml)；專案可用 `.tikz-guard.yml` 覆寫（如 `max-width`），但那是使用者對全部圖的要求，不為了讓一張圖過關而改。
- **放行要寫在圖上**：只有刻意的疊放才在 `\begin{tikzpicture}` 上方或圖裡加 `% tikz-guard: allow <規則>  % <原因>`（只放行該圖該規則，格式見 [references/rules.md](references/rules.md)）。
- **圖要能單獨編譯**：守門把每張圖抽出來單獨編，圖依賴的樣式、顏色與巨集都要在前置檔裡；回報 `compile` 而文件本身編得過，就是這個原因。
- 驗證本技能的腳本：`bash scripts/test.sh`。
