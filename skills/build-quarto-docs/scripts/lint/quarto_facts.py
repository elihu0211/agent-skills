"""檢查要照著判斷、Quarto 又沒有介面可問的規定，只在這裡宣告。

tests/test_upstream.py 在裝了 Quarto 的機器上拿它們和安裝版本的原始檔比對：Quarto 升級後改了，測試會指出是哪一項。
"""

from __future__ import annotations

#: 內建的交叉引用型別（share/filters/main.lua 的 valid_ref_types()）：定理類、浮動體、callout、證明類，加上 eq 與 sec。
#: 專案以 crossref.custom 自訂的型別由 settings.crossref_types 從設定讀。
CROSSREF_TYPES = (
    "thm", "lem", "cor", "prp", "cnj", "def", "exm", "exr", "alg",
    "fig", "tbl", "lst", "nte", "wrn", "cau", "tip", "imp", "prf", "rem", "sol",
    "eq", "sec",
)  # fmt: skip
#: LaTeX 輸出沒寫 pdf-engine 時用的引擎（share/schema/document-options.yml 的 pdf-engine 說明）
DEFAULT_LATEX_ENGINE = "lualatex"
#: post-render 時列出這次編出的檔案的環境變數，相對專案根、一行一個（https://quarto.org/docs/projects/scripts.html）
RENDERED_FILES_ENV = "QUARTO_PROJECT_OUTPUT_FILES"
