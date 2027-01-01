# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""依 Agent Skills 規格、Claude 平台限制與本 repo 的規則驗證每個技能。

官方參考驗證器（agentskills/skills-ref）標示為僅供示範，也沒有發布到 PyPI，所以 CI 跑這支。
執行：`uv run scripts/validate.py`。有錯誤時結束碼 1；警告不讓執行失敗。
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import _eval_setup as eval_setup
import sync
from _repo import (
    DISPATCHER,
    EVALS,
    LIB,
    MARKETPLACE_NAME,
    MIN_PYTHON,
    NEGATIVES,
    OWNER,
    REPO_NAME,
    REPO_SLUG,
    ROOT,
    SKILLS,
    eval_files,
    frontmatter,
    skill_dirs,
    utf8_stdio,
)

# Agent Skills 規格 https://agentskills.io/specification（2026-12-02 核對）
NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")  # 小寫英數，連字號不在頭尾、不連續
NAME_MAX = 64
DESCRIPTION_MAX = 1024
COMPATIBILITY_MAX = 500
BODY_LINES_MAX = 500
SPEC_FIELDS = ("name", "description", "license", "compatibility", "metadata", "allowed-tools")

# Claude 平台：上傳 claude.ai 或走 Skills API 時，規格以外的欄位直接報錯
# （https://code.claude.com/docs/en/skills，2026-12-02 核對）；名稱不可含保留字、名稱與描述不可含 XML 標籤
# （https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview，2026-12-02 核對）
RESERVED = ("anthropic", "claude")
XML = re.compile(r"<[^>]+>")

# 本 repo 的規則（AGENTS.md）
FIELD_ORDER = SPEC_FIELDS
PERSON = re.compile(r"\b(I can|I will|you can|You can)\b|[我你您]")
README_SUMMARY_MAX = 80
REFERENCE_TOC_LINES = 100
EVALS_MIN = 3
CASE_KEYS = {"id", "query", "expected_behavior", "setup", "trigger"}
# 英文版 Windows 的管線是 cp1252；用它跑冒煙測試，Linux 上也抓得到漏切 UTF-8 的入口
LEGACY_STDIO = {"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
TEXT_SUFFIXES = {".md", ".py", ".sh", ".yml", ".yaml", ".json", ".toml", ".lua", ".tex"}
README = ROOT / "README.md"
# 給人複製的指令：寫著 repo 名稱，但名稱以 scripts/_repo.py 的宣告為準
COPY_SOURCES = (README, ROOT / ".github" / "workflows" / "skills-update.yml")
REPO_MENTION = re.compile(rf"([\w.-]+)/{re.escape(REPO_NAME)}\b")
MARKETPLACE_MENTION = re.compile(r"@([\w.-]+-skills)\b")
CATALOG_ROW = re.compile(r"^\| \[`([^`]+)`\]\(([^)]+)\) \| (.*) \|$", re.MULTILINE)
LINK = re.compile(r"\]\((?!https?://|mailto:|#)([^)\s]+)\)")
# 圍欄程式碼區塊裡的 `](…)` 是範例語法，不是連結。
FENCE = re.compile(r"^(`{3,}|~{3,}).*?^\1[ \t]*$", re.MULTILINE | re.DOTALL)
# 技能文件不寫各宿主的接線（只由派發器安裝）；`--adapter plain` 是 pre-commit 與命令列用法，不算
HAND_WIRING = re.compile(r"hook\.py[^\n`]*--adapter (?!plain\b)\w+")
# PEP 723 的 inline 宣告（https://packaging.python.org/en/latest/specifications/inline-script-metadata/）
INLINE_METADATA = re.compile(r"^# /// script\n((?:#(?: .*)?\n)+?)# ///$", re.MULTILINE)
HOOK_IMPORT = re.compile(r"^\s*(import _hook_runtime\b|from _hook_runtime import)", re.MULTILINE)
# 技能的 hook.py 不自己找 uv：路徑與逾時的處理只在 _hook_runtime（uv()、run_uv()）
UV_LITERAL = re.compile(r"""\[\s*["']uv["']\s*,|which\(["']uv["']\)""")  # 指令清單的開頭，或自己從 PATH 找

sys.path.insert(0, str(DISPATCHER / "scripts"))
import manifest as dispatcher

errors: list[str] = []
warnings: list[str] = []


def rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def skill_files(root: Path) -> list[Path]:
    """目錄裡納管的檔案；對技能來說就是隨安裝帶走的檔案（略過本機的 .venv、快取）。"""
    return sorted(
        p
        for p in root.rglob("*")
        if p.is_file() and not any(part.startswith(".") or part == "__pycache__" for part in p.relative_to(root).parts)
    )


def check_frontmatter(skill: Path, meta: dict, body: str) -> None:
    where = rel(skill)
    name = meta.get("name")
    if not isinstance(name, str) or not NAME.match(name) or len(name) > NAME_MAX:
        errors.append(f"{where}: name {name!r} 須為 1–{NAME_MAX} 個小寫英數字，連字號不在頭尾、不連續")
    elif name != skill.name:
        errors.append(f"{where}: name {name!r} 須與目錄名稱相同")
    if isinstance(name, str) and any(w in name for w in RESERVED):
        errors.append(f"{where}: name 不可含保留字（{', '.join(RESERVED)}）")

    desc = meta.get("description")
    if not isinstance(desc, str) or not desc.strip():
        errors.append(f"{where}: 必須有 description")
    else:
        if len(desc) > DESCRIPTION_MAX:
            errors.append(f"{where}: description 有 {len(desc)} 字元（上限 {DESCRIPTION_MAX}）")
        if not re.search(r"用於|use when", desc, re.IGNORECASE):
            warnings.append(f"{where}: description 應寫明使用時機（「用於…」）")
        if PERSON.search(desc):
            warnings.append(f"{where}: description 應用第三人稱，不寫我、你、您")
    if any(isinstance(v, str) and XML.search(v) for v in (name, desc)):
        errors.append(f"{where}: name 與 description 不可含 XML 標籤")

    compat = meta.get("compatibility")
    if compat is not None and (not isinstance(compat, str) or not 1 <= len(compat) <= COMPATIBILITY_MAX):
        errors.append(f"{where}: compatibility 須為 1–{COMPATIBILITY_MAX} 字元")
    lic = meta.get("license")
    if not isinstance(lic, str) or not lic.strip():
        errors.append(f"{where}: 必須填寫 license")
    extra = meta.get("metadata")
    if not isinstance(extra, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in extra.items()):
        errors.append(f"{where}: metadata 須是字串對字串的對應表（數字加引號，例如 version: \"1.0\"）")
    elif not extra.get("author", "").strip():
        errors.append(f"{where}: metadata 必須含非空的 author")
    elif extra["author"].strip() != OWNER:
        errors.append(f"{where}: metadata.author 應為 {OWNER!r}（宣告在 scripts/_repo.py），現為 {extra['author']!r}")
    tools = meta.get("allowed-tools")
    if tools is not None and not isinstance(tools, str):
        errors.append(f"{where}: allowed-tools 須是以空白分隔的字串")

    unknown = sorted(set(meta) - set(SPEC_FIELDS))
    if unknown:
        errors.append(f"{where}: 規格以外的欄位 {', '.join(unknown)}（上傳 claude.ai 或走 Skills API 會被拒）")
    actual = [k for k in meta if k in FIELD_ORDER]
    expected = [k for k in FIELD_ORDER if k in meta]
    if actual != expected:
        errors.append(f"{where}: frontmatter 欄位順序應為 {' → '.join(expected)}，現為 {' → '.join(actual)}")

    h1 = re.search(r"^# (.+)$", body, re.MULTILINE)
    if h1 and isinstance(name, str) and (f"({name})" in h1.group(1) or f"（{name}）" in h1.group(1)):
        errors.append(f"{where}: H1 標題不應重複附加技能代稱（{name}）")
    if body.count("\n") > BODY_LINES_MAX:
        warnings.append(f"{where}: SKILL.md 本文超過 {BODY_LINES_MAX} 行；細節移到 references/")


def check_content(skill: Path) -> None:
    for path in skill_files(skill):
        if path.suffix not in TEXT_SUFFIXES:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if REPO_SLUG in text:
            errors.append(f"{rel(path)}: 技能內容不應出現來源 repo 名稱 {REPO_SLUG!r}")
        if path.suffix == ".md":
            for target in LINK.findall(FENCE.sub("", text)):
                target_path = target.split("#", 1)[0]
                if target_path and not (path.parent / target_path).exists():
                    errors.append(f"{rel(path)}: 連結失效 {target}")

    skill_md = (skill / "SKILL.md").read_text(encoding="utf-8")
    refs = skill / "references"
    for ref in sorted(refs.glob("*.md")) if refs.is_dir() else []:
        if f"references/{ref.name}" not in skill_md:
            errors.append(f"{rel(ref)}: 沒有被 SKILL.md 連結")
        text = ref.read_text(encoding="utf-8").replace("\r\n", "\n")
        if text.count("\n") > REFERENCE_TOC_LINES and not re.search(r"^#+\s*(contents|目錄)", text, re.IGNORECASE | re.MULTILINE):
            warnings.append(f"{rel(ref)}: 超過 {REFERENCE_TOC_LINES} 行卻沒有「目錄」段落")


def _run_help(script: Path, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), "--help"],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, **LEGACY_STDIO},
        check=False,
    )


def check_scripts(skill: Path, meta: dict) -> None:
    scripts = skill / "scripts"
    if (skill / "host-hook.json").is_file() and not (scripts / "hook.py").is_file():
        errors.append(f"{rel(skill)}/host-hook.json: 沒有對應的 scripts/hook.py")
    if not scripts.is_dir():
        return
    where = rel(scripts)
    if meta.get("compatibility") is None:
        errors.append(f"{rel(skill)}: 含 scripts/ 時必須填寫 compatibility，說明執行期相依")
    if not (scripts / "test.sh").is_file():
        errors.append(f"{where}: 缺少 test.sh（CI 只執行這個檔名）")

    hook = scripts / "hook.py"
    if not hook.is_file():
        return
    if not HOOK_IMPORT.search(hook.read_text(encoding="utf-8")) or not (scripts / "_hook_runtime.py").is_file():
        errors.append(
            f"{where}/hook.py: 須匯入同目錄的 _hook_runtime.py（從 lib/hook_runtime.py 複製，由 scripts/sync.py 維持一致）"
        )
        return
    if skill.name != DISPATCHER.name:
        check_hook_source(hook)
    # 在只有這個技能的暫存目錄跑 --help：證明安裝後不需要 repo 根的任何檔案
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / skill.name
        shutil.copytree(skill, copy, ignore=shutil.ignore_patterns(".*", "__pycache__"))
        r = _run_help(copy / "scripts" / "hook.py", Path(tmp))
    if r.returncode != 0:
        tail = (r.stderr.strip().splitlines() or ["（沒有輸出）"])[-1]
        errors.append(f"{where}/hook.py: 單獨安裝時 --help 失敗（結束碼 {r.returncode}）：{tail}")
    elif "--adapter" not in r.stdout:
        errors.append(f"{where}/hook.py: 缺少跨宿主 --adapter 參數（用 _hook_runtime.add_host_args）")
    elif skill.name != DISPATCHER.name:
        check_hook_manifest(skill, r.stdout)


def check_hook_source(hook: Path) -> None:
    """技能的 hook.py 與宿主無關：不寫宿主的事件名，也不自己找 uv。事件名取自宿主清單，新增宿主不必改這裡。"""
    text = hook.read_text(encoding="utf-8")
    events = {name for host in dispatcher.hr.hosts().values() for name in host["events"].values()}
    native = sorted(name for name in events if name not in dispatcher.EVENTS and name.lower() != name)
    for name in (n for n in native if re.search(rf"\b{re.escape(n)}\b", text)):
        errors.append(f"{rel(hook)}: 寫了宿主的事件名 {name}；改用與宿主無關的說法（寫入前、編輯後、收尾、工作階段開始／結束）")
    if UV_LITERAL.search(text):
        errors.append(f"{rel(hook)}: 自己找 uv；改用 _hook_runtime 的 run_uv()（或 uv()），逾時與找不到 uv 由它回報")


def check_hook_manifest(skill: Path, hook_help: str) -> None:
    """`host-hook.json` 由派發器自己的解析器驗，格式只有一份定義；宣告的參數要真的存在。"""
    path = skill / "host-hook.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        hooks = [h for user in (False, True) for h in dispatcher.parse_manifest(skill.name, data, user=user)]
    except FileNotFoundError:
        errors.append(f"{rel(path)}: 有 scripts/hook.py 就要宣告它在哪些時機執行（格式見 {rel(DISPATCHER)}/scripts/manifest.py）")
        return
    except ValueError as e:
        errors.append(f"{rel(path)}: {e}")
        return
    known = set(re.findall(r"--[a-z][a-z-]*", hook_help))
    for flag in sorted({a.split("=")[0] for h in hooks for a in h.args if a.startswith("--")} - known):
        errors.append(f"{rel(path)}: scripts/hook.py 沒有 {flag} 這個參數")
    for doc in (p for p in skill_files(skill) if p.suffix == ".md" and HAND_WIRING.search(p.read_text(encoding="utf-8"))):
        warnings.append(f"{rel(doc)}: 手寫了宿主接線；接線只由 {DISPATCHER.name} 安裝，文件只寫本技能特有的事")


def check_evals(skill: Path) -> None:
    path = EVALS / f"{skill.name}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        errors.append(f"{rel(path)}: 不存在或不是合法 JSON（{e}）")
        return
    if data.get("skill") != skill.name:
        errors.append(f"{rel(path)}: skill 欄位應為 {skill.name!r}，現為 {data.get('skill')!r}")
    cases = data.get("cases") or []
    ids = [c.get("id") for c in cases]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"{rel(path)}: 情境 id {dup!r} 重複")
    for c in cases:
        bad = sorted(set(c) - CASE_KEYS) + sorted(set(c.get("setup") or {}) - eval_setup.KEYS)
        if bad:
            errors.append(f"{rel(path)}: 情境 {c.get('id')!r} 有未知欄位 {', '.join(bad)}")
        commands = (c.get("setup") or {}).get("commands", [])
        if not isinstance(commands, list) or not all(isinstance(line, str) and line.strip() for line in commands):
            errors.append(f"{rel(path)}: 情境 {c.get('id')!r} 的 setup.commands 須為非空字串的清單")
    triggering = [c for c in cases if c.get("trigger") is not False and c.get("query") and c.get("expected_behavior")]
    if len(triggering) < EVALS_MIN:
        errors.append(
            f"{rel(path)}: 至少需要 {EVALS_MIN} 個應觸發、且有 query 與 expected_behavior 的情境（現有 {len(triggering)}）"
        )


def check_eval_files(names: set[str]) -> None:
    for path in eval_files():
        if path.stem not in names:
            errors.append(f"{rel(path)}: 沒有對應的技能 skills/{path.stem}")
    try:
        data = json.loads(NEGATIVES.read_text(encoding="utf-8"))
        if not all(c.get("query") for c in data["cases"]):
            errors.append(f"{rel(NEGATIVES)}: 每個對照情境都要有 query")
    except (OSError, ValueError, KeyError, TypeError) as e:
        errors.append(f"{rel(NEGATIVES)}: 無法讀取對照情境（{e}）")


def check_readme_catalog(names: set[str]) -> None:
    """README 的技能表是唯一的跨技能總覽：每技能一行、連到它的目錄、簡述一句；細節只在 SKILL.md。"""
    rows = CATALOG_ROW.findall(README.read_text(encoding="utf-8").replace("\r\n", "\n"))
    listed = [name for name, _, _ in rows]
    for missing in sorted(names - set(listed)):
        errors.append(f"README.md: 技能表缺少 {missing!r}")
    for extra in sorted(set(listed) - names):
        errors.append(f"README.md: 技能表列出不存在的技能 {extra!r}")
    if set(listed) == names and listed != sorted(names):
        errors.append("README.md: 技能表應依技能名稱字母排序")
    for name, link, summary in rows:
        if link != f"skills/{name}":
            errors.append(f"README.md: {name!r} 的連結應是 skills/{name}，現為 {link}")
        if len(summary) > README_SUMMARY_MAX:
            warnings.append(f"README.md: {name!r} 的簡述有 {len(summary)} 字，超過 {README_SUMMARY_MAX}")


def check_repo_identity() -> None:
    """README 與 workflow 範本裡的安裝指令要帶 `scripts/_repo.py` 宣告的帳號、名稱與 marketplace 名稱。"""
    for path in COPY_SOURCES:
        text = path.read_text(encoding="utf-8")
        for owner in sorted(set(REPO_MENTION.findall(text)) - {OWNER}):
            errors.append(f"{rel(path)}: 指令裡的帳號 {owner!r} 與 scripts/_repo.py 的 OWNER {OWNER!r} 不一致")
        for market in sorted(set(MARKETPLACE_MENTION.findall(text)) - {MARKETPLACE_NAME}):
            errors.append(f"{rel(path)}: marketplace 名稱 {market!r} 應為 {MARKETPLACE_NAME!r}")


def check_template() -> None:
    """`template/` 是新技能與本地 hook 的起點；用與正式技能相同的規則驗證，避免範本腐爛。"""
    tpl = ROOT / "template"
    if not tpl.is_dir():
        return
    for path in skill_files(tpl):
        if path.suffix == ".md":
            text = path.read_text(encoding="utf-8", errors="replace")
            for target in LINK.findall(FENCE.sub("", text)):
                target_path = target.split("#", 1)[0]
                if target_path and not (path.parent / target_path).exists():
                    errors.append(f"{rel(path)}: 連結失效 {target}")
    hook = tpl / "scripts" / "hook.py"
    manifest_path = tpl / "host-hook.json"
    if not hook.is_file():
        return
    check_hook_source(hook)
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "template"
        shutil.copytree(tpl, copy, ignore=shutil.ignore_patterns(".*", "__pycache__"))
        shutil.copy2(LIB / "hook_runtime.py", copy / "scripts" / "_hook_runtime.py")
        shutil.copy2(LIB / "hook_runtime.toml", copy / "scripts" / "_hook_runtime.toml")
        r = _run_help(copy / "scripts" / "hook.py", Path(tmp))
    if r.returncode != 0:
        tail = (r.stderr.strip().splitlines() or ["（沒有輸出）"])[-1]
        errors.append(f"{rel(hook)}: 搭配 _hook_runtime.* 執行 --help 失敗（結束碼 {r.returncode}）：{tail}")
        return
    if "--adapter" not in r.stdout:
        errors.append(f"{rel(hook)}: 缺少跨宿主 --adapter 參數（用 _hook_runtime.add_host_args）")
        return
    if manifest_path.is_file():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            hooks = [h for user in (False, True) for h in dispatcher.parse_manifest("template", data, user=user)]
        except ValueError as e:
            errors.append(f"{rel(manifest_path)}: {e}")
            return
        known = set(re.findall(r"--[a-z][a-z-]*", r.stdout))
        for flag in sorted({a.split("=")[0] for h in hooks for a in h.args if a.startswith("--")} - known):
            errors.append(f"{rel(manifest_path)}: scripts/hook.py 沒有 {flag} 這個參數")


def check_min_python() -> None:
    """每支腳本與 pyproject.toml 的 requires-python 都等於 `scripts/_repo.py` 宣告的最低版本，CI 才測得到它。"""
    expected = f">={MIN_PYTHON}"
    for path in (p for top in (LIB, ROOT / "scripts", ROOT / "template", SKILLS) for p in skill_files(top)):
        if path.name == "pyproject.toml":
            declared = tomllib.loads(path.read_text(encoding="utf-8")).get("project", {})
        elif path.suffix == ".py" and (block := INLINE_METADATA.search(path.read_text(encoding="utf-8"))):
            declared = tomllib.loads(re.sub(r"^# ?", "", block.group(1), flags=re.MULTILINE))
        else:
            continue
        if (actual := declared.get("requires-python")) != expected:
            errors.append(f"{rel(path)}: requires-python 應為 {expected!r}（宣告在 scripts/_repo.py），現為 {actual!r}")


def check_generated() -> None:
    for dst, src in sync.drift():
        errors.append(f"{rel(dst)}: 與來源 {src} 不一致（執行 uv run scripts/sync.py）")


def check_subprocess_encoding() -> None:
    """文字模式的子行程要寫明編碼：省略時跟著地區設定走（cp1252、cp950），中文會解不開。

    讀寫檔案的部分由 CI 的 ruff PLW1514 查。
    """
    for path in sorted(p for top in ("lib", "scripts", "template", "skills") for p in (ROOT / top).rglob("*.py")):
        if any(part.startswith(".") or part == "node_modules" for part in path.relative_to(ROOT).parts):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and ast.unparse(node.func).startswith("subprocess.")):
                continue
            keys = {k.arg for k in node.keywords}
            if keys & {"text", "universal_newlines"} and "encoding" not in keys:
                errors.append(f"{rel(path)}:{node.lineno}: subprocess 開了文字模式卻沒指定 encoding")


def main() -> int:
    utf8_stdio()
    check_subprocess_encoding()
    skills = skill_dirs()
    for skill in skills:
        try:
            meta, body = frontmatter(skill / "SKILL.md")
        except (OSError, ValueError) as e:
            errors.append(f"{rel(skill)}/SKILL.md: {e}")
            continue
        check_frontmatter(skill, meta, body)
        check_content(skill)
        check_scripts(skill, meta)
        check_evals(skill)
    names = {p.name for p in skills}
    check_eval_files(names)
    check_readme_catalog(names)
    check_repo_identity()
    check_min_python()
    check_template()
    check_generated()
    for w in warnings:
        print(f"警告：{w}")
    for e in errors:
        print(f"錯誤：{e}")
    print(f"{len(skills)} 個技能，{len(errors)} 個錯誤，{len(warnings)} 個警告")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
