# 品牌：色票、字型與 TikZ

Quarto 只會把 `_brand.yml` 套到 HTML 與 Typst 輸出，LaTeX 輸出不會自動套用。濾鏡 `assets/filters/brand-latex.lua` 在編譯時補上這一段，所以色碼與字型名稱只寫在 `_brand.yml`。濾鏡依 Quarto 的位置找品牌檔，依序是專案根的 `_brand.yml`、`_brand.yaml`、`_brand/_brand.yml`、`_brand/_brand.yaml`。

## 字型

`typography` 的三個角色都寫成 CSS 式的字型組「英數字型, 中文字型」；只寫一個字型時，英數與中文都用它：

```yaml
typography:
  fonts:
    - family: Noto Serif CJK TC
      source: system
  base: "Source Serif 4, Noto Serif CJK TC"      # 正文
  headings: "Source Sans 3, Noto Sans CJK TC"    # 標題（KOMA-Script 的標題用 sans）
  monospace: "JetBrains Mono, Noto Sans CJK TC"   # 程式碼裡的中文用無襯線
```

| 品牌 | 填入的 Pandoc 欄位 |
| --- | --- |
| `base` | `mainfont`（第一個）、`CJKmainfont`（第二個，只寫一個就是它） |
| `headings` | `sansfont`、`CJKsansfont`（同上；沒寫就沿用 `base`） |
| `monospace` | `monofont`（第一個）、`CJKmonofont`（第二個；沒寫就用 `base` 的中文字型） |

- 文件或設定自己寫了某個欄位，就照它的；濾鏡只填沒寫的欄位。
- **中文粗體**：濾鏡填中文字型時，也把 `CJKoptions` 設為 `BoldFont=* Bold`。fontspec 會把 `*` 換成各自的家族名稱。不指名時，XeTeX 由作業系統挑粗體字重，同一套 Noto Sans CJK 在 macOS 會挑到 Black，在其他系統可能又不同。字型沒有「<家族> Bold」這個字重時，`doctor.py` 會點名；這時在 `_quarto.yml` 自己寫 `CJKoptions`。
- 字型組只寫一個（英數也用那套中文字型）時，英數的粗體同樣指名「<家族> Bold」（`mainfontoptions`、`sansfontoptions`）；英數另寫一套字型的，照它自己的字重選擇。
- Quarto 1.11 的 LaTeX 範本只讀 `CJKoptions`（套到全部中文字型），`CJKmainfontoptions` 這類鍵會被默默忽略（2026-12-01 於 Quarto 1.11.9 核對 `font-settings.latex`）。
- 字型必須裝在編譯的那台機器上。可變字型（variable font）在 XeLaTeX 不能直接當粗體，要裝靜態字重。

## 色票

每個色票都會寫成 `\definecolor{brand-<名稱>}{HTML}{RRGGBB}`。這些定義排在 `include-in-header` 之後，所以 TikZ 樣式要到 `\AtBeginDocument` 才把它們對應成樣式色。

`tikz-styles.tex` 的語意色與它需要的色票：

| 樣式色 | 色票 | 用途 |
| --- | --- | --- |
| `cBlue`、`cBlueLite` | `blue`（`blue-lite` 可選） | 系統元件、主流程 |
| `cIndigo`、`cIndigoLite` | `indigo` | 認證、安全 |
| `cGreen`、`cGreenLite` | `green` | 成功、內部 |
| `cAmber`、`cAmberLite` | `amber` | 外部、公開、中等警示 |
| `cRose`、`cRoseLite` | `rose` | 錯誤、嚴重警示 |
| `cSlate`、`cSlateLite` | `slate` | 中性、說明 |
| `cInk` | `ink` | 節點文字（取代純黑） |

- 缺主色時，編譯會停在 `Package build-quarto-docs Error: _brand.yml 的 color.palette 缺 <名稱>`，不會默默換成別的顏色。
- 沒寫 `<色族>-lite` 時，淡色取主色 14% 加白，和分層圖技能換算淡底的比例相同。
- 文件正文要用品牌色時，直接寫 `\textcolor{brand-<名稱>}{…}`；只在 TikZ 裡用 `c*` 語意色。

## TikZ 佈局約定（`tikz-layout.tex`）

- 每個 `tikzpicture` 掛 `diagram/layout`（較密用 `diagram/layout/tight`，較疏用 `diagram/layout/loose`）。
- 節點用 `right=of`、`below=of` 這類相對定位，不寫 `at (1.2,3)`。
- 外框用 `\DiagramFit{名稱}{diagram/region-system}{(a)(b)}`，跨欄底條用 `\DiagramSpanBelow`。

`tikz-layout` 檢查守這些原始碼約定；節點、連線與標籤在 PDF 上實際有沒有互壓，由技能 `guard-tikz-figures` 量。
