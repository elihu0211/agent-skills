"""mermaid_lint：draw-mermaid-diagrams 與 build-quarto-docs 共用的 Mermaid 深／淺色規則。"""

from __future__ import annotations

import sys
from pathlib import Path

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
