"""graph 版面：全庫唯一檔名、以 topics 與 MOC 連成圖、原生 Bases。"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from .bases import base_findings
from .config import DEFAULT_MAX_DEPTH
from .finding import AuditFinding, error, warning
from .notes import INTEGER
from .vault import WIKILINK, Note, Vault


@dataclass(frozen=True)
class Topic:
    """`topics` 清單的一項。"""

    text: str
    target: str | None  # 不是 wikilink 時為 None
    hits: tuple[str, ...] | None  # 解析到的筆記；找不到目標時為 None


class Graph:
    """由 `type: moc` 與 `topics` 推得的關係，各規則共用。"""

    def __init__(self, vault: Vault, rule: dict[str, Any]) -> None:
        self.vault, self.rule = vault, rule
        self.index: str = rule["index"]
        self.members = [note for note in vault.notes if note.rel != self.index]
        self.mocs = {note.rel for note in vault.notes if note.scalar("type") == "moc"}
        self.topics = {note.rel: [self._topic(note, text) for text in note.values("topics")] for note in vault.notes}
        # 頂層資料夾屬於哪一層，由底下主題 MOC 自己宣告的 layer 推得，設定檔不必列資料夾名
        self.folder_layers: dict[str, set[str]] = defaultdict(set)
        for note in vault.notes:
            if self.is_topic_moc(note.rel) and note.scalar("layer"):
                self.folder_layers[note.path.parts[0]].add(note.scalar("layer"))

    def _topic(self, note: Note, text: str) -> Topic:
        m = WIKILINK.search(text)
        target = m.group(1).strip() if m else None
        hits = self.vault.resolve(target, note.rel) if target else None
        return Topic(text, target, None if hits is None else tuple(hits))

    def is_topic_moc(self, rel: str) -> bool:
        """頂層主題 MOC：<分區>/[分類/]<主題>/<主題>.md。"""
        path = self.vault.by_rel[rel].path
        return rel in self.mocs and len(path.parts) >= 3 and path.stem == path.parts[-2]

    def reachable(self) -> set[str]:
        """從總入口沿連結走得到的筆記。"""
        seen = {self.index} & self.vault.by_rel.keys()
        queue = list(seen)
        while queue:
            note = self.vault.by_rel[queue.pop()]
            found = {self.vault.only_note(target, note.rel) for _, target in note.links} - seen - {None}
            seen |= found
            queue.extend(found)
        return seen


def graph_findings(vault: Vault, rule: dict[str, Any]) -> tuple[list[AuditFinding], dict[str, int]]:
    graph = Graph(vault, rule)
    findings = [
        *_filename_findings(vault, rule),
        *base_findings(vault, rule),
        *(warning("unreachable-moc", rel, "無法從 Index 經連結到達") for rel in sorted(graph.mocs - graph.reachable())),
    ]
    for note in vault.notes:
        if note.rel != graph.index:
            findings.extend(_topics_findings(graph, note))
        findings.extend(_vocabulary_findings(graph, note))
        if note.rel != graph.index and rule["lead_links_topic"]:
            findings.extend(_lead_findings(graph, note))
        if rule["forbid_topic_tag"] and len(note.path.parts) >= 3:
            banned = {note.path.parts[-2].casefold(), "moc"}
            if repeated := [t for t in note.values("tags") if t.casefold() in banned]:
                findings.append(warning("topic-tag", note.rel, f"tags 重複主題名或 moc：{'、'.join(repeated)}"))
    if rule["chapter_step"]:
        findings.extend(_order_findings(graph))
    return findings, {"mocs": len(graph.mocs)}


def _filename_findings(vault: Vault, rule: dict[str, Any]) -> Iterator[AuditFinding]:
    max_depth = DEFAULT_MAX_DEPTH if rule["max_depth"] is None else rule["max_depth"]
    owners: dict[str, list[str]] = defaultdict(list)
    for note in vault.notes:
        owners[note.path.stem.casefold()].append(note.rel)
        if note.path.name in rule["forbidden_filenames"]:
            yield error("forbidden-shell", note.rel, "禁用的檔名")
        depth = len(note.path.parts)
        if 0 < max_depth < depth:
            yield error("deep-nesting", note.rel, f"路徑 {depth} 段，超過上限 {max_depth}")
    for same in owners.values():
        if len(same) > 1:
            yield error("duplicate-name", same[0], f"檔名重複：{', '.join(same)}")


def _topics_findings(graph: Graph, note: Note) -> Iterator[AuditFinding]:
    """topics 要有一個 wikilink 指向 MOC；找不到目標的已報成斷鏈，這裡不重複。"""
    topics = graph.topics[note.rel]
    if not topics:
        yield warning("missing-topics", note.rel, "缺 topics")
        return
    settled = False  # 已有有效的 MOC，或有一項斷鏈待修
    for topic in topics:
        if topic.target is None:
            yield warning("missing-topics", note.rel, f"topics 須為 Wikilink：{topic.text}")
        elif topic.hits is None or (len(topic.hits) == 1 and topic.hits[0] in graph.mocs):
            settled = True
        else:
            yield warning("missing-topics", note.rel, f"topics 指向非 MOC 筆記：{topic.target}")
    if not settled:
        yield warning("missing-topics", note.rel, "無有效 MOC topics")


def _vocabulary_findings(graph: Graph, note: Note) -> Iterator[AuditFinding]:
    """status、platforms、layer。"""
    rule = graph.rule
    status = note.scalar("status")
    if rule["statuses"] and status not in rule["statuses"]:
        yield warning("bad-status", note.rel, f"status: {status or '缺'} 不在詞彙內")

    folder = note.path.parts[0]
    layers = graph.folder_layers.get(folder, set())
    platforms = note.values("platforms")
    unwanted = layers & set(rule["forbid_platforms_layers"])
    if (folder in rule["forbid_platforms_folders"] or unwanted) and "platforms" in note.properties:
        where = f"{folder}（{'、'.join(sorted(unwanted))}層）" if unwanted else folder
        yield warning("bad-platforms", note.rel, f"{where} 下的筆記不放 platforms")
    elif (folder in rule["require_platforms_folders"] or layers & set(rule["require_platforms_layers"])) and not platforms:
        yield warning("bad-platforms", note.rel, "缺 platforms")
    elif rule["platforms_values"] and (invalid := [p for p in platforms if p not in rule["platforms_values"]]):
        yield warning("bad-platforms", note.rel, f"無效 platforms：{', '.join(invalid)}")

    if rule["layers"]:
        layer = note.scalar("layer")
        if graph.is_topic_moc(note.rel):
            if layer not in rule["layers"]:
                yield warning("missing-layer", note.rel, f"layer: {layer or '缺'} 不在詞彙內")
        elif "layer" in note.properties and note.rel != graph.index:
            yield warning("stray-layer", note.rel, "layer 只給頂層主題 MOC")


def _lead_findings(graph: Graph, note: Note) -> Iterator[AuditFinding]:
    """H1 後第一段的第一個 wikilink 要指向 topics 第一項（缺 topics、斷鏈另有規則報）。"""
    first = next(iter(graph.topics[note.rel]), None)
    if first is None or not first.hits:
        return
    link = WIKILINK.search(note.lead[1]) if note.lead else None
    target = link.group(1).strip() if link else None
    if target and tuple(graph.vault.resolve(target, note.rel) or ()) == first.hits:
        return
    line = next((at[0] for at in (note.lead, note.h1) if at), None)
    got = f"連到 [[{target}]]" if target else "沒有連結"
    yield warning("lead-link", note.rel, f"首段{got}，應先連回 topics 第一項 [[{first.target}]]", line)


def _order_findings(graph: Graph) -> Iterator[AuditFinding]:
    """以 topics 第一項歸到父 MOC：章入口的順序是步長倍數、子筆記落在章號區間、同一父 MOC 下不重號。"""
    children: dict[str, list[str]] = defaultdict(list)
    for note in graph.members:
        first = next(iter(graph.topics[note.rel]), None)
        if first and first.hits and len(first.hits) == 1 and first.hits[0] in graph.mocs:
            children[first.hits[0]].append(note.rel)
    key = graph.rule["order_key"]
    orders = {note.rel: int(text) for note in graph.vault.notes if INTEGER.match(text := note.scalar(key))}
    for parent, kids in sorted(children.items()):
        if parent == graph.index:
            continue
        if not graph.is_topic_moc(parent):
            yield from _chapter_findings(graph, parent, sorted(kids), orders)
        name = graph.vault.by_rel[parent].path.stem
        seen: dict[int, str] = {}
        for kid in sorted(kids):
            order = orders.get(kid)
            if order in seen:
                yield warning("order-mismatch", kid, f"{key}: {order} 與 {seen[order]} 重複（同屬 {name}）")
            elif order is not None:
                seen[order] = graph.vault.by_rel[kid].path.stem


def _chapter_findings(graph: Graph, parent: str, kids: list[str], orders: dict[str, int]) -> Iterator[AuditFinding]:
    step, key, pattern = (graph.rule[k] for k in ("chapter_step", "order_key", "chapter_name_pattern"))
    path = graph.vault.by_rel[parent].path
    base = orders.get(parent)
    if base is not None and base % step:
        yield warning("order-mismatch", parent, f"章入口的 {key} 須為 {step} 的倍數（實際：{base}）")
    elif base is not None:
        low, high = base + 1, base + step - 1
        for kid in kids:
            if (order := orders.get(kid)) is not None and not low <= order <= high:
                yield warning(
                    "order-mismatch", kid, f"{key}: {order} 不在章入口 {path.stem}（{base}）的區間 {low}–{high}"
                )
    if pattern and len(path.parts) >= 3:
        topic = path.parts[-2]
        if not re.fullmatch(pattern.replace("{topic}", re.escape(topic)), path.stem):
            yield warning("chapter-name", parent, f"章入口檔名不符 {pattern}（{{topic}}＝{topic}）")
