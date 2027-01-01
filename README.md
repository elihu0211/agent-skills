# agent-skills

與廠商無關的 [Agent Skills](https://agentskills.io/specification) 集合。

## 架構

共用模組與宿主清單只在 `lib/` 維護，經 `scripts/sync.py` 單向同步至各技能副本與 marketplace 索引；消費端以專案或全域層安裝後，所有編輯與收尾檢查統一由 `dispatch-skill-hooks` 依 `host-hook.json` 分派。

```mermaid
flowchart TB
    subgraph Source["單一來源"]
        direction LR
        Lib["lib/ 共用模組與宿主清單"] ~~~ SkillDef["skills/*/SKILL.md 與腳本"] ~~~ HookSpec["host-hook.json 掛鉤宣告"]
    end

    subgraph Sync["同步與驗證"]
        direction LR
        SyncPy["scripts/sync.py 同步副本"] ~~~ ValidatePy["scripts/validate.py 規格守門"] ~~~ EvalsPy["scripts/run_evals.py 觸發實測"]
    end

    subgraph Dist["安裝與派發"]
        direction LR
        Market["marketplace.json"] ~~~ SkillsDir[".agents/skills/ 安裝層"] ~~~ Dispatcher["dispatch-skill-hooks 派發器"]
    end

    subgraph Host["宿主與自動化"]
        direction LR
        Agents["Claude / Grok / Gemini / Antigravity"] ~~~ Checks["pre-commit / CI --check"]
    end

    Source --> Sync
    Sync --> Dist
    Dist --> Host

    style Source fill:transparent,stroke:#2563EB,stroke-width:1.5px
    style Sync fill:transparent,stroke:#D97706,stroke-width:1.5px
    style Dist fill:transparent,stroke:#7C3AED,stroke-width:1.5px
    style Host fill:transparent,stroke:#059669,stroke-width:1.5px
```

```mermaid
flowchart LR
    Event["宿主事件"] --> Entry["dispatch-skill-hooks"]
    Entry --> Config[".agents/dispatch-hooks.json"]
    Entry --> Parallel["平行執行適用的 hook.py"]
    Parallel --> Result["合併結果與回報"]

    style Event fill:transparent,stroke:#D97706,stroke-width:1.5px
    style Entry fill:transparent,stroke:#2563EB,stroke-width:1.5px
    style Parallel fill:transparent,stroke:#7C3AED,stroke-width:1.5px
    style Result fill:transparent,stroke:#059669,stroke-width:1.5px
```

## 技能分群

| 領域 | 包含技能 | 核心分工 |
|------|----------|----------|
| 掛鉤、脈絡與 Git 協作（4） | `dispatch-skill-hooks`、`maintain-agent-context`、`open-pull-request`、`clean-merged-branches` | 單一掛鉤派發、指示檔與技能同步、PR 流程、安全清理分支與 worktree |
| 文件、報告與中文潤稿（5） | `build-quarto-docs`、`structure-docs`、`name-files`、`write-professional-report`、`refine-chinese-prose` | Quarto＋XeLaTeX 編譯與守門、Diátaxis 結構、可攜命名、報告寫作方法、中文論述精簡 |
| 簡報、時程與視覺設計（3） | `build-deck`、`build-project-schedule`、`design-editorial-visuals` | 宣告式 YAML 簡報與時程引擎、編輯式排版與去 AI 味原則 |
| 圖表繪製與版面檢查（3） | `draw-layered-diagrams`、`draw-mermaid-diagrams`、`draw-tikz-diagrams` | 分層架構 PNG、深淺色 Mermaid 與離線 lint、TikZ PDF 幾何壓疊守門 |
| Obsidian 知識庫（3） | `audit-obsidian-vault`、`build-obsidian-book`、`guard-obsidian-canvas` | 唯讀健康稽核、專書範本與骨架、Canvas 幾何壓疊守門 |

## 技能總覽

以下清單依技能名稱字母排序，與 [`scripts/validate.py`](scripts/validate.py) 校驗保持一致：

| 技能 | 用途 |
|------|------|
| [`audit-obsidian-vault`](skills/audit-obsidian-vault) | Obsidian 知識庫唯讀稽核（template／graph／Bases、斷鏈、孤兒） |
| [`build-deck`](skills/build-deck) | 宣告式 YAML 簡報（任何主題，PPTX／可選 PDF）與版面 lint |
| [`build-obsidian-book`](skills/build-obsidian-book) | 七套 Diátaxis 知識筆記模板、百位 `order` 腳手架與成書工作流 |
| [`build-project-schedule`](skills/build-project-schedule) | 宣告式 YAML 專案時程（進度總覽、甘特圖 Excel 與 Markdown） |
| [`build-quarto-docs`](skills/build-quarto-docs) | Quarto＋XeLaTeX 引擎：品牌、TikZ、doclint、環境檢查 |
| [`clean-merged-branches`](skills/clean-merged-branches) | 清理遠端已刪、或從未推上已進主幹的本機分支與 worktree（含租約檢查） |
| [`design-editorial-visuals`](skills/design-editorial-visuals) | 編輯式視覺設計與審查：留白、網格、細線與字級階層，去除色塊、膠囊標籤與 AI 範本味 |
| [`dispatch-skill-hooks`](skills/dispatch-skill-hooks) | 每個事件一條宿主掛鉤，依各技能宣告分派 |
| [`draw-layered-diagrams`](skills/draw-layered-diagrams) | YAML 分層架構圖 → 高解析 PNG（品牌、溢位檢查） |
| [`draw-mermaid-diagrams`](skills/draw-mermaid-diagrams) | 深淺色自動切換的 Mermaid 圖與離線 lint |
| [`draw-tikz-diagrams`](skills/draw-tikz-diagrams) | TikZ 逐圖編譯，檢查重疊／溢字／圖寬 |
| [`guard-obsidian-canvas`](skills/guard-obsidian-canvas) | Obsidian Canvas（`.canvas`）版面幾何守門：檢查浮動標題、連線穿框與標籤壓疊 |
| [`maintain-agent-context`](skills/maintain-agent-context) | 以 `AGENTS.md` 為準，擋廠商檔分裂與誤改技能副本，專案技能隔離更新 |
| [`name-files`](skills/name-files) | 可攜 ASCII kebab-case 命名與文件庫結構檢查 |
| [`open-pull-request`](skills/open-pull-request) | GitHub PR 流程、squash auto-merge、狀態查驗 |
| [`refine-chinese-prose`](skills/refine-chinese-prose) | 中文文章的論述與精簡：去 AI 味與贅述，流水帳改成論點，附段落檢查腳本 |
| [`structure-docs`](skills/structure-docs) | Diátaxis 文件結構、索引、斷鏈與 ADR 唯增檢查 |
| [`write-professional-report`](skills/write-professional-report) | 專業報告（.qmd 等）撰寫與審查：圖表為主，不寫自問自答與流水帳；產物類依 DSRM（含臺灣學位檢核） |

| 安裝層 | 適用 |
|--------|------|
| 專案 | `dispatch-skill-hooks`、`audit-obsidian-vault`、`build-deck`、`build-project-schedule`、`build-quarto-docs`、`draw-layered-diagrams`、`draw-tikz-diagrams`、`guard-obsidian-canvas`（建置／CI／雲端會呼叫腳本） |
| 全域 | 其餘。全域的掛鉤要另裝全域的 `dispatch-skill-hooks` 並跑 `--install --user`，只跑宣告了 `user_args` 的，而且只接 Claude Code；要完整的自動檢查就裝專案層。同一技能只裝一層（`dispatch-skill-hooks` 例外）：兩層同名時 Claude Code 載入全域那份，專案釘的版本不生效。雲端 session 只讀專案層（[說明](https://code.claude.com/docs/en/skills)） |

## 結構

| 路徑 | 內容 |
|------|------|
| `skills/<name>/` | `SKILL.md`、`references/`、`scripts/`、`assets/`；有 hook 的另有 `host-hook.json` |
| `lib/` | 執行期共用模組與資料（sync 複製為 `_<名稱>.*`）；`hook_runtime.toml` 是宿主清單 |
| `evals/` | 觸發評估（每技能 ≥3；`_negatives.json` 為對照） |
| `template/` | 新技能範本 |
| `scripts/` | `sync`、`validate`、`check_descriptions`、`run_evals` |
| `.claude-plugin/` | `marketplace.json`（sync 產生） |
| `.github/workflows/` | `validate.yml`；`skills-update.yml`（消費端可重用） |

## 安裝

用 [`skills` CLI](https://github.com/vercel-labs/skills)。勿手拷目錄；同一專案勿與 Claude Code plugin 並用。指令前加 `DISABLE_TELEMETRY=1`。

| | 全域 | 專案 |
|--|------|------|
| 時機 | 單人互動 | 團隊、建置、CI、雲端 |
| 新增 | `npx skills add elihu0211/agent-skills --skill <name> -g -a universal -a claude-code -y` | 同上，去掉 `-g` |
| 更新 | `npx skills update -g -y` | 見〈更新〉 |
| Lock | `~/.agents/.skill-lock.json` | 倉庫根 `skills-lock.json` |
| 目錄 | `~/.agents/skills/` | `.agents/skills/` |

| `-a` | 結果 |
|------|------|
| `universal` | `.agents/skills/`（Codex、Grok Build、Gemini CLI、GitHub Copilot） |
| `claude-code` | `.claude/skills/<name>` symlink；單用時無共用目錄 |

| Claude Code plugin | 指令 |
|--------------------|------|
| marketplace | `/plugin marketplace add elihu0211/agent-skills` |
| 安裝 | `/plugin install <name>@elihu0211-skills` |

自動檢查（hook）：專案裝 [`dispatch-skill-hooks`](skills/dispatch-skill-hooks) 後執行它的 `scripts/hook.py --install`，每個事件只接一條，之後新增、移除、升級技能不必改宿主設定。pre-commit 與 CI 用同一支腳本的 `--check`（見該技能的〈日常〉）；各技能檢查什麼、哪些要另外接，見它的 `SKILL.md`。

## 更新

更新有兩條路徑，**一個專案只選一條**（兩條各釘一個版本，後併入的會把前者降版）：

| 路徑 | 做法 | 適用 |
|------|------|------|
| 本機 | 照 [`maintain-agent-context`](skills/maintain-agent-context)〈更新專案技能〉：隔離 worktree 更新 → 審 diff → 併入。不在主工作目錄跑 `npx skills update` | 要在併入前跑專案驗證的 repo；直推或走 PR 皆可 |
| 排程 | 下列 workflow：`npx skills update -p -y` → 有變更開 PR → 人工審 diff 後合併 | 走 PR、要定期自動開 PR 的 GitHub repo |

技能改名後，`npx skills update` 不會自動換成新名：先 `npx skills remove <舊名>`，再依〈安裝〉新增新名，並改掉專案裡寫到舊名的地方（`.agents/dispatch-hooks.json`、建置與 CI 指令、`AGENTS.md`）。

| 舊名 | 新名 |
|------|------|
| `guard-tikz-figures` | `draw-tikz-diagrams` |
| `build-knowledge-book` | `build-obsidian-book` |

排程要先在 repo 設定開 *Allow GitHub Actions to create and approve pull requests*，再加這份 workflow：

```yaml
on:
  schedule: [{ cron: "0 21 * * 0" }]   # 週一 05:00 Asia/Taipei
  workflow_dispatch:
permissions: { contents: write, pull-requests: write }
jobs:
  update:
    uses: elihu0211/agent-skills/.github/workflows/skills-update.yml@v2
```

## 開發

規範：[`AGENTS.md`](AGENTS.md)。觸發率：[`scripts/run_evals.py`](scripts/run_evals.py)。

| # | 動作 |
|:-:|------|
| 1 | 先寫 `evals/<name>.json`（≥3 應觸發：`query`、`expected_behavior`），記下沒有技能時 agent 怎麼做 |
| 2 | 複製 [`template/`](template) → `skills/<name>/`，改名為 `SKILL.md`，只寫補上那些落差所需的指示 |
| 3 | `uv run scripts/sync.py`（用到 `lib/` 的模組時，先複製成 `_<名稱>.py`） |
| 4 | `uv run scripts/validate.py`；有腳本再 `bash skills/<name>/scripts/test.sh` |
| 5 | 改了描述：`uv run scripts/run_evals.py --only <name>` 量前後觸發率；`check_descriptions.py` 找描述撞詞的地方 |
| 6 | 開 PR |

## 發布

| 項目 | 規則 |
|------|------|
| CI 範本 | 消費端引 `v2`；合併 `skills-update.yml` 的相容變更後 `git tag -f v2 origin/main && git push -f origin v2` |
| `v1` | 凍結、不再移動：它還帶著預設分支已移除的 `ci/skills-update.gitlab-ci.yml`，移動會讓仍引用該檔的消費端失效 |
| 技能內容 | 不打標。安裝來源是 `elihu0211/agent-skills`。`npx skills update` 跟 GitHub 預設分支，審查在消費端 PR。本機路徑（`sourceType: local`）會被 update 跳過 |
| 破壞性變更 | 發下一個主版本標籤（`v3`…），不移動舊標籤 |

## 授權

[MIT](LICENSE)。
