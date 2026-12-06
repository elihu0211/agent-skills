# agent-skills

與廠商無關的 [Agent Skills](https://agentskills.io/specification) 集合。

## 技能

| 技能 | 用途 |
|------|------|
| [`audit-obsidian-vault`](skills/audit-obsidian-vault) | Obsidian 知識庫唯讀稽核（template／graph／Bases、斷鏈、孤兒） |
| [`build-quarto-docs`](skills/build-quarto-docs) | Quarto＋XeLaTeX 引擎：品牌、TikZ、doclint、環境檢查 |
| [`build-tech-deck`](skills/build-tech-deck) | 宣告式 YAML 技術簡報（PPTX／可選 PDF）與版面 lint |
| [`clean-merged-branches`](skills/clean-merged-branches) | 清理遠端已刪的本機分支與 worktree（含租約檢查） |
| [`draw-layered-diagrams`](skills/draw-layered-diagrams) | YAML 分層架構圖 → 高解析 PNG（品牌、溢位檢查） |
| [`draw-mermaid-diagrams`](skills/draw-mermaid-diagrams) | 深淺色自動切換的 Mermaid（`look: neo`）與離線 lint |
| [`guard-tikz-figures`](skills/guard-tikz-figures) | TikZ 逐圖編譯，檢查重疊／溢字／圖寬 |
| [`maintain-agent-context`](skills/maintain-agent-context) | 以 `AGENTS.md` 為準，擋廠商檔分裂與誤改技能副本 |
| [`name-files`](skills/name-files) | 可攜 ASCII kebab-case 命名與文件庫結構檢查 |
| [`open-pull-request`](skills/open-pull-request) | GitHub／GitLab PR 流程、squash auto-merge、狀態查驗 |
| [`structure-docs`](skills/structure-docs) | Diátaxis 文件結構、索引、斷鏈與 ADR 唯增檢查 |
| [`write-dsrm-technical-report`](skills/write-dsrm-technical-report) | DSRM 技術報告撰寫與審查（含臺灣學位檢核） |

## 結構

```
skills/<name>/     SKILL.md、references/、scripts/、assets/
lib/               執行期共用模組（sync 複製為 _<名稱>.py）
evals/             觸發評估（每技能 ≥3；_negatives.json 為對照）
template/          新技能範本
scripts/           sync、validate、check_descriptions、run_evals
.claude-plugin/    marketplace.json（sync 產生）
.github/workflows/ validate.yml；skills-update.yml（消費端可重用）
ci/                skills-update.gitlab-ci.yml
```

## 安裝

互動用全域。建置／CI／雲端會呼叫腳本的裝專案層：`audit-obsidian-vault`、`build-quarto-docs`、`build-tech-deck`、`draw-layered-diagrams`、`guard-tikz-figures`。同名時專案層蓋過全域；雲端 session 只讀專案層（[Claude Code 技能說明](https://code.claude.com/docs/en/skills)）。

用 [`skills` CLI](https://github.com/vercel-labs/skills)：`-a universal` → `.agents/skills/`（Codex、Cursor、Gemini CLI、GitHub Copilot 讀此）；另加 `-a claude-code` 建立 symlink。只裝 `claude-code` 時不會出現共用目錄。勿手拷技能目錄。

### 全域

```bash
DISABLE_TELEMETRY=1 npx skills add elihu0211/agent-skills --skill <name> -g -a universal -a claude-code -y
DISABLE_TELEMETRY=1 npx skills update -g -y
```

Lock：`~/.agents/.skill-lock.json`。

### 專案

```bash
DISABLE_TELEMETRY=1 npx skills add elihu0211/agent-skills --skill <name> -a universal -a claude-code -y
```

Lock：倉庫根目錄 `skills-lock.json`。跨宿主 hook 見各技能 `references/integration.md`（`build-quarto-docs` 為 `setup.md`）。

### Claude Code plugin

```
/plugin marketplace add elihu0211/agent-skills
/plugin install <name>@elihu0211-skills
```

同一專案勿與 CLI 安裝並用，否則會載入兩次。

## 更新

消費端排程執行 `npx skills update -p -y`，有變更開合併請求，人工審 diff 後合併（技能以 agent 完整權限執行）。

**GitHub**：新增 `.github/workflows/skills-update.yml`，並開啟 *Allow GitHub Actions to create and approve pull requests*。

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

**GitLab**：include 範本、設定 `SKILLS_UPDATE_TOKEN`，並以 `SKILLS_UPDATE=true` 排程（細節見範本開頭）。

```yaml
include:
  - remote: https://raw.githubusercontent.com/elihu0211/agent-skills/v1/ci/skills-update.gitlab-ci.yml

skills-update:
  extends: .skills-update
  stage: <該 repo 的其中一個 stage>
```

## 開發

1. 複製 [`template/`](template) 為 `skills/<name>/`，將 `SKILL.template.md` 改名為 `SKILL.md`（勿直接叫 `SKILL.md`，否則 CLI 會當成可安裝技能）。命名與正文規範見 [`AGENTS.md`](AGENTS.md)。
2. 新增 `evals/<name>.json`，至少 3 個應觸發情境（`query`、`expected_behavior`）。
3. 有 hook 或共用模組時，由 `lib/` 同步為 `scripts/_*.py`：`uv run scripts/sync.py`。
4. `uv run scripts/validate.py`；有腳本再跑 `bash skills/<name>/scripts/test.sh`。
5. `uv run scripts/check_descriptions.py --strict`。觸發率（耗額度）：`uv run scripts/run_evals.py --runner claude --runs 3 [--only <name>]`。
6. 開 PR。

觸發率量測的 runner 行為、情境欄位與判定方式見 [`scripts/run_evals.py`](scripts/run_evals.py)。

## 發布

消費端以 `v1` 引用 CI 範本。合併 `ci/` 或 `skills-update.yml` 後移動標籤：

```bash
git tag -f v1 origin/main && git push -f origin v1
```

技能內容不打標：`npx skills update` 跟隨預設分支，審查點在消費端 PR。破壞性 CI 變更發 `v2`，不移動 `v1`。

## 授權

[MIT](LICENSE)。
