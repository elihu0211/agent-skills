"""兩種版面共用：總入口、屬性、欄位詞彙、別名與正文骨架。"""

from __future__ import annotations

import fnmatch
import re
from collections import defaultdict
from collections.abc import Iterator
from typing import Any

from .finding import AuditFinding, error, warning
from .links import anchor_findings, link_findings, unclosed_findings
from .properties import assigned_types, is_date, property_problem
from .vault import Note, Vault

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
INTEGER = re.compile(r"^-?\d+$")


def common_findings(vault: Vault, rule: dict[str, Any]) -> Iterator[AuditFinding]:
    index = rule["index"]
    for rel, reason in vault.unreadable:
        yield error("unreadable", rel, f"無法以 UTF-8 讀取：{reason}")
    if not (vault.root / index).is_file():
        yield error("missing-index", index, "找不到總入口")
    assigned, reason = assigned_types(vault.root)
    if reason:
        yield warning("bad-property", ".obsidian/types.json", f"讀不出屬性型別：{reason}")
    for note in vault.notes:
        yield from _property_findings(note, assigned)
        yield from unclosed_findings(note, bases_checked=rule["layout"] == "graph")
        yield from link_findings(vault, note)
        yield from anchor_findings(vault, note)
        yield from _field_findings(note, rule)
        if note.rel != index:  # 總入口的欄位與骨架自成一格，不比照一般筆記
            yield from _required_key_findings(note, rule)
            yield from _skeleton_findings(note, rule)
    yield from _alias_findings(vault)


def _property_findings(note: Note, assigned: dict[str, str]) -> Iterator[AuditFinding]:
    if note.yaml_error:
        reason, line = note.yaml_error
        yield error("bad-yaml", note.rel, f"frontmatter 讀不出來，Obsidian 不會顯示屬性：{reason}", line)
    for key, value in note.properties.items():
        if problem := property_problem(key, value, assigned):
            line = next((n for n, s in enumerate(note.text.splitlines(), 1) if s.startswith(f"{key}:")), None)
            yield warning("bad-property", note.rel, problem, line)


def _field_findings(note: Note, rule: dict[str, Any]) -> Iterator[AuditFinding]:
    updated = note.scalar("updated")
    if not ISO_DATE.match(updated) or not is_date(updated):
        yield warning("missing-updated", note.rel, f"updated 須為 ISO 日期（實際：{updated or '缺'}）")
    kind = note.scalar("type")
    if rule["types"] and kind not in rule["types"]:
        yield warning("bad-type", note.rel, f"type: {kind or '缺'} 不在詞彙內")
    if rule["allowed_keys"] and (extra := sorted(set(note.properties) - set(rule["allowed_keys"]))):
        yield warning("bad-keys", note.rel, f"未允許的欄位：{', '.join(extra)}")
    for key in rule["integer_keys"]:
        if key in note.properties and not INTEGER.match(note.scalar(key)):
            shown = "、".join(note.values(key)) or "空"
            yield warning("non-integer", note.rel, f"{key} 須為整數（實際：{shown}）")
    for key, vocabulary in rule["enum_keys"].items():
        if bad := [v for v in note.values(key) if v not in vocabulary]:
            yield warning("bad-enum", note.rel, f"{key} 的值不在詞彙內：{'、'.join(bad)}（可用：{'、'.join(vocabulary)}）")


def _required_key_findings(note: Note, rule: dict[str, Any]) -> Iterator[AuditFinding]:
    required = list(rule["required_keys"])
    for pattern, keys in rule["required_keys_by_glob"].items():
        if fnmatch.fnmatchcase(note.rel, pattern):
            required += keys
    if missing := [key for key in dict.fromkeys(required) if not note.values(key)]:
        yield warning("missing-keys", note.rel, f"缺必填欄位：{', '.join(missing)}")


def _skeleton_findings(note: Note, rule: dict[str, Any]) -> Iterator[AuditFinding]:
    if rule["h1_matches_filename"] and (note.h1 is None or note.h1[1] != note.path.stem):
        line, shown = note.h1 or (None, "缺")
        yield warning("h1-mismatch", note.rel, f"H1 須與檔名相同（實際：{shown}）", line)
    types = rule["required_sections_types"]
    if not types or note.scalar("type") in types:
        missing = [s for s in rule["required_sections"] if not any(h.startswith(s) for _, h in note.h2)]
        if missing:
            yield warning("missing-section", note.rel, f"缺章節：{'、'.join('## ' + s for s in missing)}")
    yield from _tail_findings(note, rule["tail_sections"])


def _tail_findings(note: Note, tail: list[str]) -> Iterator[AuditFinding]:
    """第一個結尾章節出現後，後面只能接清單裡排在它之後的章節。"""
    order = " → ".join(tail)
    reached: int | None = None
    for line, heading in note.h2:
        position = next((i for i, s in enumerate(tail) if heading.startswith(s)), None)
        if position is not None and (reached is None or position >= reached):
            reached = position
        elif reached is not None:
            problem = (
                f"排在結尾章節「{tail[reached]}」之後" if position is None else f"須在「{tail[reached]}」之前"
            )
            yield warning("section-order", note.rel, f"「{heading}」{problem}（結尾順序：{order}）", line)


def _alias_findings(vault: Vault) -> Iterator[AuditFinding]:
    by_alias: dict[str, set[str]] = defaultdict(set)
    by_stem: dict[str, set[str]] = defaultdict(set)
    for note in vault.notes:
        by_stem[note.path.stem.casefold()].add(note.rel)
        for alias in note.values("aliases"):
            by_alias[alias.casefold()].add(note.rel)
    for alias, owners in sorted(by_alias.items()):
        clash = sorted(owners | by_stem[alias])
        if len(clash) > 1:
            yield warning("alias-conflict", clash[0], f"別名 {alias} 撞名：{', '.join(clash)}")
