# 品牌：色票、字型與 TikZ

Quarto 只會把品牌（brand.yml）套到 HTML 與 Typst 輸出，LaTeX 輸出不會自動套用。濾鏡 `assets/filters/brand-latex.lua` 在編譯時補上這一段，所以色碼與字型名稱只寫在品牌檔。濾鏡的值取自 Quarto 已解析的品牌（`quarto.brand`），這個介面的 light／dark 寫法要 Quarto 1.7 以上（2026-12-02 核對 quarto-cli 原始碼：最後一版 1.6 的 v1.6.43 只有單一引數的 `get_color(name)`，第一版 1.7 的 v1.7.29 起是 `get_color(brandMode, name)`）。

## 品牌檔在哪

濾鏡、`doctor.py` 與 `brand-source` 檢查用同一條找法，順序同 Quarto（2026-12-02 於 Quarto 1.11.9 實測）：

1. `_quarto.yml` 頂層的 `brand`；
2. `_quarto.yml` 的 `project.brand`；
3. 都沒寫時，專案根的 `_brand.yml`、`_brand.yaml`、`_brand/_brand.yml`、`_brand/_brand.yaml`，取第一個存在的。

`brand` 的值是相對專案根的路徑，或 `{light: 路徑, dark: 路徑}`（取 light）；`brand: false` 是不用品牌。內嵌在設定裡的品牌定義、文件 frontmatter 自己寫的 `brand` 都不支援：色票名稱要從檔案列出來。

## 字型

`typography` 的三個角色都寫成 CSS 式的字型組「英數字型, 中文字型」：

```yaml
typography:
  fonts:
    - family: Noto Serif CJK TC
      source: system
  base: "Source Serif 4, Noto Serif CJK TC"      # 正文
  headings: "Source Sans 3, Noto Sans CJK TC"    # 標題（KOMA-Script 的標題用 sans）
  monospace: "JetBrains Mono, Noto Sans CJK TC"   # 程式碼裡的中文用無襯線
```

拆法只看位置，不從字型名稱猜哪個是中文：先去掉 `serif`、`sans-serif`、`monospace` 這類 CSS 通用家族，剩下的第一個是英數字型、第二個是中文字型；只剩一個就英數與中文都用它；第三個以後不用（LaTeX 沒有 CSS 那種逐字後備）。所以 `"Source Serif 4, serif"` 的中文也會用 Source Serif 4，要中文字型就寫在第二個。

只寫一套中文字型時，英數也用它。中文字型的西文字形不一定齊：Noto Sans CJK TC 沒有 Ł、ś、Š、ć 這類拉丁擴充字母（2026-12-02 以 fontTools 讀 macOS 上的 NotoSansCJKtc-Regular.otf 字元表核對），文件裡有這類外文人名時，英數那套另寫一套涵蓋它們的字型。哪些字元會缺，`glyph-coverage` 檢查逐字點出（見 [checks.md](checks.md)）。

| 品牌 | 填入的 Pandoc 欄位 |
| --- | --- |
| `base` | `mainfont`（第一個）、`CJKmainfont`（第二個，只有一個就是它） |
| `headings` | `sansfont`、`CJKsansfont`（同上；沒寫就沿用 `base`） |
| `monospace` | `monofont`（第一個）、`CJKmonofont`（第二個；只有一個或沒寫就用 `base` 的中文字型） |

- 沒寫 `base` 時濾鏡不填任何字型欄位。
- 文件或設定自己寫了某個欄位，就照它的；濾鏡只填沒寫的欄位。
- **中文粗體**：濾鏡填中文字型時，也把 `CJKoptions` 設為 `BoldFont=* Bold`，fontspec 會把 `*` 換成各自的家族名稱。不指名時 XeTeX 自己挑粗體字重：Noto Sans CJK TC 不指名時，粗體取到 Black（2026-12-02 於 macOS、TinyTeX 的 XeLaTeX 實測，以 pdffonts 看嵌入的字型；其他系統未實測）。字型沒有「<家族> Bold」這個字重時，`doctor.py` 會點名；這時在 `_quarto.yml` 自己寫 `CJKoptions`。
- 字型組只有一個（英數也用那套中文字型）時，英數的粗體同樣指名「<家族> Bold」（`mainfontoptions`、`sansfontoptions`）；英數另寫一套字型的，照它自己的字重選擇。
- Quarto 1.11 的 LaTeX 範本只讀 `CJKoptions`（套到全部中文字型），`CJKmainfontoptions` 這類鍵會被默默忽略（2026-12-01 於 Quarto 1.11.9 核對 `font-settings.latex`）。
- 字型必須裝在編譯的那台機器上。可變字型（variable font）可能套不上粗體：Source Sans 3 的可變字型版（`SourceSans3[wght].ttf`）在 XeLaTeX 裡的粗體仍印成 Regular（2026-12-02 於 macOS、TinyTeX 的 XeLaTeX 實測），裝靜態字重就沒有這個問題。

## 色票

每個色票都會寫成 `\definecolor{brand-<名稱>}{HTML}{RRGGBB}`，值要寫成 `#RRGGBB` 或 CSS 縮寫 `#RGB`（展開成六位）；其他寫法（`rgb()`、顏色名稱）不會定義，濾鏡會在編譯訊息裡點名。這些定義排在 `include-in-header` 之後，所以 TikZ 樣式要到 `\AtBeginDocument` 才把它們對應成樣式色。

`tikz-styles.tex` 的語意色與它需要的色票：

| 樣式色 | 色票 | 用途 |
| --- | --- | --- |
| `cBlue`、`cBlueLite` | `blue` | 系統元件、主流程 |
| `cIndigo`、`cIndigoLite` | `indigo`，沒有就用 `purple` | 認證、安全 |
| `cGreen`、`cGreenLite` | `green` | 成功、內部 |
| `cAmber`、`cAmberLite` | `amber`，沒有就用 `orange` | 外部、公開、中等警示 |
| `cRose`、`cRoseLite` | `rose` | 錯誤、嚴重警示 |
| `cSlate`、`cSlateLite` | `slate` | 中性、說明 |
| `cInk` | `ink` | 節點文字（取代純黑） |

- `purple`、`orange` 是分層圖技能的色族名稱，同一份品牌檔兩邊都能用。
- 缺主色（連備援也沒有）時，編譯會停在 `Package build-quarto-docs Error: _brand.yml 的 color.palette 缺 <名稱>`，不會默默換成別的顏色。
- 每個淡色 `c*Lite` 取 `<色票>-lite`（如 `blue-lite`）；沒寫時取主色 14% 加白，和分層圖技能換算淡底的比例相同。
- 文件正文要用品牌色時，直接寫 `\textcolor{brand-<名稱>}{…}`；只在 TikZ 裡用 `c*` 語意色。

## TikZ 佈局約定（`tikz-layout.tex`）

- 每個 `tikzpicture` 掛 `diagram/layout`（較密用 `diagram/layout/tight`，較疏用 `diagram/layout/loose`）。
- 節點用 `right=of`、`below=of` 這類相對定位，不寫 `at (1.2,3)`。
- 外框用 `\DiagramFit{名稱}{diagram/region-system}{(a)(b)}`，跨欄底條用 `\DiagramSpanBelow`。

`tikz-layout` 檢查守這些原始碼約定；節點、連線與標籤在 PDF 上實際有沒有互壓，由技能 `guard-tikz-figures` 量。
