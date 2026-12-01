#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：簡報規格一改就建置到暫存檔，跑規格驗證、版面溢出、零折行與白話命名檢查。

支援 Claude Code、Cursor、Gemini CLI 與純 CLI（`--adapter auto|claude|cursor|gemini|plain`）：
- PostToolUse（預設）：檢查被編輯的簡報規格。
- Stop（`--stop`）：依 git 列出工作樹裡改過的規格、品牌（`_brand.*`）、設定（`_quarto.*`／`_metadata.*`）
  逐份檢查；同一份完整依賴指紋通過過就不重跑。

規格看內容判定：最上層有 `slides:` 的 YAML。建置優先在規格所屬、有依賴 `deckstyle` 的專案環境跑，
找不到時以 `--isolated` 使用本技能附的引擎（絕不污染技能目錄）。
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
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hook_runtime as hr

SPEC = re.compile(r"(?m)^slides\s*:")
ENGINE = Path(__file__).resolve().parent.parent / "assets" / "deck-template"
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


def _depends_on_deckstyle(pyproject: Path) -> bool:
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False
    proj = data.get("project") if isinstance(data.get("project"), dict) else {}
    if proj.get("name") == "deckstyle":
        return True
    deps = proj.get("dependencies") if isinstance(proj.get("dependencies"), list) else []
    if any(isinstance(d, str) and re.match(r"^\s*deckstyle\b", d) for d in deps):
        return True
    tool = data.get("tool") if isinstance(data.get("tool"), dict) else {}
    uv_cfg = tool.get("uv") if isinstance(tool.get("uv"), dict) else {}
    sources = uv_cfg.get("sources") if isinstance(uv_cfg.get("sources"), dict) else {}
    return "deckstyle" in sources


def project_of(spec: Path, root: Path) -> tuple[Path, bool]:
    """回傳 (專案目錄, 是否使用內建引擎)。"""
    for d in [spec.parent, *spec.parent.parents]:
        py = d / "pyproject.toml"
        if py.is_file() and _depends_on_deckstyle(py):
            return d, False
        if d == root:
            break
    return ENGINE, True


def _dependency_stamp(spec: Path, proj: Path, root: Path) -> str:
    """涵蓋規格、引擎程式碼、design.yml、品牌、分層設定與圖片的時間戳指紋。"""
    h = hashlib.sha256()
    try:
        h.update(spec.read_bytes())
    except OSError:
        h.update(b"missing")
    # 專案或內建 deckstyle 模組 + design.yml
    pkg_dir = proj / "deckstyle" if (proj / "deckstyle").is_dir() else ENGINE / "deckstyle"
    for p in sorted(pkg_dir.rglob("*.py")):
        try:
            h.update(f"{p.name}:{p.stat().st_mtime_ns};".encode())
        except OSError:
            pass
    design_yml = pkg_dir / "design.yml"
    if design_yml.is_file():
        h.update(f"design:{design_yml.stat().st_mtime_ns};".encode())
    # 往上到 root 的品牌與分層設定
    for d in [spec.parent, *spec.parent.parents]:
        for name in (*BRAND_NAMES, *LAYER_NAMES):
            for cand in (d / name, d / "_brand" / name):
                if cand.is_file():
                    h.update(f"{cand}:{cand.stat().st_mtime_ns};".encode())
        if d == root:
            break
    # 簡報目錄底下的圖片與 facts 模組
    for ext in ("png", "jpg", "jpeg", "gif", "py"):
        for p in sorted(spec.parent.rglob(f"*.{ext}")):
            if "_output" not in p.parts:
                try:
                    h.update(f"{p.name}:{p.stat().st_mtime_ns};".encode())
                except OSError:
                    pass
    return h.hexdigest()


def check(spec: Path, root: Path, timeout: float) -> tuple[str, str]:
    """建置並驗證一份規格。回傳 (狀態, 訊息)：ok／fail／env。"""
    proj, is_builtin = project_of(spec, root)
    with tempfile.TemporaryDirectory(prefix="deck-hook-") as tmp:
        out = Path(tmp) / "hook.pptx"
        cmd = ["uv", "run", "--quiet"]
        if is_builtin:
            cmd.append("--isolated")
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
            lines: list[str] = []
            for w in payload.get("wrap", []):
                lines.append(
                    f"第 {w['slide']} 頁 {w['where']}：{w['type']}（估 {w['width_pt']}pt > {w['limit_pt']}pt）「{w['text']}」"
                )
            for n in payload.get("names", []):
                lines.append(f"第 {n['slide']} 頁 {n['where']}：{n['type']}「{n['text']}」，改成白話的功能名稱")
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
        for p in sorted(root.rglob(ext)):
            if any(part.startswith(".") or part in {"node_modules", "_output"} for part in p.relative_to(root).parts):
                continue
            if is_deck(p):
                out.append(p)
    return out


def post_tool_use(ctx: hr.HookContext, timeout: float) -> int:
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)
    if ctx.file_path is None:
        return hr.emit_pass(ctx)
    spec = ctx.file_path
    if not is_deck(spec):
        return hr.emit_pass(ctx)

    status, msg = check(spec, ctx.project_root, timeout)
    if status == "env":
        return hr.emit_env(ctx, msg)
    if status == "fail":
        return hr.emit_fail(ctx, f"簡報規格 {spec} 建置或版面檢查沒過：\n{msg}")

    proj, _ = project_of(spec, ctx.project_root)
    cache_file = _cache(ctx.project_root)
    entries = _load_cache(cache_file)
    entries.append(_dependency_stamp(spec, proj, ctx.project_root))
    _save_cache(cache_file, entries)
    return hr.emit_pass(
        ctx,
        f"簡報規格 {spec.name} 已建置（{msg}），規格驗證、版面溢出、零折行與白話命名檢查都通過。",
    )


def stop(ctx: hr.HookContext, timeout: float) -> int:
    if ctx.stdin_error:
        return hr.emit_env(ctx, ctx.stdin_error)
    if ctx.stop_hook_active:
        # 避免宿主已重入 Stop loop 時反覆阻斷
        pass
    changed = hr.git_changed_files(ctx.project_root, include_deleted=True)
    if changed is None:
        return hr.emit_env(ctx, "簡報 hook 無法執行 git status，略過收尾檢查")

    brand_or_layer_changed = any(p.name in (*BRAND_NAMES, *LAYER_NAMES) for p in changed)
    specs = _find_specs_under(ctx.project_root) if brand_or_layer_changed else [p for p in changed if is_deck(p)]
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
        if digest in passed_set:
            continue
        status, msg = check(spec, ctx.project_root, remaining)
        if status == "ok":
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
    ap.add_argument("--adapter", choices=hr.ADAPTERS, default="auto", help="宿主協議（預設 auto）")
    ap.add_argument("--timeout", type=float, default=240, help="總檢查上限秒數（應小於宿主 hook timeout）")
    ap.add_argument("--files", nargs="*", help="純 CLI 模式：直接指定要檢查的檔案")
    args = ap.parse_args(argv)

    event = "stop" if args.stop else "post_tool"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    return stop(ctx, args.timeout) if args.stop else post_tool_use(ctx, args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
