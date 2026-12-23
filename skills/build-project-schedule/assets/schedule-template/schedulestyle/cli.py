"""命令列：`new`、`validate`、`build`（`--check`）、`schema`。

結束碼：0 通過；1 規格沒過或產物過期；2 用法錯誤。
"""

from __future__ import annotations

import argparse
import io
import json
import shutil
import sys
import zipfile
from pathlib import Path

from schedulestyle import brand, markdown, xlsx
from schedulestyle.spec import Schedule, SpecError, load

TEMPLATE = Path(__file__).resolve().parent / "templates" / "default" / "schedule.yml"


def _members(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {name: z.read(name) for name in z.namelist()}


def _same_xlsx(path: Path, data: bytes) -> bool:
    """比壓縮前的內容：不同平台的壓縮結果可以不一樣。"""
    try:
        return _members(path.read_bytes()) == _members(data)
    except (OSError, zipfile.BadZipFile):
        return False


def _build(spec_path: Path, s: Schedule, check: bool) -> int:
    base = spec_path.parent
    book_path = base / s.outputs.xlsx
    data = xlsx.render(s, brand.load(spec_path))
    # 全部先算好再寫，Markdown 缺標記時不會只更新一半
    text = doc_path = current = None
    if s.outputs.markdown:
        doc_path = base / s.outputs.markdown
        current = doc_path.read_text(encoding="utf-8") if doc_path.is_file() else None
        text = markdown.merge(current, s)

    if check:
        stale = [] if _same_xlsx(book_path, data) else [book_path]
        if doc_path and current != text:
            stale.append(doc_path)
        for path in stale:
            print(
                f"過期或缺少：{path}（重跑 build；直接改產物的內容會被蓋掉，先搬進 {spec_path.name}）", file=sys.stderr
            )
        return 1 if stale else 0

    for path in (book_path, doc_path):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
    book_path.write_bytes(data)
    print(f"已寫入 {book_path}")
    if doc_path:
        doc_path.write_text(text, encoding="utf-8")
        print(f"已寫入 {doc_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="schedulestyle", description="由 schedule.yml 產生時程的 Excel 與 Markdown")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("new", help="在目錄建立範本規格").add_argument("directory", type=Path)
    sub.add_parser("validate", help="只驗證規格").add_argument("spec", type=Path)
    build = sub.add_parser("build", help="產生規格宣告的輸出檔")
    build.add_argument("spec", type=Path)
    build.add_argument("--check", action="store_true", help="不寫檔；輸出檔與規格不一致時以 1 結束")
    sub.add_parser("schema", help="印出規格的 JSON Schema")
    args = ap.parse_args(argv)

    if args.command == "schema":
        print(json.dumps(Schedule.model_json_schema(by_alias=True), ensure_ascii=False, indent=2))
        return 0
    if args.command == "new":
        target = args.directory / "schedule.yml"
        if target.exists():
            print(f"{target} 已存在，不覆蓋", file=sys.stderr)
            return 1
        args.directory.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(TEMPLATE, target)
        print(f"已建立 {target}")
        return 0

    try:
        s = load(args.spec)
        for note in s.reminders():
            print(f"提醒：{note}", file=sys.stderr)
        if args.command == "validate":
            print(f"通過：{len(s.milestones)} 個里程碑、{len(s.tasks)} 項工作、{len(s.mondays())} 週")
            return 0
        return _build(args.spec, s, args.check)
    except (SpecError, ValueError, OSError) as e:
        print(str(e), file=sys.stderr)
        return 1
