#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "fonttools>=4.50"]
# ///
"""把宣告式 YAML 規格畫成「淡色層帶＋白色圓角方塊」風格的分層圖，直接輸出兩倍解析度 PNG（命令列入口）。

規格寫法見 ../references/spec.md。兩種模式：層帶模式（layered.py，每層一列等寬方塊、層間說明框）與節點圖模式
（graph/，規格含 rows 或 edges：節點照格線擺放、節點之間有連線，走線、標籤與間距由引擎排）。
畫布寬由引擎取放得下所有文字的最小寬。顏色與字型讀專案的 _brand.yml（見 ../references/brand.md）。
先在記憶體組 SVG，再以 headless Chrome（或 Chromium、Edge）截圖成 PNG（export.py）；規格有誤、品牌缺色族、
文字溢出或版面不乾淨，就逐條列出並停下，不輸出有問題的圖。

用法：
  uv run draw.py SPEC.yml                  輸出與 SPEC 同名的 .png
  uv run draw.py --check DIR               驗目錄下的每一份規格（可混著給多個檔案與目錄；不加 --check 就全部重畫）
  uv run draw.py --check --verify-png DIR  另驗每份規格旁的 PNG 是目前的規格、品牌與引擎畫出來的（守門用）
  uv run draw.py SPEC.yml -o OUT.png       指定輸出路徑
  uv run draw.py SPEC.yml --check [--json] 只驗規格、品牌色族與文字寬度，不需要瀏覽器
  uv run draw.py SPEC.yml --svg OUT.svg    另存中間 SVG（除錯用）
  uv run draw.py --doctor [PATH]           檢查這台機器：用哪份品牌、找得到哪個瀏覽器、品牌的字型裝了沒

結束碼：0 成功｜1 規格有誤、品牌缺色族、文字溢出、版面不乾淨或 PNG 過期（--doctor：缺瀏覽器或字型）｜
2 執行環境問題（讀不到檔、找不到瀏覽器、截圖失敗）。
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

import _machine
import brand
import export
import graph
import layered
import specs
import yaml
from base import Issue


def run(path: Path, args: argparse.Namespace, many: bool) -> int:
    """處理一份規格，回傳結束碼；many 時每行訊息都帶檔名。"""
    prefix = f"{path}：" if many else ""

    def report(ok: bool, issues: list[Issue], size=None, output=None) -> None:
        if args.json:
            result = {"spec": str(path), "ok": ok, "issues": [asdict(i) for i in issues]}
            print(json.dumps({**result, "size": size, "output": output}, ensure_ascii=False))
            return
        for i in issues:
            print(f"✗ [{i.rule}] {prefix}{i.where}：{i.message}", file=sys.stderr)

    def environment(message: str) -> int:
        """執行環境問題（結束碼 2）：--json 時另印一行 {spec, ok: false, error}，呼叫端才分得出不是規格的錯。"""
        if args.json:
            print(json.dumps({"spec": str(path), "ok": False, "error": message}, ensure_ascii=False))
        print(f"✗ {prefix}{message}", file=sys.stderr)
        return 2

    try:
        spec = specs.load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        return environment(f"讀不到規格檔：{e}")
    except yaml.YAMLError as e:
        report(False, [Issue("schema", str(path), f"YAML 語法錯誤：{e}")])
        return 1

    mode = graph if graph.is_graph(spec) else layered
    model, issues = mode.validate(spec)
    if issues:
        report(False, issues)
        return 1
    try:
        theme = brand.discover(path.parent)
    except brand.BrandError as e:
        report(False, [Issue("brand", "_brand.yml", str(e))])
        return 1
    if absent := brand.missing(theme, model):
        report(False, [Issue("brand", where, message) for where, message in absent])
        return 1
    if clash := brand.clashes(theme, model):
        report(False, [Issue(rule, where, message) for rule, where, message in clash])
        return 1
    svg, issues, size = mode.render(model, theme)
    if issues:
        report(False, issues, list(size))
        return 1
    if args.svg:
        args.svg.write_text(svg, encoding="utf-8")
    if args.check:
        passed = "規格與文字寬度通過"
        if args.verify_png:
            png = args.output or path.with_suffix(".png")
            if reason := export.stale_reason(png, export.fingerprint(svg)):
                report(False, [Issue("png", png.name, f"{reason}：去掉 --check 重畫，PNG 與規格一起提交")], list(size))
                return 1
            passed += "，PNG 是最新的"
        report(True, [], list(size))
        if not args.json:
            print(f"✓ {prefix}{passed}（畫布 {size[0]}×{size[1]}）")
        return 0
    out = args.output or path.with_suffix(".png")
    try:
        export.to_png(svg, size, args.scale, out)
    except (RuntimeError, OSError) as e:
        return environment(str(e))
    report(True, [], [size[0] * args.scale, size[1] * args.scale], str(out))
    if not args.json:
        print(f"✓ 輸出 {out}（{size[0] * args.scale}×{size[1] * args.scale}）")
    return 0


def doctor(start: Path, as_json: bool) -> int:
    """這台機器畫得出一致的圖嗎：用哪份品牌、找得到哪個瀏覽器、品牌指名的字型裝了沒。缺瀏覽器或字型結束碼 1。"""
    try:
        theme = brand.discover(start if start.is_dir() else start.parent)
    except brand.BrandError as e:
        if as_json:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        print(f"✗ {e}", file=sys.stderr)
        return 1
    browser = export.find_browser()
    fonts = _machine.installed(theme.fonts, _machine.font_dirs()) if theme.fonts else {}
    ok = bool(browser.path) and all(fonts.values())
    if as_json:
        print(json.dumps({
            "ok": ok,
            "brand": str(theme.path),
            "fallback": theme.fallback,
            "absent_families": dict(theme.absent),
            "browser": browser.path,
            "browser_found_by": browser.how if browser.path else None,
            "browser_searched": browser.searched,
            "fonts": fonts,
        }, ensure_ascii=False))
        return 0 if ok else 1
    note = "（備用品牌：往上到專案根都沒有 _brand.yml）" if theme.fallback else ""
    print(f"品牌：{theme.path}{note}")
    if theme.absent:
        need = "、".join(f"{family}（補 {entry}）" for family, entry in theme.absent.items())
        print(f"  品牌沒有的色族：{need}；規格用到時會擋下")
    if browser.path:
        print(f"✓ 瀏覽器：{browser.path}（{browser.how}）")
    else:
        print(f"✗ {export.browser_error(browser)}")
    for family, found in fonts.items():
        if found:
            print(f"✓ 字型：{family}")
        else:
            print(f"✗ 字型：{family} 沒有安裝；瀏覽器會改用別的字型，畫出的 PNG 和別台機器不同")
    if not theme.fonts:
        print("  品牌沒有指名字型（typography.base、headings），用瀏覽器預設的 sans-serif")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    # Windows 的管線預設用系統字碼頁（如 cp950），印不出 ✓、✗；hook 也以 UTF-8 讀這裡的輸出
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(
        description="把 YAML 規格畫成淡色層帶風格的分層圖，直接輸出兩倍解析度 PNG；顏色與字型讀專案的 _brand.yml。",
        epilog="結束碼：0 成功｜1 規格有誤、品牌缺色族、文字溢出、版面不乾淨或 PNG 過期（--doctor：缺瀏覽器或字型）｜"
        "2 執行環境問題。",
    )
    ap.add_argument("paths", type=Path, nargs="*", metavar="PATH",
                    help="YAML 規格檔或目錄；目錄會遞迴找頂層有 bands 的 .yml／.yaml（寫法見 references/spec.md）")
    ap.add_argument("--doctor", action="store_true",
                    help="檢查這台機器：PATH（預設目前目錄）用哪份品牌、找得到哪個瀏覽器、品牌的字型裝了沒")
    ap.add_argument("-o", "--output", type=Path, help="輸出 PNG（預設與規格同名、副檔名 .png；只能配一個規格檔）")
    ap.add_argument("--scale", type=int, default=2, choices=(1, 2, 3), help="PNG 倍率（預設 2）")
    ap.add_argument("--svg", type=Path, help="另存中間 SVG（除錯用；只能配一個規格檔）")
    ap.add_argument("--check", action="store_true", help="只驗規格、品牌色族與文字寬度，不輸出 PNG、不需要瀏覽器")
    ap.add_argument("--verify-png", action="store_true",
                    help="配 --check：另驗 PNG（預設與規格同名）是目前的規格、品牌與引擎畫出來的，不需要瀏覽器")
    ap.add_argument("--json", action="store_true", help="以 JSON 輸出結果，每份規格一行（spec、ok、issues、size、output）")
    args = ap.parse_args(argv)

    if args.doctor:
        if len(args.paths) > 1 or args.output or args.svg or args.check or args.verify_png:
            ap.error("--doctor 只配 --json 與至多一個 PATH")
        return doctor(args.paths[0] if args.paths else Path.cwd(), args.json)
    if not args.paths:
        ap.error("要給至少一個規格檔或目錄")
    many = len(args.paths) > 1 or args.paths[0].is_dir()
    if many and (args.output or args.svg):
        ap.error("-o 與 --svg 只能配一個規格檔")
    if args.verify_png and not args.check:
        ap.error("--verify-png 要配 --check")
    found = [spec for path in args.paths for spec in (specs.find_specs(path) if path.is_dir() else [path])]
    if not found:
        print("沒有找到分層圖規格（頂層有 bands 的 .yml／.yaml）", file=sys.stderr)
    return max((run(spec, args, many) for spec in found), default=0)


if __name__ == "__main__":
    sys.exit(main())
