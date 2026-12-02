"""規格 → Markdown 大綱：簡報內容的純文字孿生，供 diff、審稿與全文檢索。

不依賴 python-pptx 的部分只有本檔的輔助函式；每個區塊輸出成哪一段 Markdown 寫在區塊自己的模組（`Block.outline`），
所以 `export` 執行時會載入區塊登記表。內容與 PPTX 同源（都讀同一份規格），改規格後大綱跟著變；PPTX 是二進位檔，
審稿與 git diff 看這份。講稿備註放在頁末的引言區塊。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .config import format_author, normalize_authors
from .spec import as_lines, slides_of, validate


def _cell(value: Any) -> str:
    text = value[0] if isinstance(value, list) else str(value)
    return text.replace("|", "\\|").replace("\n", " ")


def md_table(rows: Sequence[Sequence[Any]]) -> str:
    """Markdown 管線表：首列是欄名；`[文字, kind]` 的儲存格只取文字。"""
    head, *body = rows
    out = ["| " + " | ".join(_cell(c) for c in head) + " |", "|" + " --- |" * len(head)]
    out += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in body]
    return "\n".join(out)


def md_titled(items: Sequence[Mapping[str, Any]], body_key: str = "body") -> str:
    """一組「**標題**：說明」條列。"""
    out = []
    for it in items:
        body = "；".join(as_lines(it.get(body_key)))
        out.append(f"- **{it['title']}**" + (f"：{body}" if body else ""))
    return "\n".join(out)


def export(spec: Mapping[str, Any]) -> str:
    """回傳完整的 Markdown 大綱（先驗證規格）。"""
    from .blocks import REGISTRY  # 延後匯入：區塊模組匯入本檔的輔助函式

    validate(spec)
    out = [f"# {str(spec['title']).replace(chr(10), '')}", "", f"{spec['subtitle']}", ""]
    meta = [f"作者：{format_author(normalize_authors(spec['author']))}"]
    meta += [f"{k}：{spec[k]}" for k in ("date",) if spec.get(k)]
    out += ["　".join(meta), ""]
    if spec.get("notes"):
        out += [f"> 講稿：{spec['notes']}", ""]
    for page in slides_of(spec):
        label = f"{page['ref']}　" if page["ref"] else ""
        out += [f"## {label}{page['title']}", ""]
        if page["type"] == "divider" and page["sub"]:
            out += [page["sub"], ""]
        if page["type"] == "closing":
            out += [x for x in (page["sub"], page["meta"]) if x] + [""]
        for kind, kw in page["blocks"]:
            out += [REGISTRY[kind].outline(kw), ""]
        if page["notes"]:
            out += [f"> 講稿：{page['notes']}".replace("\n", "\n> "), ""]
    return "\n".join(out).rstrip() + "\n"
