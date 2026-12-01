# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""文件庫守門：對 Quarto 專案的文件庫跑來源層（不需 PDF）或產物層（讀編好的 PDF）檢查。

用法：uv run doclint.py [路徑…] [--stage source|pdf|all] [--only 名稱,…] [--json] [--list]
  路徑是檔案或目錄（預設目前目錄），各自對到所屬的文件庫後整庫檢查；給專案根就是全部文件庫。
結束碼：0 通過｜1 內容違規｜2 檢查跑不起來（路徑錯、設定讀不懂、缺 PDF 或外部工具、檢查本身出錯）。

檢查是 lint/checks/ 下的模組，專案自己的檢查放在 `_quarto.yml` 的 `doc-lint.extra-checks` 指的目錄，介面相同：
`NAME`、`STAGE`（source／pdf）、可選的 `SCOPE`（library 逐庫／project 整個專案一次）、`HINT`、`run(root, args)`。
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import sys
import traceback
from pathlib import Path
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True  # 不在技能目錄或專案裡留下 __pycache__

from lint import finding
from lint.finding import Blocked, ConfigError, Result

BUILTIN = Path(__file__).resolve().parent / "lint" / "checks"
STAGES = ("source", "pdf")


def _builtin() -> list[ModuleType]:
    return [importlib.import_module(f"lint.checks.{p.stem}") for p in sorted(BUILTIN.glob("*.py")) if p.stem != "__init__"]


def _extra(folder: Path) -> list[ModuleType]:
    """專案自己的檢查。`_` 開頭的是共用的輔助模組（檢查之間 `import _名稱` 取用），不當檢查載入。"""
    if not folder.is_dir():
        raise ConfigError(f"_quarto.yml 的 doc-lint.extra-checks 指向不存在的目錄：{folder}")
    sys.path.insert(0, str(folder))
    out = []
    for p in sorted(folder.glob("*.py")):
        if p.name.startswith("_"):
            continue
        spec = importlib.util.spec_from_file_location(f"doclint_extra_{p.stem}", p)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module  # dataclass 等在載入當下就要從 sys.modules 找到模組
        try:
            spec.loader.exec_module(module)
        except Exception as e:
            del sys.modules[spec.name]
            raise ConfigError(f"載入專案檢查 {p} 失敗：{type(e).__name__}: {e}") from e
        out.append(module)
    return out


def registry(project: Path | None) -> dict[str, ModuleType]:
    """全部檢查：技能附的加上專案自己的。名稱重複或介面不齊就擋下，不讓某支檢查悄悄沒跑。"""
    modules = _builtin()
    if project is not None and (extra := finding.project_config(project).extra_checks) is not None:
        modules += _extra(extra)
    out: dict[str, ModuleType] = {}
    for m in modules:
        missing = [a for a in ("NAME", "STAGE", "HINT", "run") if not hasattr(m, a)]
        if missing:
            raise ConfigError(f"{m.__file__} 缺 {', '.join(missing)}，不是檢查模組")
        if m.STAGE not in STAGES or getattr(m, "SCOPE", "library") not in ("library", "project"):
            raise ConfigError(f"{m.__file__} 的 STAGE 要是 source／pdf、SCOPE 要是 library／project")
        if m.NAME in out:
            raise ConfigError(f"檢查名稱 {m.NAME} 重複：{out[m.NAME].__file__} 與 {m.__file__}")
        out[m.NAME] = m
    return out


def _run_one(check: ModuleType, target: Path, args, known: set[str]) -> Result:
    """在一個庫（或專案）上跑一支檢查。跑不起來的一律收成 blocked，不讓 Python 的結束碼 1 冒充內容違規。"""
    name, where = check.NAME, finding.label(target)
    try:
        if getattr(check, "SCOPE", "library") == "library":
            cfg = finding.config(target)
            if unknown := cfg.skip - known:
                raise ConfigError(f"skip 裡沒有這些檢查：{', '.join(sorted(unknown))}")
            if name in cfg.skip:
                return Result(name, where, skipped=f"本庫在 {finding.LIBRARY_MARK} 宣告略過")
        return check.run(target, args)
    except ConfigError as e:
        return Result(name, where, blocked=f"{finding.CONFIG_KEY} 設定有誤：{e}")
    except Blocked as e:
        return Result(name, where, blocked=str(e))
    except Exception as e:  # noqa: BLE001 — 檢查本身的錯：是「跑不起來」，不是內容違規
        at = traceback.extract_tb(e.__traceback__)[-1]
        return Result(name, where, blocked=f"檢查本身出錯（{type(e).__name__}: {e}，於 {Path(at.filename).name}:{at.lineno}）")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")  # Windows 主控台預設不是 UTF-8，✓✗⊘ 會讓輸出出錯
            except (OSError, ValueError):
                pass
    ap = argparse.ArgumentParser(prog="doclint", description=__doc__.split("\n\n")[0])
    ap.add_argument("paths", nargs="*", metavar="路徑", help="檔案或目錄（預設目前目錄）")
    ap.add_argument("--stage", choices=(*STAGES, "all"), default="source", help="source（預設）、pdf 或 all")
    ap.add_argument("--only", default="", help="只跑這些檢查，逗號分隔")
    ap.add_argument("--json", action="store_true", help="輸出 JSON")
    ap.add_argument("--list", action="store_true", help="列出可用的檢查後結束")
    args = ap.parse_args(argv)
    paths = args.paths or ["."]

    def fail_early(msg: str) -> int:
        if args.json:
            print(json.dumps([{"check": "doclint", "library": ".", "ok": False, "blocked": msg, "findings": []}], ensure_ascii=False, indent=2))
        else:
            print(f"✗ doclint: {msg}", file=sys.stderr)
        return 2

    try:
        paths, ignored = finding.split_vendored(paths)
        if ignored:
            print(f"⊘ doclint: 略過 {len(ignored)} 個路徑：屬於收在隱藏或非內容目錄裡的另一個 Quarto 專案", file=sys.stderr)
        if not paths:
            print("[]" if args.json else "⊘ doclint: 沒有要檢查的路徑")
            return 0
        projects = finding.project_roots(paths)
        checks = registry(projects[0] if projects else None)
        if len(projects) > 1:
            raise Blocked("給的路徑分屬不同的 Quarto 專案，請分開跑")
    except (Blocked, ConfigError) as e:
        return fail_early(str(e))
    if args.list:
        for name, m in checks.items():
            scope = getattr(m, "SCOPE", "library")
            doc = (m.__doc__ or "").strip().splitlines()[0] if m.__doc__ else ""
            print(f"{name:20} {m.STAGE:6} {scope:7} {doc}")
        return 0
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    if unknown := only - set(checks):
        return fail_early(f"沒有這些檢查：{', '.join(sorted(unknown))}（--list 看可用的）")
    chosen = [m for n, m in checks.items() if (not only or n in only) and (args.stage == "all" or m.STAGE == args.stage)]
    try:
        libraries = finding.library_roots(paths)
    except (Blocked, ConfigError) as e:
        return fail_early(str(e))
    results = []
    for m in chosen:
        targets = projects if getattr(m, "SCOPE", "library") == "project" else libraries
        results += [_run_one(m, t, args, set(checks)) for t in targets]
    if args.json:
        print(json.dumps([r.as_dict() for r in results], ensure_ascii=False, indent=2))
        return max((r.exit_code() for r in results), default=0)
    if not libraries and any(getattr(m, "SCOPE", "library") == "library" for m in chosen):
        print(f"⊘ doclint: 給的路徑不屬於任何文件庫（沒有宣告 {finding.CONFIG_KEY} 的 {finding.LIBRARY_MARK}）")
    return finding.emit(results, {m.NAME: m.HINT for m in chosen})


if __name__ == "__main__":
    sys.exit(main())
