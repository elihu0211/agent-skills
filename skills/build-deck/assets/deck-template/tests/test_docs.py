"""技能文件與引擎一致：字數上限表、區塊欄位表、文件裡的範例與連結都由測試核對，不靠人記得同步。

文件在技能目錄的 `references/`；引擎單獨複製到專案時沒有它們，整個檔案略過。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
from conftest import BRAND_FILE, one_slide
from test_limits import LIMITS

from deckstyle import lint, yamlio
from deckstyle.blocks import REGISTRY
from deckstyle.spec import from_yaml, kebab

SKILL = BRAND_FILE.parents[2] / "SKILL.md"
REFS = SKILL.parent / "references"
#: 註解會指向文件章節的檔案
CODE = {".py", ".yml"}
pytestmark = pytest.mark.skipif(not (REFS / "patterns.md").is_file(), reason="引擎不在技能目錄裡，沒有參考文件")


def _table(section: str) -> list[list[str]]:
    """`patterns.md` 某一節第一張表的內容列（不含表頭與分隔列）。"""
    text = (REFS / "patterns.md").read_text(encoding="utf-8")
    body = text.split(f"\n## {section}\n", 1)[1].split("\n## ", 1)[0]
    rows = [[c.strip() for c in line.strip("|").split("|")] for line in body.splitlines() if line.startswith("|")]
    return rows[2:]


def _documented(cell: str) -> set[str]:
    """欄位欄裡的欄位：`items[{a,b}]` 展開成 items、items.a、items.b；括號裡的列舉值不算。"""
    out: set[str] = set()
    for code in re.findall(r"`([^`]+)`", re.sub(r"（[^）]*）", "", cell)):
        stack: list[str] = []
        last = ""
        for tok in re.findall(r"[\w-]+|[{}]", code):
            if tok == "{":
                stack.append(last)
            elif tok == "}":
                stack.pop()
            else:
                last = ".".join([*(stack[-1:]), tok])
                out.add(last)
    return out


def _declared(fields: Mapping[str, Any], prefix: str = "") -> set[str]:
    out: set[str] = set()
    for name in (*fields.get("req", ()), *fields.get("opt", ())):
        path = prefix + kebab(name)
        out.add(path)
        if name in fields.get("lists", {}):
            out |= _declared(fields["lists"][name], path + ".")
    return out


#: 右側卡片與節點欄位清單在正文說明，欄位表只寫欄位名稱
_SHARED = re.compile(r"^(side|thesis|side-thesis)\.|\.fields\.")
#: 欄位本身是有固定鍵的物件：引擎在 check 驗證，欄位表不展開
_OBJECTS = {
    "x-axis.title",
    "x-axis.range",
    "y-axis.title",
    "y-axis.range",
    "band.name",
    "band.kind",
    "band.lo",
    "band.hi",
}


def test_field_table_matches_the_registry() -> None:
    rows = {row[0].strip("`"): _documented(row[2]) for row in _table("區塊欄位速查")}
    assert set(rows) == {kebab(name) for name in REGISTRY}
    for name, block in REGISTRY.items():
        declared = {f for f in _declared(block.fields) if not _SHARED.search(f)}
        assert rows[kebab(name)] - _OBJECTS == declared, kebab(name)


def test_field_table_marks_the_supporting_blocks() -> None:
    """文字區塊標「輔助」：故事線以同一個宣告判斷一頁有沒有主圖。"""
    marked = {row[0].strip("`") for row in _table("區塊欄位速查") if row[1].startswith("輔助")}
    assert marked == {kebab(name) for name, block in REGISTRY.items() if not block.exhibit}


def test_limit_table_matches_the_measured_limits() -> None:
    documented = [int(n) for row in _table("字數上限速查表") for n in row[1].split("／")]
    assert sorted(documented) == sorted(limit for _, _, limit in LIMITS)


def _examples() -> list[Any]:
    out = []
    for path in sorted(REFS.glob("*.md")):
        for i, code in enumerate(
            re.findall(r"^```yaml\n(.*?)^```", path.read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL)
        ):
            if code.startswith(("slides:", "cover-figure:")):
                out.append(pytest.param(code, id=f"{path.stem}-{i}"))
    return out


@pytest.mark.parametrize("code", _examples())
def test_documented_specs_build_without_findings(code: str, build_spec: Callable[..., Path]) -> None:
    """文件裡的規格範例照貼就能建置，而且通過檢查。"""
    out = build_spec({**one_slide([("note", {"lines": ["註記"]})]), **from_yaml(yamlio.loads(code))})
    assert lint.lint_wrap(out) == []
    assert lint.lint_names(out) == []
    assert lint.lint_overlap(out) == []


def test_section_links_exist() -> None:
    """文件、程式與測試裡〈章節〉的指引都指得到標題。"""
    heads = {  # 「圖例：`legend`」這種標題，指引只寫冒號前的名稱
        p.name: {h.split("：")[0] for h in re.findall(r"^#+ (.+)$", p.read_text(encoding="utf-8"), re.MULTILINE)}
        for p in (*REFS.glob("*.md"), SKILL)
    }
    for path in (*REFS.glob("*.md"), SKILL):
        text = path.read_text(encoding="utf-8")
        for target, section in re.findall(r"\[[^\]]*\]\((?:references/|\.\./)?([\w-]+\.md)\)〈([^〉]+)〉", text):
            assert section in heads[target], f"{path.name} → {target}〈{section}〉"
    for path in (p for d in ("deckstyle", "tests") for p in (BRAND_FILE.parent / d).rglob("*") if p.suffix in CODE):
        for target, section in re.findall(r"([\w-]+\.md)〈([^〉]+)〉", path.read_text(encoding="utf-8")):
            assert section in heads[target], f"{path.name} → {target}〈{section}〉"
