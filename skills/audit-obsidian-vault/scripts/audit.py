#!/usr/bin/env python3
"""Obsidian 技術知識庫結構與健康度診斷（唯讀、零第三方依賴）。

支援兩種版面模式（由 `.agents/audit.json` 的 `layout` 或 `--layout` 指定）：
1. `template`（預設）：章節模板（庫首頁.md + 00 總論/0 章首.md + 01..XX/0 章首.md）。
2. `graph`：現代平桶圖譜＋本體化 Properties＋原生 Bases（全域唯一檔名、禁止舊殼檔、
   嚴格深度限制、Bases 語法檢查、topics 與從 Index 出發的 MOC 圖譜連通性）。

結束碼：0 通過；1 有結構、斷鏈（或 --strict 下的警告）問題；2 用法錯誤。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import deque
from pathlib import Path

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
INLINE_CODE = re.compile(r"(`+)(?:(?!\1).)+?\1")
WIKILINK = re.compile(r"\[\[([^\]\\\|#]+)(?:#[^\]\\\|]+)?(?:\\?\|[^\]]+)?\]\]")
ALWAYS_IGNORED = {".git", ".obsidian", ".serena", ".agents", ".claude", "node_modules"}
ROOT_IGNORED = {"scripts", "evals"}
GRAPH_IGNORED = ALWAYS_IGNORED | ROOT_IGNORED | {"_templates", "_assets"}
NOT_THEMES = ALWAYS_IGNORED | ROOT_IGNORED | {"template"}
DOC_FILES = {"README.md", "AGENTS.md", "CLAUDE.md", "LICENSE"}

RULE_DEFAULTS = {
    "layout": "template",  # template | graph
    "types": [],  # 允許的 type 值；空清單表示不檢查
    "statuses": [],  # 允許的 status 值（graph 模式建議 ["seed", "active", "evergreen", "deprecated"]）
    "layers": [],  # 頂層主題 MOC 的 layer 詞彙（如 ["專論", "工具", "平台"]）
    "platforms_values": [],  # 允許的 platforms 值（如 ["macOS", "Windows", "Linux"]）
    "require_platforms_folders": [],  # 必須填寫 platforms 的頂層目錄
    "allowed_keys": [],  # 允許出現的 frontmatter 欄位；空清單表示不檢查
    "forbidden_filenames": [],  # graph 模式禁用的檔名（如 ["庫首頁.md", "0 章首.md"]）
    "max_depth": 0,  # 最大相對路徑段數（graph 模式預設為 3；0 表示不限制）
    "min_tag_uses": 0,  # 標籤至少被幾篇筆記使用；0 表示不檢查
    "require_topic_tag": False,  # template 模式下主題內筆記 tags 須含主題資料夾名
    "home_keys": [],  # template 模式下庫首頁必備欄位
}
CONFIG_PATH = ".agents/audit.json"

DEFAULTS = {
    "index": "Index.md",
    "theme_home": "庫首頁.md",
    "overview_dir": "00 總論",
    "chapter_home": "0 章首.md",
}


def parse_frontmatter(content: str) -> dict[str, str]:
    if not content.startswith("---\n"):
        return {}
    head, sep, _ = content[4:].partition("\n---\n")
    if not sep:
        return {}
    meta = {}
    for line in head.splitlines():
        line = line.strip()
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta


def parse_aliases(content: str) -> list[str]:
    return parse_list_field(content, "aliases")


def parse_list_field(content: str, key: str) -> list[str]:
    """支援 `key: [a, b]`、`key: a` 與多行 `- a` 清單。"""
    if not content.startswith("---\n"):
        return []
    head, sep, _ = content[4:].partition("\n---\n")
    if not sep:
        return []
    lines = head.splitlines()
    for i, line in enumerate(lines):
        if not re.match(rf"^{re.escape(key)}\s*:", line):
            continue
        value = line.split(":", 1)[1].strip()
        if value:
            items = value.strip("[]").split(",")
        else:
            items = []
            for nxt in lines[i + 1 :]:
                m = re.match(r"^\s+-\s*(.+)$", nxt)
                if not m:
                    break
                items.append(m.group(1))
        return [a.strip().strip("\"'") for a in items if a.strip().strip("\"'")]
    return []


def extract_frontmatter(content: str) -> tuple[str, dict[str, str], dict[str, list[str]]]:
    if not content.startswith("---\n"):
        return "", {}, {}
    head, sep, _ = content[4:].partition("\n---\n")
    if not sep:
        return "", {}, {}
    scalars: dict[str, str] = {}
    lists: dict[str, list[str]] = {}
    lines = head.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            k = k.strip()
            v = v.strip()
            if v:
                if v.startswith("[") and v.endswith("]"):
                    items = [x.strip().strip("\"'") for x in v[1:-1].split(",") if x.strip().strip("\"'")]
                    lists[k] = items
                else:
                    scalars[k] = v.strip("\"'")
                    lists[k] = [scalars[k]] if scalars[k] else []
            else:
                items = []
                j = i + 1
                while j < len(lines):
                    m = re.match(r"^\s+-\s*(.+)$", lines[j])
                    if not m:
                        break
                    val = m.group(1).strip().strip("\"'")
                    if val:
                        items.append(val)
                    j += 1
                lists[k] = items
                i = j - 1
        i += 1
    return head, scalars, lists


def is_ignored(rel: Path, ignored_dirs: set[str] | None = None) -> bool:
    """依相對於 vault 根的路徑判斷是否忽略，避免 vault 本身位於 .claude 等目錄下時全數被排除。"""
    dirs = ignored_dirs or ALWAYS_IGNORED
    parts = rel.parts
    return any(part in dirs for part in parts[:-1]) or parts[0] in (dirs | ROOT_IGNORED)


def strip_code(content: str) -> str:
    """移除 fenced code（``` 與 ~~~）與 inline code，避免 `[[ -t 1 ]]` 之類被誤判為 wikilink。"""
    out = []
    fence = None
    for line in content.splitlines():
        m = FENCE_OPEN.match(line)
        if fence is None:
            if m:
                fence = m.group(1)
                continue
            out.append(INLINE_CODE.sub("", line))
        elif m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and line.strip() == m.group(1):
            fence = None
    return "\n".join(out)


def extract_base_blocks(content: str) -> list[tuple[int, str, bool]]:
    """回傳 [(起始行號, 區塊內容, 是否已閉合)]。"""
    blocks = []
    lines = content.splitlines()
    i = 0
    while i < len(lines):
        m = FENCE_OPEN.match(lines[i])
        if m and m.group(2).strip().lower() == "base":
            fence = m.group(1)
            start = i + 1
            buf = []
            closed = False
            i += 1
            while i < len(lines):
                cm = FENCE_OPEN.match(lines[i])
                if cm and cm.group(1)[0] == fence[0] and len(cm.group(1)) >= len(fence) and lines[i].strip() == cm.group(1):
                    closed = True
                    break
                buf.append(lines[i])
                i += 1
            blocks.append((start, "\n".join(buf), closed))
        i += 1
    return blocks


def validate_base_block(block: str, closed: bool) -> list[str]:
    errs: list[str] = []
    if not closed:
        errs.append("base 區塊未閉合")
        return errs
    if not re.search(r"^views\s*:", block, re.M):
        errs.append("缺少 views:")
    if not re.search(r"^\s*-\s*type\s*:\s*(table|cards|list|map|kanban)\b", block, re.M):
        errs.append("views 缺少合法的 type (table/cards/list/map/kanban)")
    for dm in re.finditer(r"^\s*direction\s*:\s*(\S+)", block, re.M):
        if dm.group(1) not in ("ASC", "DESC"):
            errs.append(f"sort direction 須為 ASC 或 DESC（實際：{dm.group(1)}）")
    lines = block.splitlines()
    for idx, line in enumerate(lines):
        if re.match(r"^properties\s*:\s*$", line):
            for sub in lines[idx + 1 :]:
                if sub and not sub.startswith(" "):
                    break
                pm = re.match(r"^  ([A-Za-z_][\w.-]*)\s*:", sub)
                if pm:
                    prop_key = pm.group(1)
                    if not prop_key.startswith(("note.", "file.", "formula.")):
                        errs.append(f"properties 欄位 {prop_key} 須加 note./file./formula. 前綴")
    return errs


def path_suffixes(rel_stem: str) -> set[str]:
    """`a/b/c` → {`a/b/c`, `b/c`, `c`}：Obsidian 以路徑尾綴解析 wikilink。"""
    parts = rel_stem.split("/")
    return {"/".join(parts[i:]) for i in range(len(parts))}


def find_themes(vault_dir: Path, theme_home: str) -> tuple[list[Path], list[Path]]:
    """回傳 (分區, 主題)。"""
    areas: list[Path] = []
    themes: list[Path] = []

    def visible(parent: Path) -> list[Path]:
        return sorted(d for d in parent.iterdir() if d.is_dir() and not d.name.startswith("."))

    for d in visible(vault_dir):
        if d.name in NOT_THEMES:
            continue
        if not (d / theme_home).is_file() and any((c / theme_home).is_file() for c in visible(d)):
            areas.append(d)
            themes.extend(c for c in visible(d) if c.name not in NOT_THEMES)
        else:
            themes.append(d)
    return areas, themes


def load_rules(vault_dir: Path, config: str | None = None) -> dict:
    """讀 `.agents/audit.json`（或 --config 指定的檔）；沒有檔案就回傳預設。"""
    path = Path(config) if config else vault_dir / CONFIG_PATH
    rules = dict(RULE_DEFAULTS)
    if path.is_file():
        rules.update({k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if k in RULE_DEFAULTS})
    return rules


def diagnose_graph(vault_dir: Path, index_name: str, rule: dict) -> dict:
    """現代平桶圖譜＋本體化 Properties＋原生 Bases 稽核。"""
    all_md = sorted(
        p for p in vault_dir.rglob("*.md")
        if not (any(part in GRAPH_IGNORED or part.startswith(".") for part in p.relative_to(vault_dir).parts[:-1]) or p.relative_to(vault_dir).parts[0] in GRAPH_IGNORED)
    )
    note_files = [p for p in all_md if p.name not in DOC_FILES]

    attachments: set[str] = set()
    for p in vault_dir.rglob("*"):
        rel = p.relative_to(vault_dir)
        if p.is_file() and p.suffix.lower() != ".md" and not any(part in (ALWAYS_IGNORED | ROOT_IGNORED) or part.startswith(".") for part in rel.parts):
            attachments.update({p.name, rel.as_posix()})

    unreadable: list[str] = []
    contents: dict[Path, str] = {}
    stem_owners: dict[str, list[str]] = {}
    all_suffixes: set[str] = set()
    all_stems: set[str] = set()
    all_rel_stems: set[str] = set()

    for p in note_files:
        rel = p.relative_to(vault_dir)
        rel_str = rel.as_posix()
        stem_owners.setdefault(p.stem.casefold(), []).append(rel_str)
        all_rel_stems.add(rel.with_suffix("").as_posix())
        all_suffixes |= path_suffixes(rel.with_suffix("").as_posix())
        all_stems.add(p.stem)
        try:
            contents[p] = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            unreadable.append(f"{rel_str}: {exc}")

    forbidden_shells = [
        p.relative_to(vault_dir).as_posix()
        for p in note_files
        if p.name in rule["forbidden_filenames"]
    ]
    duplicate_names = [
        {"stem": stem, "files": sorted(owners)}
        for stem, owners in sorted(stem_owners.items())
        if len(owners) > 1
    ]
    max_depth = rule["max_depth"] if rule["max_depth"] else 3
    deep_nesting = [
        p.relative_to(vault_dir).as_posix()
        for p in note_files
        if len(p.relative_to(vault_dir).parts) > max_depth
    ]

    broken_links: list[dict[str, str]] = []
    base_errors: list[str] = []
    outbound: dict[str, set[str]] = {}
    stem_to_rel = {
        p.stem: p.relative_to(vault_dir).as_posix()
        for p in note_files
        if len(stem_owners[p.stem.casefold()]) == 1
    }
    rel_metas: dict[str, tuple[dict[str, str], dict[str, list[str]], str]] = {}

    for p, content in contents.items():
        rel_str = p.relative_to(vault_dir).as_posix()
        head, scalars, lists = extract_frontmatter(content)
        rel_metas[rel_str] = (scalars, lists, head)
        outbound[rel_str] = set()

        for m in WIKILINK.finditer(strip_code(content)):
            target = m.group(1).strip()
            if target in all_suffixes or target in all_stems or target in all_rel_stems:
                tail = Path(target).name
                if tail in stem_to_rel:
                    outbound[rel_str].add(stem_to_rel[tail])
                continue
            if Path(target).suffix and (target in attachments or Path(target).name in attachments):
                continue
            broken_links.append({"file": rel_str, "target": target})

        for line_no, block, closed in extract_base_blocks(content):
            for err in validate_base_block(block, closed):
                base_errors.append(f"{rel_str}:{line_no} {err}")

    missing_updated: list[str] = []
    bad_type: list[str] = []
    bad_status: list[str] = []
    bad_keys: list[str] = []
    bad_platforms: list[str] = []
    missing_layer: list[str] = []
    missing_topics: list[str] = []
    alias_owners: dict[str, list[str]] = {}
    moc_rels = {r for r, (sc, _, _) in rel_metas.items() if sc.get("type") == "moc"}

    for p, content in contents.items():
        rel = p.relative_to(vault_dir)
        rel_str = rel.as_posix()
        scalars, lists, head = rel_metas[rel_str]

        if not ISO_DATE.match(scalars.get("updated", "")):
            missing_updated.append(rel_str)

        ntype = scalars.get("type", "")
        if rule["types"] and ntype not in rule["types"]:
            bad_type.append(f"{rel_str}（type: {ntype or '缺'}）")

        status = scalars.get("status", "")
        if rule["statuses"] and status not in rule["statuses"]:
            bad_status.append(f"{rel_str}（status: {status or '缺'}）")

        if rule["allowed_keys"]:
            extra = sorted({k for k in re.findall(r"^([A-Za-z_][\w-]*)\s*:", head, re.M)} - set(rule["allowed_keys"]))
            if extra:
                bad_keys.append(f"{rel_str}（{', '.join(extra)}）")

        if rule["require_platforms_folders"] or rule["platforms_values"]:
            in_req = rel.parts[0] in rule["require_platforms_folders"]
            plats = lists.get("platforms", [])
            if in_req and not plats:
                bad_platforms.append(f"{rel_str}（缺 platforms）")
            elif plats and rule["platforms_values"]:
                invalid_p = [x for x in plats if x not in rule["platforms_values"]]
                if invalid_p:
                    bad_platforms.append(f"{rel_str}（無效 platforms: {', '.join(invalid_p)}）")

        if rule["layers"] and ntype == "moc" and len(rel.parts) == 3 and p.stem == rel.parts[1]:
            layer = scalars.get("layer", "")
            if layer not in rule["layers"]:
                missing_layer.append(f"{rel_str}（layer: {layer or '缺'}）")

        if rel_str != index_name:
            topic_entries = lists.get("topics", [])
            if not topic_entries:
                missing_topics.append(f"{rel_str}（缺 topics）")
            else:
                valid_topic_found = False
                for raw in topic_entries:
                    m = WIKILINK.search(raw)
                    if not m:
                        missing_topics.append(f"{rel_str}（topics 須為 Wikilink：{raw}）")
                        continue
                    tname = m.group(1).strip()
                    trel = stem_to_rel.get(Path(tname).name)
                    if not trel:
                        broken_links.append({"file": rel_str, "target": tname})
                    elif trel not in moc_rels:
                        missing_topics.append(f"{rel_str}（topics 指向非 MOC 筆記：{tname}）")
                    else:
                        valid_topic_found = True
                if not valid_topic_found and not any(b["file"] == rel_str for b in broken_links):
                    missing_topics.append(f"{rel_str}（無有效 MOC topics）")

        for alias in lists.get("aliases", []):
            alias_owners.setdefault(alias.casefold(), []).append(rel_str)

    reachable_mocs: set[str] = set()
    if index_name in outbound:
        q = deque([index_name])
        seen = {index_name}
        while q:
            cur = q.popleft()
            if cur in moc_rels:
                reachable_mocs.add(cur)
            for nxt in outbound.get(cur, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    q.append(nxt)
    unreachable_mocs = sorted(moc_rels - reachable_mocs)

    alias_conflicts = []
    for alias, owners in sorted(alias_owners.items()):
        clash = sorted(set(owners) | {f for f in stem_owners.get(alias, []) if f not in owners})
        if len(owners) > 1 or any(f not in owners for f in stem_owners.get(alias, [])):
            alias_conflicts.append({"alias": alias, "files": clash})

    return {
        "layout": "graph",
        "vault": str(vault_dir),
        "notes": len(note_files),
        "mocs": len(moc_rels),
        "has_index": (vault_dir / index_name).is_file(),
        "forbidden_shells": sorted(forbidden_shells),
        "duplicate_names": duplicate_names,
        "deep_nesting": sorted(deep_nesting),
        "broken_links": broken_links,
        "base_errors": sorted(base_errors),
        "unreachable_mocs": unreachable_mocs,
        "missing_topics": sorted(missing_topics),
        "missing_updated": sorted(missing_updated),
        "bad_type": sorted(bad_type),
        "bad_status": sorted(bad_status),
        "bad_keys": sorted(bad_keys),
        "bad_platforms": sorted(bad_platforms),
        "missing_layer": sorted(missing_layer),
        "alias_conflicts": alias_conflicts,
        "unreadable": unreadable,
    }


def diagnose(vault_dir: Path, names: dict[str, str] | None = None, rules: dict | None = None) -> dict:
    """掃描 vault，回傳結構化結果；不輸出、不改檔。"""
    n = {**DEFAULTS, **(names or {})}
    rule = {**RULE_DEFAULTS, **(rules or {})}
    vault_dir = vault_dir.resolve()

    if rule.get("layout") == "graph":
        return diagnose_graph(vault_dir, n["index"], rule)

    md_files = [p for p in vault_dir.rglob("*.md") if not is_ignored(p.relative_to(vault_dir))]
    attachments: set[str] = set()
    for p in vault_dir.rglob("*"):
        if p.is_file() and p.suffix.lower() != ".md" and not is_ignored(p.relative_to(vault_dir)):
            attachments.update({p.name, p.relative_to(vault_dir).as_posix()})

    unreadable: list[str] = []
    contents: dict[Path, str] = {}
    all_relative_stems: set[str] = set()
    all_suffixes: set[str] = set()
    all_stems: set[str] = set()
    for p in md_files:
        rel = p.relative_to(vault_dir)
        all_relative_stems.add(str(rel.with_suffix("")))
        all_suffixes |= path_suffixes(rel.with_suffix("").as_posix())
        all_stems.add(p.stem)
        try:
            contents[p] = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            unreadable.append(f"{rel}: {exc}")

    # 結構模板
    structure_errors: list[str] = []
    area_dirs, theme_dirs = find_themes(vault_dir, n["theme_home"])
    for theme in theme_dirs:
        label = theme.relative_to(vault_dir).as_posix()
        if not (theme / n["theme_home"]).is_file():
            structure_errors.append(f"{label}: 缺少 {n['theme_home']}")
        overview = theme / n["overview_dir"]
        if not overview.is_dir() or not (overview / n["chapter_home"]).is_file():
            structure_errors.append(f"{label}: 缺少 {n['overview_dir']}/{n['chapter_home']}")
        for chapter in sorted(c for c in theme.iterdir() if c.is_dir() and not c.name.startswith(".")):
            if not (chapter / n["chapter_home"]).is_file():
                structure_errors.append(f"{label}/{chapter.name}: 缺少 {n['chapter_home']}")

    # 斷鏈與被引用集合
    broken_links: list[dict[str, str]] = []
    referenced: set[str] = set()
    for p, content in contents.items():
        if p.name in DOC_FILES:
            continue
        for m in WIKILINK.finditer(strip_code(content)):
            target = m.group(1).strip()
            referenced.update({target, Path(target).name})
            if target in all_suffixes or target in all_stems or target + ".md" in all_relative_stems:
                continue
            if Path(target).suffix and (target in attachments or Path(target).name in attachments):
                continue
            broken_links.append({"file": str(p.relative_to(vault_dir)), "target": target})

    # 孤兒
    exempt = {Path(n["index"]).stem, Path(n["theme_home"]).stem, Path(n["chapter_home"]).stem, "README", "AGENTS", "CLAUDE"}
    orphans = [
        str(p.relative_to(vault_dir))
        for p in md_files
        if p.stem not in exempt and p.stem not in referenced and str(p.relative_to(vault_dir).with_suffix("")) not in referenced
    ]

    # Frontmatter 與 aliases
    missing_updated: list[str] = []
    missing_moc: list[str] = []
    alias_owners: dict[str, list[str]] = {}
    for p, content in contents.items():
        if p.name in DOC_FILES:
            continue
        rel = str(p.relative_to(vault_dir))
        meta = parse_frontmatter(content)
        if not ISO_DATE.match(meta.get("updated", "").strip("\"'")):
            missing_updated.append(rel)
        if p.name in (n["index"], n["theme_home"]) and ("moc" not in meta.get("tags", "") or meta.get("type") != "moc"):
            missing_moc.append(rel)
        for alias in parse_aliases(content):
            alias_owners.setdefault(alias.casefold(), []).append(rel)

    # 詞彙規則（選用）
    theme_of = {d: d.name for d in theme_dirs}
    bad_type: list[str] = []
    bad_keys: list[str] = []
    missing_topic_tag: list[str] = []
    missing_home_keys: list[str] = []
    tag_users: dict[str, set[str]] = {}
    for p, content in contents.items():
        if p.name in DOC_FILES:
            continue
        rel = str(p.relative_to(vault_dir))
        meta = parse_frontmatter(content)
        head = content[4:].partition("\n---\n")[0] if content.startswith("---\n") else ""
        tags = parse_list_field(content, "tags")
        for tag in tags:
            tag_users.setdefault(tag, set()).add(rel)
        if rule["types"] and meta.get("type", "") not in rule["types"]:
            bad_type.append(f"{rel}（type: {meta.get('type') or '缺'}）")
        if rule["allowed_keys"]:
            extra = sorted({k for k in re.findall(r"^([A-Za-z_][\w-]*)\s*:", head, re.M)} - set(rule["allowed_keys"]))
            if extra:
                bad_keys.append(f"{rel}（{', '.join(extra)}）")
        topic = next((theme_of[a] for a in p.parents if a in theme_of), None)
        if rule["require_topic_tag"] and topic and p.name != n["theme_home"] and topic not in tags:
            missing_topic_tag.append(f"{rel}（缺標籤 {topic}）")
        if rule["home_keys"] and p.name == n["theme_home"] and p.parent in theme_of:
            lacking = [k for k in rule["home_keys"] if not meta.get(k)]
            if lacking:
                missing_home_keys.append(f"{rel}（缺 {', '.join(lacking)}）")
    topic_names = set(theme_of.values()) | {"moc"}
    lone_tags = (
        sorted(f"{t}（{next(iter(u))}）" for t, u in tag_users.items() if len(u) < rule["min_tag_uses"] and t not in topic_names)
        if rule["min_tag_uses"]
        else []
    )

    stem_owners: dict[str, list[str]] = {}
    for p in contents:
        stem_owners.setdefault(p.stem.casefold(), []).append(str(p.relative_to(vault_dir)))
    alias_conflicts = []
    for alias, owners in sorted(alias_owners.items()):
        clash = sorted(set(owners) | {f for f in stem_owners.get(alias, []) if f not in owners})
        if len(owners) > 1 or any(f not in owners for f in stem_owners.get(alias, [])):
            alias_conflicts.append({"alias": alias, "files": clash})

    return {
        "vault": str(vault_dir),
        "notes": len(md_files),
        "has_index": (vault_dir / n["index"]).is_file(),
        "themes": len(theme_dirs),
        "areas": len(area_dirs),
        "structure_errors": structure_errors,
        "broken_links": broken_links,
        "orphans": sorted(orphans),
        "missing_updated": sorted(missing_updated),
        "missing_moc": sorted(missing_moc),
        "alias_conflicts": alias_conflicts,
        "rules": {k: v for k, v in rule.items() if v != RULE_DEFAULTS[k]},
        "bad_type": sorted(bad_type),
        "bad_keys": sorted(bad_keys),
        "lone_tags": lone_tags,
        "missing_topic_tag": sorted(missing_topic_tag),
        "missing_home_keys": sorted(missing_home_keys),
        "unreadable": unreadable,
    }


def _section(title: str, rows: list[str], limit: int, level: str) -> None:
    if not rows:
        print(f"[ok]   {title}：0")
        return
    print(f"[{level}] {title}：{len(rows)}")
    shown = rows if limit == 0 else rows[:limit]
    for row in shown:
        print(f"         - {row}")
    if len(shown) < len(rows):
        print(f"         … 還有 {len(rows) - len(shown)} 筆（--limit 0 顯示全部）")


def render_text(r: dict, limit: int, index_name: str) -> None:
    if r.get("layout") == "graph":
        print(f"知識庫：{r['vault']}\n筆記 {r['notes']} 篇、MOC {r['mocs']} 篇")
        print(f"[{'ok' if r['has_index'] else 'FAIL'}] 總入口 {index_name}：{'存在' if r['has_index'] else '缺失'}")
        _section("禁用舊式殼檔", r["forbidden_shells"], limit, "FAIL")
        _section("重複檔名", [f"{d['stem']}：{', '.join(d['files'])}" for d in r["duplicate_names"]], limit, "FAIL")
        _section("超過深度上限的子目錄", r["deep_nesting"], limit, "FAIL")
        _section("斷鏈", [f"{b['file']} → [[{b['target']}]]" for b in r["broken_links"]], limit, "FAIL")
        _section("Bases 語法錯誤", r["base_errors"], limit, "FAIL")
        _section("無法從 Index 到達的 MOC", r["unreachable_mocs"], limit, "warn")
        _section("缺少或無效 topics", r["missing_topics"], limit, "warn")
        _section("缺少 ISO updated", r["missing_updated"], limit, "warn")
        _section("type 不在詞彙內", r["bad_type"], limit, "warn")
        _section("status 不在詞彙內", r["bad_status"], limit, "warn")
        _section("frontmatter 出現未允許欄位", r["bad_keys"], limit, "warn")
        _section("platforms 缺失或無效", r["bad_platforms"], limit, "warn")
        _section("頂層主題 MOC 缺 layer", r["missing_layer"], limit, "warn")
        _section("aliases 撞名", [f"{c['alias']}：{', '.join(c['files'])}" for c in r["alias_conflicts"]], limit, "warn")
        _section("無法讀取的檔案", r["unreadable"], limit, "warn")
        return

    areas = f"、分區 {r['areas']} 個" if r.get("areas") else ""
    print(f"知識庫：{r['vault']}\n筆記 {r['notes']} 篇、主題 {r['themes']} 個{areas}")
    print(f"[{'ok' if r['has_index'] else 'FAIL'}] 總入口 {index_name}：{'存在' if r['has_index'] else '缺失'}")
    _section("結構模板缺漏", r["structure_errors"], limit, "FAIL")
    _section("斷鏈", [f"{b['file']} → [[{b['target']}]]" for b in r["broken_links"]], limit, "FAIL")
    _section("孤兒筆記", r["orphans"], limit, "warn")
    _section("缺少 ISO updated", r["missing_updated"], limit, "warn")
    _section("MOC 缺 type: moc 或 tags: [moc]", r["missing_moc"], limit, "warn")
    _section("aliases 撞名", [f"{c['alias']}：{', '.join(c['files'])}" for c in r["alias_conflicts"]], limit, "warn")
    active = r.get("rules", {})
    if "types" in active:
        _section("type 不在詞彙內", r["bad_type"], limit, "warn")
    if "allowed_keys" in active:
        _section("frontmatter 出現未允許的欄位", r["bad_keys"], limit, "warn")
    if "min_tag_uses" in active:
        _section(f"標籤少於 {active['min_tag_uses']} 篇使用", r["lone_tags"], limit, "warn")
    if "require_topic_tag" in active:
        _section("筆記缺所屬主題標籤", r["missing_topic_tag"], limit, "warn")
    if "home_keys" in active:
        _section("庫首頁缺必備欄位", r["missing_home_keys"], limit, "warn")
    _section("無法讀取的檔案", r["unreadable"], limit, "warn")


def failed(r: dict, strict: bool) -> bool:
    if r.get("layout") == "graph":
        hard = bool(
            not r["has_index"]
            or r["forbidden_shells"]
            or r["duplicate_names"]
            or r["deep_nesting"]
            or r["broken_links"]
            or r["base_errors"]
            or r["unreadable"]
        )
        soft = bool(
            r["unreachable_mocs"]
            or r["missing_topics"]
            or r["missing_updated"]
            or r["bad_type"]
            or r["bad_status"]
            or r["bad_keys"]
            or r["bad_platforms"]
            or r["missing_layer"]
            or r["alias_conflicts"]
        )
        return hard or (strict and soft)

    hard = bool(r["structure_errors"] or r["broken_links"])
    soft = bool(
        r["orphans"] or r["missing_updated"] or r["missing_moc"] or r["alias_conflicts"]
        or r["bad_type"] or r["bad_keys"] or r["lone_tags"] or r["missing_topic_tag"] or r["missing_home_keys"]
    )
    return hard or (strict and soft)


def run_audit(
    vault_dir: Path,
    names: dict[str, str] | None = None,
    *,
    limit: int = 20,
    as_json: bool = False,
    strict: bool = False,
    config: str | None = None,
    layout: str | None = None,
) -> int:
    rules = load_rules(vault_dir, config)
    if layout:
        rules["layout"] = layout
    report = diagnose(vault_dir, names, rules)
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        render_text(report, limit, (names or {}).get("index", DEFAULTS["index"]))
        print("結果：" + ("需要修復" if failed(report, strict) else "通過"))
    return 1 if failed(report, strict) else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("vault", nargs="?", default=".", help="知識庫根目錄（預設當前目錄）")
    for key, default in DEFAULTS.items():
        parser.add_argument(f"--{key.replace('_', '-')}", default=default, help=f"預設 {default}")
    parser.add_argument("--layout", choices=["template", "graph"], help="版面模式（預設讀設定檔或 template）")
    parser.add_argument("--json", action="store_true", help="輸出 JSON（不受 --limit 影響，列出全部）")
    parser.add_argument("--limit", type=int, default=20, help="每類最多列出幾筆（預設 20；0 為全部）")
    parser.add_argument("--strict", action="store_true", help="孤兒／圖譜連通、Frontmatter 缺漏與 aliases 撞名也視為失敗")
    parser.add_argument("--config", help=f"詞彙規則檔（預設 vault 內的 {CONFIG_PATH}，沒有就不檢查）")
    args = parser.parse_args()
    root = Path(args.vault)
    if not root.is_dir():
        print(f"找不到目錄：{root}", file=sys.stderr)
        sys.exit(2)
    names = {k: getattr(args, k) for k in DEFAULTS}
    sys.exit(run_audit(root, names, limit=args.limit, as_json=args.json, strict=args.strict, config=args.config, layout=args.layout))


if __name__ == "__main__":
    main()
