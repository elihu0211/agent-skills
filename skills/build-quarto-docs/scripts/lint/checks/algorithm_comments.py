"""algorithm2e 的行尾註解讓 PDF 多出一行只有行號的空行。

`\\tcp*{}`、`\\tcc*{}`（與 `\\SetKwComment` 定義的同類指令）不帶 `[f]`／`[h]` 時自己結束該行。兩種寫法會再多一行：

- 寫在 `\\lIf`、`\\lElse`、`\\lForEach` 這類單行條件的引數裡或緊接在後面：單行指令本身還會收尾一次。
- 後面再接 `\\;`。

改成 `\\tcp*[f]{}`（靠右、不換行）即可；render 不會報任何訊息，只有看 PDF 才知道。
"""

from __future__ import annotations

import re
from pathlib import Path

from lint.files import read_text
from lint.library import sources
from lint.project import label
from lint.result import Finding, Result
from lint.text import (
    blank_fences,
    close_brace,
    is_raw_latex,
    line_of,
    strip_latex_comments,
)

NAME = "algorithm-comments"
STAGE = "source"
HINT = (
    "  單行條件裡的行尾註解寫 \\tcp*[f]{…}（或放進指令的圓括號：\\lIf(\\tcp*[f]{…}){條件}{敘述}）；\n"
    "  \\tcp*{…} 自己結束該行，後面不要再接 \\;。"
)

ENVIRONMENT = re.compile(r"\\begin\{(algorithm2e|algorithm\*?|function\*?|procedure\*?)\}(.*?)\\end\{\1\}", re.DOTALL)
CUSTOM_COMMENT = re.compile(r"\\SetKwComment\{\\?([A-Za-z]+)\}")
#: 單行指令與它的引數個數
ONE_LINERS = {
    "lIf": 2, "lElseIf": 2, "lElse": 1, "lFor": 2, "lForEach": 2, "lForAll": 2,
    "lWhile": 2, "lRepeat": 2, "lCase": 2, "lOther": 1,
}  # fmt: skip
ONE_LINER = re.compile(rf"\\({'|'.join(ONE_LINERS)})(?![A-Za-z])")


def _ending_comments(body: str, names: set[str]) -> list[tuple[int, int]]:
    """會結束該行的行尾註解：（起點, 終點之後）。`[f]`、`[h]` 不換行，不算。"""
    rx = re.compile(rf"\\(?:{'|'.join(sorted(names))})\*(?![A-Za-z])\s*(?:\[([a-z]*)\]\s*)?(?=\{{)")
    found = []
    for m in rx.finditer(body):
        end = close_brace(body, m.end())
        if m.group(1) not in ("f", "h") and end >= 0:
            found.append((m.start(), end + 1))
    return found


def _skip_space(s: str, i: int) -> int:
    while i < len(s) and s[i].isspace():
        i += 1
    return i


def _one_liner_spans(body: str) -> list[tuple[int, int, str]]:
    """每個單行指令的引數範圍：（起點, 終點之後, 指令名）。名稱後的圓括號註解不算引數。"""
    spans = []
    for m in ONE_LINER.finditer(body):
        i = _skip_space(body, m.end())
        if i < len(body) and body[i] == "(" and (end := close_brace(body, i, "()")) >= 0:
            i = _skip_space(body, end + 1)
        start, taken = i, 0
        while taken < ONE_LINERS[m.group(1)] and i < len(body) and body[i] == "{":
            end = close_brace(body, i)
            if end < 0:
                break
            taken, i = taken + 1, end + 1
            if taken < ONE_LINERS[m.group(1)]:
                i = _skip_space(body, i)
        if taken == ONE_LINERS[m.group(1)]:
            spans.append((start, i, m.group(1)))
    return spans


def _body_findings(body: str, names: set[str]) -> list[tuple[int, str]]:
    """一個演算法環境裡的問題：（註解位置, 訊息）。同一個註解只報一次。"""
    spans = _one_liner_spans(body)
    out: dict[int, str] = {}
    for start, end in _ending_comments(body, names):
        rest = body[end:]
        inside = next((name for a, b, name in spans if a <= start < b), None)
        after = next((name for _, b, name in spans if b <= start and not body[b:start].strip(" \t")), None)
        if inside:
            out[start] = f"\\{inside} 引數裡的行尾註解沒帶 [f]，PDF 多出一個空行號"
        elif after:
            out[start] = f"\\{after} 後面接的行尾註解沒帶 [f]，PDF 多出一個空行號"
        elif rest.lstrip().startswith("\\;"):
            out[start] = "行尾註解已經結束該行，後面的 \\; 讓 PDF 多出一個空行號"
    return sorted(out.items())


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    n = 0
    for path in sources(root):
        text = strip_latex_comments(blank_fences(read_text(path), is_raw_latex))
        n += 1
        names = {"tcp", "tcc", *CUSTOM_COMMENT.findall(text)}
        for env in ENVIRONMENT.finditer(text):
            res.findings += [
                Finding(message, path, line_of(text, env.start(2) + at))
                for at, message in _body_findings(env.group(2), names)
            ]
    res.summary = f"{n} 份演算法的行尾註解都不會多出空行號"
    return res
