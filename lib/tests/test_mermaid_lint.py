"""mermaid_lint：draw-mermaid-diagrams 與 build-quarto-docs 共用的 Mermaid 深／淺色規則。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mermaid_lint as ml  # noqa: E402


def rules(block: str, **kw) -> list[tuple[str, int]]:
    return [(i.rule, i.line) for i in ml.lint_block("a.md", 10, block, **kw)]


NEO = "---\nconfig:\n  look: neo\n---\n"


def test_issues_point_at_the_offending_line():
    block = "%%{init: {'theme': 'base'}}%%\nflowchart LR\n  subgraph S1\n    A\n  end\n  style A fill:#fff\n"
    # 圍欄在第 10 行，區塊第 0 行在第 11 行
    assert sorted(rules(block)) == [("hardcoded-color", 16), ("legacy-init", 11), ("subgraph-fill", 13)]


def test_hardcoded_theme_reported_on_its_frontmatter_line():
    assert rules("---\nconfig:\n  look: neo\n  theme: base\n---\nflowchart LR\n  A\n") == [("hardcoded-theme", 14)]


def test_look_neo_must_sit_directly_under_config():
    assert rules(NEO + "flowchart LR\n  A\n", require_frontmatter=True) == []
    elsewhere = "---\ntitle: x\nlook: neo\nconfig:\n  flowchart:\n    look: neo\n---\nflowchart LR\n  A\n"
    assert rules(elsewhere, require_frontmatter=True) == [("missing-frontmatter", 10)]
    commented = "---\nconfig:\n  # look: neo\n  layout: elk\n---\nflowchart LR\n  A\n"
    assert rules(commented, require_frontmatter=True) == [("missing-frontmatter", 10)]


def test_require_frontmatter_only_for_types_whose_default_look_is_neo():
    for head in ("flowchart LR", "graph TD", "sequenceDiagram", "erDiagram", "stateDiagram-v2", "classDiagram"):
        assert rules(f"{head}\n  A\n", require_frontmatter=True) == [("missing-frontmatter", 10)], head
    for head in ("pie title 分布", "gantt", "mindmap", "timeline", "gitGraph"):
        assert rules(f"{head}\n  A\n", require_frontmatter=True) == [], head


def test_subgraph_without_an_addressable_id_is_reported():
    quoted = 'flowchart LR\n  subgraph "Quoted title only"\n    A\n  end\n  style A fill:transparent\n'
    assert rules(quoted) == [("subgraph-fill", 12)]
    bare = "flowchart LR\n  subgraph\n    A\n  end\n"
    assert rules(bare) == [("subgraph-fill", 12)]


def test_subgraph_ids_follow_mermaid():
    ok = (
        'flowchart LR\n  subgraph 現場["現場層"]\n  end\n  subgraph "Solo"\n  end\n  subgraph Plain\n  end\n'
        "  style 現場 fill:transparent\n  style Solo fill:none\n  classDef c fill:transparent\n  class Plain c\n"
    )
    assert rules(ok) == []


def test_sequence_rect_only_in_sequence_diagrams():
    assert rules(NEO + "sequenceDiagram\n  rect rgb(1, 2, 3)\n  end\n") == [("sequence-rect", 16)]
    assert rules(NEO + "flowchart LR\n  rect rgb(1, 2, 3)\n") == []


def test_example_inside_an_outer_fence_is_not_a_diagram():
    text = "````markdown\n```mermaid\nflowchart LR\n```\n````\n```{mermaid}\nflowchart LR\n```\n"
    assert ml.extract_blocks_from_text(text) == [(6, "flowchart LR")]


def test_unclosed_fence_keeps_last_line():
    text = "```mermaid\nflowchart LR\n  style A fill:#fff"
    blocks = ml.extract_blocks_from_text(text)
    assert blocks == [(1, "flowchart LR\n  style A fill:#fff")]
    assert [(i.rule, i.line) for i in ml.lint_block("a.md", 1, blocks[0][1])] == [("hardcoded-color", 3)]


def test_quarto_option_lines_before_frontmatter_are_skipped():
    head = "%%| label: fig-a\n%%| fig-cap: 圖\n"
    themed = head + "---\nconfig:\n  look: neo\n  theme: base\n---\nflowchart LR\n  A\n"
    assert rules(themed) == [("hardcoded-theme", 16)]
    assert rules(head + NEO + "flowchart LR\n  A\n", require_frontmatter=True) == []
    sequence = head + NEO + "sequenceDiagram\n  rect rgb(1, 2, 3)\n  end\n"
    assert rules(sequence) == [("sequence-rect", 18)]


@pytest.mark.parametrize(
    ("before", "indent"),
    [
        ("1. 步驟\n\n", 4),
        ("- 甲\n  - 乙\n\n", 4),
        ("- 甲\n  - 乙\n    - 丙\n\n", 6),
        ("10. 步驟\n延續行\n\n", 4),
        ("- 項目\n\n  段落\n\n", 4),
    ],
)
def test_fence_indented_inside_a_list_is_a_diagram(before, indent):
    pad = " " * indent
    body = ["```mermaid", "---", "config:", "  look: neo", "---", "flowchart LR", "  A", "```"]
    text = before + "".join(f"{pad}{ln}\n" for ln in body)
    start = before.count("\n") + 1
    block = "---\nconfig:\n  look: neo\n---\nflowchart LR\n  A"
    assert ml.extract_blocks_from_text(text) == [(start, block)]
    assert ml.lint_block("a.md", start, block, require_frontmatter=True) == []


def test_fence_on_the_list_marker_line_is_a_diagram():
    assert ml.extract_blocks_from_text("- ```mermaid\n  flowchart LR\n  ```\n") == [(1, "flowchart LR")]


@pytest.mark.parametrize(
    "text",
    [
        "段落\n\n    ```mermaid\n    flowchart LR\n    ```\n",
        "- 項目\n\n段落\n\n    ```mermaid\n    flowchart LR\n    ```\n",
        "- 項目\n## 標題\n\n    ```mermaid\n    flowchart LR\n    ```\n",
        "- 項目\n\n      ```mermaid\n      flowchart LR\n      ```\n",
        "- - -\n\n    ```mermaid\n    flowchart LR\n    ```\n",
        "版本\n2. 不能打斷段落\n\n    ```mermaid\n    flowchart LR\n    ```\n",
    ],
)
def test_indented_code_block_is_not_a_diagram(text):
    assert ml.extract_blocks_from_text(text) == []


def test_unclosed_fence_in_a_list_ends_with_the_list_item():
    text = "- 項目\n\n  ```text\n  內容\n段落\n\n```mermaid\nflowchart LR\n```\n"
    assert ml.fences(text.splitlines()) == [(2, 3, "text"), (6, 8, "mermaid")]


@pytest.mark.parametrize(("name", "dropped"), [("a.qmd", True), ("a.md", False)])
def test_mmdc_gets_what_the_renderer_would_see(monkeypatch, name, dropped):
    """Quarto 會拿掉 `%%|` 選項列再交給 Mermaid；一般 Markdown 閱讀器不會。"""
    seen: list[str] = []

    def fake_run(cmd, **_):
        seen.append(Path(cmd[cmd.index("-i") + 1]).read_text(encoding="utf-8"))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(ml.subprocess, "run", fake_run)
    options = "%%| label: fig-a\n%%| fig-cap: 圖\n"
    diagram = NEO + "flowchart LR\n  A"
    assert ml.check_mmdc(name, 1, options + diagram) == []
    assert seen == [diagram if dropped else options + diagram]
