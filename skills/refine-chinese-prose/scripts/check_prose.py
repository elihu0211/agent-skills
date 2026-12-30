#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""找出繁體中文文章裡該重讀的段落：過長、太密、流水帳、自問自答與空話。

只看 `.md`、`.qmd` 與 `.txt` 的中文散文；程式碼、表格、引文、註解與前言不算。
發現是線索，不是錯誤：逐筆判斷，合理的保留。輸出合約在 `_doc_checker.py`。
結束碼：0 沒有發現；1 有發現；2 用法錯誤（路徑不存在、沒有可檢查的檔案）。
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc

SUFFIXES = {".md", ".qmd", ".txt"}
SKIP_DIRS = {"node_modules", "__pycache__"}

MAX_SENTENCE = 80
MAX_PARAGRAPH = 250
MAX_NUMBERS = 10
MAX_ASIDES = 4
MAX_DISCLAIMERS = 3
MIN_SEQUENCE = 3
MAX_CONTRAST = 2

RULES = {
    "long-sentence": f"一句超過 {MAX_SENTENCE} 字：拆成一句一件事",
    "long-paragraph": f"一段超過 {MAX_PARAGRAPH} 字：一個論點一段",
    "dense-numbers": f"一段有 {MAX_NUMBERS} 個以上的數字：改成表格，正文留關鍵的一兩個",
    "many-asides": f"一段有 {MAX_ASIDES} 個以上的括號：重要的寫成句子，不重要的刪掉",
    "stacked-disclaimers": f"一段有 {MAX_DISCLAIMERS} 個以上的否認語：把主張寫準，限制集中寫一次",
    "diary": f"一段有 {MIN_SEQUENCE} 個以上的時序詞：先寫結果或判斷（操作步驟除外）",
    "self-question": "正文或標題是問句：直接寫答案",
    "empty-phrase": "空話或開場白：刪掉，或換成具體的事",
    "nominalized": "「進行＋動詞」：直接用動詞",
    "unresolved-placeholder": "還有〈待補〉：向作者要資料，補上後刪掉標記",
    "contrast-pattern": f"一個檔案裡「不是…而是」「不僅…更」超過 {MAX_CONTRAST} 次：改成直述句",
}

HAN = re.compile(r"[㐀-鿿]")
NUMBER = re.compile(r"\d+(?:[,.:]\d+)*")
SEQUENCE = re.compile(r"首先|其次|接著|然後|隨後|後來|之後我們|最後")
DISCLAIMER = re.compile(
    r"不代表|不宣稱|不主張|不可宣稱|不可主張|不能宣稱|不能主張|並非表示|不表示|無法宣稱|無法主張"
)
EMPTY = re.compile(
    r"值得注意的是|值得一提的是|綜上所述|總而言之|不言而喻|眾所周知|至關重要|舉足輕重|不可或缺的角色"
    r"|奠定[^，。；]{0,8}基礎|隨著[^，。；]{0,20}(?:快速|蓬勃|迅速|日益|不斷)[^，。；]{0,6}(?:發展|進步|普及|變化)"
    r"|(?:大幅|顯著|有效)(?:地)?(?:提升|改善|優化|降低)(?![^，。；]{0,20}\d)|深遠的?影響|全方位|賦能"
)
NOMINALIZED = re.compile(
    r"進行(?:了|一次|一個|相關)?(?:分析|評估|檢核|檢查|驗證|測試|規劃|設計|開發|比較|討論|研究|處理|量測|調整|確認|說明|修改|改善|整合|停止|啟動)"
)
CONTRAST = re.compile(
    r"(?:不是|並非)[^。；！？]{1,30}而是|不僅(?:僅)?[^。；！？]{1,30}(?:更|還|也)"
)
PLACEHOLDER = re.compile(r"〈待補[^〉]*〉")
QUESTION = re.compile(r"[？?]\s*[」』”)）*]*$")

COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
CITATION = re.compile(r"\[[^\[\]]*@[\w:.-]+[^\[\]]*\]|-?@[\w:.-]*\w")
LINK = re.compile(r"!?\[([^\[\]]*)\]\([^()\s]*(?:\s+\"[^\"]*\")?\)")
ATTRIBUTE = re.compile(r"\{[#.][^{}]*\}")
MATH = re.compile(r"\$[^$\n]+\$")
QUOTED = re.compile(r"「[^「」]*」|『[^『』]*』")
HEADING = re.compile(r"^ {0,3}#{1,6}\s+(.*)$")
ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
OTHER_BLOCK = re.compile(r"^\s*(?:\||>|:::|: |\[\^|\{\{<|\\)")


@dataclass(frozen=True)
class Block:
    line: int
    text: str
    heading: bool = False
    ordered: bool = False


def _blank(match: re.Match[str]) -> str:
    return "\n" * match.group(0).count("\n")


def _clean(text: str) -> str:
    """去掉不是散文的記號；連結留下看得到的文字。"""
    for pattern in (MATH, CITATION, ATTRIBUTE):
        text = pattern.sub("", text)
    return LINK.sub(r"\1", text).replace("**", "").strip()


def blocks(text: str) -> Iterator[Block]:
    """依空行、標題與清單項目切出散文區塊；相鄰的行併成一段。"""
    text = text.replace("\r\n", "\n")
    if text.startswith("---\n") and (end := text.find("\n---", 4)) != -1:
        text = "\n" * text.count("\n", 0, end + 4) + text[end + 4 :]
    text = COMMENT.sub(_blank, text)

    start, buffer, ordered, previous = 0, [], False, 0
    for number, line in dc.prose_lines(text):
        heading = HEADING.match(line)
        item = ITEM.match(line)
        breaks = (
            not line.strip()
            or heading
            or item
            or OTHER_BLOCK.match(line)
            or number != previous + 1
        )
        previous = number
        if breaks and buffer:
            yield Block(start, _clean("".join(buffer)), ordered=ordered)
            buffer = []
        if heading:
            yield Block(number, _clean(heading.group(1)), heading=True)
        elif line.strip() and not OTHER_BLOCK.match(line):
            if not buffer:
                start, ordered = (
                    number,
                    bool(item and item.group(0).strip()[0].isdigit()),
                )
            buffer.append(ITEM.sub("", line, count=1).strip())
    if buffer:
        yield Block(start, _clean("".join(buffer)), ordered=ordered)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[。！？；])", text) if s.strip()]


def check_block(block: Block) -> Iterator[tuple[str, str]]:
    """一個區塊的發現：(規則, 說明)。引號裡是別人的話或被討論的詞，不算作者的用語。"""
    text = block.text
    own = QUOTED.sub("", text)
    if block.heading:
        if QUESTION.search(own):
            yield "self-question", f"標題是問句：{text}"
        return

    parts = sentences(text)
    if parts and (longest := max(parts, key=len)) and len(longest) > MAX_SENTENCE:
        yield "long-sentence", f"最長一句 {len(longest)} 字：{longest[:24]}…"
    if len(text) > MAX_PARAGRAPH:
        yield "long-paragraph", f"{len(text)} 字：{text[:24]}…"
    if (count := len(NUMBER.findall(text))) >= MAX_NUMBERS:
        yield "dense-numbers", f"{count} 個數字：{text[:24]}…"
    if (count := len(re.findall(r"[（(]", text))) >= MAX_ASIDES:
        yield "many-asides", f"{count} 個括號：{text[:24]}…"
    if (count := len(DISCLAIMER.findall(own))) >= MAX_DISCLAIMERS:
        yield "stacked-disclaimers", f"{count} 個否認語：{text[:24]}…"
    if not block.ordered and len(found := SEQUENCE.findall(own)) >= MIN_SEQUENCE:
        yield "diary", f"時序詞 {'、'.join(found)}"
    if question := next((s for s in sentences(own) if QUESTION.search(s)), None):
        yield "self-question", question[:40]
    if found := EMPTY.findall(own):
        yield "empty-phrase", "、".join(dict.fromkeys(found))
    if found := PLACEHOLDER.findall(text):
        yield "unresolved-placeholder", "、".join(found)[:60]
    if found := NOMINALIZED.findall(own):
        yield "nominalized", "、".join(dict.fromkeys(found))


def check_text(text: str, name: str) -> list[dc.Finding]:
    findings: list[dc.Finding] = []
    contrasts: list[int] = []
    for block in blocks(text):
        if not HAN.search(block.text):
            continue
        findings += [
            dc.Finding(rule, name, block.line, message)
            for rule, message in check_block(block)
        ]
        contrasts += [block.line] * len(CONTRAST.findall(QUOTED.sub("", block.text)))
    if len(contrasts) > MAX_CONTRAST:
        where = "、".join(map(str, dict.fromkeys(contrasts)))
        findings.append(
            dc.Finding(
                "contrast-pattern",
                name,
                contrasts[0],
                f"共 {len(contrasts)} 次，在第 {where} 行",
            )
        )
    return findings


def collect(paths: list[Path]) -> list[Path]:
    out: list[Path] = []
    for path in paths:
        dc.require_path(path)
        if path.is_file():
            if path.suffix.lower() not in SUFFIXES:
                raise dc.UsageError(
                    f"不支援的檔案類型：{path}（可用：{'、'.join(sorted(SUFFIXES))}）"
                )
            out.append(path)
            continue
        for child in sorted(path.rglob("*")):
            parents = child.relative_to(path).parts[:-1]
            hidden = any(p.startswith(".") or p in SKIP_DIRS for p in parents)
            if child.is_file() and child.suffix.lower() in SUFFIXES and not hidden:
                out.append(child)
    if not out:
        raise dc.UsageError("沒有可檢查的 .md、.qmd 或 .txt 檔")
    return list(dict.fromkeys(out))


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        description="找出中文文章裡該重讀的段落；發現是線索，逐筆判斷"
    )
    parser.add_argument("paths", nargs="*", type=Path, help="檔案或目錄")
    parser.add_argument("--json", action="store_true", help=dc.JSON_HELP)
    parser.add_argument(
        "--limit", type=int, default=50, help="文字輸出最多幾筆，0 為全部（預設 50）"
    )
    parser.add_argument("--list", action="store_true", help="列出規則與門檻後結束")
    args = parser.parse_args()
    if args.list:
        for rule, meaning in RULES.items():
            print(f"{rule}: {meaning}")
        return 0
    try:
        if not args.paths:
            raise dc.UsageError("請給檔案或目錄")
        files = collect(args.paths)
        findings: list[dc.Finding] = []
        for path in files:
            try:
                findings += check_text(
                    path.read_text(encoding="utf-8-sig"), path.as_posix()
                )
            except UnicodeDecodeError as e:
                raise dc.UsageError(
                    f"不是 UTF-8 文字檔：{path}（{e.reason}）"
                ) from None
    except dc.UsageError as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 2
    return dc.emit_report(
        findings,
        as_json=args.json,
        summary=f"{len(files)} 個檔案，{len(findings)} 處該重讀",
        limit=args.limit,
    )


if __name__ == "__main__":
    raise SystemExit(main())
