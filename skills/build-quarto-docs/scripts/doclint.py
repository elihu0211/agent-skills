# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "fonttools>=4.47"]
# ///
"""文件庫守門：對 Quarto 專案的文件庫跑來源層（不需 PDF）或產物層（讀編好的 PDF）檢查。

用法：uv run doclint.py [路徑…] [--stage source|pdf|all] [--only 名稱,…] [--json] [--list]
  路徑是檔案或目錄（預設目前目錄），各自對到所屬的文件庫後整庫檢查；給專案根就是全部文件庫。
  沒給 --stage 時跑來源層；給了 --only 就跑那幾支，不論哪一層。
結束碼：0 通過｜1 內容違規｜2 檢查跑不起來（路徑錯、設定讀不懂、缺 PDF 或外部工具、檢查本身出錯）。

檢查是 lint/checks/ 下的模組，專案自己的檢查放在 `_quarto.yml` 的 `doc-lint.extra-checks` 指的目錄，介面相同：
`NAME`、`STAGE`（source／pdf）、可選的 `SCOPE`（library 逐庫／project 整個專案一次）、`HINT`、`run(root, args)`。
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import importlib.util
import json
import sys
import traceback
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True  # 不在技能目錄或專案裡留下 __pycache__

from lint.files import Blocked, ConfigError
from lint.library import library_roots
from lint.project import (
    CONFIG_KEY,
    group_by_project,
    has_project,
    label,
    project_config,
    split_vendored,
)
from lint.result import Result
from lint.settings import config

BUILTIN = Path(__file__).resolve().parent / "lint" / "checks"
STAGES = ("source", "pdf")
#: 專案外的這類檔案本來就不歸任何文件庫管（如 repo 根的 README.md），略過；書目與設定檔可能被某個庫引用，不略過
DOCUMENT_SUFFIXES = (".qmd", ".md")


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
    if project is not None and (extra := project_config(project).extra_checks) is not None:
        modules += _extra(extra)
    out: dict[str, ModuleType] = {}
    for m in modules:
        missing = [a for a in ("NAME", "STAGE", "HINT", "run") if not hasattr(m, a)]
        if missing:
            raise ConfigError(f"{m.__file__} 缺 {', '.join(missing)}，不是檢查模組")
        m.SCOPE = getattr(m, "SCOPE", "library")  # 沒寫就是逐庫；在這裡補齊，其餘地方直接讀
        if m.STAGE not in STAGES or m.SCOPE not in ("library", "project"):
            raise ConfigError(f"{m.__file__} 的 STAGE 要是 source／pdf、SCOPE 要是 library／project")
        if m.NAME in out:
            raise ConfigError(f"檢查名稱 {m.NAME} 重複：{out[m.NAME].__file__} 與 {m.__file__}")
        out[m.NAME] = m
    return out


@contextlib.contextmanager
def loaded_checks(project: Path | None) -> Iterator[dict[str, ModuleType]]:
    """一個專案的全部檢查。離開時卸掉它帶進來的模組，下一個專案的同名檢查與輔助模組才不會拿到這一份。"""
    before = list(sys.path)
    try:
        yield registry(project)
    finally:
        added = [p for p in sys.path if p not in before]
        sys.path[:] = before
        for name, module in list(sys.modules.items()):
            file = getattr(module, "__file__", None)
            if file and any(Path(file).is_relative_to(p) for p in added):
                del sys.modules[name]


def _shown(path: Path) -> str:
    """相對目前目錄的寫法；不在底下就給原樣。"""
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return str(path)


def _run_one(check: ModuleType, target: Path, args, known: set[str]) -> Result:
    """在一個庫（或專案）上跑一支檢查。跑不起來的一律收成 blocked，不讓 Python 的結束碼 1 冒充內容違規。"""
    name, where = check.NAME, label(target)
    try:
        if check.SCOPE == "library":
            cfg = config(target)
            if unknown := cfg.skip - known:
                raise ConfigError(f"skip 裡沒有這些檢查：{', '.join(sorted(unknown))}")
            if name in cfg.skip:
                return Result(name, where, skipped=f"本庫在 {CONFIG_KEY}.skip 宣告略過")
        return check.run(target, args)
    except ConfigError as e:
        return Result(name, where, blocked=f"{CONFIG_KEY} 設定有誤：{e}")
    except Blocked as e:
        return Result(name, where, blocked=str(e))
    except Exception as e:  # noqa: BLE001 — 檢查本身的錯：是「跑不起來」，不是內容違規
        at = traceback.extract_tb(e.__traceback__)[-1]
        return Result(name, where, blocked=f"檢查本身出錯（{type(e).__name__}: {e}，於 {Path(at.filename).name}:{at.lineno}）")


def emit(results: list[Result], hints: dict[str, str]) -> int:
    """印出全部結果，回傳行程結束碼。0 通過｜1 內容違規｜2 檢查跑不起來。"""
    worst = 0
    for r in sorted(results, key=lambda r: (r.check, r.library)):
        tag = f"{r.check}[{r.library}]"
        if r.skipped:
            print(f"⊘ {tag}: {r.skipped}")
            continue
        if r.blocked:
            print(f"✗ {tag}: {r.blocked}", file=sys.stderr)
        elif r.findings:
            print(f"✗ {tag}: {len(r.findings)} 處", file=sys.stderr)
            for f in r.findings:
                print(f"    {f.human()}", file=sys.stderr)
        else:
            print(f"✓ {tag}{': ' + r.summary if r.summary else ''}")
        worst = max(worst, r.exit_code())
    # 修法提示只在「內容違規」時印，且只印有違規的檢查：blocked 是檢查跑不起來，對它印修法只會帶錯方向。
    for name in sorted({r.check for r in results if r.findings}):
        print(f"\n[{name}]\n{hints.get(name, '').rstrip()}", file=sys.stderr)
    return worst


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")  # Windows 主控台預設不是 UTF-8，✓✗⊘ 會讓輸出出錯
            except (OSError, ValueError):
                pass
    ap = argparse.ArgumentParser(prog="doclint", description=__doc__.split("\n\n")[0])
    ap.add_argument("paths", nargs="*", metavar="路徑", help="檔案或目錄（預設目前目錄）")
    ap.add_argument("--stage", choices=(*STAGES, "all"), help="source（預設）、pdf 或 all；給了 --only 時預設是那幾支所在的層")
    ap.add_argument("--only", default="", help="只跑這些檢查，逗號分隔")
    ap.add_argument("--json", action="store_true", help="輸出 JSON")
    ap.add_argument("--list", action="store_true", help="列出可用的檢查後結束")
    args = ap.parse_args(argv)
    paths = args.paths or ["."]

    def fail_early(msg: str) -> int:
        if args.json:  # 與一般結果同一個形狀，讀 JSON 的一方不必分兩種
            print(json.dumps([Result("doclint", ".", blocked=msg).as_dict()], ensure_ascii=False, indent=2))
        else:
            print(f"✗ doclint: {msg}", file=sys.stderr)
        return 2

    try:
        paths, ignored = split_vendored(paths)
        if ignored:
            print(f"⊘ doclint: 略過 {len(ignored)} 個路徑：屬於收在隱藏或非內容目錄裡的另一個 Quarto 專案", file=sys.stderr)
        if not paths:
            print("[]" if args.json else "⊘ doclint: 沒有要檢查的路徑")
            return 0
        groups, outside = group_by_project(paths)
        # 整個地方都沒有 Quarto 專案時，專案外的文件是路徑打錯或缺 _quarto.yml，不能略過
        skipped = [p for p in outside if p.is_file() and p.suffix.lower() in DOCUMENT_SUFFIXES]
        if skipped and not groups and not has_project(Path.cwd()):
            skipped = []
    except (Blocked, ConfigError) as e:
        return fail_early(str(e))
    if skipped:
        names = ", ".join(map(str, skipped[:3])) + ("…" if len(skipped) > 3 else "")
        print(f"⊘ doclint: 略過 {len(skipped)} 份不屬於任何 Quarto 專案的文件：{names}", file=sys.stderr)
    results = [Result("doclint", str(p), blocked=f"找不到 _quarto.yml（Quarto 專案根）：{p}")
               for p in outside if p not in skipped]

    only = {x.strip() for x in args.only.split(",") if x.strip()}
    stage = args.stage or ("all" if only else "source")
    known: dict[str, ModuleType] = {}
    hints: dict[str, str] = {}
    unloadable = library_checks = found_library = False
    for project, group in groups.items():
        try:
            with loaded_checks(project) as checks:
                known.update(checks)
                if args.list:
                    continue
                if mismatched := sorted(n for n in only & set(checks) if stage != "all" and checks[n].STAGE != stage):
                    return fail_early(f"--only 的 {', '.join(mismatched)} 不在 --stage {stage}（--list 看各檢查的層）")
                chosen = [m for n, m in checks.items() if (not only or n in only) and (stage == "all" or m.STAGE == stage)]
                libraries = library_roots(group)
                found = [_run_one(m, t, args, set(checks))
                         for m in chosen for t in ([project] if m.SCOPE == "project" else libraries)]
        except (Blocked, ConfigError) as e:  # 這個專案查不了，別的專案照查
            unloadable = True
            results.append(Result("doclint", _shown(project), blocked=str(e)))
            continue
        hints.update({m.NAME: m.HINT for m in chosen})
        library_checks |= any(m.SCOPE == "library" for m in chosen)
        found_library |= bool(libraries)
        if len(groups) > 1:  # 各專案常有同名的庫（docs），庫名前面加上專案
            for r in found:
                r.library = (Path(_shown(project)) / r.library).as_posix()
        results += found

    if not groups:
        known = registry(None)
    if args.list and not results:
        for name, m in known.items():
            doc = (m.__doc__ or "").strip().splitlines()[0] if m.__doc__ else ""
            print(f"{name:20} {m.STAGE:6} {m.SCOPE:7} {doc}")
        return 0
    if not unloadable and (unknown := only - set(known)):
        return fail_early(f"沒有這些檢查：{', '.join(sorted(unknown))}（--list 看可用的）")
    if args.json:
        print(json.dumps([r.as_dict() for r in results], ensure_ascii=False, indent=2))
        return max((r.exit_code() for r in results), default=0)
    if not groups and not results:
        print("⊘ doclint: 沒有要檢查的路徑")
        return 0
    if library_checks and not found_library:
        print(f"⊘ doclint: 給的路徑不屬於任何文件庫（沒有宣告 {CONFIG_KEY} 的 _metadata.yml）")
    return emit(results, hints)


if __name__ == "__main__":
    sys.exit(main())
