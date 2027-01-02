"""成書慣例的單一來源：命名與編號讀 `assets/book.json`，範本清單與骨架由 `assets/templates/` 推得。

知識庫要改命名或編號時，在 `.agents/obsidian-book.json`（舊名 `.agents/knowledge-book.json` 仍相容）只寫要改的鍵。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import _doc_checker as dc

ASSETS = Path(__file__).resolve().parent.parent / "assets"
TEMPLATES = ASSETS / "templates"
CONFIGS = (Path(".agents") / "obsidian-book.json", Path(".agents") / "knowledge-book.json")
SCHEMA = {
    "index": "str",
    "layer": "str",
    "draft_status": "str",
    "chapter_step": "int",
    "chapter_name": "str",
    "glossary_name": "str",
}
# 範本變數。`{{title}}` 與 `{{date}}` 是 Obsidian 核心外掛 Templates 的內建變數，在 app 裡插入範本時會自動代入
VARIABLE = re.compile(r'"\{\{([a-z_]+)\}\}"|\{\{([a-z_]+)\}\}')
HINT = "%% 填："  # 給作者的提示；Obsidian 閱讀檢視不顯示，Mermaid 區塊裡是註解
HEADING2 = re.compile(r"^## (.+?)\s*$", re.MULTILINE)
TYPE = re.compile(r"^type: (\S+)$", re.MULTILINE)


def load_book(start: Path) -> dict[str, Any]:
    """內建慣例，加上 `start` 往上第一個 `.agents/obsidian-book.json`（或舊名 `knowledge-book.json`）的覆寫。"""
    book = dc.load_json_config(ASSETS / "book.json", SCHEMA, required=True)
    here = start.resolve()
    path = next((p / cfg for p in (here, *here.parents) for cfg in CONFIGS if (p / cfg).is_file()), None)
    if path:
        book |= dc.load_json_config(path, SCHEMA)
    if book["chapter_step"] < 2:
        raise dc.UsageError(f"chapter_step 須為 2 以上的整數，實際：{book['chapter_step']}")
    for key, needed in (("chapter_name", ("{topic}", "{chapter}")), ("glossary_name", ("{topic}",))):
        if missing := [part for part in needed if part not in book[key]]:
            raise dc.UsageError(f"{key} 須含 {'、'.join(missing)}，實際：{book[key]!r}")
    return book


def template_names() -> list[str]:
    return sorted(p.name for p in TEMPLATES.glob("*.md"))


def render(name: str, values: Mapping[str, Any]) -> str:
    """代入範本變數；沒給值的原樣留下。整數連同外層引號一起換掉，屬性才是數字而不是文字。"""

    def fill(m: re.Match[str]) -> str:
        value = values.get(m.group(1) or m.group(2))
        if value is None:
            return m.group(0)
        return f'"{value}"' if m.group(1) and not isinstance(value, int) else str(value)

    return VARIABLE.sub(fill, (TEMPLATES / name).read_text(encoding="utf-8"))


def vault_template(name: str, book: Mapping[str, Any]) -> str:
    """放進知識庫 `_templates/` 的版本：先代入慣例，其餘變數留給 Obsidian 或作者。"""
    return render(name, book)


def audit_config(book: Mapping[str, Any]) -> dict[str, Any]:
    """與範本、命名、編號一致的 audit-obsidian-vault 設定。"""
    texts = [(TEMPLATES / name).read_text(encoding="utf-8") for name in template_names()]
    sections = [HEADING2.findall(text) for text in texts]
    required = [s for s in sections[0] if all(s in others for others in sections)]
    # 結尾順序：每份範本都有的章節，加上排在它後面的
    after = [s for others in sections for s in others[others.index(required[0]) + 1 :]]
    name = "".join(
        {"{topic}": "{topic}", "{chapter}": ".+"}.get(part, re.sub(r"([\\.^$*+?{}\[\]|()])", r"\\\1", part))
        for part in re.split(r"(\{topic\}|\{chapter\})", book["chapter_name"])
    )
    return {
        "layout": "graph",
        "index": f"{book['index']}.md",
        "types": sorted({kind for text in texts for kind in TYPE.findall(text)}),
        "required_keys": ["order"],
        "integer_keys": ["order"],
        "h1_matches_filename": True,
        "lead_links_topic": True,
        "required_sections": required,
        "tail_sections": list(dict.fromkeys([*required, *after])),
        "chapter_step": book["chapter_step"],
        "chapter_name_pattern": name,
        "chapter_index": True,
    }
