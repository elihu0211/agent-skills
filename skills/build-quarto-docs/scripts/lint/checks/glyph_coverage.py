"""字型缺字：每個字元都要在 XeLaTeX 會交給它的那套品牌字型裡。

XeLaTeX 沒有逐字後備：字型沒有的字元印成缺字方框，render 照樣成功，只在 log 留一行 Missing character。
xeCJK 依字元分類決定交給哪一套：CJK 區段與全形標點給中文字型，其餘給英數字型。所以中文字型收了的符號
（如上標負號 ⁻），英數字型沒有，照樣缺字。這支檢查照同一套分類，逐字比對品牌字型的字元表：
正文用 base、標題用 headings、程式碼用 monospace（各自的英數, 中文兩套，填法同品牌濾鏡，見 lint/brand.py）。
數學式交給數學字型、圖表圍欄（Mermaid、Graphviz）畫成圖，都不算。

參考文獻也排進正文字型：庫與文件宣告的書目檔一併比對，只看 citeproc 會印出的欄位（annote、abstract 這類不印）。
書目裡的 LaTeX 重音與特殊字母巨集（{\\'s}、{\\L}）由 citeproc 轉成 Unicode 才交給 XeLaTeX，所以先照樣轉換再比對。
"""

from __future__ import annotations

import re
import unicodedata
from functools import cache
from pathlib import Path

import _machine

from lint.brand import brand_file, latex_fonts
from lint.files import load_yaml, read_text
from lint.library import sources
from lint.project import label, project_root
from lint.result import Finding, Result
from lint.settings import config, document_bibliography
from lint.text import fences, is_raw_latex, strip_latex_comments

NAME = "glyph-coverage"
STAGE = "source"
HINT = (
    "  缺字：換成字型有的字元，或改用 LaTeX 寫法（上標負號寫 $^{-}$）；外文人名這類非用不可的字元，"
    "在品牌檔把 base 寫成「英數字型, 中文字型」兩套，英數那套選涵蓋它們的字型（doctor.py 會確認裝了沒）。"
)

#: xeCJK 預設歸為 CJK 的區段（xeCJK.sty 的 \c__xeCJK_CJK_chars_clist）：交給中文字型。
#: 2026-12-22 核對 3.11.0；tests/test_upstream.py 拿它和這台機器裝的版本比對
CJK_RANGES = (
    (0x02EA, 0x02EB), (0x2E80, 0x2FDF), (0x2FF0, 0x2FFF), (0x3000, 0x4DBF), (0x4DC0, 0x9FFF),
    (0xA000, 0xA4CF), (0xAC00, 0xD7AF), (0xF900, 0xFAFF), (0xFE10, 0xFE1F), (0xFE30, 0xFE4F),
    (0xFF00, 0xFFEF), (0x16FE0, 0x18DFF), (0x1AFF0, 0x1B2FF), (0x1F200, 0x1F2FF), (0x20000, 0x2A6DF),
    (0x2A700, 0x2EE5F), (0x2F800, 0x2FA1F), (0x30000, 0x3347F),
)
#: 全形標點（FullLeft、FullRight 兩類）中落在上面區段以外的：也交給中文字型
CJK_PUNCT = frozenset({
    0x2018, 0x201C, 0x00B7, 0x2019, 0x201D, 0x2013, 0x2014, 0x2025, 0x2026, 0x2027, 0x2E3A,
    0xFE59, 0xFE5B, 0xFE5D, 0xFE69, 0xFE50, 0xFE52, 0xFE5A, 0xFE5C, 0xFE5E, 0xFE54, 0xFE55,
    0xFE56, 0xFE57, 0xFE6A,
})
#: 不佔字形的控制字元：異體字選擇器、零寬字元與方向控制交給字型的 shaping，不必在字元表裡
_NO_GLYPH = re.compile(r"[\u200b-\u200f\u2060-\u2064\ufe00-\ufe0f\U000e0100-\U000e01ef]")

#: 圖表圍欄：內容畫成圖，不是排進 PDF 的字
_DIAGRAM = re.compile(r"mermaid|dot|graphviz", re.IGNORECASE)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
#: 數學式（Pandoc 的 tex_math_dollars 與 LaTeX 的 \( \) \[ \]）：交給數學字型
DISPLAY_MATH = re.compile(r"\$\$.*?\$\$|\\\[.*?\\\]|\\\(.*?\\\)", re.DOTALL)
INLINE_MATH = re.compile(r"(?<![\\$])\$(?=\S)(?:[^$\n\\]|\\.)*?(?<=[^\s\\])\$(?!\d)")
INLINE_CODE = re.compile(r"`[^`\n]*`")
HEADING = re.compile(r"^#{1,6}\s")
#: 書目欄位的開頭（`author = {…`）；接續的行屬於同一欄
BIB_FIELD = re.compile(r"^\s*([A-Za-z][\w-]*)\s*=")
#: citeproc 不印出的書目欄位
BIB_UNPRINTED = frozenset({"abstract", "annote", "annotation", "comment", "file", "keywords", "owner", "timestamp"})

#: 角色 → 品牌濾鏡填的（英數, 中文）欄位
ROLES = {"body": ("mainfont", "CJKmainfont"), "heading": ("sansfont", "CJKsansfont"), "code": ("monofont", "CJKmonofont")}
ROLE_NAMES = {"body": "正文", "heading": "標題", "code": "程式碼"}


def is_cjk(cp: int) -> bool:
    """xeCJK 預設把這個字元交給中文字型嗎。"""
    return cp in CJK_PUNCT or any(lo <= cp <= hi for lo, hi in CJK_RANGES)


def _blank(m: re.Match) -> str:
    """換成等長空白，換行照留：位置與行號不變。"""
    return re.sub(r"[^\n]", " ", m.group(0))


def segments(text: str) -> list[tuple[int, str, str]]:
    """來源拆成 (行號, 角色, 文字)：正文、標題與程式碼各歸各的字型；數學式、註解與圖表圍欄不算。"""
    lines = text.split("\n")
    out: list[tuple[int, str, str]] = []
    fenced = [False] * len(lines)
    for start, end, info in fences(lines):
        for i in range(start, end + 1):
            fenced[i] = True
        body = lines[start + 1 : end]
        if is_raw_latex(info):
            if re.search(r"=(la)?tex\b", info):
                raw = "\n".join(body)
                raw = DISPLAY_MATH.sub(_blank, strip_latex_comments(raw))
                raw = INLINE_MATH.sub(_blank, raw)
                out += [(start + 2 + k, "body", line) for k, line in enumerate(raw.split("\n"))]
        elif not _DIAGRAM.search(info):
            # 程式碼儲存格的選項列（#| echo: false）不會印出
            out += [(start + 2 + k, "code", line) for k, line in enumerate(body) if not line.lstrip().startswith("#|")]
    prose = "\n".join("" if fenced[i] else line for i, line in enumerate(lines))
    prose = HTML_COMMENT.sub(_blank, prose)
    prose = DISPLAY_MATH.sub(_blank, prose)
    for i, line in enumerate(prose.split("\n"), 1):
        if not line.strip():
            continue
        out += [(i, "code", m.group(0)[1:-1]) for m in INLINE_CODE.finditer(line)]
        line = INLINE_MATH.sub(_blank, INLINE_CODE.sub(_blank, line))
        out.append((i, "heading" if HEADING.match(line) else "body", line))
    return out


#: 書目的 LaTeX 特殊字母（{\L}awrynowicz）
_LATEX_LETTERS = {
    "L": "Ł", "l": "ł", "O": "Ø", "o": "ø", "ss": "ß", "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ",
    "aa": "å", "AA": "Å", "i": "ı", "j": "ȷ",
}
#: 書目的 LaTeX 重音（Wi{\'s}niewski、{\v{S}}imkus）→ 組合用附加符號
_LATEX_ACCENTS = {
    "`": "\u0300", "'": "\u0301", "^": "\u0302", "~": "\u0303", "=": "\u0304", "u": "\u0306", ".": "\u0307",
    '"': "\u0308", "r": "\u030a", "H": "\u030b", "v": "\u030c", "d": "\u0323", "c": "\u0327", "k": "\u0328",
    "b": "\u0331",
}
LATEX_LETTER = re.compile(r"\\(ss|ae|AE|oe|OE|aa|AA|L|l|O|o|i|j)(?![A-Za-z])(?:\{\})?")
LATEX_ACCENT = re.compile(
    r"\\(?:([`'^~=.\"])\s*|([urHvdckb])(?:\s+|(?=\{)))(?:\{\s*([^{}\s]+)\s*\}|([A-Za-z\u0131\u0237]))"
)


def latex_to_unicode(text: str) -> str:
    """書目裡常見的 LaTeX 特殊字母與重音巨集換成 Unicode（照 citeproc 讀 BibTeX 的轉法）；其餘不動。"""
    text = LATEX_LETTER.sub(lambda m: _LATEX_LETTERS[m.group(1)], text)

    def accent(m: re.Match) -> str:
        base = m.group(3) or m.group(4)
        base = {"ı": "i", "ȷ": "j"}.get(base, base)  # \'{\i} 是 í：無點的 i 只是為了放重音
        return unicodedata.normalize("NFC", base + _LATEX_ACCENTS[m.group(1) or m.group(2)])

    return LATEX_ACCENT.sub(accent, text)


def bib_segments(text: str) -> list[tuple[int, str, str]]:
    """書目檔裡會印出的欄位：(行號, 角色, 文字)；條目開頭（`@book{鍵,`）、註解與不印的欄位不算。"""
    out: list[tuple[int, str, str]] = []
    field = None
    for i, line in enumerate(text.split("\n"), 1):
        stripped = line.lstrip()
        if stripped.startswith(("@", "%")):
            field = None
            continue
        if m := BIB_FIELD.match(line):
            field = m.group(1).lower()
        if field is not None and field not in BIB_UNPRINTED:
            out.append((i, "body", latex_to_unicode(line)))
    return out


@cache
def charsets(families: tuple[str, ...], dirs: tuple[Path, ...]) -> dict[str, frozenset[int]]:
    """每個家族收了哪些字元（Unicode 碼位）；這台機器沒有的家族不在結果裡。

    字型以 name 表的家族名稱比對（大小寫不分），不看檔名：XeLaTeX 依家族名稱找字型，兩者一致。
    同一家族有多套字重時取 Regular（字元表各字重通常相同，粗體也由同一家族供字）；沒有 Regular 就取先找到的那套。
    掃一次目錄就把要的家族都找齊；每個家族都找到 Regular 就提早結束。
    """
    from fontTools.ttLib import TTLibError

    want = {family.casefold(): family for family in families}
    chosen: dict[str, tuple[Path, int, bool]] = {}
    for path in _machine.font_files(dirs):
        try:
            with _machine.faces(path) as fonts:
                for index, font in enumerate(fonts):
                    names = _machine.names_by_id(font)
                    regular = any("regular" in names.get(i, ()) for i in _machine.STYLE_NAME_IDS)
                    for name in set().union(*(names.get(i, ()) for i in _machine.FAMILY_NAME_IDS)) & want.keys():
                        if name not in chosen or (regular and not chosen[name][2]):
                            chosen[name] = (path, index, regular)
        except (TTLibError, *_machine.BAD_FONT):
            continue
        if len(chosen) == len(want) and all(r for _, _, r in chosen.values()):
            break
    out = {}
    for name, (path, index, _) in chosen.items():
        with _machine.faces(path) as fonts:
            out[want[name]] = frozenset(fonts[index].getBestCmap() or {})
    return out


def _fonts(project: Path) -> dict[str, str] | None:
    brand = brand_file(project)
    if brand is None:
        return None
    typography = load_yaml(brand).get("typography")
    return latex_fonts(typography) if isinstance(typography, dict) else {}


def run(root: Path, _args=None) -> Result:
    res = Result(NAME, label(root))
    fields = _fonts(project_root(root))
    if fields is None:
        res.skipped = "專案沒有品牌檔，字型由各文件自己設定"
        return res
    if not fields:
        res.skipped = "品牌檔沒有 typography.base，濾鏡不填字型"
        return res
    families = tuple(sorted(set(fields.values())))
    found = charsets(families, tuple(_machine.font_dirs()))
    if missing := [f for f in families if f not in found]:
        res.skipped = f"這台機器找不到品牌字型 {'、'.join(missing)}（doctor.py 會列出怎麼裝）"
        return res
    texts = {path: read_text(path) for path in sources(root)}
    bibs = dict.fromkeys(config(root).bibliography)
    for path, text in texts.items():
        bibs |= dict.fromkeys(document_bibliography(path, text))
    found_segments = {path: segments(text) for path, text in texts.items()}
    found_segments |= {bib: bib_segments(read_text(bib)) for bib in bibs if bib.is_file()}
    for path, parts in found_segments.items():
        for line, missing_here in _missing(parts, fields, found).items():
            res.findings.append(Finding("缺字：" + "；".join(missing_here), path, line))
    res.summary = f"{len(texts)} 份文件與 {len(found_segments) - len(texts)} 份書目的字元都在品牌字型裡"
    return res


def _missing(
    parts: list[tuple[int, str, str]], fields: dict[str, str], found: dict[str, frozenset[int]]
) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    seen: set[tuple[int, str]] = set()
    for line, role, segment in parts:
        latin_field, cjk_field = ROLES[role]
        for ch in _NO_GLYPH.sub("", segment):
            if ch.isspace() or unicodedata.category(ch) == "Cc":
                continue
            cp = ord(ch)
            cjk = is_cjk(cp)
            family = fields.get(cjk_field if cjk else latin_field)
            if family is None or cp in found[family] or (line, ch) in seen:
                continue  # 沒設等寬英數字型時用 LaTeX 預設字型，這裡不知道它收了什麼
            seen.add((line, ch))
            kind = "中文字型" if cjk else "英數字型"
            out.setdefault(line, []).append(
                f"「{ch}」U+{cp:04X} 不在{ROLE_NAMES[role]}的{kind} {family}（{_effect(ch, found[family])}）"
            )
    return out


def _effect(ch: str, charset: frozenset[int]) -> str:
    """印出來會怎樣：XeTeX 找不到預組字時改排拆開的字母加附加符號（重音常跑位），拆不開就整個印不出來。"""
    parts = unicodedata.normalize("NFD", ch)
    if len(parts) > 1 and all(ord(c) in charset for c in parts):
        return "會拆成字母加附加符號，重音位置跑掉"
    return "印不出來"

