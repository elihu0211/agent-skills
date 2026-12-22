# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""部署筆記範本、建立成書骨架，並產生與範本一致的稽核設定。

結束碼：0 成功或範本一致；1 範本有漂移；2 用法或環境錯誤。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr
import book


def init_templates(args: argparse.Namespace) -> int:
    target: Path = args.target_dir
    if target.exists() and not target.is_dir():
        raise dc.UsageError(f"目標路徑不是目錄：{target}")
    conventions = book.load_book(target)
    target.mkdir(parents=True, exist_ok=True)
    counts = {"新增": 0, "覆寫": 0, "略過": 0}
    for name in book.template_names():
        path = target / name
        action = "新增" if not path.exists() else "覆寫" if args.force else "略過"
        if action != "略過":
            path.write_text(book.vault_template(name, conventions), encoding="utf-8")
        counts[action] += 1
        print(f"{action}：{path}")
    print("完成：" + "、".join(f"{action} {n} 份" for action, n in counts.items()))
    return 0


def check_templates(args: argparse.Namespace) -> int:
    target: Path = args.target_dir
    if not target.is_dir():
        raise dc.UsageError(f"找不到範本目錄：{target}")
    conventions = book.load_book(target)
    names = book.template_names()
    findings: list[dc.Finding] = []
    for name in names:
        path = target / name
        if not path.is_file():
            findings.append(dc.Finding("template-missing", str(path), None, "缺少這份範本；用 init-templates 補上"))
        elif path.read_text(encoding="utf-8") != book.vault_template(name, conventions):
            message = "與技能內建的範本不同；用 init-templates --force 換成內建版本"
            findings.append(dc.Finding("template-drift", str(path), None, message))
    summary = f"檢查 {target} 的 {len(names)} 份範本，發現 {len(findings)} 份漂移"
    return dc.emit_report(findings, as_json=args.as_json, summary=summary, extra={"templates_checked": len(names)})


def plan_book(topic: str, chapters: list[str], glossary: bool, topic_order: int, conventions: dict[str, Any]) -> dict[str, str]:
    """{檔名（不含 .md）: 內容}，主題 MOC 在最前面。"""
    step = conventions["chapter_step"]
    common = {**conventions, "date": dt.date.today().isoformat()}
    chapter_name, glossary_name = (conventions[k].replace("{topic}", topic) for k in ("chapter_name", "glossary_name"))
    pages = [(chapter_name.replace("{chapter}", c), c, "chapter-moc.md") for c in chapters]
    if glossary:
        name = glossary_name
        pages.append((name, name.removeprefix(topic).strip(), "glossary.md"))
    rows = [
        f"| [[{name}\\|第 {n} 章　{label}]] | {book.HINT}這一章回答什麼問題。 %% |"
        for n, (name, label, _) in enumerate(pages, 1)
    ]
    parent = {"title": topic, "parent": f"[[{conventions['index']}]]", "order": topic_order, "chapter_rows": "\n".join(rows)}
    files = {topic: book.render("moc.md", {**common, **parent})}
    for n, (name, _, template) in enumerate(pages, 1):
        files[name] = book.render(template, {**common, "title": name, "parent": f"[[{topic}]]", "order": n * step})
    if len(files) != len(pages) + 1:
        raise dc.UsageError("章名重複，或與主題同名")
    return files


def scaffold_book(args: argparse.Namespace) -> int:
    topic_dir: Path = args.topic_dir
    chapters = [c.strip() for c in args.chapters.split(",") if c.strip()]
    if not chapters:
        raise dc.UsageError("--chapters 至少須提供一個章名（以逗號分隔）")
    if bad := [c for c in chapters if set(c) & set('\\/:*?"<>|#^[]')]:
        raise dc.UsageError(f"章名會成為檔名與連結，不能含 \\ / : * ? \" < > | # ^ [ ]：{'、'.join(bad)}")
    conventions = book.load_book(topic_dir)
    if args.layer:
        conventions["layer"] = args.layer
    topic = topic_dir.resolve().name
    files = plan_book(topic, chapters, args.with_glossary, args.topic_order, conventions)
    if args.dry_run:
        for name in files:
            print(f"[dry-run] {topic_dir / name}.md")
        return 0
    topic_dir.mkdir(parents=True, exist_ok=True)
    written = 0
    for name, content in files.items():
        path = topic_dir / f"{name}.md"
        if path.exists():
            print(f"略過既有：{path}")
            continue
        path.write_text(content, encoding="utf-8")
        written += 1
        print(f"建立：{path}")
    print(f"完成：建立 {written} 檔、略過 {len(files) - written} 檔")
    print(f"接著在 {conventions['index']}.md 加上 [[{topic}]]，讀者與稽核才走得到這本書")
    return 0


def audit_config(args: argparse.Namespace) -> int:
    print(json.dumps(book.audit_config(book.load_book(args.vault)), ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True, metavar="子命令")

    p = sub.add_parser("init-templates", help="把筆記範本複製到知識庫（預設不覆寫）")
    p.add_argument("target_dir", type=Path, help="範本目錄，例如 vault/_templates")
    p.add_argument("--force", action="store_true", help="覆寫既有的同名範本")
    p.set_defaults(run=init_templates)

    p = sub.add_parser("check-templates", help="檢查知識庫的範本是否與技能內建的一致")
    p.add_argument("target_dir", type=Path, help="範本目錄，例如 vault/_templates")
    p.add_argument("--json", action="store_true", dest="as_json", help=dc.JSON_HELP)
    p.set_defaults(run=check_templates)

    p = sub.add_parser("scaffold-book", help="建立主題 MOC、各章入口與選配的術語章（既有檔案一律略過）")
    p.add_argument("topic_dir", type=Path, help="主題目錄；目錄名就是主題名")
    p.add_argument("--chapters", required=True, help="章名，以逗號分隔，依閱讀順序")
    p.add_argument("--with-glossary", action="store_true", help="最後加一章術語表")
    p.add_argument("--layer", help="主題 MOC 的 layer（預設讀慣例設定）")
    p.add_argument("--topic-order", type=int, default=1, help="主題在所屬層裡的順序（預設 1）")
    p.add_argument("--dry-run", action="store_true", help="只列出會建立的檔案")
    p.set_defaults(run=scaffold_book)

    p = sub.add_parser("audit-config", help="印出與範本、命名、編號一致的 audit-obsidian-vault 設定（JSON）")
    p.add_argument("vault", type=Path, nargs="?", default=Path("."), help="知識庫根目錄（預設當前目錄）")
    p.set_defaults(run=audit_config)
    return ap


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    args = build_parser().parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(dc.run(main))
