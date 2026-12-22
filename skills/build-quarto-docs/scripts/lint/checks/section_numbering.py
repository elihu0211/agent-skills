"""章節編號連續不重複，且交叉引用不懸空。

其餘檢查都不看章節結構：一份文件缺一節或同一編號出現兩次，其他項全綠、
render 也照樣成功，只會安靜產出跳號的 PDF。\\ref 指向不存在的錨點時 LaTeX
印出「??」而不報錯，Quarto 的 @sec-x 找不到錨點時也只印出「?@sec-x」，同理。

引用有三種寫法：LaTeX 的 \\ref／\\cref、Quarto 的 @sec-x 這類交叉引用，以及散文裡直接寫「§N」——
最後一種不經過任何錨點，錨點檢查完全看不到它。錨點以「同一份 PDF」為範圍：include 進來的片段與
include 它的文件彼此引用得到。

raw LaTeX 圍欄裡連結不解析，節號寫成 `《篇名》\\S N`：圍欄裡的 `\\S N` 與 `§N` 同樣看待（正文裡單獨的 `\\S`
多半是在講寫法，不驗），`《篇名》` 後的節號不論寫在哪裡都到標題相同的那份文件查。標題不是本專案任何文件的（法規、標準），或那份文件沒有手寫節號，就無從判斷、不報。
"""

from __future__ import annotations

import re
from pathlib import Path

from lint import thresholds
from lint.files import frontmatter, read_text
from lint.library import documents, libraries_in, sources, target_file
from lint.project import label, project_config, project_root
from lint.result import Finding, Result
from lint.settings import crossref_types
from lint.text import (
    NUMBERED_SECTION,
    anchors,
    blank_fences,
    cross_refs,
    is_raw_latex,
    line_of,
    mask_inline_code,
    quarto_refs,
    raw_latex_only,
    squeeze,
    title_keys,
)

NAME = "section-numbering"
STAGE = "source"
HINT = "  章節編號：補回缺少的章節或重編使其連續；懸空引用補上對應 \\label{} 或 {#anchor}；散文 §引用改指實際存在的節。"

# 引用指令涵蓋 \cref／\Cref／\autoref，不只 \ref（text.cross_refs）：懸空的 \cref 一樣只會安靜印出「??」。

# 散文引用。三條規則的取捨都是為了不誤報，理由見各自註解。
ANY_HEADING = re.compile(r"^#{2,4} (\d+(?:\.\d+)*)[.\s、]", re.MULTILINE)
#: 同檔：只驗帶小數點的 §N.M。法條的 § 用「§159 II 二」「§26 III」這種寫法，
#: 條號本身不帶小數點，故限定小數形式即可把法條引用整批排除，不必維護法規名清單。
PROSE_SELF = re.compile(r"§\s?(\d+\.\d+(?:\.\d+)*)")
#: LaTeX 的節號符號 \\S 3、\\S{}3、\\S~3；換成 § 後和散文寫法走同一條路
LATEX_SIGN = re.compile(r"\\S(?![A-Za-z])(?:\{\})?[ \t~]*(?=\d)")
#: 《篇名》後的節號，可連寫多節（§1、§3 至 §5）
_SIGN = r"(?:§|\\S(?![A-Za-z])(?:\{\})?)[ \t~]*"
_NUMBER = r"\d+(?:\.\d+)*"
SECTION_SIGN = re.compile(rf"{_SIGN}({_NUMBER})")
_ONE = _SIGN + _NUMBER
TITLED = re.compile(rf"《([^《》\n]+)》[ \t~]*\n?[ \t~]*({_ONE}(?:(?:\s|[、，,與及和或至到–—～~-])*{_ONE})*)")
#: 出現在 §N 之前就代表這個 § 屬於別份文件，同檔檢查不管它。「主篇」「正文」是
#: 附錄指涉其本文的寫法，本文是哪一份無法自檔名機械推得，故只排除不驗證。
SELF_SKIP = ("主篇", "正文")
#: 連到別份文件的 Markdown 連結（含 .md 與帶 #錨點者）：§N 緊跟其後就屬於那份文件。
OTHER_DOC = re.compile(r"\.(?:qmd|md)(?:#[^()\s]*)?\)")
#: 反過來宣告「這個 § 講的是本檔」。連結後面接 §N 天生模稜——讀者無從得知它指
#: 連結那份還是目前這份，`相關文件` 清單尤其常見。寫上本篇／本卷即為明示，兩邊
#: 檢查都據此改判，等於把消歧義做成可執行的約定而不只是風格建議。
SELF_MARK = ("本篇", "本卷", "本文")


def _patterns(code: str, gap: int) -> tuple[re.Pattern, re.Pattern, re.Pattern]:
    """跨檔的 §引用：（markdown 連結後緊跟 §N, 短代號後緊跟 §N, 「前文剛提過別份文件的短代號」）。

    連結或短代號與 §N 之間最多隔 `gap` 個字元（門檻 prose-gap）且不跨句讀；短代號樣式由專案設定。
    """
    link = re.compile(rf"\(([^()\s#]+?\.(?:qmd|md))(?:#[^()\s]*)?\)([^§\n。；;]{{0,{gap}}}?)§\s?(\d+(?:\.\d+)*)")
    prose = re.compile(rf"\\texttt\{{({code})\}}([^§\n。；;]{{0,{gap}}}?)§\s?(\d+(?:\.\d+)*)", re.IGNORECASE)
    skip = re.compile(rf"\\texttt\{{(?:{code})\}}[^§\n]{{0,{gap}}}$", re.IGNORECASE)
    return link, prose, skip


def _short(stem: str, code: str) -> str | None:
    """檔名 stem → 短代號（如 03-05-topic → 03-05；01-a1-corpus → 01-A1），不分大小寫；沒有則 None。"""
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


def _titled_refs(path, text, by_title) -> tuple[list[Finding], set[int]]:
    """`《篇名》§N`：（查無此節的, 這種寫法裡每個 § 的位置）。後者指的是《》那一份，其他規則不再認它。"""
    out: list[Finding] = []
    claimed: set[int] = set()
    written_out = mask_inline_code(text)  # 行內程式碼裡的是寫法示範，不驗
    for m in TITLED.finditer(text):
        signs = [(m.start(2) + s.start(), s.group(1)) for s in SECTION_SIGN.finditer(m.group(2))]
        claimed.update(pos for pos, _ in signs)
        written = re.sub(r"\\([&_%#])", r"\1", m.group(1))
        if have := by_title.get(squeeze(written)):
            out += [
                Finding(f"散文引用《{written}》§{num}，該文件無此節", path, line_of(text, pos))
                for pos, num in signs
                if num not in have and written_out[pos] != " "
            ]
    return out, claimed


def _prose_refs(path, text, docs, project, by_path, by_short, by_title, patterns, context: int) -> list[Finding]:
    """散文式 §引用是否指向存在的節；本檔的 §N.M 看它前面 `context` 個字元（門檻 self-context）判斷指誰。

    連結的路徑從印出這份來源的每一份主檔 `docs` 算，和 links 檢查同一條規則。
    """
    text = "\n".join(
        LATEX_SIGN.sub("§", line) if raw else line
        for line, raw in zip(text.split("\n"), raw_latex_only(text).split("\n"), strict=True)
    )
    out, claimed = _titled_refs(path, text, by_title)
    prose_link, prose_code, self_skip_code = patterns
    for m in prose_link.finditer(text):
        target, gap, num = m.group(1), m.group(2), m.group(3)
        if any(k in gap for k in SELF_MARK) or text.rfind("§", 0, m.start(3)) in claimed:
            continue
        try:
            resolved = {target_file(target, doc, project).resolve() for doc in docs}
        except OSError:
            continue
        # 不在本庫的目標不驗；links 檢查另有把關
        if any(num not in by_path[p] for p in resolved if p in by_path):
            out.append(Finding(f"散文引用 {target} §{num}，該文件無此節", path, line_of(text, m.start())))
    for m in prose_code.finditer(text):
        short, gap, num = m.group(1).upper(), m.group(2), m.group(3)
        if any(k in gap for k in SELF_MARK) or text.rfind("§", 0, m.start(3)) in claimed:
            continue
        secs = by_short.get(short)
        if secs is None:
            out.append(Finding(f"散文引用之短代號 {short} 無對應文件", path, line_of(text, m.start())))
        elif num not in secs:
            out.append(Finding(f"散文引用 {short} §{num}，該文件無此節", path, line_of(text, m.start())))
    own = by_path.get(path.resolve(), set())
    for m in PROSE_SELF.finditer(text):
        if m.start() in claimed:
            continue
        pre = text[max(0, m.start() - context) : m.start()]
        other = any(k in pre for k in SELF_SKIP) or OTHER_DOC.search(pre) or self_skip_code.search(pre)
        if not _refers_to_self(pre) and other:
            continue
        if m.group(1) not in own:
            out.append(Finding(f"散文引用本檔 §{m.group(1)}，本檔無此節", path, line_of(text, m.start())))
    return out


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    # 散文引用要跨檔比對，故先把全庫節號蒐齊再驗；編號連續性逐檔判，錨點以同一份 PDF 為範圍。
    texts: dict = {}
    by_path: dict = {}
    headings: dict = {}
    project = project_root(root)
    code = project_config(project).short_code
    limits = thresholds.of(root, NAME)
    patterns = _patterns(code, limits["prose-gap"])
    for path in sources(root):
        texts[path] = read_text(path)
        # 章節標題、錨點與散文引用只認圍欄外；raw LaTeX 圍欄（表格、圖）原樣進 PDF，其中的 \label 是真的錨點
        headings[path] = blank_fences(texts[path], is_raw_latex)
        by_path[path.resolve()] = _sections(headings[path])
    # 短代號與篇名可指到別的文件庫（如論文引用技術報告），所以全專案蒐集
    by_short: dict = {}
    by_title: dict[str, set[str]] = {}
    for lib in libraries_in(project):
        for path in sources(lib):
            text = read_text(path)
            sections = by_path.get(path.resolve()) or _sections(blank_fences(text, is_raw_latex))
            if (short := _short(path.stem, code)) is not None:
                by_short[short] = sections
            if isinstance(title := frontmatter(text).get("title"), str):
                for key in title_keys(title, code):
                    by_title.setdefault(key, set()).update(sections)

    own = {path: anchors(text) for path, text in texts.items()}
    printed = [(doc, members, set().union(*(own[m] for m in members if m in own))) for doc, members in documents(root).items()]
    # 一份來源可能印在幾份 PDF 裡（沒人 include 的片段則只看它自己）：在每一份裡都要找得到錨點
    pools_of = {path: [(doc, pool) for doc, members, pool in printed if path in members] or [(path, own[path])] for path in texts}

    for path, text in texts.items():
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
        body_for_refs = headings[path]
        dangling = sorted({
            ref
            for doc, pool in pools_of[path]
            for ref in (cross_refs(body_for_refs) | quarto_refs(body_for_refs, crossref_types(root, text, texts[doc]))) - pool
        })
        if dangling:
            res.findings.append(Finding(f"交叉引用指向不存在的錨點：{', '.join(dangling)}", path))
        res.findings.extend(_prose_refs(
            path, body_for_refs, [doc for doc, _ in pools_of[path]], project, by_path, by_short, by_title, patterns,
            limits["self-context"],
        ))
    res.summary = f"{len(texts)} 份編號連續、錨點與散文 §引用皆不懸空"
    return res


