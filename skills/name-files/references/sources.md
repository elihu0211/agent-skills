# 來源

「已讀」指讀過原始頁面或論文本身。日期是核對日。

## 命名與結構

| 來源 | 它說了什麼 | 核對 |
| :--- | :--- | :--- |
| [arXiv submission guidelines](https://info.arxiv.org/help/submit/) | 檔名只能含 `a-z A-Z 0-9 _ + - . , =`，其他字元（含空白）一律拒收；檔名與副檔名區分大小寫，LaTeX 內的引用要完全一致 | 已讀，2026-12-22 |
| [Microsoft Learn: Naming Files, Paths, and Namespaces](https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file) | 保留字元 `< > : " / \ \| ? *` 與控制字元 1–31；裝置名稱 `CON`、`PRN`、`AUX`、`NUL`、`COM1`–`COM9`、`LPT1`–`LPT9`（含上標 `¹²³`），加副檔名也等同裝置；名稱不以空白或句點結尾；不要假設區分大小寫；`MAX_PATH` 是 260 字元，要解除須同時改系統設定與應用程式的 `longPathAware` | 已讀，2026-12-22（頁面更新於 2025-04-11） |
| [CTAN pkgcheck E0001](https://codeberg.org/ManfredLotz/pkgcheck/raw/branch/master/docs/errorsd.tex) | 檔名不應含非 ASCII 字元 | 已讀，2026-12-22 |
| [RFC 3986 §2](https://www.rfc-editor.org/rfc/rfc3986#section-2) | 非 ASCII 字元在 URL 裡要百分比編碼，所以連結會變得不可讀 | 已讀，2026-12-22 |
| [Wilson et al. (2017), *Good enough practices in scientific computing*](https://doi.org/10.1371/journal.pcbi.1005510) | 文字文件放在文件目錄（4b）；檔名反映內容或功能（4f） | 已讀，2026-12-22 |
| [The Turing Way: naming files and folders](https://book.the-turing-way.org/project-design/info-management/filenaming/) | 名稱要人機皆可讀、避免空白與特殊字元、日期用 ISO 8601。它接受用大寫或底線分隔字詞；一律小寫加連字號是本技能的選擇 | 已讀，2026-12-22 |
| [Cookiecutter Data Science](https://cookiecutter-data-science.drivendata.org/) | `docs/` 放專案文件，`reports/` 放產生出來的分析；數字前綴用在 notebook。本技能把 `reports/<name>/` 用來放報告的原始檔，並把編號用到所有需要順序的檔案 | 已讀，2026-12-22 |
| [Quarto includes](https://quarto.org/docs/authoring/includes.html) | 被 include 的檔案以 `_` 開頭，渲染專案時才會略過 | 已讀，2026-12-22 |
| [Quarto: Managing Extensions](https://quarto.org/docs/extensions/managing.html) | 擴充套件裝在 `_extensions/`，與程式碼一起提交；檔名由上游決定，所以預設略過 | 已讀，2026-12-22 |
| [PEP 8](https://peps.python.org/pep-0008/#package-and-module-names)、[Effective Dart](https://dart.dev/effective-dart/style) | Python 模組與 Dart 檔案用小寫加底線；PEP 8 不鼓勵套件目錄用底線，但沒有禁止 | 已讀，2026-12-22 |
| [git log](https://git-scm.com/docs/git-log) 的 `--follow` 與 `--find-renames` | 改名靠比對內容相似度得出，預設門檻 50%；`--follow` 只能追單一檔案 | 已讀，2026-12-22 |
| [Pro Git：Recording Changes to the Repository](https://git-scm.com/book/en/v2/Git-Basics-Recording-Changes-to-the-Repository) 的 Moving Files | Git 不記錄檔案搬移，提交後才推斷；`git mv` 等於搬檔、`git rm`、`git add` 三步 | 該節已讀，2026-12-22 |

`papers/`、`shared/`、根目錄的 `references.bib` 與 `_output/` 是本技能的建議，沒有外部依據。只改大小寫的搬法在 macOS 以 git 2.98.0 實測（2026-12-22）。

## 工具規定的名稱

[`../assets/naming-rules.json`](../assets/naming-rules.json) 的 `tool_names` 依據，2026-12-22 核對。

| 名稱 | 出處 |
| :--- | :--- |
| `README`、`LICENSE`、`CONTRIBUTING.md`、`CODE_OF_CONDUCT.md`、`SECURITY.md`、`SUPPORT.md`、`CODEOWNERS`、`CITATION.cff` | GitHub Docs：[README](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-readmes)、[授權](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository)、[社群檔案](https://docs.github.com/en/communities/setting-up-your-project-for-healthy-contributions/creating-a-default-community-health-file)、[CODEOWNERS](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners)、[CITATION](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-citation-files) |
| `NOTICE`、`CHANGELOG.md` | [Apache License 2.0 第 4 條](https://www.apache.org/licenses/LICENSE-2.0)、[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) |
| `AGENTS.md`、`CLAUDE.md`、`CLAUDE.local.md`、`GEMINI.md` | [agents.md](https://agents.md/)、[Claude Code](https://code.claude.com/docs/en/memory)、[Gemini CLI](https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/gemini-md.md) |
| `SKILL.md`、`REFERENCE.md` | [Agent Skills 規格](https://agentskills.io/specification)；後者是規格列的範例檔名 |
| `Dockerfile`、`Containerfile` | [Docker](https://docs.docker.com/build/concepts/dockerfile/)、[Containerfile(5)](https://github.com/containers/common/blob/main/docs/Containerfile.5.md) |
| `Makefile`、`GNUmakefile`、`CMakeLists.txt` | [GNU make](https://www.gnu.org/software/make/manual/html_node/Makefile-Names.html)、[CMake](https://cmake.org/cmake/help/latest/manual/cmake-language.7.html) |
| `Justfile` | [just](https://github.com/casey/just)：任何大小寫都找得到，新專案用小寫的 `justfile` |
| `Cargo.toml`、`Cargo.lock` | [Cargo](https://doc.rust-lang.org/cargo/reference/manifest.html) |
| `Gemfile`、`Rakefile`、`Vagrantfile` | [Bundler](https://guides.rubygems.org/gemfile/)、[Rake](https://ruby.github.io/rake/doc/rakefile_rdoc.html)、[Vagrant](https://developer.hashicorp.com/vagrant/docs/vagrantfile) |
| `Pipfile` | [Pipenv](https://pipenv.pypa.io/en/latest/pipfile.html) |
| `Jenkinsfile`、`Procfile`、`Brewfile`、`Chart.yaml` | [Jenkins](https://www.jenkins.io/doc/book/pipeline/jenkinsfile/)、[Heroku](https://devcenter.heroku.com/articles/procfile)、[Homebrew](https://docs.brew.sh/Brew-Bundle-and-Brewfile)、[Helm](https://helm.sh/docs/topics/charts/) |
