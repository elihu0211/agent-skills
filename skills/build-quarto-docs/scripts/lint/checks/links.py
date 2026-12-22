"""跨文件相對路徑引用是否指向存在的檔案。

Quarto/pandoc 不驗相對連結，斷鏈不會讓 render 失敗，只會安靜產出一份連結全壞
的 PDF；一次檔案改名就能留下整批死連結。

include、Markdown 連結、圖片與 \\href 的相對路徑照 Quarto 編譯後怎麼解：片段原樣併進主檔，所以從主檔所在
目錄算（開頭是 / 的從專案根算），片段裡的路徑在同一個庫裡每一份印出它的文件都要找得到。庫裡沒有文件
include 的片段不知道會從哪裡算，就照它自己被編譯的情形，從它自己的目錄算。raw LaTeX 的 \\href 不經 Quarto
改寫，開頭是 / 的在 PDF 裡是檔案系統的絕對路徑，一律算死連結。任何副檔名都驗目標存在——圖、資料、程式檔
斷鏈一樣是死連結。\\includegraphics 不驗：找不到圖時 XeLaTeX 自己會停下。

哪些 include 會展開照 Quarto 的讀法（text.includes）：圍欄裡單獨成行的也算。三種 Quarto 不擋或說不清楚的另外報：
寫在正文裡卻不會展開的（沒單獨成行、空白寫法不對），片段的內容不會出現；同一行後面還有字、以另一個短代碼收尾的，
後面的字會被丟掉；繞回自己的，編譯會失敗。

展示用路徑（\\texttt{} 與行內程式碼裡寫的文件路徑）不是可點的連結，寫法常相對某個上層目錄或文件庫，
所以這些基準都算有效：文件所在目錄與它到專案根之間的每一層、專案內任一文件庫根或其下一層子目錄；
都找不到才是真的死連結。展示用路徑只驗 .qmd／.md，免得把指令與片段當成路徑。

程式碼不是連結：圍欄區塊裡的一律不驗（.qmd 的 raw LaTeX 圍欄除外，它會原樣進 PDF），行內程式碼裡的
Markdown 連結語法也不驗。例外清單由專案 _quarto.yml 的 doc-lint.link-ignore 指定（沒指定就沒有）。
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import unquote

from lint.files import Blocked, frontmatter, read_text
from lint.library import (
    include_graphs,
    is_entry,
    is_fragment,
    libraries_in,
    loops_back,
    markdown_sources,
    sources,
    target_file,
)
from lint.project import label, project_config, project_root
from lint.result import Finding, Result
from lint.text import (
    NUMBERED_SECTION,
    Include,
    blank_fences,
    includes,
    inert_includes,
    is_raw_latex,
    line_of,
    mask_inline_code,
)

NAME = "links"
STAGE = "source"
HINT = (
    "  死連結：目標若是改名，改成新路徑；若真的已刪除，據實在文中標註退役，\n"
    "  不要硬湊一個看起來像的路徑；確定無替代文件者連同理由加進專案的連結例外清單\n"
    "  （_quarto.yml 的 doc-lint.link-ignore）。\n"
    "  片段裡的 include、連結與圖片要寫從主檔所在目錄算起的路徑，或以 / 開頭從專案根算起（\\href 不行）。\n"
    "  include 要單獨成行，寫成 {{< include 路徑 >}}；要示範寫法就用三個大括號 {{{< include 路徑 >}}}。\n"
    "  連結文字要等於目標的 title（可省略標題前的短代號），限定語寫在連結外。"
)

PATTERNS = [
    ("md", re.compile(r"\]\(\s*([^)\s]+?)\s*(?:\"[^\"]*\")?\s*\)")),
    ("texttt", re.compile(r"\\texttt\{([^{}]*)\}")),
    ("href", re.compile(r"\\href\{([^{}]*)\}")),
    ("code", re.compile(r"`([^`\n]+)`")),
]
DOC_EXT = re.compile(r"\.(qmd|md)(#.*)?$")
#: 展示用路徑：寫給人看、不可點，可相對某個上層目錄或文件庫；其餘是讀者點得到的連結
DISPLAY_KINDS = {"texttt", "code"}
#: 命名規範文件裡的樣板字串，不是真路徑。
TEMPLATE_CHARS = ("*", "[", "]", "<", ">", "NN-", "{")
#: 裸檔名而不含目錄分隔時，這些是 monorepo 的泛稱而非引用。
BARE_GENERIC = {"AGENTS.md", "README.md"}


def _load_ignore(project: Path) -> tuple[list[str], set[str]]:
    """例外清單外置：例外要能被 review、能過期審查，不該埋在腳本常數裡。"""
    prefixes, exact = [], set()
    ignore_file = project_config(project).link_ignore
    if ignore_file is None:
        return prefixes, exact
    if not ignore_file.is_file():
        raise Blocked(f"_quarto.yml 的 doc-lint.link-ignore 指向不存在的檔案：{ignore_file}")
    for raw in ignore_file.read_text(encoding="utf-8").splitlines():
        rule = raw.split("#", 1)[0].strip()
        if not rule:
            continue
        prefixes.append(rule) if rule.endswith("/") else exact.add(rule)
    return prefixes, exact


def _library_bases(project: Path) -> list[Path]:
    roots = libraries_in(project)
    return roots + [sub for r in roots for sub in sorted(r.iterdir()) if sub.is_dir()]


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    project = project_root(root)
    skip_prefixes, skip_exact = _load_ignore(project)
    library_bases = _library_bases(project)
    code = project_config(project).short_code
    files = markdown_sources(root)
    graphs = include_graphs(root)
    # 每個檔案（含 `.md`）印在哪些文件上；沒人 include 的是空清單
    hosts = {path: sorted(doc for doc, graph in graphs.items() if path in graph) for path in files}

    def checkable(kind: str, t: str) -> bool:
        if not t or t.startswith(("http://", "https://", "mailto:", "tel:", "data:", "#")) or "://" in t:
            return False
        if kind in DISPLAY_KINDS and not DOC_EXT.search(t):
            return False
        if os.path.basename(t).startswith("."):  # 光是副檔名，是行文提及格式
            return False
        if any(t.startswith(p) for p in skip_prefixes) or t in skip_exact:
            return False
        if any(c in t for c in TEMPLATE_CHARS):
            return False
        return not ("/" not in t and t in BARE_GENERIC)

    # 一律用 os.path.exists：Path.exists() 在 Python 3.11–3.13 遇到過長的檔名會丟 OSError
    def display_resolves(path: Path, target: str) -> bool:
        t = target.split("#", maxsplit=1)[0]
        if os.path.exists(target_file(t, path, project)):
            return True
        here = path.parent.resolve()
        ups = [d for d in (here, *here.parents) if d == project or project in d.parents]
        return not t.startswith("/") and any(os.path.exists(base / t) for base in (*ups, *library_bases))

    def dead(kind: str, target: str, path: Path, docs: list[Path]) -> str | None:
        """在 `docs` 這些主檔裡有找不到的，回傳路徑是從哪裡算的（就是這份檔案自己時是空字串）；都找得到回 None。"""
        if kind in DISPLAY_KINDS:
            return None if display_resolves(path, target) else ""
        if kind == "href" and target.startswith("/"):
            return "（raw LaTeX 的路徑不從專案根算，/ 開頭是檔案系統的絕對路徑）"
        # include 的目標整個是檔名；連結的 # 之後是錨點
        t = target if kind == "include" else target.split("#", maxsplit=1)[0]
        broken = [d for d in docs if not os.path.exists(target_file(t, d, project))]
        if not broken:
            return None
        if not hosts[path] and is_fragment(path, root):
            return "（本庫沒有文件 include 這個片段，從它自己的目錄算）"
        if broken == [path]:
            return ""
        more = f"等 {len(broken)} 份文件" if len(broken) > 1 else ""
        return f"（從主檔所在目錄算，印在 {broken[0].relative_to(root).as_posix()} {more}裡時找不到）"

    checked = 0
    # 連結檢查看的是所有 .qmd/.md，含 README/AGENTS 這類說明檔——它們一樣會
    # 引用其他文件，一樣會在改名後斷掉。
    for path in files:
        text = read_text(path)
        docs = hosts[path] or [path]
        found: list[Finding] = []
        # 沒有文件 include 的 `.md`，會不會編譯看專案的 project.render（說明檔則一定不會）：圍欄裡的 include 當示範
        example = not hosts[path] and (is_entry(path) or path.suffix == ".md")
        used: dict[Include, list[Path]] = {}
        for doc in docs:
            for inc in includes(blank_fences(text) if example else text, nested=doc != path):
                used.setdefault(inc, []).append(doc)
        for inc, where_used in used.items():
            checked += 1
            if checkable("include", inc.target) and (where := dead("include", inc.target, path, where_used)) is not None:
                found.append(Finding(f"[include] 死連結：{inc.target}{where}", path, inc.line))
            if any(loops_back(graphs.get(doc, {}), path, inc.target) for doc in where_used):
                found.append(Finding(f"[include] 繞回自己，Quarto 編不過：{inc.target}", path, inc.line))
            if inc.lost:
                found.append(Finding(f"[include] 同一行後面的內容會被 Quarto 丟掉：{inc.lost}", path, inc.line))
        for lineno, written in inert_includes(text) if hosts[path] or not is_entry(path) else ():
            checked += 1
            found.append(Finding(f"[include] Quarto 不會展開這個 include：{written}", path, lineno))

        keep = is_raw_latex if path.suffix == ".qmd" else None
        for lineno, line in enumerate(blank_fences(text, keep).split("\n"), 1):
            seen = set()
            # 行內程式碼裡的 `[x](y.md)` 是在講語法，不是連結；展示用路徑（code）本來就在行內程式碼裡找
            outside_code = mask_inline_code(line)
            for kind, rx in PATTERNS:
                for m in rx.finditer(line if kind == "code" else outside_code):
                    target = m.group(1).strip()
                    if kind == "md":
                        target = unquote(target)
                    if (kind, target) in seen or not checkable(kind, target):
                        continue
                    seen.add((kind, target))
                    checked += 1
                    if (where := dead(kind, target, path, docs)) is not None:
                        found.append(Finding(f"[{kind}] 死連結：{target}{where}", path, lineno))
        res.findings += sorted(found, key=lambda f: f.line)
    checked += _check_targets(root, res, code, hosts)
    res.summary = f"{checked} 筆引用全部指向存在的檔案與章節"
    return res


#: [文字](相對路徑.qmd) 後接「 §3」「 §4、§6」；續列的每一項都要帶 §，「§3，2026 年」的 2026 不是節號
MD_DOC_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+?\.qmd)\)((?:\s*§\d+(?:[、，,]\s*§\d+)*)?)")


def _title_matches(text: str, title: str, code: str) -> bool:
    """連結文字等於目標標題，或等於去掉開頭短代號（如 03-01-、03-A1-）的標題；空白不計。"""
    norm = lambda s: re.sub(r"\s+", "", s)
    if norm(text) == norm(title):
        return True
    m = re.match(rf"(?:{code})-", title, re.IGNORECASE)
    return bool(m) and norm(text) == norm(title[m.end() :])


def _check_targets(root: Path, res: Result, code: str, hosts: dict[Path, list[Path]]) -> int:
    """連結文字須等於目標文件的標題，其後的 §N 須是目標文件實有的章節（程式碼圍欄與行內碼略過）。

    片段裡的連結在不同目錄的主檔裡可能指到不同的檔案，每一份都要符合。
    """
    n = 0
    project = project_root(root)
    for path in sources(root):
        text = mask_inline_code(blank_fences(read_text(path), is_raw_latex))
        for m in MD_DOC_LINK.finditer(text):
            line = line_of(text, m.start())
            for target in sorted({target_file(m.group(2), doc, project).resolve() for doc in hosts[path] or [path]}):
                if not os.path.isfile(target):
                    continue  # 斷鏈由上面的檢查回報
                ttext = read_text(target)
                n += 1
                title = frontmatter(ttext).get("title")
                if isinstance(title, str) and not _title_matches(m.group(1), title, code):
                    res.findings.append(Finding(f"連結文字「{m.group(1)}」與目標標題「{title}」不符", path, line))
                have = set(NUMBERED_SECTION.findall(ttext))
                for num in re.findall(r"\d+", m.group(3)):
                    if num not in have:
                        res.findings.append(Finding(f"引用 {target.name} §{num}，該文件無此節", path, line))
    return n


