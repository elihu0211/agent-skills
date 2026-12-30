"""template 版面：每個主題資料夾有首頁與總論，各章資料夾有章首。"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .finding import AuditFinding, error, warning
from .vault import SKIP_DIRS, Vault


def _subfolders(parent: Path, skipped: frozenset[str]) -> list[Path]:
    return sorted(d for d in parent.iterdir() if d.is_dir() and not d.name.startswith(".") and d.name not in skipped)


def find_themes(root: Path, theme_home: str, skipped: frozenset[str]) -> tuple[list[Path], list[Path]]:
    """(分區, 主題)：根目錄子資料夾沒有主題首頁、但它的子資料夾有，就是分區。"""
    areas: list[Path] = []
    themes: list[Path] = []
    for folder in _subfolders(root, skipped):
        children = _subfolders(folder, frozenset())
        if not (folder / theme_home).is_file() and any((c / theme_home).is_file() for c in children):
            areas.append(folder)
            themes.extend(c for c in children if c.name not in skipped)
        else:
            themes.append(folder)
    return areas, themes


def template_findings(vault: Vault, rule: dict[str, Any]) -> tuple[list[AuditFinding], dict[str, int]]:
    skipped = SKIP_DIRS | set(rule["ignored_dirs"])
    areas, themes = find_themes(vault.root, rule["theme_home"], skipped)
    findings = [
        *(f for theme in themes for f in _structure_findings(vault.root, theme, skipped, rule)),
        *_orphan_findings(vault, rule),
        *_label_findings(vault, {t.relative_to(vault.root).as_posix() for t in themes}, rule),
    ]
    return findings, {"themes": len(themes), "areas": len(areas)}


def _structure_findings(root: Path, theme: Path, skipped: frozenset[str], rule: dict[str, Any]) -> Iterator[AuditFinding]:
    home, overview, chapter_home = rule["theme_home"], rule["overview_dir"], rule["chapter_home"]
    label = theme.relative_to(root).as_posix()
    if not (theme / home).is_file():
        yield error("structure", label, f"缺少 {home}")
    if not (theme / overview / chapter_home).is_file():
        yield error("structure", label, f"缺少 {overview}/{chapter_home}")
    for chapter in _subfolders(theme, skipped):
        if not (chapter / chapter_home).is_file():
            yield error("structure", f"{label}/{chapter.name}", f"缺少 {chapter_home}")


def _orphan_findings(vault: Vault, rule: dict[str, Any]) -> Iterator[AuditFinding]:
    referenced = {rel for note in vault.notes for _, t in note.links for rel in vault.resolve(t, note.rel) or ()}
    entrances = {Path(rule[key]).stem for key in ("index", "theme_home", "chapter_home")}
    for note in vault.notes:
        if note.rel not in referenced and note.path.stem not in entrances:
            yield warning("orphan", note.rel, "沒有任何筆記連到這裡")


def _label_findings(vault: Vault, themes: set[str], rule: dict[str, Any]) -> Iterator[AuditFinding]:
    home = rule["theme_home"]
    tag_users: dict[str, list[str]] = defaultdict(list)
    for note in vault.notes:
        tags = note.values("tags")
        for tag in dict.fromkeys(tags):
            tag_users[tag].append(note.rel)
        if note.path.name in (rule["index"], home) and ("moc" not in tags or note.scalar("type") != "moc"):
            yield warning("missing-moc", note.rel, "缺 type: moc 或 tags: [moc]")
        topic = next((folder.name for folder in note.path.parents if folder.as_posix() in themes), None)
        if rule["require_topic_tag"] and topic and note.path.name != home and topic not in tags:
            yield warning("missing-topic-tag", note.rel, f"缺所屬主題標籤 {topic}")
        is_home = note.path.name == home and note.path.parent.as_posix() in themes
        if is_home and (lacking := [key for key in rule["home_keys"] if not note.values(key)]):
            yield warning("missing-home-keys", note.rel, f"缺 {', '.join(lacking)}")
    minimum = rule["min_tag_uses"]
    exempt = {Path(theme).name for theme in themes} | {"moc"}
    for tag, users in sorted(tag_users.items()):
        if len(users) < minimum and tag not in exempt:
            yield warning("lone-tag", users[0], f"標籤 {tag} 只有 {len(users)} 篇使用（下限 {minimum}）")
