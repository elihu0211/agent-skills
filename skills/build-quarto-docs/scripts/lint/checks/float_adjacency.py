"""產物層：沒有交叉引用的浮動體，是否與導入它的段落落在同一頁。

一個編號浮動體有兩種被找到的方式:正文以 `\\cref{}` 叫它的編號，或讀者靠版面相鄰
看見它。**兩者至少要有一個成立。** 都不成立時，讀者看到「表 13」卻無從得知哪一段
在討論它，作者也沒有任何機械手段察覺該圖表已經飄離它的討論段落。

為什麼是產物層而不是來源層:「有沒有跨頁」只有 render 之後才確定。同一份原始碼在
不同字級、邊界或加了一段話之後，浮動體會落在不同頁——這正是 `rendered_layout` 所
說「無法從原始碼可靠判定」的同一類。

為什麼不改成「所有錨點都必須被引用」:2026-09 盤點時全庫 284 個錨點有 205 個未被
引用，其中相當比例是貼著段落的小表，強制引用只會產出「如表 N 所示」這種無資訊的
句子。守門一旦開始要求無意義的動作，人就會想辦法繞過它，那比缺陷本身更貴。判準
因此對準真正的失效——**跨頁之後讀者找不回去**——而不是形式上的一致。

比對方式:把 caption 與其前一段散文各取一段指紋，於逐頁文字中找出所在頁。兩者皆
需正規化（去 LaTeX 指令、去 markdown 記號、去全部空白），因為 pdftotext 會在句中
斷行。任一方找不到即跳過該筆並計入未判定數——未判定數隨結論一起印出，使「這道
檢查其實沒看到幾筆」無法悄悄發生。
"""

from __future__ import annotations

import re
from pathlib import Path

from lint import finding as _finding
from lint import thresholds
from lint.finding import (
    Finding,
    Result,
    config,
    cross_refs,
    missing_tool,
    pdf_for,
    printed_in,
    read_text,
    run_tool,
    stale_outputs,
)
from lint.finding import label as library_label

NAME = "float-adjacency"
STAGE = "pdf"
HINT = """  [浮動體與其導入段落不同頁，且無交叉引用] 讀者看到編號卻找不到哪一段在討論它。
    → 於導入段落加上 \\cref{fig:...} 或 \\cref{tbl:...}，讓編號成為找回去的路徑。
    → 或縮短前一段、調整浮動體位置，使兩者回到同一頁。
    兩者擇一即可，不必兩者兼備。"""

# 指紋長度、最短指紋與要報的頁差是門檻（thresholds.yml 的 float-adjacency），校準理由寫在那裡。

FLOAT_OPEN = re.compile(r"\\begin\{(figure|table)\}|\\begin\{xltabular\}")
LABEL = re.compile(r"\\label\{((?:fig|tbl|alg|prop):[^}]+)\}")
CAPTION = re.compile(r"\\caption\{(.+?)\}\\label", re.DOTALL)
#: 無 `\label` 緊接的 caption。**必須非貪婪並收在行末的右括號**——貪婪版會一路吃到
#: 區塊末尾，把後面的 markdown 標題也捲進來，指紋尾巴因此冒出 `#`（實測 2 筆）。
CAPTION_LOOSE = re.compile(r"\\caption\{(.+?)\}\s*$", re.DOTALL | re.MULTILINE)
#: 保留內文的排版指令；其餘反斜線指令整個丟掉。
KEEP_INNER = re.compile(r"\\(?:texttt|textbf|textit|emph|nolinkurl|num|texorpdfstring)\{([^{}]*)\}")
CMD = re.compile(r"\\[a-zA-Z@]+\*?(?:\[[^\]]*\])?(?:\{[^{}]*\})?")


#: LaTeX 轉義字元在 PDF 裡是**實際印出來的字元**，剝掉會使指紋對不上:資料集代號
#: `\texttt{EMS\_P\_46}` 印出 `EMS_P_46`，而舊版 `_plain` 連 `_` 一起剝，指紋成了
#: `EMSP46` 而永遠比不到。先還原成字面字元，再剝指令。
ESCAPED = re.compile(r"\\([_%&#$])")


def _plain(s: str) -> str:
    """LaTeX／markdown 混寫 → 可與 pdftotext 輸出比對的裸字串（不含空白）。"""
    s = KEEP_INNER.sub(r"\1", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)  # markdown 連結留文字
    s = ESCAPED.sub(lambda m: "\x00" + m.group(1), s)  # 轉義字元先藏起來
    s = CMD.sub("", s)
    s = re.sub(r"[{}$*`|&\\~^]", "", s)
    s = s.replace("\x00", "")
    return re.sub(r"\s+", "", s)


#: 目次頁的點引線。前置頁（封面、目次）不得參與比對——縮短指紋換到了覆蓋率，
#: 代價是它會與封面標題碰撞:05-07 的圖說「LiteLLM Proxy 路由架構模型」取 12 字
#: 得「LiteLLMProxy」，正好也出現在封面的「LiteLLM Proxy 代理設計」裡，於是該圖
#: 被判成排在導入段落之前六頁。浮動體不可能落在封面或目次，整批排除即可。
#: pdftotext 輸出的點引線帶空格（「. . . .」），故不可寫成 `\.{4,}`。
TOC_LEADER = re.compile(r"(?:\.\s*){4,}")


#: 英數與連字號構成的 token。指紋的切點不得落在其中——pdftotext 可能在該處斷行或
#: 改變字距，半截的 token 因此比不到。實測 7 個 caption 屬此:「大氣環境目（law-ai」
#: （截在 law-air 中間）、「已於2026-05-30」、「Last-Admin保護」。
TOKEN = re.compile(r"[0-9A-Za-z._-]+")


def _cut(s: str, n: int, *, tail: bool = False, min_len: int) -> str:
    """取 `s` 的前 n 字（或後 n 字），切點退到 token 邊界。"""
    piece = s[-n:] if tail else s[:n]
    if not piece or len(s) <= n:
        return piece
    if tail:
        head = s[: len(s) - n]
        if head and TOKEN.match(head[-1]) and TOKEN.match(piece[0]):
            m = TOKEN.match(piece)
            trimmed = piece[m.end() :] if m else piece
            # 退完若太短，改往前吃完整個 token，而不是交出一個沒用的短片段。
            if len(trimmed) >= min_len:
                piece = trimmed
            else:
                start = len(s) - n
                while start > 0 and TOKEN.match(s[start - 1]):
                    start -= 1
                piece = s[start:]
    else:
        rest = s[n:]
        if rest and TOKEN.match(piece[-1]) and TOKEN.match(rest[0]):
            m = list(TOKEN.finditer(piece))
            if m and m[-1].end() == len(piece):
                trimmed = piece[: m[-1].start()]
                # 同理:整段都是一個 token 時退到起點會變空字串（實測 5 筆 caption
                # 因此無法判定），此時改往後補完整個 token。
                if len(trimmed) >= min_len:
                    piece = trimmed
                else:
                    end = n
                    while end < len(s) and TOKEN.match(s[end]):
                        end += 1
                    piece = s[:end]
    return piece


def _pages(exe: str, pdf: Path) -> list[str | None]:
    """逐頁純文字（已去空白）。前置頁以 None 佔位，保持頁碼與實際頁次一致。"""
    raw = run_tool([exe, "-enc", "UTF-8", str(pdf), "-"]).split("\f")
    out: list[str | None] = []
    for i, page in enumerate(raw):
        front = i == 0 or bool(TOC_LEADER.search(page))
        out.append(None if front else re.sub(r"\s+", "", page))
    return out


_AUX_LABEL = re.compile(r"\\newlabel\{([^}]+)\}\{\{[^}]*\}\{(\d+)\}")


def _aux_pages(doc: Path) -> dict[str, int]:
    """若同目錄存在 LaTeX `.aux`，直接讀精確的 0-based 頁碼，不依賴文字指紋猜頁。"""
    aux = doc.with_suffix(".aux")
    if not aux.is_file():
        return {}
    try:
        text = aux.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return {}
    return {m.group(1): int(m.group(2)) - 1 for m in _AUX_LABEL.finditer(text)}


def _page_of(pages: list[str | None], needle: str, min_len: int, not_after: int | None = None) -> int | None:
    """`needle` 所在頁。給了 `not_after` 就取不超過該頁、且最靠近它的一次命中。"""
    if len(needle) < min_len:
        return None
    hits = [i for i, p in enumerate(pages) if p is not None and needle in p]
    if not hits:
        return None
    if not_after is None:
        return hits[0]
    bounded = [i for i in hits if i <= not_after]
    return bounded[-1] if bounded else None


def _floats(text: str, limits: dict | None = None) -> list[tuple[int, str, str, tuple[str, ...]]]:
    """(行號, label, caption 指紋, 導入錨點之候選指紋)。無 label 或無 caption 者不納入。

    錨點給多個候選而非一個:行尾若收在數學式（`$I_q$` 之類），pdftotext 的呈現與
    原始碼差距最大，末段指紋因此常比不到——實測 6 筆屬此。改為末段優先、首段次之，
    任一命中即採用。
    """
    limits = limits or thresholds.defaults()[NAME]
    size, min_len = limits["fingerprint"], limits["min-fingerprint"]
    lines = text.splitlines()
    out = []
    for i, ln in enumerate(lines):
        if not FLOAT_OPEN.search(ln):
            continue
        # 範圍到這個浮動體自己的 \\end 為止：沒有 label 的浮動體不能借下一個浮動體的 label
        env = FLOAT_OPEN.search(ln).group(1) or "xltabular"
        end = next((k for k in range(i, min(i + 120, len(lines))) if f"\\end{{{env}}}" in lines[k]), i + 119)
        block = "\n".join(lines[i : end + 1])
        lab = LABEL.search(block)
        if not lab:
            continue
        cap_m = CAPTION.search(block) or CAPTION_LOOSE.search(block)
        if not cap_m:
            continue
        cap = _cut(_plain(cap_m.group(1)), size, min_len=min_len)
        # 導入段落：往上找最近一個「讀者會認為它在介紹這個浮動體」的錨點。
        #
        # **標題算數。** 浮動體緊接小節標題時，標題就是它的導入處;把標題跳過會讓
        # 搜尋一路退到前一張表的儲存格，量出一個不存在的頁差——實測 04-02 的
        # `tbl:oidc-realm-config` 因此被誤報為相隔四頁，實際上它就在標題正下方。
        lead: tuple[str, ...] = ()
        # 往回最多看 29 行，含檔案第一行：章節片段沒有前言區，第一行就可能是導入段落
        for j in range(i - 1, max(-1, i - 30), -1):
            s = lines[j].strip()
            if not s or s.startswith(("\\", "```", "{", "-", "|", ":", "%")):
                continue
            if s.startswith("#"):
                s = s.lstrip("#").strip()
            # 表格列不是散文。`_plain` 會吃掉 `&`，指紋因此橫跨兩個儲存格而在 PDF
            # 裡不存在。結尾的 `&` 與 `\\\\` 都是列的續行標記，一併排除。
            elif " & " in s or s.endswith(("&", "\\\\")):
                continue
            # **取到第一個候選就停，不再往上找。** 候選太短時判為未判定，而不是
            # 繼續往上——繼續找會越過中間的小節與表格，量出一個實際不存在的頁差:
            # 05-01 的 `fig:data-flow` 正上方是四字標題「資料流向」，短於指紋下限，
            # 舊寫法因此退到兩頁前的段落，把它誤報為相隔兩頁。
            plain = _plain(s)
            if len(plain) >= min_len:
                cands = [_cut(plain, size, tail=True, min_len=min_len)]
                if len(plain) > size:
                    cands.append(_cut(plain, size, min_len=min_len))
                lead = tuple(dict.fromkeys(cands))
            break
        out.append((i + 1, lab.group(1), cap, lead))
    return out


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, library_label(root))
    if not config(root).xelatex:
        res.skipped = "本庫不是 xelatex／lualatex，沒有這些版面問題"
        return res
    exe = _finding.find_tool("pdftotext")
    if exe is None:
        res.blocked = missing_tool("pdftotext")
        return res

    # 產物落後原始碼時不驗：驗過期的 PDF 全綠不代表什麼，與 rendered_layout 同一原則。
    printed = printed_in(root)
    if stale := stale_outputs(printed):
        res.blocked = f"{stale[0].message}，先修好再 render 後驗：{stale[0].file.name}"
        return res

    # 引用是跨檔的：某篇的錨點可能由另一篇引用，故先收齊全庫。
    texts = {src: read_text(src) for src in printed}
    referenced = set().union(*(cross_refs(t) for t in texts.values()))

    limits = thresholds.of(root, NAME)
    min_len, min_gap = limits["min-fingerprint"], limits["min-page-gap"]
    page_cache: dict[Path, list[str | None]] = {}
    aux_cache: dict[Path, dict[str, int]] = {}
    checked = undecided = 0
    for src, doc in ((src, doc) for src, docs in printed.items() for doc in docs):
        pdf = pdf_for(doc)
        if pdf not in page_cache:
            page_cache[pdf] = _pages(exe, pdf)
            aux_cache[doc] = _aux_pages(doc)
        pages = page_cache[pdf]
        aux_map = aux_cache.get(doc, {})
        for line, label, cap, leads in _floats(texts[src], limits):
            if label in referenced:
                continue
            cp = aux_map.get(label) if label in aux_map else _page_of(pages, cap, min_len)
            # 錨點以 caption 頁為上界解析：[H] 之下錨點不可能排在浮動體之後。
            lp = next((q for c in leads if (q := _page_of(pages, c, min_len, not_after=cp)) is not None), None)
            if cp is None or lp is None:
                undecided += 1
                continue
            checked += 1
            gap = cp - lp
            if gap >= min_gap:
                res.findings.append(
                    Finding(
                        f"{label} 之 caption 排在導入段落之後 {gap} 頁"
                        f"（caption 第 {cp + 1} 頁、導入段落第 {lp + 1} 頁），且無任何交叉引用",
                        src,
                        line,
                    )
                )
    res.summary = (
        f"未引用之浮動體 {checked} 個，其 caption 與導入段落相隔未達 {min_gap} 頁"
        f"（另 {undecided} 個指紋比對不到，未判定）"
    )
    return res


