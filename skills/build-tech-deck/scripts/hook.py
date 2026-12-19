#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""跨宿主 Hook：簡報規格一改就建置到暫存檔，跑規格驗證、版面溢出、零折行與白話命名檢查。

支援 Claude Code、Grok Build（原 Cursor）、Gemini CLI、Antigravity CLI 與純 CLI（`--adapter auto|claude|cursor|gemini|antigravity|plain`）：
- PostToolUse（預設）：檢查被編輯的簡報規格。
- Stop（`--stop`）：依 git 列出工作樹裡改過的規格、品牌（`_brand.*`）、設定（`_quarto.*`／`_metadata.*`）
  逐份檢查；依賴指紋（見 `_dependency_stamp`）和上次通過時相同就不重跑。
- plain（`--adapter plain --files 規格…`）：pre-commit 與命令列用，一次收多份規格，逐份檢查後一起回報。
- `--install`：把上述接線寫進專案，已有的同一條不重複。指令非互動；
  執行前由呼叫它的人先向使用者說明寫入的檔案與 `facts` 會被執行，取得同意（見 SKILL.md）。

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


_HOOK_ID = "build-tech-deck/scripts/hook.py"


class InstallError(Exception):
    """專案根判斷不了，或某個設定檔不能安全合併。"""


def _is_ours(command: object, adapter: str, stop: bool) -> bool:
    if not isinstance(command, str) or _HOOK_ID not in command:
        return False
    if f"--adapter {adapter}" not in command and f"--adapter={adapter}" not in command:
        return False
    return ("--stop" in command.split()) is stop


def _place(root: Path) -> str:
    """專案裡有這份技能就寫專案路徑；這次執行的是家目錄那份、專案裡沒有，才寫 $HOME。"""
    project = root / ".agents" / "skills" / "build-tech-deck" / "scripts" / "hook.py"
    home = Path.home() / ".agents" / "skills" / "build-tech-deck" / "scripts" / "hook.py"
    try:
        if project.is_file():
            return "project"
        if home.is_file() and Path(__file__).resolve() == home.resolve():
            return "home"
    except OSError:
        pass
    return "project"


def _script(root: Path, var: str | None) -> str:
    if _place(root) == "home":
        return '"$HOME"/.agents/skills/build-tech-deck/scripts/hook.py'
    if var is None:
        return ".agents/skills/build-tech-deck/scripts/hook.py"
    return f'"${var}"/.agents/skills/build-tech-deck/scripts/hook.py'


def _command(root: Path, var: str | None, adapter: str, stop: bool) -> str:
    flags = f"--adapter {adapter}"
    if stop:
        flags += " --stop"
    if adapter == "plain":
        flags += " --files"
    return f"uv run --quiet {_script(root, var)} {flags}"


# pre-commit（language: system）拆開 entry 後直接執行、不經過 shell，`$HOME` 不會展開；改由 Python 展開家目錄，
# 設定檔進版控也不帶任何人的絕對路徑
_HOME_ENTRY = (
    'uv run --quiet --no-project --python ">=3.11" python -c '
    '"import os, runpy; runpy.run_path(os.path.expanduser('
    "'~/.agents/skills/build-tech-deck/scripts/hook.py'"
    '), run_name=\'__main__\')" --adapter plain --files'
)
# 舊版寫出的家目錄 entry（跑不起來），重跑 --install 時換掉
_STALE_ENTRY = 'uv run --quiet "$HOME"/.agents/skills/build-tech-deck/scripts/hook.py --adapter plain --files'


def _yaml_scalar(value: str) -> str:
    plain = value == value.strip() and value and not any(c in value for c in ":#\"'{}[]&*!|>%@`")
    if plain:
        return value
    return "'" + value.replace("'", "''") + "'"


def _hooks_object(data: dict) -> dict | str:
    hooks = data.get("hooks")
    if hooks is None:
        data["hooks"] = {}
        return data["hooks"]
    if not isinstance(hooks, dict):
        return "hooks 不是物件"
    return hooks


# Claude Code 的 `if` 依工具名比對：舊版只寫 `Edit(...)`，用 Write 新建規格時不會觸發
_STALE_IF = "Edit(**/*.yml)"


def _fix_stale(nested: list, wanted: list[dict]) -> None:
    fixed = []
    for old in nested:
        if not (isinstance(old, dict) and old.get("if") == _STALE_IF):
            fixed.append(old)
            continue
        base = {key: value for key, value in old.items() if key != "if"}
        fixed.extend({**base, **({"if": new["if"]} if "if" in new else {})} for new in wanted)
    nested[:] = fixed


def _add_grouped(
    data: dict, event: str, matcher: str | None, wanted: list[dict], adapter: str, stop: bool
) -> str | None:
    hooks = _hooks_object(data)
    if isinstance(hooks, str):
        return hooks
    groups = hooks.get(event)
    if groups is None:
        hooks[event] = []
        groups = hooks[event]
    if not isinstance(groups, list):
        return f"hooks.{event} 不是陣列"
    for item in groups:
        if not isinstance(item, dict):
            continue
        nested = item.get("hooks")
        if isinstance(nested, list) and any(
            isinstance(h, dict) and _is_ours(h.get("command"), adapter, stop) for h in nested
        ):
            _fix_stale(nested, wanted)
            return None
        if _is_ours(item.get("command"), adapter, stop):
            return None
    target = None
    for item in groups:
        if (
            isinstance(item, dict)
            and isinstance(item.get("hooks"), list)
            and (matcher is None or item.get("matcher") == matcher)
        ):
            target = item
            break
    if target is None:
        target = {"matcher": matcher, "hooks": []} if matcher is not None else {"hooks": []}
        groups.append(target)
    target["hooks"].extend(wanted)
    return None


def _host_catalog() -> dict:
    """技能目錄裡的這份與倉庫根目錄 host-hooks.json 相同。改路徑只改根目錄那份，再複製過來。"""
    path = Path(__file__).resolve().parent / "host-hooks.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("hosts"), list):
        raise InstallError(f"{path} 缺少 hosts")
    return data


def _skill_hooks() -> dict:
    path = Path(__file__).resolve().parents[1] / "host-hook.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data.get("skill") or not isinstance(data.get("hooks"), list):
        raise InstallError(f"{path} 須有 skill 與 hooks")
    return data


def _install_host(data: dict, root: Path, host: dict, spec: dict) -> str | None:
    adapter = host["adapter"]
    for hook in spec["hooks"]:
        event = host["events"][hook["event"]]
        matcher = hook.get("matchers", {}).get(host["id"], hook.get("matcher"))
        stop = hook["event"] == "stop"
        handler: dict = {"type": "command", "command": _command(root, host["project_dir"], adapter, stop)}
        timeout = hook.get("timeout", {}).get(host["id"])
        if timeout is not None:
            handler["timeout"] = timeout
        # `if` 一次只能寫一條規則，多條就多個 handler
        rules = hook.get("if", {}).get(host["id"])
        wanted = [{**handler, "if": rule} for rule in ([rules] if isinstance(rules, str) else rules)] if rules else [handler]
        err = _add_grouped(data, event, matcher, wanted, adapter, stop)
        if err:
            return err
    return None


def _dispatched(root: Path, host: dict) -> bool:
    """這個宿主已由 dispatch-skill-hooks 分派：再接一次本技能會跑兩遍。"""
    path = root / host["file"].replace("{skill}", "dispatch-skill-hooks")
    return path.is_file() and "skills/dispatch-skill-hooks/scripts/hook.py" in path.read_text(encoding="utf-8")


def _precommit(root: Path) -> tuple[str | None, str | None]:
    """回傳 (新內容, 錯誤)。新內容為 None 表示這份檔不用改。"""
    path = root / ".pre-commit-config.yaml"
    entry = _yaml_scalar(_HOME_ENTRY if _place(root) == "home" else _command(root, None, "plain", False))
    block = (
        "  - repo: local\n"
        "    hooks:\n"
        "      - id: deckstyle\n"
        "        name: 簡報規格建置與版面檢查\n"
        f"        entry: {entry}\n"
        "        language: system\n"
        "        types: [yaml]\n"
    )
    if not path.exists():
        return "repos:\n" + block, None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        return None, f".pre-commit-config.yaml 讀不了：{e}"
    if _HOOK_ID in text:
        stale = _yaml_scalar(_STALE_ENTRY)
        return (text.replace(stale, _yaml_scalar(_HOME_ENTRY)) if stale in text else None), None
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        code = line.split("#", 1)[0].strip()
        if code == "repos:":
            lines.insert(index + 1, block)
            return "".join(lines), None
        if code == "repos: []":
            newline = "\n" if line.endswith("\n") else ""
            indent = line[: len(line) - len(line.lstrip())]
            lines[index] = f"{indent}repos:{newline}"
            lines.insert(index + 1, block)
            return "".join(lines), None
        if code.startswith("repos:"):
            return None, ".pre-commit-config.yaml 的 repos 不是區塊清單，沒有改它"
    suffix = "" if text.endswith("\n") or text == "" else "\n"
    return text + suffix + "repos:\n" + block, None


def _load_json(path: Path) -> tuple[dict | None, str | None]:
    if not path.exists():
        return {}, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        return None, f"讀不了：{e}"
    if not isinstance(data, dict):
        return None, "最上層須為物件"
    return data, None


def _queue_json(root: Path, rel: str, mutate, changes: list, errors: list) -> None:
    path = root / rel
    data, err = _load_json(path)
    if err or data is None:
        errors.append(f"{rel}：{err}")
        return
    err = mutate(data, root)
    if err:
        errors.append(f"{rel}：{err}")
        return
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if path.is_file():
        old = path.read_text(encoding="utf-8")
        try:
            if json.loads(old) == data:
                return
        except json.JSONDecodeError:
            pass
        if old == text:
            return
    changes.append((path, text))


def _root(explicit: str | None) -> Path:
    if explicit:
        root = Path(explicit).expanduser().resolve()
        if not root.is_dir():
            raise InstallError(f"找不到專案根：{explicit}")
        return root
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError, OSError):
        raise InstallError("不在 git 工作樹裡。到專案根執行，或加 --root。") from None
    out = result.stdout.strip()
    if not out:
        raise InstallError("不在 git 工作樹裡。到專案根執行，或加 --root。")
    return Path(out)


def install(root: Path) -> int:
    """寫入四份接線。任一份讀不了就全部不寫。只印有改動的路徑。

    宿主檔案、adapter 與事件名來自 scripts/host-hooks.json（與倉庫根目錄那份相同）。
    這支技能要掛的事件在 host-hook.json。
    """
    changes: list[tuple[Path, str]] = []
    errors: list[str] = []
    try:
        catalog, spec = _host_catalog(), _skill_hooks()
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, InstallError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    for host in catalog["hosts"]:
        if _dispatched(root, host):
            continue
        rel = host["file"].replace("{skill}", spec["skill"])

        def mutate(data: dict, project: Path, host: dict = host, spec: dict = spec) -> str | None:
            return _install_host(data, project, host, spec)

        _queue_json(root, rel, mutate, changes, errors)
    precommit, err = _precommit(root)
    if err:
        errors.append(err)
    elif precommit is not None:
        changes.append((root / ".pre-commit-config.yaml", precommit))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 2
    for path, text in changes:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(path.relative_to(root).as_posix())
    return 0


def main(argv: list[str] | None = None) -> int:
    hr.utf8_stdio()
    ap = argparse.ArgumentParser(description="跨宿主簡報 Hook（PostToolUse / Stop）")
    ap.add_argument("--stop", action="store_true", help="Stop 事件：檢查工作樹裡改過、還沒提交的規格")
    ap.add_argument("--timeout", type=float, default=240, help="總檢查上限秒數（應小於宿主 hook timeout）")
    ap.add_argument("--install", action="store_true", help="把 Git、Claude Code、Grok Build、Gemini 的 hook 寫進專案，已有的不重複（先取得使用者同意）")
    ap.add_argument("--root", help="專案根。省略時用 git 工作樹根")
    hr.add_host_args(ap)
    args = ap.parse_args(argv)
    if args.install:
        try:
            return install(_root(args.root))
        except InstallError as e:
            print(e, file=sys.stderr)
            return 2

    event = "stop" if args.stop else "post_tool"
    ctx = hr.read_context(adapter=args.adapter, event=event, cli_files=args.files)
    return stop(ctx, args.timeout) if args.stop else post_tool_use(ctx, args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
