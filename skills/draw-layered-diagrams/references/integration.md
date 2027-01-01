# 接上規格與 PNG 檢查

## 編輯與收尾時

接線交給 `dispatch-skill-hooks` 技能：裝進專案後，取得使用者同意再執行它的 `scripts/hook.py --install`，每個宿主的設定檔、事件名與輸出格式都由它處理。本技能要在哪些時機檢查，宣告在 [`../host-hook.json`](../host-hook.json)。

- **編輯後**預設只執行純 CPU 的 `--check`（不開瀏覽器、不中途覆寫工作樹的 PNG）。被改的檔是不是規格，和 `draw.py` 找目錄時用同一個判斷（頂層有 `bands` 鍵的 `.yml`／`.yaml`）。
- **收尾時**檢查工作樹改動過的規格與 PNG 新鮮度（只改或刪掉 PNG 時，查同名的 `.yml`／`.yaml` 規格）；`_brand.yml`／`_brand.yaml` 有變更或刪除時驗整個專案。
- 規格沒過守門或 PNG 過期就交回 agent 修；找不到 uv、瀏覽器截圖失敗這類執行環境問題只警告，不擋編輯。
- 整次檢查的上限照 `host-hook.json` 宣告的時限，hook 提早幾秒收工，逾時以警告收場而不是被砍掉；直接執行時是 600 秒，`--timeout SEC` 只能再縮短。`--files PATH...` 不讀 stdin、直接檢查這些檔。

## pre-push 與 CI

在 `.pre-commit-config.yaml` 加入，CI 直接跑同一個指令：

```yaml
repos:
  - repo: local
    hooks:
      - id: layered-diagrams-check
        name: 分層圖規格與 PNG 新鮮度檢查
        entry: uv run --quiet --no-project .agents/skills/draw-layered-diagrams/scripts/draw.py --check --verify-png .
        language: system
        pass_filenames: false
        always_run: true
        stages: [pre-push]
```

給目錄 `.`、不讓 pre-commit 傳檔名：`draw.py` 會把點名給它的每個 YAML 都當規格驗，`_brand.yml` 這類別的 YAML 傳進去會被報成規格錯；給目錄時它只挑頂層有 `bands` 的檔。`always_run` 讓只刪 PNG 或只改品牌的推送也驗得到。

## 一次處理多份規格

`PATH` 可以給多個規格檔或目錄；目錄會遞迴找頂層有 `bands` 鍵的 `.yml`／`.yaml`，隱藏目錄與 `node_modules` 不看。結束碼取各份之中最大的；目錄裡沒有規格時印一行提示、以 `0` 結束。`-o` 與 `--svg` 只能配一個規格檔。

- 守門：`uv run <技能目錄>/scripts/draw.py --check --verify-png <目錄>`，不需要瀏覽器。引擎更新可能讓守門變嚴或畫面改變，所以規格、PNG、品牌（`_brand.yml`）或引擎任一改動都驗整個目錄，不只驗改到的檔案。
- 改規格途中只用 `--check`：這時 PNG 本來就還沒重畫。
- 全部重畫：`draw.py <目錄>`。

### `--verify-png`

畫圖時引擎把整頁內容的 SHA-256 寫進 PNG 的 `tEXt` 區塊；`--verify-png`（要配 `--check`）重組目前的內容來比對，預設比對規格旁的同名 `.png`（單一規格可用 `-o` 指定）。下列情形以 `png` 擋下：沒有這張 PNG、不是 PNG、沒有指紋（不是這個引擎畫的，或被其他工具改寫過），或指紋不符（改了規格沒重畫，或引擎更新讓畫面改變）。指紋只看內容，不看截圖的機器與倍率。會移除中繼資料的壓縮工具不要用在這些 PNG 上。
