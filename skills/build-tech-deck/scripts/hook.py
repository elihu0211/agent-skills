#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：簡報規格一改就建置到暫存檔，跑規格驗證、版面溢出、零折行與白話命名檢查。

- PostToolUse（預設）：檢查被編輯的簡報規格。
- Stop（`--stop`）：依 git 列出工作樹裡改過的規格、品牌（`_brand.*`）、設定（`_quarto.*`／`_metadata.*`）
  逐份檢查；依賴指紋（見 `_dependency_stamp`）和上次通過時相同就不重跑。
- plain（`--adapter plain --files 規格…`）：pre-commit 與命令列用，一次收多份規格，逐份檢查後一起回報。

規格看內容判定：最上層有 `slides:` 的 YAML。本技能目錄裡的範例與測試規格、點開頭的目錄
（如 `.agents/skills/`）與 `node_modules`、`_output` 裡的 YAML 不是專案的簡報，不檢查。
建置優先在規格所屬、有依賴 `deckstyle` 的專案環境跑（`uv run --frozen`：照專案的 uv.lock、不改寫它，
沒有 uv.lock 回報環境問題；規格宣告的 `facts` 供值函式是專案自己的程式，會被執行），
找不到時以 `--isolated` 使用本技能附的引擎（不在技能目錄留下環境或鎖定檔）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hook_runtime as hr

SPEC = re.compile(r"(?m)^slides\s*:")
FACTS = re.compile(r"(?m)^facts\s*:")
IMAGE = re.compile(r"""\bimage\s*:\s*["']?([^"',}\n]+)""")  # 規格引用的圖片（區塊或流式寫法）
SKILL_DIR = Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "assets" / "deck-template"
SKIP_DIRS = {"node_modules", "_output"}
LIMIT = 40
CACHE_MAX = 200
BRAND_NAMES = ("_brand.yml", "_brand.yaml")
LAYER_NAMES = ("_quarto.yml", "_quarto.yaml", "_metadata.yml", "_metadata.yaml")


def is_deck(path: Path) -> bool:
    if path.suffix.lower() not in (".yml", ".yaml") or not path.is_file():
        return False
    try:
        return bool(SPEC.search(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError):
        return False


def is_project_spec(path: Path, root: Path) -> bool:
    """專案自己的簡報規格。技能更新會改到本技能目錄裡的範例規格，它不屬於專案、也沒有鎖定檔可照著建置。"""
    try:
        resolved = path.resolve()
        if resolved.is_relative_to(SKILL_DIR):
            return False
        parts = resolved.relative_to(root.resolve()).parts if resolved.is_relative_to(root.resolve()) else ()
    except OSError:
        return False
    if any(part.startswith(".") or part in SKIP_DIRS for part in parts):
        return False
    return is_deck(path)


def _pyproject(path: Path) -> dict:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _table(data: dict, *keys: str) -> dict:
    for key in keys:
        data = data.get(key) if isinstance(data.get(key), dict) else {}
    return data


def _depends_on_deckstyle(pyproject: Path) -> bool:
    data = _pyproject(pyproject)
    proj = _table(data, "project")
    if proj.get("name") == "deckstyle":
        return True
    deps = proj.get("dependencies") if isinstance(proj.get("dependencies"), list) else []
    if any(isinstance(d, str) and re.match(r"^\s*deckstyle\b", d) for d in deps):
        return True
    return "deckstyle" in _table(data, "tool", "uv", "sources")


def project_of(spec: Path, root: Path) -> tuple[Path, bool]:
    """回傳 (專案目錄, 是否使用內建引擎)。"""
    for d in [spec.parent, *spec.parent.parents]:
        py = d / "pyproject.toml"
        if py.is_file() and _depends_on_deckstyle(py):
            return d, False
        if d == root:
            break
    return ENGINE, True


def _engine_dir(proj: Path) -> Path:
    """專案實際用的 deckstyle 套件目錄：以 path 依賴引用的照它的路徑，否則（從套件索引安裝）退回本技能附的引擎。"""
    if (proj / "deckstyle").is_dir():
        return proj / "deckstyle"
    source = _table(_pyproject(proj / "pyproject.toml"), "tool", "uv", "sources").get("deckstyle")
    if isinstance(source, dict) and isinstance(source.get("path"), str):
        pkg = (proj / source["path"]).resolve() / "deckstyle"
        if pkg.is_dir():
            return pkg
    return ENGINE / "deckstyle"


def _dependency_stamp(spec: Path, proj: Path, root: Path) -> str | None:
    """規格的依賴指紋：規格文字、引擎程式碼與 design.yml、專案的 pyproject.toml 與 uv.lock、往上到專案根的
    品牌與分層設定，以及規格以 `image:` 引用的圖片。

    宣告 `facts` 的規格回傳 None、不快取：供值函式讀哪些模組與資料，hook 看不到，指紋涵蓋不了。
    """
    try:
        text = spec.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if FACTS.search(text):
        return None
    h = hashlib.sha256(text.encode())

    def stamp(path: Path) -> None:
        try:
            h.update(f"{path}:{path.stat().st_mtime_ns};".encode())
        except OSError:
            h.update(f"{path}:missing;".encode())

    pkg = _engine_dir(proj)
    for p in sorted(pkg.rglob("*.py")):
        stamp(p)
    for p in (pkg / "design.yml", proj / "pyproject.toml", proj / "uv.lock"):
        stamp(p)
    for d in [spec.parent, *spec.parent.parents]:
        for name in (*BRAND_NAMES, *LAYER_NAMES):
            for cand in (d / name, d / "_brand" / name):
                if cand.is_file():
                    stamp(cand)
        if d == root:
            break
    for ref in sorted(set(IMAGE.findall(text))):
        stamp((spec.parent / ref.strip()).resolve())
    return h.hexdigest()


def check(spec: Path, root: Path, timeout: float) -> tuple[str, str]:
    """建置並驗證一份規格。回傳 (狀態, 訊息)：ok／fail／env。"""
    proj, is_builtin = project_of(spec, root)
    if not is_builtin and not (proj / "uv.lock").is_file():
        # --frozen 沒有鎖定檔時 uv 以結束碼 1 報錯，會被誤當成規格沒過
        return "env", f"{proj} 沒有 uv.lock，簡報 hook 沒有檢查 {spec.name}：在該目錄執行 uv lock 後再試"
    with tempfile.TemporaryDirectory(prefix="deck-hook-") as tmp:
        out = Path(tmp) / "hook.pptx"
        # 內建引擎：--isolated 不在技能目錄建環境；專案環境：--frozen 照鎖定檔跑，不改寫專案的 uv.lock
        cmd = ["uv", "run", "--quiet", "--isolated" if is_builtin else "--frozen"]
        cmd += [
            "--project",
            str(proj),
            "deckstyle",
            "build",
            str(spec),
            "-o",
            str(out),
            "--json",
        ]
        try:
            r = subprocess.run(
                cmd,
                check=False,
                cwd=proj,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=max(1.0, timeout),
            )
        except FileNotFoundError:
            return "env", "找不到 uv，簡報 hook 沒有檢查"
        except subprocess.TimeoutExpired:
            return "env", f"簡報建置超過 {timeout:.0f} 秒，hook 沒有檢查完：{spec.name}"

    if r.returncode == 0:
        try:
            payload = json.loads(r.stdout.strip() or "{}")
            pages = payload.get("pages")
            if isinstance(pages, int):
                return "ok", f"{pages} 頁"
        except ValueError:
            pass
        return "ok", "通過"

    if r.returncode == 1:
        try:
            payload = json.loads(r.stdout.strip() or "{}")
        except ValueError:
            payload = None
        if isinstance(payload, dict) and not payload.get("ok", True):
            # 違規清單由引擎自己格式化（`Result.issues()`）：檢查項目增減不必改這裡，也不會漏報
            lines = [x for x in payload.get("issues", []) if isinstance(x, str)]
            if lines:
                more = f"\n…另有 {len(lines) - LIMIT} 行" if len(lines) > LIMIT else ""
                return "fail", "\n".join(lines[:LIMIT]) + more

        text = "\n".join(line for line in (r.stderr + "\n" + r.stdout).splitlines() if line.strip())
        lines = text.splitlines()
        more = f"\n…另有 {len(lines) - LIMIT} 行" if len(lines) > LIMIT else ""
        return "fail", "\n".join(lines[:LIMIT]) + more

    # exit 2 或其他非 1 錯誤屬於執行環境／指令失敗，不可當成簡報內容錯誤無限重試
    err_text = (r.stderr or r.stdout).strip() or f"deckstyle 結束碼 {r.returncode}"
    return "env", err_text


def _cache(root: Path) -> Path:
    key = hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / "deck-hook" / f"{key}.json"


def _load_cache(cache_file: Path) -> list[str]:
    try:
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        return [x for x in data if isinstance(x, str)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save_cache(cache_file: Path, entries: list[str]) -> None:
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    trimmed = list(dict.fromkeys(entries))[-CACHE_MAX:]
    fd, tmp_name = tempfile.mkstemp(prefix=".cache-", dir=str(cache_file.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(trimmed, fh)
        os.replace(tmp_name, cache_file)
    except OSError:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass


def _find_specs_under(root: Path) -> list[Path]:
    out: list[Path] = []
    for ext in ("*.yml", "*.yaml"):
        out += [p for p in sorted(root.rglob(ext)) if is_project_spec(p, root)]
    return out


def post_tool_use(ctx: hr.HookContext, timeout: float) -> int:
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)
    specs = [p for p in ctx.files if is_project_spec(p, ctx.project_root)]
    if not specs:
        return hr.emit_pass(ctx)

    cache_file = _cache(ctx.project_root)
    entries = _load_cache(cache_file)
    built, failures, warnings = [], [], []
    deadline = time.monotonic() + timeout
    for spec in specs:  # 逐份檢查、一起回報：pre-commit 一次給多份規格
        status, msg = check(spec, ctx.project_root, max(deadline - time.monotonic(), 1.0))
        if status == "env":
            warnings.append(msg)
        elif status == "fail":
            failures.append(f"簡報規格 {spec} 建置或版面檢查沒過：\n{msg}")
        else:
            proj, _ = project_of(spec, ctx.project_root)
            if digest := _dependency_stamp(spec, proj, ctx.project_root):
                entries.append(digest)
            built.append(f"{spec.name}（{msg}）")
    _save_cache(cache_file, entries)
    if failures:
        return hr.emit_fail(ctx, "\n\n".join(failures))
    if warnings:
        return hr.emit_env(ctx, "；".join(warnings))
    return hr.emit_pass(
        ctx,
        f"簡報規格 {'、'.join(built)} 已建置，規格驗證、版面溢出、零折行與白話命名檢查都通過。",
    )


def stop(ctx: hr.HookContext, timeout: float) -> int:
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)
    changed = hr.git_changed_files(ctx.project_root, include_deleted=True)
    if changed is None:
        return hr.emit_env(ctx, "簡報 hook 無法執行 git status，略過收尾檢查")

    brand_or_layer_changed = any(p.name in (*BRAND_NAMES, *LAYER_NAMES) for p in changed)
    specs = (
        _find_specs_under(ctx.project_root)
        if brand_or_layer_changed
        else [p for p in changed if is_project_spec(p, ctx.project_root)]
    )
    if not specs:
        return hr.emit_pass(ctx)

    cache_file = _cache(ctx.project_root)
    passed_list = _load_cache(cache_file)
    passed_set = set(passed_list)
    failures, warnings = [], []
    deadline = time.monotonic() + timeout
    for spec in specs:
        remaining = deadline - time.monotonic()
        if remaining <= 2.0:
            warnings.append(f"簡報收尾檢查接近逾時上限（{timeout:.0f}s），其餘規格略過")
            break
        proj, _ = project_of(spec, ctx.project_root)
        digest = _dependency_stamp(spec, proj, ctx.project_root)
        if digest is not None and digest in passed_set:
            continue
        status, msg = check(spec, ctx.project_root, remaining)
        if status == "ok":
            if digest is not None:
                passed_list.append(digest)
                passed_set.add(digest)
        elif status == "env":
            warnings.append(msg)
        else:
            rel = spec.relative_to(ctx.project_root) if spec.is_relative_to(ctx.project_root) else spec
            failures.append(f"■ {rel}\n{msg}")

    _save_cache(cache_file, passed_list)
    if failures:
        return hr.emit_fail(ctx, "改過的簡報規格建置或版面檢查沒過，修好再結束：\n" + "\n\n".join(failures))
    if warnings:
        return hr.emit_env(ctx, "；".join(warnings))
    return hr.emit_pass(ctx)


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    ap = argparse.ArgumentParser(description="跨宿主簡報 Hook（PostToolUse / Stop）")
    ap.add_argument("--stop", action="store_true", help="Stop 事件：檢查工作樹裡改過、還沒提交的規格")
    ap.add_argument("--timeout", type=float, default=240, help="總檢查上限秒數（應小於宿主 hook timeout）")
    hr.add_host_args(ap)
    args = ap.parse_args(argv)

    event = "stop" if args.stop else "post_tool"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    return stop(ctx, args.timeout) if args.stop else post_tool_use(ctx, args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
