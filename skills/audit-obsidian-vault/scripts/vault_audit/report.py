"""規則一覽與文字報告；每條規則的說明在 references/rules.md。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .config import LAYOUTS
from .finding import AuditFinding

TEMPLATE, GRAPH = LAYOUTS


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    layout: str | None = None  # None：兩種版面都有
    options: tuple[str, ...] = ()  # 其中一個設定有值才會查；空的一律查


RULES = (
    Rule("structure", "結構模板缺漏", TEMPLATE),
    Rule("forbidden-shell", "禁用檔名", GRAPH, ("forbidden_filenames",)),
    Rule("duplicate-name", "重複檔名", GRAPH),
    Rule("deep-nesting", "超過深度上限的路徑", GRAPH),
    Rule("unreadable", "無法讀取的檔案"),
    Rule("bad-yaml", "frontmatter 讀不出來"),
    Rule("bad-property", "屬性值不符 Obsidian 型別"),
    Rule("broken-link", "斷鏈"),
    Rule("broken-anchor", "連到不存在的標題或區塊"),
    Rule("unclosed-block", "沒收尾的區塊、註解或連結"),
    Rule("base-error", "Bases 語法錯誤", GRAPH),
    Rule("orphan", "孤兒筆記", TEMPLATE),
    Rule("unreachable-moc", "無法從總入口到達的 MOC", GRAPH),
    Rule("missing-moc", "MOC 缺 type: moc 或 tags: [moc]", TEMPLATE),
    Rule("missing-topics", "缺少或無效 topics", GRAPH),
    Rule("missing-updated", "缺少 ISO updated"),
    Rule("alias-conflict", "aliases 撞名"),
    Rule("bad-type", "type 不在詞彙內", None, ("types",)),
    Rule("bad-status", "status 不在詞彙內", GRAPH, ("statuses",)),
    Rule("bad-keys", "frontmatter 出現未允許的欄位", None, ("allowed_keys",)),
    Rule("missing-keys", "缺少必填欄位", None, ("required_keys", "required_keys_by_glob")),
    Rule("non-integer", "欄位值不是整數", None, ("integer_keys",)),
    Rule("bad-enum", "欄位值不在詞彙內", None, ("enum_keys",)),
    Rule(
        "bad-platforms",
        "platforms 缺失或無效",
        GRAPH,
        (
            "platforms_values",
            "require_platforms_folders",
            "forbid_platforms_folders",
            "require_platforms_layers",
            "forbid_platforms_layers",
        ),
    ),
    Rule("missing-layer", "頂層主題 MOC 缺 layer", GRAPH, ("layers",)),
    Rule("stray-layer", "非頂層筆記帶 layer", GRAPH, ("layers",)),
    Rule("missing-home-keys", "主題首頁缺必備欄位", TEMPLATE, ("home_keys",)),
    Rule("missing-topic-tag", "筆記缺所屬主題標籤", TEMPLATE, ("require_topic_tag",)),
    Rule("lone-tag", "標籤使用篇數不足", TEMPLATE, ("min_tag_uses",)),
    Rule("topic-tag", "tags 重複主題名", GRAPH, ("forbid_topic_tag",)),
    Rule("h1-mismatch", "H1 與檔名不同", None, ("h1_matches_filename",)),
    Rule("lead-link", "首段未連回 topics 第一項", GRAPH, ("lead_links_topic",)),
    Rule("missing-section", "缺必有章節", None, ("required_sections",)),
    Rule("section-order", "結尾章節順序不符", None, ("tail_sections",)),
    Rule("order-mismatch", "閱讀順序與章入口不符", GRAPH, ("chapter_step",)),
    Rule("unlisted-note", "所屬 MOC 沒有列出的筆記", GRAPH, ("chapter_index",)),
    Rule("chapter-name", "章入口檔名不符", GRAPH, ("chapter_name_pattern",)),
)
COUNT_LABELS = {"mocs": "MOC {} 篇", "themes": "主題 {} 個", "areas": "分區 {} 個"}


@dataclass
class Report:
    layout: str
    vault: str
    notes: int
    findings: list[AuditFinding]
    counts: dict[str, int]

    def of(self, rule: str) -> list[AuditFinding]:
        return [f for f in self.findings if f.rule == rule]

    def failed(self, strict: bool) -> bool:
        return any(strict or f.level == "error" for f in self.findings)


def render_text(report: Report, config: dict[str, Any], limit: int) -> None:
    counts = "".join(f"、{COUNT_LABELS[k].format(n)}" for k, n in report.counts.items() if n or k != "areas")
    print(f"知識庫：{report.vault}\n筆記 {report.notes} 篇{counts}")
    missing = report.of("missing-index")
    print(f"[{'FAIL' if missing else 'ok'}] 總入口 {config['index']}：{'缺失' if missing else '存在'}")
    for rule in RULES:
        rows = report.of(rule.id)
        if not rows:
            if rule.layout in (None, report.layout) and (not rule.options or any(config[o] for o in rule.options)):
                print(f"[ok]   {rule.title}：0")
            continue
        print(f"[{'FAIL' if any(f.level == 'error' for f in rows) else 'warn'}] {rule.title}：{len(rows)}")
        shown = rows if limit <= 0 else rows[:limit]
        for f in shown:
            print(f"         - {f.file}{f':{f.line}' if f.line else ''}：{f.message}")
        if len(shown) < len(rows):
            print(f"         … 還有 {len(rows) - len(shown)} 筆（--limit 0 顯示全部）")
