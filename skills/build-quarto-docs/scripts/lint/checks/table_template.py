"""表格模板一致性：型別、標題位置、跨頁機制。

## 為什麼擋在這裡

表格的四種偏離都不會讓 render 失敗，卻各自造成看得見的後果，而且都只在 PDF 上
看得出來：

1. **長表用 `tabularx`**。`tabularx` 包在 `table` 浮動體裡，浮動體不可分割，列數
   一多就整張衝出版心下緣。這類表不是壞在內容，是壞在型別，所以判準也只能是型別。
2. **`xltabular` 缺 `\\endhead` 或 `\\endlastfoot`**。前者缺了，續頁沒有表頭；後者
   缺了，表尾沒有 `\\bottomrule`。兩者都只在表真的跨頁時才顯現。
3. **缺 `\\caption` 或 `\\label`**。沒有 caption 的表在正文裡無從稱呼；沒有 label
   的表無法 `\\cref`，交叉引用只能寫死頁碼或節號。
4. **caption 寫在表下**。`xltabular` 的 caption 是表內第一列，一律印在表上；
   `tabularx` 浮動體則看 `\\caption` 的位置。兩者並存時同一份 PDF 裡標題忽上忽下。
   全庫以表上為準（學界慣例亦然）。

## 判準

只驗結構，不看內容：表格環境的型別、`\\caption`／`\\label` 的有無與相對位置、
以及 `xltabular` 的續頁指令是否齊備。列數以 ``\\\\`` 計，超過上限即要求改型別。
"""

from __future__ import annotations

import re
from pathlib import Path

from lint import thresholds
from lint.files import read_text
from lint.library import sources
from lint.project import label
from lint.result import Finding, Result
from lint.text import blank_fences, is_raw_latex, line_of, strip_latex_comments

NAME = "table-template"
STAGE = "source"
HINT = (
    "  表格模板：長表改 xltabular（caption 與 label 寫在表內首行並以 \\\\ 收尾），\n"
    "  短表 tabularx 的 caption 須在 \\begin{tabularx} 之前；xltabular 需有 endhead 與 endlastfoot。"
)

# tabularx 撐得住的列數上限與找 caption 的範圍是門檻（thresholds.yml 的 table-template）。

ENV = re.compile(r"\\begin\{(xltabular|tabularx)\}(.*?)\\end\{\1\}", re.DOTALL)
FLOAT_OPEN = re.compile(r"\\begin\{table\}(?:\[[^\]]*\])?")
FLOAT_CLOSE = "\\end{table}"
#: \\caption{…}、\\caption*{…} 與帶目錄短標題的 \\caption[短]{長}
CAPTION = re.compile(r"\\caption\*?(?:\[[^\]]*\])?\{")


def _float_scope(text: str, start: int, end: int, limits: dict) -> tuple[str, str]:
    """回傳（表格之前的浮動體內文, 表格之後的浮動體內文）。

    往前後各看 `float-scope-chars` 個字元找表格所在的 table 浮動體。非浮動體的 ``xltabular`` 取表前、表後各
    `loose-scope-chars` 個字元作為近似範圍——它的 caption 本來就寫在表內，這兩段只用來確認沒有把 caption 漏在外面。
    """
    wide, near = limits["float-scope-chars"], limits["loose-scope-chars"]
    head = text[max(0, start - wide) : start]
    opens = list(FLOAT_OPEN.finditer(head))
    if opens and FLOAT_CLOSE not in head[opens[-1].end() :]:
        before = head[opens[-1].end() :]  # 表在這個浮動體裡
    else:
        # 不在浮動體裡：近似範圍不越過前一個浮動體的結尾，免得借到別張表的 caption
        before = head[-near:]
        before = before[before.rfind(FLOAT_CLOSE) + len(FLOAT_CLOSE) :] if FLOAT_CLOSE in before else before
    tail = text[end : end + wide]
    stop = tail.find(FLOAT_CLOSE)
    nxt = FLOAT_OPEN.search(tail)
    if stop >= 0 and (nxt is None or nxt.start() > stop):
        after = tail[:stop]
    else:
        after = tail[: min(near, nxt.start())] if nxt else tail[:near]
    return before, after


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    limits = thresholds.of(root, NAME)
    n = 0
    for path in sources(root):
        text = strip_latex_comments(blank_fences(read_text(path), is_raw_latex))
        n += 1
        for m in ENV.finditer(text):
            env, body = m.group(1), m.group(2)
            line = line_of(text, m.start())
            before, after = _float_scope(text, m.start(), m.end(), limits)
            rows = body.count("\\\\")

            cap_body, cap_before, cap_after = (bool(CAPTION.search(s)) for s in (body, before, after))
            has_cap = cap_body or cap_before or cap_after
            has_lab = "\\label{" in body or "\\label{" in before or "\\label{" in after
            if not has_cap:
                res.findings.append(Finding("表格無 \\caption，正文無從稱呼它", path, line))
            elif not has_lab:
                res.findings.append(Finding("表格有 \\caption 但無 \\label，無法 \\cref", path, line))
            elif cap_after and not cap_body and not cap_before:
                res.findings.append(
                    Finding("caption 寫在表下；全庫一律表上（移到 \\begin{tabularx} 之前）", path, line)
                )

            if env == "xltabular":
                for cmd in ("endhead", "endlastfoot"):
                    if f"\\{cmd}" not in body:
                        lack = "續頁沒有表頭" if cmd == "endhead" else "表尾沒有 bottomrule"
                        res.findings.append(Finding(f"xltabular 缺 \\{cmd}，跨頁時{lack}", path, line))
            elif rows > limits["max-tabularx-rows"]:
                res.findings.append(
                    Finding(
                        f"{rows} 列的表用 tabularx（浮動體不可分割，會整張衝出版心）；改用 xltabular",
                        path,
                        line,
                    )
                )
    res.summary = f"{n} 份表格型別、標題位置與跨頁機制皆合模板"
    return res


