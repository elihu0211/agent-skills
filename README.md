# agent-skills

與廠商無關的 [Agent Skills](https://agentskills.io/specification) 集合。

## 技能

| 技能 | 用途 |
|------|------|
| [`audit-obsidian-vault`](skills/audit-obsidian-vault) | 唯讀稽核 Obsidian 知識庫（template／graph／Bases）、斷鏈、孤兒筆記與 Frontmatter |
| [`build-quarto-docs`](skills/build-quarto-docs) | Quarto＋XeLaTeX 文件庫引擎：跨技能品牌色票、語意 TikZ 樣式、doclint 與環境檢查 |
| [`build-tech-deck`](skills/build-tech-deck) | 宣告式 YAML 技術簡報（PPTX／PDF）：Quarto 品牌與作者分層、語義色票、圖表與版面 lint |
| [`clean-merged-branches`](skills/clean-merged-branches) | 稽核並刪除 PR／MR 已合併、遠端已刪的本機分支與 worktree，含 agent 租約與執行前重查 |
| [`draw-layered-diagrams`](skills/draw-layered-diagrams) | 以 YAML 規格繪製高解析度分層架構／流程 PNG，支援跨技能品牌與文字溢位檢查 |
| [`draw-mermaid-diagrams`](skills/draw-mermaid-diagrams) | 深／淺色自動切換的 Mermaid 圖表（`look: neo`、透明外框與離線 lint） |
| [`guard-tikz-figures`](skills/guard-tikz-figures) | 逐張編譯 TikZ 圖、檢查重疊／截斷／溢字，附跨宿主 hook |
| [`maintain-agent-context`](skills/maintain-agent-context) | 以 `AGENTS.md` 為單一基準，阻止平行廠商檔分裂與誤改鎖定技能副本 |
| [`name-files`](skills/name-files) | 可攜式小寫 ASCII kebab-case 命名、文件庫結構與自動檢查 |
| [`open-pull-request`](skills/open-pull-request) | GitHub PR／GitLab MR 全流程自動化、squash auto-merge 與狀態查驗 |
| [`structure-docs`](skills/structure-docs) | 以 Diátaxis 組織文件、檢查索引登記、斷鏈與已採用 ADR 唯增性 |
| [`write-dsrm-technical-report`](skills/write-dsrm-technical-report) | 撰寫與審查 DSRM 技術報告（可選配臺灣學位法規檢核） |

## 結構

```
skills/<name>/                      SKILL.md（+ references/、scripts/、assets/）
lib/                                技能執行期共用模組的唯一來源（複製成各技能的 _<名稱>.py，同名資料檔一併複製）
evals/<name>.json                   每個技能至少 3 個應觸發的評估情境（不隨技能安裝）
evals/_negatives.json               不該觸發任何技能的對照情境
template/                           新技能的起點
.claude-plugin/marketplace.json     Claude Code plugin marketplace（由 scripts/sync.py 產生）
scripts/sync.py                     同步 lib/ 副本、產生 marketplace.json（--check 只檢查）
scripts/validate.py                 規格、Claude 平台限制與 repo 規則驗證
scripts/check_descriptions.py       描述可區分度（離線）
scripts/run_evals.py                觸發率量測（支援多種 CLI runner，耗額度）
scripts/_repo.py                    上面幾支腳本共用的路徑與讀檔函式
.github/workflows/validate.yml      PR 驗證（Ubuntu 全套、Windows 單元測試與冒煙測試）
.github/workflows/skills-update.yml GitHub 消費端用的可重用 workflow
ci/skills-update.gitlab-ci.yml      GitLab 消費端用的 CI 範本
```

## 安裝

單人單機先裝全域；只有團隊共用或雲端 session 才裝進專案。Claude Code 的個人技能（`~/.claude/skills/`）對本機所有專案生效，同名時蓋過專案層；雲端 session 讀不到它，只讀專案層（[技能文件](https://code.claude.com/docs/en/skills)，2026-12-02 核對）。

用 [`skills` CLI](https://github.com/vercel-labs/skills) 安裝，`-a` 列出要用的 agent。同時列 `claude-code` 與 `codex` 時，技能放在 `.agents/skills/<name>/`（Codex、Cursor、GitHub Copilot、Gemini CLI、Antigravity 讀這裡），CLI 另建相對連結 `.claude/skills/<name> → ../../.agents/skills/<name>` 給 Claude Code；只列 `claude-code` 時直接複製到 `.claude/skills/<name>/`（skills 1.10.0 實測，2026-12-02）。不要手動複製技能目錄：鎖定檔不認得，更新時會被當成未追蹤。

### 全域（單人單機）

```bash
DISABLE_TELEMETRY=1 npx skills add elihu0211/agent-skills --skill <name> -a claude-code codex -g -y   # 裝到 ~/.agents/skills，來源與雜湊記在 ~/.agents/.skill-lock.json
DISABLE_TELEMETRY=1 npx skills update -g -y                                                         # 更新
```

### 專案（團隊或雲端）

```bash
DISABLE_TELEMETRY=1 npx skills add elihu0211/agent-skills --skill <name> -a claude-code codex -y   # 來源與內容雜湊釘在 skills-lock.json
```

各技能的跨宿主 hook 接法（Claude Code、Cursor、Gemini CLI、純 CLI）寫在該技能的 `references/integration.md`（build-quarto-docs 是 `references/setup.md`）。

### Claude Code 全域

```
/plugin marketplace add elihu0211/agent-skills
/plugin install <name>@elihu0211-skills
```

同一專案只用一種管道，否則技能會載入兩次。

## 更新

消費端專案以排程工作執行 `npx skills update -p -y`，有變更就開合併請求，不自動合併（技能以 agent 的完整權限執行，需人工審 diff）。

**GitHub**：新增 `.github/workflows/skills-update.yml`，再開啟 *Settings → Actions → General → Allow GitHub Actions to create and approve pull requests*。

```yaml
on:
  schedule: [{ cron: "0 21 * * 0" }]   # 週一 05:00 Asia/Taipei
  workflow_dispatch:
permissions:
  contents: write
  pull-requests: write
jobs:
  update:
    uses: elihu0211/agent-skills/.github/workflows/skills-update.yml@v1
```

**GitLab**：include 範本，把隱藏工作指定到該 repo 的某個 stage，再加入 `SKILLS_UPDATE_TOKEN` 變數與帶 `SKILLS_UPDATE=true` 的 pipeline 排程。步驟見範本開頭。

```yaml
include:
  - remote: https://raw.githubusercontent.com/elihu0211/agent-skills/v1/ci/skills-update.gitlab-ci.yml

skills-update:
  extends: .skills-update
  stage: <該 repo 的其中一個 stage>
```

## 開發

1. 名稱用「動詞＋受詞」（`open-pull-request`），與目錄同名；`description` 第三人稱，先寫做什麼，再寫「用於…」，關鍵用途放前段。複製 [`template/`](template) 為 `skills/<name>/`，並把 `SKILL.template.md` 改名為 `SKILL.md`。範本不叫 `SKILL.md`，因為 skills CLI 會把它當成可安裝技能。規範見 [`AGENTS.md`](AGENTS.md)。
2. 新增 `evals/<name>.json`，至少 3 個應觸發的情境（`query`、`expected_behavior`）。先從「沒有此技能時 agent 會做錯的任務」寫起，再寫技能本文。
3. 有 hook 時把 `lib/hook_runtime.py` 複製成 `scripts/_hook_runtime.py`，參數用 `add_host_args`；其他 `lib/` 模組同理（`_<名稱>.py`；模組有同名資料檔時由 sync 一併放上）。
4. `uv run scripts/sync.py` 更新共用副本與 marketplace.json，再跑 `uv run scripts/validate.py`；技能有腳本時加跑 `bash skills/<name>/scripts/test.sh`（CI 只執行這個檔名）。
5. 離線檢查描述可區分度（不耗額度、結果固定，CI 也跑）：`uv run scripts/check_descriptions.py --strict`。量測真實觸發率：`uv run scripts/run_evals.py --runner claude --runs 3 [--only <name>]`（可換 `gemini`／`codex`／`cmd`，耗模型額度）。
6. 開 PR。

### 觸發率量測

每個情境在全新的暫時 git repo 中，把版控裡的技能檔放進 `.agents/skills/`（並建立 `.claude/skills/<name>` 逐技能連結），執行指定 CLI runner，統計 agent 是否載入預期技能；另跑 `evals/_negatives.json` 的對照情境量測誤觸發。`claude` 以 plan 模式並禁用 Bash、Edit、Write，`codex` 以 read-only 沙箱，`gemini` 與 `--runner-cmd` 沿用該 CLI 的預設；`claude` 讀串流事件判定，其餘以輸出中出現 `skills/<name>/SKILL.md` 判定，可能低估。runner 執行失敗（額度用盡、未登入）時整批中止並印出原因，不會把失敗當成 0% 觸發率。

情境欄位：

| 欄位 | 說明 |
|------|------|
| `query`、`expected_behavior` | 使用者請求與預期行為（目前不評分，只量觸發） |
| `setup.files` | 先 commit 的檔案 |
| `setup.dirty` | 未提交的變更 |
| `setup.branches` | 額外建立的分支 |
| `setup.worktrees` | 額外建立的 worktree（各開一個同名分支） |
| `setup.checkout` | 建好後切到這個新分支 |
| `trigger: false` | 不要求觸發（不計入最少 3 個應觸發情境） |

結果有隨機性，看多次的趨勢。`check_descriptions.py` 以 TF-IDF 比對情境與各技能的 name + description，檢查預期技能是否排第一；它只衡量描述的區別度，不代表 agent 一定會載入技能。

## 發布

消費端以 `v1` 標籤引用 CI 範本。合併 `ci/` 或 `.github/workflows/skills-update.yml` 的變更後移動標籤：

```bash
git tag -f v1 origin/main && git push -f origin v1
```

技能內容不打標籤：`npx skills update` 跟隨預設分支，審查點是消費端的合併請求。CI 範本有破壞性變更時發 `v2`，不移動 `v1`。

## 授權

[MIT](LICENSE)。
