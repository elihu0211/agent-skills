"""跨文件相對路徑引用是否指向存在的檔案。

Quarto/pandoc 不驗相對連結，斷鏈不會讓 render 失敗，只會安靜產出一份連結全壞
的 PDF；一次檔案改名就能留下整批死連結。

Markdown 連結與 \\href 的相對路徑照讀者會怎麼解：只認文件所在目錄（開頭是 / 的從專案根算，同 Quarto），
任何副檔名都驗目標存在——圖、資料、程式檔斷鏈一樣是死連結。

include 的相對路徑照 Quarto 編譯時怎麼解：從主檔所在目錄算，寫在片段裡的也一樣，所以片段裡的 include 在
同一個庫裡每一份印出它的文件都要找得到。庫裡沒有文件 include 的片段不知道會從哪裡算，就照它自己被編譯的
情形，從它自己的目錄算。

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
    include_file,
    is_fragment,
    libraries_in,
    markdown_sources,
    printed_in,
    sources,
)
from lint.project import label, project_config, project_root
from lint.result import Finding, Result
from lint.text import (
    NUMBERED_SECTION,
    blank_fences,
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
    "  片段裡的 include 要寫從主檔所在目錄算起的路徑，或以 / 開頭從專案根算起。\n"
    "  連結文字要等於目標的 title（可省略標題前的短代號），限定語寫在連結外。"
)

PATTERNS = [
    ("md", re.compile(r"\]\(\s*([^)\s]+?)\s*(?:\"[^\"]*\")?\s*\)")),
    ("texttt", re.compile(r"\\texttt\{([^{}]*)\}")),
    ("href", re.compile(r"\\href\{([^{}]*)\}")),
    ("include", re.compile(r"\{\{<\s*include\s+([^\s>]+)")),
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
    hosts = printed_in(root, files)

    def checkable(kind: str, t: str) -> bool:
        if not t or t.startswith(("http://", "https://", "mailto:", "tel:", "#")) or "://" in t:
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

    def resolves(kind: str, base_dir: str, target: str) -> bool:
        t = target.split("#", maxsplit=1)[0]
        if t.startswith("/"):
            return (project / t.lstrip("/")).exists()
        cands = [os.path.normpath(os.path.join(base_dir, t))]
        if kind in DISPLAY_KINDS:
            here = Path(base_dir).resolve()
            ups = [d for d in (here, *here.parents) if d == project or project in d.parents]
            cands += [str(d / t) for d in (*ups, *library_bases)]
        return any(os.path.exists(c) for c in cands)

    def dead_include(target: str, path: Path) -> str | None:
        """include 找不到目標時，回傳路徑是從哪裡算的（就是這份檔案自己時是空字串）；找得到回 None。"""
        docs = hosts[path] or [path]
        broken = [d for d in docs if not include_file(target.split("#", maxsplit=1)[0], d, project).exists()]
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
        keep = is_raw_latex if path.suffix == ".qmd" else None
        lines = blank_fences(read_text(path), keep).split("\n")
        base_dir = str(path.parent)
        for lineno, line in enumerate(lines, 1):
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
                    if kind == "include":
                        where = dead_include(target, path)
                    else:
                        where = None if resolves(kind, base_dir, target) else ""
                    if where is not None:
                        res.findings.append(Finding(f"[{kind}] 死連結：{target}{where}", path, lineno))
    checked += _check_targets(root, res, code)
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


def _check_targets(root: Path, res: Result, code: str) -> int:
    """連結文字須等於目標文件的標題，其後的 §N 須是目標文件實有的章節（程式碼圍欄與行內碼略過）。"""
    n = 0
    for path in sources(root):
        text = mask_inline_code(blank_fences(read_text(path), is_raw_latex))
        for m in MD_DOC_LINK.finditer(text):
            target = (path.parent / m.group(2)).resolve()
            if not target.is_file():
                continue  # 斷鏈由上面的檢查回報
            ttext = read_text(target)
            line = line_of(text, m.start())
            n += 1
            title = frontmatter(ttext).get("title")
            if isinstance(title, str) and not _title_matches(m.group(1), title, code):
                res.findings.append(Finding(f"連結文字「{m.group(1)}」與目標標題「{title}」不符", path, line))
            have = set(NUMBERED_SECTION.findall(ttext))
            for num in re.findall(r"\d+", m.group(3)):
                if num not in have:
                    res.findings.append(Finding(f"引用 {target.name} §{num}，該文件無此節", path, line))
    return n


