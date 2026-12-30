"""tikz-styles.tex 的 xeCJK 相容段：TikZ 節點裡的中文換行要編得過。

上游同一個函式有兩種壞法：它讀的變數不存在（plain），或前面的深層分組段落已建過那個變數、於是插進
TikZ 正在解析的路徑（deep）。

實際呼叫 XeLaTeX，只用 TeX 發行版內附的字型（中文字不會有字形，換行邊界的處理照樣會跑），不依賴系統字型。
這台沒有 XeLaTeX 或缺套件就略過。
"""

from __future__ import annotations

import re
import shutil
import subprocess
import warnings
from pathlib import Path

import pytest

STYLES = Path(__file__).parents[1] / "assets" / "latex" / "tikz-styles.tex"
FONT = "lmroman10-regular.otf"
DEEP = "{" * 30 + r"x\par" + "}" * 30  # 讓各分組層級的變數都先建起來
BODY = r"""\begin{document}
\tikz\node[align=center,text width=4cm]{中\\文};
\tikz\node[align=left,text width=3cm]{很長的中文句子會自動換行很長的中文句子會自動換行\\下一行 ABC};

段落甲\\乙
\end{document}
"""
CASES = {
    "plain": BODY,
    "deep": BODY.replace(r"\begin{document}", r"\begin{document}" + DEEP, 1),
}


def found(name: str) -> bool:
    return bool(shutil.which("kpsewhich")) and subprocess.run(["kpsewhich", name], capture_output=True, check=False).returncode == 0


pytestmark = pytest.mark.skipif(
    not (shutil.which("xelatex") and all(map(found, ("xeCJK.sty", "tikz.sty", FONT)))),
    reason="這台沒有 XeLaTeX、xeCJK、TikZ 或 Latin Modern",
)


def compat_block() -> str:
    blocks = re.findall(r"^\\ExplSyntaxOn$.*?^\\ExplSyntaxOff$", STYLES.read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL)
    assert len(blocks) == 1, "tikz-styles.tex 應該只有相容段這一個 expl3 區塊"
    return blocks[0]


def compile_tex(tmp_path: Path, case: str, before: str = "", after: str = "") -> tuple[bool, str]:
    """before／after：相容段放在載入 xeCJK 之前或之後。"""
    source = "\n".join(
        [r"\documentclass{article}", before, r"\usepackage{xeCJK}", rf"\setCJKmainfont{{{FONT}}}", r"\usepackage{tikz}", after, CASES[case]]
    )
    (tmp_path / "t.tex").write_text(source, encoding="utf-8")
    run = subprocess.run(
        ["xelatex", "-interaction=nonstopmode", "-halt-on-error", "t.tex"],
        cwd=tmp_path, capture_output=True, encoding="utf-8", errors="replace", timeout=240,
        check=False,
    )
    return run.returncode == 0, run.stdout[-2000:]


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("position", ["before", "after"])
def test_compiles_with_compat_block(tmp_path, position, case):
    ok, log = compile_tex(tmp_path, case, **{position: compat_block()})
    assert ok, log


def test_report_when_block_is_no_longer_needed(tmp_path):
    if all(compile_tex(tmp_path, case)[0] for case in CASES):
        warnings.warn(
            "這台的 xeCJK 不加相容段也編得過；CTAN 最新版也如此時，可刪掉 tikz-styles.tex 的相容段與本測試",
            stacklevel=1,
        )
