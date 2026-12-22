# 文件檢查

`doclint.py` 是唯一的入口：`uv run scripts/doclint.py [路徑…] [--stage source|pdf|all] [--only 名稱,…] [--json] [--list]`。

## 目錄

1. [對象、層與輸出](#對象層與輸出)
2. [檢查一覽](#檢查一覽)
3. [產物層怎麼找 PDF](#產物層怎麼找-pdf)
4. [設定](#設定)
5. [門檻](#門檻)
6. [專案自己的檢查](#專案自己的檢查)

## 對象、層與輸出

- **對象**：每個路徑都往上找到所屬的文件庫，再整庫檢查。跨檔的檢查（連結、章節引用、文獻鍵、浮動體）不會因為只給一份檔案而漏看別份。給的目錄不屬於任何庫時（如專案根），就檢查它底下的全部文件庫。給的是設定檔時，檢查它影響的庫：`_quarto.yml`、品牌檔與書目檔（`.bib`）是整個專案，`_metadata.yml` 是它所在目錄底下的庫。給的路徑有些已刪除（hook 的檔案清單常見）時只略過那幾個；全部都不存在才算路徑打錯，回結束碼 2。一批路徑裡有分屬幾個 Quarto 專案的，各專案分開查（庫名前面加上專案目錄）。不屬於任何專案的 `.qmd`／`.md`（如 repo 根的 `README.md`）略過並在 stderr 說明；其他不屬於任何專案的路徑（書目檔、目錄），以及目前目錄的上下都沒有專案時的任何路徑，回 2，但不影響同一批其他路徑的檢查。收在隱藏或非內容目錄裡的另一個 Quarto 專案（如技能附的範本）不算在內：直接給它的路徑（hook 的檔案清單）會略過並在 stderr 說明，要檢查它就到那個目錄裡執行。判斷以目前工作目錄所在的專案為準，所以在隱藏目錄下的 worktree 裡工作照常檢查。
- **層**：沒給 `--stage` 時只跑來源層（不需要 PDF，適合 push 前跑）；給了 `--only` 就跑那幾支，不論哪一層。`--stage pdf` 讀編好的 PDF。`--stage` 與 `--only` 都給、而某支檢查不在那一層時回 2，不會什麼都不跑就通過。
- **結束碼**：0 通過｜1 內容違規｜2 跑不起來，例如路徑或設定錯、PDF 沒產出或比來源舊、缺外部工具、檢查本身出錯。
- **JSON**：`--json` 印出一個陣列，每個結果都是同一個形狀：`check`、`library`（相對專案根）、`ok`、`summary`（通過時的一句話）、`blocked`（跑不起來的原因）、`skipped`（前提不成立而沒跑的原因）與 `findings`（每筆 `file`、`line`、`message`）。入口本身就跑不起來時（路徑、設定），陣列裡是一筆 `check` 為 `doclint` 的結果。

## 檢查一覽

| 名稱 | 層 | 守什麼 | 前提（不成立就略過） |
| --- | --- | --- | --- |
| `links` | source | Markdown 連結、圖片、include 與 `\href` 的相對路徑指向存在的檔案（從主檔所在目錄算，見表後說明）；正文裡沒有 Quarto 不會展開的 include；展示用路徑（`\texttt{}`、行內程式碼裡的 `.qmd`／`.md`）可相對任一上層或文件庫；連結文字等於目標 `title`（可省略開頭短代號）；`§N` 是目標實有的節 | 無 |
| `forbidden-chars` | source | 西文與中文字型多半都缺的字元（○、圓圈數字、狀態 emoji）；不需要字型就能查，沒有品牌檔的專案與沒裝字型的 CI 靠它 | 無 |
| `glyph-coverage` | source | 每個字元都在 XeLaTeX 會交給它的品牌字型裡：照 xeCJK 預設分類分給英數或中文字型，正文、標題、程式碼各用 `base`、`headings`、`monospace`；書目檔會印出的欄位一併比對（LaTeX 重音巨集先轉成 Unicode）；數學式、註解與圖表圍欄不算 | 專案有品牌檔且寫了 `typography.base`，品牌字型裝在這台機器 |
| `punctuation` | source | 中文字後緊接的 `, ; : (` 用全形；`.md` 的程式碼不算 | 無 |
| `section-numbering` | source | `## N.` 連續不重複、順序正確；`\ref`／`\cref` 與 Quarto 交叉引用（`@sec-x`、`@fig-x` 等）都有錨點；散文 `§N`、短代號 `\texttt{03-05} §4` 與 `《篇名》§N` 指到實有的節（短代號與篇名可跨庫）。raw LaTeX 圍欄裡的 `\S N` 同 `§N`，`《篇名》\S N` 寫在哪裡都驗 | 無 |
| `unparsed-markdown` | source | 不會被解析、原樣印出的 Markdown：raw LaTeX 圍欄裡的連結與粗體；正文裡清單或標題前少空行、`**` 沒成對、行內程式碼或數學式沒收尾、散文千分位 `1{,}234` | 正文部分要有 Quarto 內附或 PATH 上的 pandoc（沒有時只查圍欄） |
| `algorithm-comments` | source | algorithm2e 的 `\tcp*{}` 沒有多出只有行號的空行：單行條件（`\lIf` 等）裡與後面的要帶 `[f]`，後面不接 `\;` | 無 |
| `cjk-line-break` | source | 兩個中文字之間沒有原始檔換行（正文與 raw LaTeX 圍欄），否則 PDF 多一個空白 | 庫以 xelatex 編 PDF |
| `table-columns` | source | 文字欄用 `X`、`p{}` 換掉、`\hsize` 係數配平、l/c/r 欄總寬有上限、l/c/r 欄裡不寫沒有作用的 `\newline` | 無 |
| `table-template` | source | 表格型別、標題位置與跨頁機制合模板 | 無 |
| `tikz-layout` | source | 每張圖掛 `diagram/layout`，不寫 `at (1.2,3)` 這類數值絕對座標 | 無 |
| `mermaid` | source | Mermaid 圖支援深淺色、不寫死色碼 | 無 |
| `brand-source` | source | 字型與色碼只寫在品牌檔：Quarto 套到本庫的各層設定與文件 frontmatter 不寫 `mainfont` 這類欄位，正文不寫 `\definecolor`、`\setmainfont`、`\setCJKmainfont` 這類指令 | 專案有品牌檔（找法見 [brand.md](brand.md)） |
| `citations` | source | `[@key]` 都在文件吃得到的書目檔；不手寫作者年份；raw LaTeX 區塊裡的引用不會被處理 | 庫或其中的文件有 `bibliography` |
| `doc-type` | source | frontmatter `type` 是庫宣告的詞彙；`paper-type` 的文件要有文獻與編號章節；`_` 開頭的片段不驗 | 庫宣告了 `types` |
| `layout` | pdf | 表格欄被壓成一兩字寬、內容印到紙外（跨在紙張邊緣的字；整個落在紙外的字 `pdftotext` 不輸出） | 庫編 LaTeX PDF，引擎是 xelatex 或 lualatex |
| `float-adjacency` | pdf | 沒有交叉引用的圖表和導入它的段落在同一頁 | 同上 |

`cjk-line-break` 的前提是 Quarto 的 LaTeX 範本以 `space` 選項載入 xeCJK；專案前置已改回 `\xeCJKsetup{CJKspace=false}` 的，在 `doc-lint.skip` 略過它。故意要印出 Markdown 記號時照 Markdown 寫反斜線跳脫，`unparsed-markdown` 不報。

不適用的檢查寫進該庫的 `doc-lint.skip`。`skip` 裡寫了不存在的檢查名稱，回結束碼 2，不會默默忽略。

- **路徑從哪裡算**：片段的內容原樣併進主檔，所以 include、Markdown 連結、圖片與 raw LaTeX 的 `\href`、`\includegraphics`，相對路徑一律從主檔所在目錄算，寫在片段裡的（不論第幾層）也一樣（Quarto 1.11.9，2026-12-22 以 HTML 與 XeLaTeX 實際編譯及它的原始碼核對）。所以 `a.qmd` include 的 `_parts/_q.qmd` 要用同目錄的 `_r.qmd` 或 `x.png` 時，寫 `_parts/_r.qmd`、`_parts/x.png`。
  - 開頭是 `/` 的從專案根算，只限 include、Markdown 連結與圖片。raw LaTeX 的路徑 Quarto 不改寫，`\href{/…}` 在 PDF 裡是檔案系統的絕對路徑，`links` 一律當死連結。
  - 片段印在幾份文件裡，就要從每一份的目錄都找得到；由不同目錄的主檔共用的片段，用 `/` 開頭最省事。
  - 主檔只在同一個文件庫裡找；庫裡沒有文件 include 的片段，從它自己的目錄算，等於把它當主檔編譯。
  - `\includegraphics` 不由 `links` 驗：找不到圖時 XeLaTeX 會讓編譯失敗。
  - 主檔在程式碼圍欄裡 include 片段來展示原始碼時，片段裡的連結也照「印在主檔裡」驗，不分辨它只是展示。
- **哪些 include 會展開**：單獨成行、寫成 `{{< include 路徑 >}}`（`<` 之後與 `>` 之前各有空白）的才會；路徑可加引號，含空白時必須加（Quarto 1.11.9，2026-12-22 同上核對）。
  - 程式碼圍欄與多行 HTML 註解裡單獨成行的照樣展開，目標不存在就編不過，所以 `links` 也驗。要示範寫法就用三個大括號 `{{{< include 路徑 >}}}`。`{shortcodes=false}` 的圍欄只在主檔裡有效，而且不能併寫別的屬性。
  - 沒有文件 include 的 `.md`，圍欄裡的當示範、不驗：README、AGENTS、CLAUDE（含 `.local`）與 `*.llms.md` Quarto 不編譯，其他 `.md` 看專案的 `project.render`。
  - 前後還有字、放在 `- ` 或 `> ` 後面、空白寫法不對的，片段的內容不會出現，印出來的是短代碼原文，在清單與引言裡連警告都沒有。`links` 會報出來。
  - 後面還有字、但那一行以另一個短代碼收尾的（`{{< include a.qmd >}} 結論 {{< pagebreak >}}`），include 照樣展開，後面的字與短代碼全丟掉，沒有警告。`links` 也報，圍欄裡的一樣。
  - 片段互相 include 繞成一圈時 Quarto 編譯失敗，但訊息多半只有 `Maximum call stack size exceeded`；`links` 會指出是哪幾行。
- **錨點的範圍**：交叉引用以同一份 PDF 為範圍。主檔 include 進來的片段與主檔彼此引用得到；沒 include 某個片段的文件引用它的錨點，算懸空。錨點可以是 `\label{}`、Pandoc 屬性 `{#id}`（標題、區塊、圖、表、式），或程式碼區塊的 `{#lst-x}` 與 `#| label: fig-x`。
- **書目的範圍**：照 Quarto 的合併方式，專案 `_quarto.yml`、各層 `_metadata.yml` 與文件 frontmatter 的 `bibliography` 串在一起（各自相對宣告處的目錄，清單裡每一份都算）；文件自己 frontmatter 的書目只算那份文件和它 include 的片段（2026-12-22 以實際編譯核對）。片段印在幾份文件裡，就要在每一份都查得到。
- **Quarto 交叉引用的型別**：Quarto 內建的（圖表、式、節、callout、定理與證明類），加上專案、庫或文件以 `crossref.custom` 自訂的 `key`；文件宣告的也適用於它 include 的片段。`@` 接這些前綴的是交叉引用、不是文獻。內建清單在 `scripts/lint/quarto_facts.py`，測試會拿它和安裝的 Quarto 比對。

## 產物層怎麼找 PDF

- **適用的庫**：最近一層寫了 `format` 的設定決定庫的輸出格式（Quarto 不把上層的格式清單疊上來），其中有 `pdf` 才驗；引擎取最近的 `pdf-engine`，沒寫就是 Quarto 的預設（`scripts/lint/quarto_facts.py`，同樣由測試比對）。只看專案與目錄層的設定，文件 frontmatter 自己改的格式不算。
- **位置**：`project.output-dir`（沒寫就在來源旁）加上來源相對專案根的路徑；frontmatter 的 `output-file` 會改檔名。名稱以 `_` 開頭的片段不會單獨編譯，它的內容出現在 include 它的文件裡。沒人 include 的片段回 2，因為沒有 PDF 可驗。PDF 沒產出或比來源舊時也回 2：拿過期的產物驗，全綠也不算數。
- **接在 post-render 時**：Quarto 把這次編出的檔案列在環境變數 `QUARTO_PROJECT_OUTPUT_FILES`（[Quarto 文件](https://quarto.org/docs/projects/scripts.html)，2026-12-22 核對）。有這個變數時，產物層只驗列在裡面的 PDF，這次沒編到的庫標為略過；只編一份文件時，別份還沒編不會讓 render 失敗。Quarto 改用檔案傳清單（`QUARTO_USE_FILE_FOR_PROJECT_OUTPUT_FILES`）時沒有這個變數，就照常驗全部。
- **要的工具**：`pdftotext`；`layout` 另用同屬 poppler 的 `pdfinfo` 讀頁面旋轉角度。

## 設定

| 位置 | 鍵 | 意思 |
| --- | --- | --- |
| 文件庫 `_metadata.yml` 的 `doc-lint` | `types`、`paper-type`、`skip` | 文體詞彙、須有文獻的文體、略過的檢查 |
| 專案 `_quarto.yml` 的 `doc-lint` | `extra-checks` | 專案自己的檢查模組目錄 |
| | `link-ignore` | 連結例外清單檔：一行一個目標，結尾 `/` 的是前綴，`#` 起是註解 |
| | `exclude-dirs` | 再加的非內容目錄名稱（預設已有 `references`、`assets`、`_assets`、`scripts`、`_output`、`.quarto`、`.venv`、`node_modules`、`.git` 與常見快取目錄） |
| | `short-code` | 文件短代號的正規表示式，預設 `\d{2}-(?:\d{2}\|A\d)` |
| | `root-library` | `true` 時專案根本身就是文件庫（單層專案），這時 `types`、`paper-type`、`skip` 也寫在這裡。沒寫 `root-library: true` 卻寫了這三個鍵，回 2 |
| 專案 `_quarto.yml` 或文件庫 `_metadata.yml` 的 `doc-lint` | `thresholds` | 覆寫檢查門檻（見下節）；文件庫的蓋過專案的 |

設定以 YAML 讀取，`_metadata.yml` 與 `_metadata.yaml` 都認。寫了未知的鍵、型別錯、或同一層有重複的鍵，都回 2，不猜測。`bibliography`、`format` 與 `pdf-engine` 是 Quarto 自己的鍵，照上面兩節說的 Quarto 規則讀。

## 門檻

各檢查的判定門檻與比對窗格（表格欄寬上限、字級換算比例、tabularx 列數上限、找 caption 的範圍、文獻至少幾處、手寫引用的作者長度、§N 與連結的距離、壓扁的判定、浮動體指紋長度、頁差與搜尋行數）寫在技能的 `scripts/lint/thresholds.yml`，每個值的理由寫在同一份檔案裡，程式碼不寫死；語法格式（如 arXiv 編號的位數）與訊息摘錄的長度不算門檻。預設值以 13pt 字級、A4 公文版心校準；字級或版心不同的庫在自己的 `_metadata.yml` 覆寫，整個專案都不同時寫在 `_quarto.yml`：

```yaml
doc-lint:
  thresholds:
    table-columns:
      bare-columns-max: 52        # 12pt、版心較寬：l/c/r 欄放得下更多字
      font-size-ratio:
        small: 0.92               # 對照表逐鍵合併，沒寫的沿用預設
```

- 只能覆寫預設檔列出的檢查與鍵，型別要相同；寫錯鍵名或型別回 2，不默默沿用預設。
- 門檻是校準值，不是放行違規的開關：違規先改內容；只有版心或字級不同、預設值確實不適用時才覆寫，並在同一行註解寫理由。

## 專案自己的檢查

在 `extra-checks` 指的目錄放 `.py` 模組，介面和技能附的檢查相同：

```python
"""每個庫都要有 README.md。"""   # 第一行是 --list 的說明
from lint.finding import Finding, Result, label

NAME = "readme"          # 不得和既有檢查重名
STAGE = "source"         # source 或 pdf
SCOPE = "library"        # library 逐庫（預設）；project 整個專案跑一次
HINT = "  補上 README.md。"


def run(root, args=None):
    res = Result(NAME, label(root))
    if not (root / "README.md").is_file():
        res.findings.append(Finding("缺 README.md", root))
    return res
```

`run` 的 `args` 是 `doclint` 解析好的命令列引數；技能附的檢查用不到，介面仍保留它。幾支檢查共用的函式放在同目錄、名稱以 `_` 開頭的模組（如 `_repos.py`），檢查以 `import _repos` 取用；`_` 開頭的不當檢查載入。

專案自己的檢查從 `lint.finding` 匯入共用的東西：

| 名稱 | 用途 |
| --- | --- |
| `Finding`、`Result`、`label` | 違規、結果與輸出用的庫名 |
| `read_text`、`frontmatter` | 讀檔（非法 UTF-8 丟 `Blocked`）與讀 frontmatter |
| `sources`、`markdown_sources` | 庫裡的 `.qmd`，與 `.qmd`＋`.md` |
| `library_root`、`libraries_in`、`nearest_library`、`declares_library`、`is_entry` | 找庫與判定庫的規則 |
| `project_root`、`project_config`、`config` | 專案根、專案層設定、庫的設定 |
| `pdf_for` | 來源對應的 PDF 位置 |
| `Blocked`、`ConfigError` | 跑不起來、設定讀不懂（都回 2） |
| `LIBRARY_MARK`、`NON_CONTENT_DIRS` | 庫設定檔的慣用名稱與預設的非內容目錄 |

檢查丟出 `Blocked`、`ConfigError` 或任何例外都回 2，不會冒充內容違規。模組缺 `NAME`、`STAGE`、`HINT`、`run`，或名稱重複時，整個 `doclint` 都會停下。
