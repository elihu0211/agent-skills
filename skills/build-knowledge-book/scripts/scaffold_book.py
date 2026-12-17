# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""知識筆記七套模板與成書腳手架工具（純標準函式庫）。

子命令：
    init-templates <target_dir> [--force]
    scaffold-book  <topic_dir> --chapters "章名一,章名二" [--layer 專論] [--with-glossary] [--dry-run]
    check-orders   <topic_dir> [--json] [--limit N]
    check-notes    <paths...> [--check-architecture] [--check-content] [--check-commands] [--all] [--json] [--limit N]
    check-templates <target_dir> [--json]

結束碼：0 成功／無問題；1 檢查發現問題；2 用法或環境錯誤。
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _doc_checker as dc
import _hook_runtime as hr
import lint_notes

ASSETS_TEMPLATES = Path(__file__).resolve().parent.parent / "assets" / "templates"
TEMPLATE_NAMES = ("moc.md", "chapter-moc.md", "concept.md", "guide.md", "reference.md", "glossary.md", "postmortem.md")
WIKILINK_RE = re.compile(r"\[\[([^\]|\\#]+)(?:#[^\]|\\]+)?(?:\\?\|[^\]]*)?\]\]")
FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---", re.S)


def _today_iso() -> str:
    return dt.date.today().isoformat()


def _render_template(template_name: str, replacements: dict[str, str]) -> str:
    src = ASSETS_TEMPLATES / template_name
    if not src.is_file():
        raise dc.UsageError(f"找不到內建模板：{src}")
    text = src.read_text(encoding="utf-8")
    for key, val in replacements.items():
        text = text.replace(key, val)
    return text


def cmd_init_templates(args: argparse.Namespace) -> int:
    target: Path = args.target_dir
    if target.exists() and not target.is_dir():
        raise dc.UsageError(f"目標路徑不是目錄：{target}")
    if not ASSETS_TEMPLATES.is_dir():
        raise dc.UsageError(f"找不到模板目錄：{ASSETS_TEMPLATES}")

    target.mkdir(parents=True, exist_ok=True)
    created = skipped = overwritten = 0
    for name in TEMPLATE_NAMES:
        src = ASSETS_TEMPLATES / name
        dst = target / name
        if dst.exists() and not args.force:
            skipped += 1
            print(f"略過既有：{dst}")
            continue
        if dst.exists():
            overwritten += 1
        else:
            created += 1
        dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"寫入：{dst}")

    print(f"完成：新增 {created} 份、覆寫 {overwritten} 份、略過 {skipped} 份")
    return 0


def cmd_check_templates(args: argparse.Namespace) -> int:
    """比對消費端的 `_templates/` 與內建模板：缺少或內容不同都算漂移，模板只由技能同步。"""
    target: Path = args.target_dir
    if not target.is_dir():
        raise dc.UsageError(f"找不到模板目錄：{target}")
    findings: list[dc.Finding] = []
    for name in TEMPLATE_NAMES:
        src, dst = ASSETS_TEMPLATES / name, target / name
        if not dst.is_file():
            findings.append(dc.Finding("template-missing", str(dst), None, f"缺少模板 {name}；用 init-templates 補上"))
        elif dst.read_text(encoding="utf-8") != src.read_text(encoding="utf-8"):
            findings.append(
                dc.Finding("template-drift", str(dst), None, f"{name} 與內建模板不同；改內建模板再用 init-templates --force 同步，不手改副本")
            )
    return dc.emit_report(
        findings,
        as_json=args.as_json,
        limit=0,
        summary=f"檢查 {target} 的 {len(TEMPLATE_NAMES)} 份模板，發現 {len(findings)} 份漂移",
        extra={"templates_checked": len(TEMPLATE_NAMES)},
    )


def cmd_scaffold_book(args: argparse.Namespace) -> int:
    topic_dir: Path = args.topic_dir
    topic = topic_dir.name.strip()
    if not topic:
        raise dc.UsageError("主題目錄名稱不可為空")
    chapters = [c.strip() for c in args.chapters.split(",") if c.strip()]
    if not chapters:
        raise dc.UsageError("--chapters 至少須提供一個章名（以逗號分隔）")

    today = _today_iso()
    files_to_write: list[tuple[Path, str]] = []

    # 1. 各章節入口 (<主題> <章名>總覽.md)
    chapter_links: list[str] = []
    chapter_map_rows: list[str] = []
    for idx, ch in enumerate(chapters, 1):
        order_val = idx * 100
        ch_stem = f"{topic} {ch}總覽"
        ch_path = topic_dir / f"{ch_stem}.md"
        chapter_links.append(f"**[[{ch_stem}|第 {idx} 章　{ch}]]** — 本章摘要")
        chapter_map_rows.append(f"| [[{ch_stem}\\|第 {idx} 章]] | {ch} | 核心層 |")

        ch_content = _render_template(
            "chapter-moc.md",
            {
                "主題名稱 章名總覽": ch_stem,
                "[[主題名稱]]": f"[[{topic}]]",
                "order: 100": f"order: {order_val}",
                "YYYY-MM-DD": today,
                "Chapter English Name": f"{ch} Overview",
            },
        )
        files_to_write.append((ch_path, ch_content))

    # 2. 選配術語章
    if args.with_glossary:
        gl_order = (len(chapters) + 1) * 100
        gl_stem = f"{topic} 術語"
        gl_path = topic_dir / f"{gl_stem}.md"
        chapter_links.append(f"**[[{gl_stem}|第 {len(chapters) + 1} 章　術語]]** — 全書名詞定義與譯名對照")
        chapter_map_rows.append(f"| [[{gl_stem}\\|第 {len(chapters) + 1} 章]] | 術語對照 | 參考層 |")
        gl_content = _render_template(
            "glossary.md",
            {
                "主題名稱 術語": gl_stem,
                "[[主題名稱]]": f"[[{topic}]]",
                "order: 900": f"order: {gl_order}",
                "YYYY-MM-DD": today,
                "YYYY-MM": today[:7],
                "Topic Glossary": f"{topic} Glossary",
            },
        )
        files_to_write.append((gl_path, gl_content))

    # 3. 主入口 MOC (<主題>.md)
    moc_path = topic_dir / f"{topic}.md"
    moc_content = _render_template(
        "moc.md",
        {
            "| [[<主題名> 第一章總覽\\|第一章]] | | |": "\n".join(chapter_map_rows),
            "- [[總論筆記]] — 一句說明（order 1–99）": "\n\n".join(chapter_links),
            "# 主題名稱": f"# {topic}",
            "<主題名>": topic,
            "layer: 專論": f"layer: {args.layer}",
            "order: 0": f"order: {args.topic_order}",
            "YYYY-MM-DD": today,
        },
    )
    files_to_write.insert(0, (moc_path, moc_content))

    if args.dry_run:
        for path, _ in files_to_write:
            print(f"[dry-run] {path}")
        return 0

    topic_dir.mkdir(parents=True, exist_ok=True)
    written = skipped = 0
    for path, content in files_to_write:
        if path.exists() and not args.force:
            skipped += 1
            print(f"略過既有：{path}")
            continue
        path.write_text(content, encoding="utf-8")
        written += 1
        print(f"建立：{path}")
    print(f"完成：建立 {written} 檔、略過 {skipped} 檔")
    return 0


def _parse_note_meta(path: Path) -> tuple[dict[str, str], list[str], str]:
    text = path.read_text(encoding="utf-8")
    m = FRONTMATTER_RE.match(text)
    if not m:
        return ({}, [], text)
    fm_lines = m.group(1).splitlines()
    scalars: dict[str, str] = {}
    topics: list[str] = []
    in_topics = False
    for ln in fm_lines:
        stripped = ln.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if in_topics:
            if stripped.startswith("- "):
                item = stripped[2:].strip().strip('"\'')
                topics.append(item)
                continue
            in_topics = False
        if ":" in ln and not ln.startswith(" "):
            key, val = ln.split(":", 1)
            key = key.strip()
            val = val.strip()
            if key == "topics":
                if val.startswith("[") and val.endswith("]"):
                    for part in val[1:-1].split(","):
                        p = part.strip().strip('"\'')
                        if p:
                            topics.append(p)
                else:
                    in_topics = True
            else:
                scalars[key] = val.strip('"\'')
    body = text[m.end() :]
    return (scalars, topics, body)


def cmd_check_orders(args: argparse.Namespace) -> int:
    topic_dir: Path = dc.require_path(args.topic_dir, "主題目錄")
    if not topic_dir.is_dir():
        raise dc.UsageError(f"路徑必須為目錄：{topic_dir}")

    topic = topic_dir.name
    moc_path = topic_dir / f"{topic}.md"
    findings: list[dc.Finding] = []
    notes = sorted(p for p in topic_dir.glob("*.md") if p != moc_path)
    if not moc_path.is_file():
        findings.append(dc.Finding("missing-topic-moc", str(moc_path), None, f"缺少主題總入口 {moc_path.name}"))

    parsed: list[tuple[Path, int, str, list[str], str]] = []
    order_owners: dict[int, list[str]] = {}
    openers: dict[int, tuple[Path, str]] = {}

    for path in notes:
        try:
            scalars, topics, body = _parse_note_meta(path)
        except (OSError, UnicodeDecodeError) as exc:
            findings.append(dc.Finding("unreadable", str(path), None, f"無法讀取：{exc}"))
            continue
        raw_order = scalars.get("order", "")
        if not re.fullmatch(r"\d+", raw_order):
            findings.append(dc.Finding("bad-order", str(path), None, f"order 須為非負整數（實際：{raw_order or '缺'}）"))
            continue
        order = int(raw_order)
        ntype = scalars.get("type", "")
        parsed.append((path, order, ntype, topics, body))
        order_owners.setdefault(order, []).append(path.name)
        if order >= 100 and order % 100 == 0:
            openers[order // 100] = (path, body)
            expected_suffix = "總覽"
            if ntype == "moc" and not (path.stem.startswith(f"{topic} ") and path.stem.endswith(expected_suffix)):
                findings.append(
                    dc.Finding(
                        "bad-chapter-name",
                        str(path),
                        None,
                        f"章入口（order={order}）檔名須符合「{topic} <章名>總覽」",
                    )
                )

    for order, owners in sorted(order_owners.items()):
        if len(owners) > 1:
            findings.append(
                dc.Finding("duplicate-order", str(topic_dir), None, f"order={order} 重號：{', '.join(owners)}")
            )

    for path, order, _ntype, _topics, _body in parsed:
        chap, rest = divmod(order, 100)
        if chap > 0 and rest > 0:
            if chap not in openers:
                findings.append(
                    dc.Finding(
                        "missing-chapter-opener",
                        str(path),
                        None,
                        f"第 {chap} 章節筆記（order={order}）找不到對應的 order={chap * 100} 章入口",
                    )
                )
            else:
                op_path, op_body = openers[chap]
                linked = {m.group(1).strip() for m in WIKILINK_RE.finditer(op_body)}
                if path.stem not in linked:
                    findings.append(
                        dc.Finding(
                            "missing-chapter-index-link",
                            str(op_path),
                            None,
                            f"章入口筆記索引缺少 [[{path.stem}]]（order={order}）",
                        )
                    )

    return dc.emit_report(
        findings,
        as_json=args.as_json,
        limit=args.limit,
        summary=f"檢查 {topic_dir}（{len(notes)} 篇筆記），發現 {len(findings)} 個問題",
        extra={"notes_checked": len(notes)},
    )


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="知識筆記模板與成書主題腳手架工具。")
    sub = ap.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-templates", help="將七套標準知識筆記模板複製到目標目錄（預設不覆蓋）")
    p_init.add_argument("target_dir", type=Path, help="目標模板目錄（例如 vault/_templates）")
    p_init.add_argument("--force", action="store_true", help="覆寫既有同名模板")

    p_scaf = sub.add_parser("scaffold-book", help="建立新成書專論的主題 MOC、各章總覽與選配術語章")
    p_scaf.add_argument("topic_dir", type=Path, help="主題目錄路徑（例如 10 專論/新主題）")
    p_scaf.add_argument("--chapters", required=True, help="章名清單，以逗號分隔（例如：基礎架構,流程設計,維運治理）")
    p_scaf.add_argument("--layer", default="專論", help="頂層主題 MOC 的 layer 欄位（預設：專論）")
    p_scaf.add_argument("--topic-order", type=int, default=1, help="頂層主題 MOC 在所屬層的 order（預設：1）")
    p_scaf.add_argument("--with-glossary", action="store_true", help="額外建立最後一章術語表（<主題> 術語.md）")
    p_scaf.add_argument("--force", action="store_true", help="覆寫既有檔案")
    p_scaf.add_argument("--dry-run", action="store_true", help="只列出會建立的檔案，不寫入磁碟")

    p_tpl = sub.add_parser("check-templates", help="檢查庫內 _templates/ 是否與內建模板一致（模板只由技能同步）")
    p_tpl.add_argument("target_dir", type=Path, help="庫內模板目錄（例如 vault/_templates）")
    p_tpl.add_argument("--json", action="store_true", dest="as_json", help=dc.JSON_HELP)

    p_chk = sub.add_parser("check-orders", help="檢查成書主題目錄的 order 編碼、章入口與筆記索引完整性")
    p_chk.add_argument("topic_dir", type=Path, help="要檢查的主題目錄")
    p_chk.add_argument("--json", action="store_true", dest="as_json", help=dc.JSON_HELP)
    p_chk.add_argument("--limit", type=int, default=50, help="文字輸出最多列幾筆（預設 50，0 為全部）")

    p_lint = sub.add_parser("check-notes", help="檢查筆記排版（CJK 粗體定界符、表格管線）、分層與圖文結構")
    p_lint.add_argument("paths", nargs="+", type=Path, help="要檢查的 .md 檔案或目錄")
    p_lint.add_argument("--check-architecture", action="store_true", help="啟用 Mermaid 圖表結論句與 look: neo 檢查")
    p_lint.add_argument("--check-content", action="store_true", help="啟用工作日誌流水帳措辭檢查")
    p_lint.add_argument("--check-commands", action="store_true", help="啟用指令區塊 `#` 註解檢查")
    p_lint.add_argument("--all", action="store_true", help="啟用全部檢查項目（排版＋架構＋內容＋指令區塊）")
    p_lint.add_argument("--include-templates", action="store_true", help="一併檢查 _templates/ 內檔案")
    p_lint.add_argument("--json", action="store_true", dest="as_json", help=dc.JSON_HELP)
    p_lint.add_argument("--limit", type=int, default=50, help="文字輸出最多列幾筆（預設 50，0 為全部）")
    return ap


def cmd_check_notes(args: argparse.Namespace) -> int:
    arch = args.check_architecture or args.all
    content = args.check_content or args.all
    commands = args.check_commands or args.all
    files = lint_notes._iter_markdown_files(args.paths, include_templates=args.include_templates)
    findings: list[dc.Finding] = []
    for path, display in files:
        try:
            findings.extend(
                lint_notes.check_markdown_file(
                    path,
                    display_path=display,
                    check_architecture=arch,
                    check_content=content,
                    check_commands=commands,
                    include_templates=args.include_templates,
                )
            )
        except (OSError, UnicodeDecodeError) as exc:
            findings.append(dc.Finding("unreadable", display, None, f"無法讀取：{exc}"))
    return dc.emit_report(
        findings,
        as_json=args.as_json,
        limit=args.limit,
        summary=f"檢查 {len(files)} 篇筆記，發現 {len(findings)} 個排版／結構問題",
        extra={"notes_checked": len(files)},
    )


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    args = build_parser().parse_args(argv)
    if args.command == "init-templates":
        return cmd_init_templates(args)
    if args.command == "scaffold-book":
        return cmd_scaffold_book(args)
    if args.command == "check-orders":
        return cmd_check_orders(args)
    if args.command == "check-notes":
        return cmd_check_notes(args)
    if args.command == "check-templates":
        return cmd_check_templates(args)
    raise dc.UsageError(f"未知子命令：{args.command}")


if __name__ == "__main__":
    sys.exit(dc.run(main))
