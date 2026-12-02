# 來源

核對日期寫在各列；「已讀」指讀過原始頁面或論文本身；「摘要」指只看過搜尋結果的摘要，引用前須重讀。

| 來源 | 它確立了什麼 | 核對程度 |
|------|--------------|----------|
| [arXiv submission guidelines](https://info.arxiv.org/help/submit/)〈File names and case sensitivity〉 | 檔名只能含 `a-z A-Z 0-9 _ + - . , =`，其他字元（含空白）一律拒收，理由是可攜與降低歸檔風險；檔名與副檔名區分大小寫，LaTeX 內的引用要與檔名大小寫完全一致 | 已讀（2026-12-02） |
| [Microsoft Learn: Naming Files, Paths, and Namespaces](https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file) | 保留字元 `< > : " / \ \| ? *` 與控制字元；保留裝置名稱 `CON`、`PRN`、`AUX`、`NUL`、`COM1`–`COM9`、`LPT1`–`LPT9`（含上標數字），加副檔名也等同裝置（`NUL.txt`）；名稱不以空白或句點結尾；不要假設區分大小寫；`MAX_PATH` 為 260 字元，Windows 10 1607 起須改登錄或群組原則才能解除 | 已讀（2026-12-02，頁面 ms.date 2024-08-28） |
| [CTAN pkgcheck error E0001](https://mirror.ircam.fr/pub/CTAN/support/pkgcheck/docs/errorsd.tex) | 檔名不應含非 ASCII 字元 | 摘要（2026-10-23） |
| [Wilson et al. (2017), *Good enough practices in scientific computing*](https://arxiv.org/abs/1609.00037)，PLOS Computational Biology | 文字文件放在文件目錄，大型專案依文件類別分子目錄（4b）；檔名反映內容或功能（4f） | 已讀（2026-10-23） |
| [Cookiecutter Data Science](https://cookiecutter-data-science.drivendata.org/) | `docs/` 是專案文件（MkDocs）；報告放 `reports/`；有序檔案用「一個數字（排序用）… 加上以 `-` 分隔的簡短描述」 | 已讀（2026-10-23） |
| [The Turing Way: naming files and folders](https://book.the-turing-way.org/project-design/filenaming) | 名稱要人機皆可讀；避免空白與特殊字元；用連字號連接字詞；日期用 ISO 8601 | 摘要（2026-10-23） |
| [Quarto manuscripts](https://quarto.org/docs/manuscripts/components.html) | 單篇文章專案的入口檔預設為 `index.qmd` | 已讀（官方文件，2026-10-23） |
| [Quarto includes](https://quarto.org/docs/authoring/includes.html) | 被 include 的檔案一律以 `_` 開頭，`quarto render` 專案時才會略過、不當獨立文件；被 include 的檔案若帶中繼資料區塊，多半會產生非預期的行為 | 已讀（官方文件，2026-12-02） |
| [Quarto: Managing Extensions](https://quarto.org/docs/extensions/managing.html) | 擴充套件裝在專案根的 `_extensions/<作者>/<名稱>/`，應與程式碼一起提交進版控（所以 lint 略過其中由上游決定的檔名） | 已讀（官方文件，2026-12-02） |
| [GitHub Docs: About CITATION files](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-citation-files) | 預設分支根目錄的 `CITATION.cff` 會在 repo 首頁加上引用連結，所以檔名照 GitHub 規定 | 已讀（2026-12-02） |
| [RFC 3986 §2](https://www.rfc-editor.org/rfc/rfc3986#section-2) | 非保留字元之外的字元在 URL 中要百分比編碼，所以非 ASCII 路徑在連結裡會變得不可讀 | 標準（2026-10-23） |
