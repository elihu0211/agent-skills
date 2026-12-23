# 接上自動建置與檢查

引擎怎麼接進專案（path 依賴，不另複製）見 [SKILL.md](../SKILL.md)〈流程〉第 1 步。

## 目錄

- [hook 做的事](#hook-做的事)
- [編輯與收尾時](#編輯與收尾時)
- [pre-commit 與 CI](#pre-commit-與-ci)
- [交付檔有沒有過期](#交付檔有沒有過期)

## hook 做的事

被改到的檔案若是簡報規格（最上層有 `slides:` 的 YAML），就建置到暫存檔，跑規格驗證、版面溢出、零折行與白話命名檢查。

- **違規清單由引擎給**：hook 逐行轉述建置結果的 `issues`（`deckstyle build --json`），不自己認得各項檢查，所以檢查項目增減時 hook 不必改、也不會漏報。
- **只管 YAML 規格**：在程式裡組規格的專案（沒有 `deck.yml`）不會觸發 hook；它的建置腳本用 `deckstyle.pipeline.build` 取得同一組檢查（見 [engine.md](engine.md)〈從程式建置〉），測試以 `--check` 或 `pipeline.check` 擋過期交付檔。
- **只檢查專案自己的簡報**：本技能目錄裡的範例與測試規格不檢查（`npx skills update` 會改到它們，pre-commit 因此收到這些檔名），點開頭的目錄（如 `.agents/skills/`）與 `node_modules`、`_output` 裡的 YAML 也略過。
- **在哪個環境建置**：規格往上第一個依賴 `deckstyle` 的 `pyproject.toml` 所在的專案，以 `uv run --frozen` 執行：照專案的 `uv.lock` 跑、不改寫它；專案沒有 `uv.lock` 時 hook 不建置，當成環境問題回報（在該目錄跑 `uv lock`）。找不到這樣的專案才用本技能附的引擎（`uv run --isolated`，不在技能目錄留下環境或鎖定檔）。
- **會執行專案的程式**：規格宣告了 `facts: 模組:函式` 時，建置會匯入並呼叫那個函式（見 [declarations.md](declarations.md)），它做什麼 hook 不管；只在信任的專案接上這個 hook。
- **收尾（`--stop`）不重跑沒變的規格**：依賴指紋（規格文字、引擎程式碼與 `design.yml`、專案的 `pyproject.toml` 與 `uv.lock`、往上的品牌與分層設定、規格以 `image:` 引用的圖片）和上次通過時相同就略過；宣告 `facts` 的規格每次都重建，供值函式讀哪些資料 hook 看不到。

## 編輯與收尾時

接線交給 `dispatch-skill-hooks` 技能：裝進專案後，取得使用者同意再執行它的 `scripts/hook.py --install`，每個宿主的設定檔、事件名與輸出格式都由它處理。本技能要在哪些時機檢查，宣告在 [`../host-hook.json`](../host-hook.json)。徵求同意時一併說明 `facts` 函式會被執行（見上）。

整次檢查的上限照 `host-hook.json` 宣告的時限，hook 提早幾秒收工、自己回報逾時，不會被砍掉；直接執行（pre-commit、命令列）時是 240 秒。`--timeout` 只能再縮短。

## pre-commit 與 CI

```yaml
repos:
  - repo: local
    hooks:
      - id: deckstyle
        name: 簡報規格建置與版面檢查
        entry: uv run --quiet .agents/skills/build-tech-deck/scripts/hook.py --adapter plain --files
        language: system
        types: [yaml]
```

pre-commit 把這次涉及的 YAML 檔名接在 `--files` 後面，一次可能好幾份；hook 依內容挑出規格（檔名不必叫 `deck.yml`），逐份檢查後一起回報。結束碼：0 通過，1 有規格沒過（訊息點名是哪一份），2 執行環境有問題（找不到 uv、專案沒有 `uv.lock`、逾時）。CI 與命令列跑同一行，後面接規格路徑。

全域安裝（技能只在家目錄）時，pre-commit 不經過 shell、不展開 `$HOME`，`entry` 改由 Python 展開家目錄：

```yaml
        entry: 'uv run --quiet --no-project --python ">=3.11" python -c "import os, runpy; runpy.run_path(os.path.expanduser(''~/.agents/skills/build-tech-deck/scripts/hook.py''), run_name=''__main__'')" --adapter plain --files'
```

## 交付檔有沒有過期

要擋「版控裡交付的 .pptx 不是現在建得出來的那一份」，在專案自己的測試對每份交付檔跑 `deckstyle build <規格> -o <交付檔> --check`（或 `deckstyle.verify.stale_reason`）：交付檔在哪裡只有專案知道，hook 不猜。
