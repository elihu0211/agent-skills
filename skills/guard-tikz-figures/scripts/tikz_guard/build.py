"""整批編譯：共用同一份前置的圖放進同一份文件，一次 TeX 啟動處理整批；某張圖編不過就拿掉它重編其餘的。"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path

from .context import Context
from .measure import measure_pdf
from .source import TEMP_PREFIX, Figure
from .toolchain import EnvError, run

PAGE = "paperwidth=150cm,paperheight=150cm,margin=5cm"
MARK = r"""
\makeatletter
\@ifpackageloaded{geometry}{\geometry{%(page)s}}{\usepackage[%(page)s]{geometry}}
\makeatother
\newcommand\tikzguardmark[2]{\definecolor{tikzguardmark}{RGB}{1,#1,#2}%%
  \path[draw=tikzguardmark,line width=0.1pt,solid,-,fill=none,draw opacity=1]
  (current bounding box.south west) rectangle (current bounding box.north east);}
"""


def document(ctx: Context, figures: list[tuple[int, Figure]]) -> str:
    """每張圖一頁；記號框的顏色帶著圖在整批裡的序號 k，重編時序號不變。"""
    pages = []
    for k, fig in figures:
        cut = fig.code.rfind("\\end{tikzpicture}")
        code = f"{fig.code[:cut]}\\tikzguardmark{{{k // 256}}}{{{k % 256}}}\n{fig.code[cut:]}"
        pages.append(f"\\clearpage\\thispagestyle{{empty}}\\typeout{{TIKZGUARD-BEGIN {k}}}%\n"
                     f"\\noindent{code}\\par\n\\typeout{{TIKZGUARD-END {k}}}%\n")
    return (f"{ctx.preamble}\n{MARK % {'page': PAGE}}\n\\begin{{document}}\n{ctx.body_head}\n"
            f"\\pagestyle{{empty}}\n{''.join(pages)}\\end{{document}}\n")


def compile_batch(ctx: Context, figures: list[Figure], timeout: int, keep_pdf: Path | None) -> dict[int, dict]:
    """編譯一批圖，回傳「序號 k（從 1 起）→ 量測或錯誤」。"""
    results: dict[int, dict] = {}
    pending = list(range(1, len(figures) + 1))
    env = {**os.environ, "max_print_line": "10000",
           "TEXINPUTS": os.pathsep.join([".", *(str(p) for p in ctx.inputs)]) + os.pathsep}
    # Windows 上防毒或還沒結束的子行程可能暫時鎖住中繼檔，刪不乾淨不該讓已量好的結果失敗
    with tempfile.TemporaryDirectory(prefix=TEMP_PREFIX, ignore_cleanup_errors=True) as tmp:
        tmpdir = Path(tmp)
        while pending:
            batch = [(k, figures[k - 1]) for k in pending]
            (tmpdir / "tikz-guard.tex").write_text(document(ctx, batch), encoding="utf-8")
            done = run([ctx.engine, "-interaction=nonstopmode", "-halt-on-error", "-file-line-error", "./tikz-guard.tex"],
                       tmpdir, timeout, env)
            logfile = tmpdir / "tikz-guard.log"
            log = logfile.read_text(encoding="utf-8", errors="replace") if logfile.is_file() else done.stdout
            pdf = tmpdir / "tikz-guard.pdf"
            if done.returncode == 0 and pdf.is_file():
                if keep_pdf:
                    shutil.copyfile(pdf, keep_pdf)
                measured = measure_pdf(pdf)
                missing = missing_glyphs(log)
                for k in pending:
                    results[k] = measured.get(k) or {"skip": "圖沒有畫出內容（overlay 或空白圖），略過"}
                    if k in missing and "raw" in results[k]:
                        chars = "".join(sorted(missing[k]))[:12]
                        results[k]["warn"] = f"字型缺字（{chars}）：前置的字型沒有這些字，它們不會印出來，字寬也量不準"
                break
            failed, message = failing_figure(log)
            if failed not in pending:
                raise EnvError(f"LaTeX 前置編譯失敗（{Path(ctx.engine).name}）：\n{message}")
            pending.remove(failed)
            results[failed] = {"error": message}
    return results


def missing_glyphs(log: str) -> dict[int, set[str]]:
    """log 的 Missing character 警告，依出現位置歸到整批的第 k 張圖。"""
    found: dict[int, set[str]] = {}
    marks = [(m.start(), int(m.group(1))) for m in re.finditer(r"TIKZGUARD-BEGIN (\d+)", log)]
    for m in re.finditer(r"Missing character: There is no (\S+)", log):
        before = [k for pos, k in marks if pos < m.start()]
        if before:
            found.setdefault(before[-1], set()).add(m.group(1))
    return found


def failing_figure(log: str) -> tuple[int | None, str]:
    """log 裡第一個錯誤落在哪張圖（整批的序號 k），以及錯誤摘要。"""
    err = re.search(r"^(?:\S*:\d+: |! ).*$", log, re.MULTILINE)
    if not err:
        return None, "\n".join(log.strip().splitlines()[-8:])
    lines = log[err.start() :].splitlines()
    context = [re.sub(r"^l\.\d+\s*", "", line).strip() for line in lines[1:8] if re.match(r"^l\.\d+", line)]
    message = (lines[0] + (f"（出錯處：{context[0]}）" if context else "")).strip()
    begins = list(re.finditer(r"TIKZGUARD-BEGIN (\d+)", log[: err.start()]))
    if not begins:
        return None, message
    k = int(begins[-1].group(1))
    if f"TIKZGUARD-END {k}" in log[begins[-1].end() : err.start()]:
        return None, message  # 錯在兩張圖之間，不是圖本身
    return k, re.sub(r"^\S*tikz-guard\.tex:\d+: ", "", message)
