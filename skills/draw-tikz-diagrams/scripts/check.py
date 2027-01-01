# /// script
# requires-python = ">=3.11"
# dependencies = ["pymupdf>=1.24", "shapely>=2", "pyyaml>=6"]
# ///
"""把文件來源裡的每張 TikZ 圖單獨編譯，量出節點、連線與標籤的實際位置，有任何壓疊就列出並擋下（命令列入口）。

量的是編譯後 PDF 裡真正畫出來的東西（PyMuPDF 讀圖形與文字），不是猜原始碼：
  節點互壓或太近｜連線穿過兩端以外的節點｜邊標籤壓到節點、其他標籤或箭頭｜字超出節點外形｜
  兩條連線有一段疊在一起｜（指定 --max-width 時）圖寬超過上限。
另讀原始碼擋下數值絕對座標、落在箭頭上的 pos 與寫錯的放行註記（--static-only 只跑這些，不必編譯）。
規則與修法見 ../references/rules.md，容差見 ../assets/tolerances.yml；實作依職責分在 tikz_guard/。

用法：
  uv run check.py docs/                         遞迴檢查目錄下含 tikzpicture 的 .qmd／.tex
  uv run check.py a.qmd b.tex --json            JSON 輸出
  uv run check.py fig.tex --mode latex --preamble styles.tex
兩種編譯模式（--mode auto 依來源判斷：上層有 _quarto.yml 就用 quarto，否則 latex）：
  quarto  在來源檔旁（來源在 _ 開頭的目錄時在其外層）暫放 .qmd，以 quarto render 取得專案實際的 LaTeX 前置（繼承 _quarto.yml 與 _metadata.yml），
          之後每張圖用同一份前置直接編譯；暫存檔與產出在結束時刪除，前置依設定檔與 Quarto 版本的雜湊快取。
  latex   以 --preamble（可多個）當前置；沒給時，來源本身是完整文件就用它自己的前置，否則只載入 tikz。
每張圖依「前置、引擎、PyMuPDF 版本、來源目錄、圖原始碼、引用的本地檔」的雜湊快取量測結果，只重編改過的圖。

結束碼：0 通過｜1 圖有問題（含圖本身編譯失敗）｜2 執行環境問題（找不到 TeX、Quarto、檔案，或前置編不過）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from tikz_guard import cache as measure_cache
from tikz_guard import references
from tikz_guard.build import compile_batch
from tikz_guard.context import Context, latex_context, quarto_context
from tikz_guard.measure import measure_pdf
from tikz_guard.quarto import project_root
from tikz_guard.report import issue_line, omitted_line
from tikz_guard.rules import Issue, lint, static_issues
from tikz_guard.scene import classify
from tikz_guard.settings import PROJECT_FILE, Length, tolerances
from tikz_guard.source import Figure, find_sources, scan_file
from tikz_guard.toolchain import EnvError

#: 由程式填值的圖範本寫的佔位符；`<<->>` 這類箭頭寫法不算
PLACEHOLDER = re.compile(r"<<[A-Za-z_]\w*>>")


def length(text: str) -> Length:
    try:
        return Length(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e


def measure(sources: list[Path], args) -> tuple[list[Figure], dict, list[str], int]:
    """抽圖並取得每張圖的量測（快取、編譯或 --from-pdf）；--static-only 不量。回傳圖、量測、警告與編譯張數。"""
    cache = None if args.no_cache or args.keep_pdf or args.from_pdf else (args.cache_dir or measure_cache.default_dir())
    figures: list[Figure] = []
    warnings: list[str] = []
    results: dict[tuple[Path, int, int], dict] = {}
    groups: dict[str, tuple[Context, list[Figure]]] = {}
    compiled = 0
    cache_keys: dict[tuple[Path, int, int], str] = {}

    def key(f: Figure) -> tuple[Path, int, int]:
        return (f.file, f.line, f.index)

    for src in sources:
        found, notes = scan_file(src)
        warnings += notes
        figures += found
        if not found or args.static_only:
            continue
        if src.suffix == ".tex" and PLACEHOLDER.search(src.read_text(encoding="utf-8", errors="replace")):
            warnings.append(f"{src}：圖範本帶未填的 <<佔位符>>，只跑靜態規則；填值後的圖在產出的文件裡檢查")
            continue
        if args.from_pdf:
            if not args.from_pdf.is_file():
                raise EnvError(f"找不到 {args.from_pdf}")
            measured = measure_pdf(args.from_pdf)
            for k, fig in enumerate(found, 1):
                results[key(fig)] = measured.get(k) or {"skip": "PDF 裡沒有這張圖"}
            continue
        mode = args.mode if args.mode != "auto" else ("quarto" if project_root(src) else "latex")
        if mode == "quarto":
            ctx = quarto_context(src, args.engine, args.timeout, cache)
        else:
            ctx = latex_context(src, args.preamble, args.engine)
        for fig in found:
            # 在合併各來源的搜尋目錄（下面幾行）之前算好，讀與寫才用同一個鍵
            cache_keys[key(fig)] = _figure_key(ctx, fig)
            hit = measure_cache.read(cache, "figure", cache_keys[key(fig)])
            if hit is not None:
                results[key(fig)] = hit
                continue
            group = groups.setdefault(ctx.key, (ctx, []))
            group[0].inputs = list(dict.fromkeys(group[0].inputs + ctx.inputs))
            group[1].append(fig)
    # 共用同一份前置的圖一起編：一次 TeX 啟動處理整批
    for ctx, todo in groups.values():
        batch = compile_batch(ctx, todo, args.timeout, args.keep_pdf)
        compiled += len(todo)
        for local, fig in enumerate(todo, 1):
            results[key(fig)] = batch[local]
            measure_cache.write(cache, "figure", cache_keys[key(fig)], batch[local])
    return figures, {key(f): results.get(key(f), {}) for f in figures}, warnings, compiled


def _figure_key(ctx: Context, fig: Figure) -> str:
    refs = references.digest(fig.code, [fig.file.parent, *ctx.inputs])
    return measure_cache.figure_key(ctx.key, ctx.engine, ctx.body_head, fig.file.parent, fig.code, refs)


def figure_issues(fig: Figure, result: dict, args) -> list[Issue]:
    """一張圖的問題：靜態規則，加上量得到時的幾何規則；放行註記列出的規則不報。"""
    tol = tolerances(fig.file, min_gap=args.min_gap, max_width=args.max_width)
    issues = static_issues(fig, tol)
    if "error" in result:
        issues.append(Issue("compile", f"這張圖編譯失敗：{result['error']}"))
    elif "raw" in result:
        issues += lint(classify(result["raw"], tol), tol)
    return [i for i in issues if i.rule not in fig.allow]


def check(args) -> dict:
    sources = find_sources(args.paths)
    if (args.keep_pdf or args.from_pdf) and len(sources) != 1:
        raise EnvError("--keep-pdf 與 --from-pdf 只能配一個來源檔")
    figures, results, warnings, compiled = measure(sources, args)
    report = {"ok": True, "files": len({f.file for f in figures}), "figures": len(figures), "compiled": compiled,
              "issues": [], "warnings": warnings}
    for fig in figures:
        result = results[(fig.file, fig.line, fig.index)]
        for issue in figure_issues(fig, result, args):
            report["issues"].append({"file": str(fig.file), "line": fig.line, "figure": fig.index, "label": fig.label,
                                     "rule": issue.rule, "message": issue.message, "nodes": issue.nodes})
        if "warn" in result or "skip" in result:
            report["warnings"].append(f"{fig.where}：{result.get('warn') or result.get('skip')}")
    report["ok"] = not report["issues"]
    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="把 .qmd／.tex 裡的每張 TikZ 圖單獨編譯並量測，節點、連線、標籤有任何壓疊就列出並以非零結束碼擋下。",
        epilog="結束碼：0 通過｜1 圖有問題（含圖本身編譯失敗）｜2 執行環境問題。規則與修法見 references/rules.md。",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", type=Path, nargs="+", metavar="FILE_OR_DIR",
                    help=".qmd（從 {=latex}／{=tex} raw block 抽圖）或 .tex；目錄會遞迴找含 tikzpicture 的檔案，略過 . 開頭的目錄與 Quarto 的輸出，_ 開頭的目錄只收 .qmd")
    ap.add_argument("--mode", choices=("auto", "quarto", "latex"), default="auto",
                    help="auto（預設）：上層有 _quarto.yml 用 quarto，否則 latex")
    ap.add_argument("--preamble", type=Path, action="append", default=[], metavar="FILE",
                    help="latex 模式的前置檔，可重複；也可以是一份完整文件（取 \\begin{document} 之前）")
    ap.add_argument("--engine", help="TeX 引擎名稱或路徑（預設：quarto 模式沿用專案設定，latex 模式 xelatex）")
    base = tolerances()
    ap.add_argument("--min-gap", type=length, metavar="LEN",
                    help=f"節點之間的最小間距（預設 {base.min_gap}）；全部容差可由專案的 {PROJECT_FILE} 覆寫")
    ap.add_argument("--max-width", type=length, metavar="LEN", help="圖寬上限，例如 16cm（預設不檢查）")
    ap.add_argument("--json", action="store_true", help="以單一 JSON 物件輸出（ok、issues、warnings 與計數）")
    ap.add_argument("--limit", type=int, default=30, metavar="N", help="最多列出幾個問題（預設 30；0 表示全部）")
    ap.add_argument("--timeout", type=int, default=300, metavar="SEC", help="每次 quarto／TeX 執行的時限（預設 300 秒）")
    ap.add_argument("--cache-dir", type=Path, metavar="DIR", help=f"量測快取目錄（預設 {measure_cache.default_dir()}）")
    ap.add_argument("--no-cache", action="store_true", help="不讀也不寫快取")
    ap.add_argument("--keep-pdf", type=Path, metavar="PDF", help="另存編譯出的 PDF（除錯用；只能配一個來源檔，不用快取）")
    ap.add_argument("--from-pdf", type=Path, metavar="PDF", help="不編譯，直接量測 --keep-pdf 存下的 PDF（只能配一個來源檔）")
    ap.add_argument("--static-only", action="store_true",
                    help="只跑讀原始碼的靜態規則（abs-coord、pos-near-arrow、invalid-allow），不需要 TeX")
    args = ap.parse_args(argv)
    if args.limit < 0:
        ap.error("--limit 不能是負數")
    return args


def main(argv: list[str] | None = None) -> int:
    # Windows 的管線預設用系統字碼頁（如 cp950），印不出 ✓、✗；hook.py 也以 UTF-8 讀這裡的 JSON
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)
    try:
        report = check(args)
    except EnvError as e:
        if args.json:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        print(f"✗ {e}", file=sys.stderr)
        return 2

    issues = report["issues"]
    shown = issues if args.limit == 0 else issues[: args.limit]
    report["omitted"] = len(issues) - len(shown)
    if args.static_only:
        how = "只跑靜態規則"
    elif args.from_pdf:
        how = f"量自 {args.from_pdf}"
    else:
        how = f"編譯 {report['compiled']} 張、其餘取自快取"
    summary = f"{report['figures']} 張圖（{report['files']} 個檔案，{how}）"
    if args.json:
        print(json.dumps({**report, "issues": shown}, ensure_ascii=False))
    else:
        for w in report["warnings"]:
            print(f"! {w}", file=sys.stderr)
        for i in shown:
            print(f"✗ {issue_line(i)}", file=sys.stderr)
        if report["omitted"]:
            print(omitted_line(report["omitted"]), file=sys.stderr)
        if issues:
            bad = len({(i["file"], i["line"]) for i in issues})
            print(f"✗ {summary}：{bad} 張有問題，共 {len(issues)} 個", file=sys.stderr)
        elif report["figures"] == 0:
            print("沒有找到 tikzpicture", file=sys.stderr)
        else:
            print(f"✓ {summary}：{'靜態規則通過' if args.static_only else '沒有壓疊'}")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
