"""章節編號連續不重複，且交叉引用不懸空。

其餘檢查都不看章節結構：一份文件缺一節或同一編號出現兩次，其他項全綠、
render 也照樣成功，只會安靜產出跳號的 PDF。\\ref 指向不存在的錨點時 LaTeX
印出「??」而不報錯，同理。

引用有三種寫法，前兩種是 LaTeX／Quarto 錨點，第三種是散文裡直接寫「§N」——
本庫大量使用第三種（「見 §5.5」「\\texttt{03-05} §9」「(03-06-….qmd) §4」），
而它不經過 \\label／\\ref，錨點檢查完全看不到它。2026-09 盤點時全庫有四處指向
不存在的節，其中兩處在需求追蹤矩陣的「已知落地缺口」表——那是全論文唯一集中
記載未落地項目的地方，指錯文件會讓讀者翻到一份沒有該記載的文章。
"""

from __future__ import annotations

import re
from pathlib import Path

from lint.finding import (
    NUMBERED_SECTION,
    Finding,
    Result,
    blank_fences,
    cross_refs,
    label,
    libraries_in,
    line_of,
    project_config,
    project_root,
    read_text,
    sources,
)

NAME = "section-numbering"
STAGE = "source"
HINT = "  章節編號：補回缺少的章節或重編使其連續；懸空引用補上對應 \\label{} 或 {#anchor}；散文 §引用改指實際存在的節。"

# 錨點有兩種寫法都算：LaTeX 的 \label{x} 與 Quarto 的標題錨點 {#x}。只找前者
# 會把所有用 Quarto 語法標記的章節誤判為懸空。
LABEL = re.compile(r"\\label\{([^}]+)\}")
#: 錨點後面可再接 class 與屬性（{#sec-x .unnumbered}、{#fig-x width="80%"}），錨點名止於空白或右大括號。
ANCHOR = re.compile(r"\{#([A-Za-z][\w:.-]*)[\s}]")
# 引用指令涵蓋 \cref／\Cref／\autoref，不只 \ref（finding.cross_refs）：本庫實際是 63 個 \cref 對
# 5 個 \ref，只驗後者等於只涵蓋 7%，而懸空的 \cref 一樣只會安靜印出「??」。

# 散文引用。三條規則的取捨都是為了不誤報，理由見各自註解。
ANY_HEADING = re.compile(r"^#{2,4} (\d+(?:\.\d+)*)[.\s、]", re.MULTILINE)
#: 跨檔：markdown 連結或短代號，後面緊跟 §N。窗格只給 12 字元且不得跨句讀——
#: 放寬到 40 字元就會把「(…02-01….qmd) 之結構化諮詢模組……為本卷 §5.2 之對照」
#: 這種「連結講 A、§ 講本檔」的句子誤判成跨檔引用。
PROSE_LINK = re.compile(r"\(([^()\s#]+?\.(?:qmd|md))(?:#[^()\s]*)?\)([^§\n。；;]{0,12}?)§\s?(\d+(?:\.\d+)*)")
#: 同檔：只驗帶小數點的 §N.M。法條的 § 用「§159 II 二」「§26 III」這種寫法，
#: 條號本身不帶小數點，故限定小數形式即可把法條引用整批排除，不必維護法規名清單。
PROSE_SELF = re.compile(r"§\s?(\d+\.\d+(?:\.\d+)*)")
#: 出現在 §N 之前就代表這個 § 屬於別份文件，同檔檢查不管它。「主篇」「正文」是
#: 附錄指涉其本文的寫法，本文是哪一份無法自檔名機械推得，故只排除不驗證。
SELF_SKIP = ("主篇", "正文")
#: 連到別份文件的 Markdown 連結（含 .md 與帶 #錨點者）：§N 緊跟其後就屬於那份文件。
OTHER_DOC = re.compile(r"\.(?:qmd|md)(?:#[^()\s]*)?\)")
#: 反過來宣告「這個 § 講的是本檔」。連結後面接 §N 天生模稜——讀者無從得知它指
#: 連結那份還是目前這份，`相關文件` 清單尤其常見。寫上本篇／本卷即為明示，兩邊
#: 檢查都據此改判，等於把消歧義做成可執行的約定而不只是風格建議。
SELF_MARK = ("本篇", "本卷", "本文")


def _code_patterns(code: str) -> tuple[re.Pattern, re.Pattern]:
    """散文裡以短代號指別份文件的 §引用，與「前文剛提過別份文件的短代號」；短代號樣式由專案設定。"""
    prose = re.compile(rf"\\texttt\{{({code})\}}([^§\n。；;]{{0,12}}?)§\s?(\d+(?:\.\d+)*)", re.IGNORECASE)
    skip = re.compile(rf"\\texttt\{{(?:{code})\}}[^§\n]{{0,12}}$", re.IGNORECASE)
    return prose, skip


def _short(stem: str, code: str) -> str | None:
    """檔名 stem → 短代號（03-05-裁判論理…→ 03-05；01-a1-裁處語料…→ 01-A1），不分大小寫；沒有則 None。"""
    m = re.match(rf"(?:{code})(?=-|$)", stem.upper(), re.IGNORECASE)
    return m.group(0) if m else None


def _sections(text: str) -> set[str]:
    """該文件所有節號，含由子節推得的父節（有 §5.2 就算有 §5）。"""
    got: set[str] = set()
    for num in ANY_HEADING.findall(text):
        parts = num.split(".")
        for i in range(1, len(parts) + 1):
            got.add(".".join(parts[:i]))
    return got


def _refers_to_self(pre: str) -> bool:
    """前文裡「本篇／本卷」比「別份文件的標記」更靠近這個 §，就是自指。"""
    last_skip = max([pre.rfind(k) for k in SELF_SKIP] + [m.start() for m in OTHER_DOC.finditer(pre)])
    last_self = max((pre.rfind(k) for k in SELF_MARK), default=-1)
    return last_self > last_skip


def _prose_refs(path, text, by_path, by_short, patterns) -> list[Finding]:
    """散文式 §引用是否指向存在的節。"""
    out: list[Finding] = []
    prose_code, self_skip_code = patterns
    for m in PROSE_LINK.finditer(text):
        target, gap, num = m.group(1), m.group(2), m.group(3)
        if any(k in gap for k in SELF_MARK):
            continue
        try:
            resolved = (path.parent / target).resolve()
        except OSError:
            continue
        secs = by_path.get(resolved)
        if secs is None:
            continue  # 目標不在本庫；links 檢查另有把關
        if num not in secs:
            out.append(Finding(f"散文引用 {target} §{num}，該文件無此節", path, line_of(text, m.start())))
    for m in prose_code.finditer(text):
        short, gap, num = m.group(1).upper(), m.group(2), m.group(3)
        if any(k in gap for k in SELF_MARK):
            continue
        secs = by_short.get(short)
        if secs is None:
            out.append(Finding(f"散文引用之短代號 {short} 無對應文件", path, line_of(text, m.start())))
        elif num not in secs:
            out.append(Finding(f"散文引用 {short} §{num}，該文件無此節", path, line_of(text, m.start())))
    own = by_path.get(path.resolve(), set())
    for m in PROSE_SELF.finditer(text):
        pre = text[max(0, m.start() - 24) : m.start()]
        other = any(k in pre for k in SELF_SKIP) or OTHER_DOC.search(pre) or self_skip_code.search(pre)
        if not _refers_to_self(pre) and other:
            continue
        if m.group(1) not in own:
            out.append(Finding(f"散文引用本檔 §{m.group(1)}，本檔無此節", path, line_of(text, m.start())))
    return out


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    # 散文引用要跨檔比對，故先把全庫節號蒐齊再驗；錨點與編號連續性仍逐檔判。
    texts: dict = {}
    by_path: dict = {}
    headings: dict = {}
    project = project_root(root)
    code = project_config(project).short_code
    for path in sources(root):
        texts[path] = read_text(path)
        # 章節標題只認圍欄外的：```{python} 裡的 `## 1.` 是註解，不是章節
        headings[path] = blank_fences(texts[path])
        by_path[path.resolve()] = _sections(headings[path])
    # 短代號可指到別的文件庫（如論文引用技術報告），所以全專案蒐集
    by_short: dict = {}
    for lib in libraries_in(project):
        for path in sources(lib):
            if (short := _short(path.stem, code)) is not None:
                by_short[short] = by_path.get(path.resolve()) or _sections(blank_fences(read_text(path)))

    n = 0
    for path, text in texts.items():
        n += 1
        nums = [int(m) for m in NUMBERED_SECTION.findall(headings[path])]
        if nums:
            seen = sorted(set(nums))
            missing = [i for i in range(seen[0], seen[-1] + 1) if i not in seen]
            dup = sorted({i for i in seen if nums.count(i) > 1})
            if missing:
                res.findings.append(Finding(f"缺少 §{', §'.join(map(str, missing))}（現有：{nums}）", path))
            if dup:
                res.findings.append(Finding(f"重複 §{', §'.join(map(str, dup))}（現有：{nums}）", path))
            if not missing and not dup and nums != seen:
                res.findings.append(Finding(f"章節順序錯亂（現有：{nums}）", path))
        labels = set(LABEL.findall(text)) | set(ANCHOR.findall(text))
        refs = cross_refs(text)
        dangling = sorted(refs - labels)
        if dangling:
            res.findings.append(Finding(f"交叉引用指向不存在的錨點：{', '.join(dangling)}", path))
        res.findings.extend(_prose_refs(path, text, by_path, by_short, _code_patterns(code)))
    res.summary = f"{n} 份編號連續、錨點與散文 §引用皆不懸空"
    return res


