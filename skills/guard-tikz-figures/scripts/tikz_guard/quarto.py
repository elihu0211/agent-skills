"""quarto 模式：在來源旁 render 一份空白探針取得專案實際的 LaTeX 前置，結束後把專案還原成原樣。"""

from __future__ import annotations

import json
import os
import re
import shutil
import uuid
from pathlib import Path

from .source import TEMP_PREFIX
from .toolchain import EnvError, find_tool, run

# 只從來源 frontmatter 帶走會進 LaTeX 前置的鍵（Pandoc／Quarto 的 LaTeX 範本變數），
# 其餘（標題、日期、自訂欄位）每份文件都不同，帶了會讓每份文件各 render 一次前置
FRONTMATTER_KEEP = re.compile(
    r"format|pdf-engine(-opts)?|documentclass|classoption|fontsize|geometry|papersize|margin-\w+|\w*fonts?(options)?"
    r"|CJK\w*|fontfamily(options)?|linestretch|lang|dir|header-includes|include-in-header|colorlinks|\w+color"
    r"|indent|block-headings|pagestyle|template(-partials)?|latex-\w+|mathspec|microtypeoptions|hyperrefoptions")
BODY_MARK = "% TIKZGUARD-BODY"

_VERSIONS: dict[str, str] = {}


def project_root(path: Path) -> Path | None:
    for d in [path.parent, *path.parent.parents]:
        if (d / "_quarto.yml").is_file() or (d / "_quarto.yaml").is_file():
            return d
    return None


def probe_dir(src: Path, root: Path) -> Path:
    """探針放哪個目錄：來源所在目錄；來源在 `_` 或 `.` 開頭的目錄裡時，退到最近一層不在其中的目錄。

    Quarto 不把那些目錄當專案內容，放在裡面的檔案 render 時不套用 `_quarto.yml`，前置會少掉專案的套件與樣式
    （2026-12-29 以 Quarto 1.11.10 實測）。
    那裡放的通常是 include 用的片段（如 `_chapters/`），真正編譯時用的本來就是外層主文件的設定。"""
    here = root
    for part in src.parent.relative_to(root).parts:
        if part.startswith(("_", ".")):
            break
        here /= part
    return here


def quarto_binary() -> str:
    quarto = find_tool("quarto")
    if not quarto:
        raise EnvError("找不到 quarto：安裝 Quarto，或改用 --mode latex --preamble …")
    return quarto


def version(quarto: str, timeout: int) -> str:
    """Quarto 的版本：它的 LaTeX 範本隨版本改，前置快取要跟著失效。"""
    if quarto not in _VERSIONS:
        done = run([quarto, "--version"], Path.cwd(), timeout)
        _VERSIONS[quarto] = done.stdout.strip() or done.stderr.strip()
    return _VERSIONS[quarto]


def frontmatter(text: str) -> str:
    """來源 .qmd 的 frontmatter，去掉與 LaTeX 前置無關的頂層鍵（支援 CRLF）。"""
    normalized = text.replace("\r\n", "\n")
    m = re.match(r"---\n(.*?)\n---[ \t]*(?:\n|$)", normalized, re.DOTALL)
    if not m:
        return ""
    keep, out = False, []
    for line in m.group(1).split("\n"):
        key = re.match(r"^([A-Za-z][\w-]*)\s*:", line)
        if key:
            keep = bool(FRONTMATTER_KEEP.fullmatch(key.group(1)))
        elif not line.startswith((" ", "\t", "-")):
            keep = False
        if keep:
            out.append(line)
    return "\n".join(out).strip()


def _tree(d: Path) -> list[Path]:
    return sorted(p for p in d.rglob("*") if p.is_file()) if d.is_dir() else []


def config_files(root: Path, src_dir: Path, front: str = "") -> list[Path]:
    """影響前置的設定檔：_quarto*.yml、沿路的 _metadata.yml、它們與來源 frontmatter 提到的 .tex/.sty/.cls/.lua、
    品牌與 _extensions/。"""
    files = sorted(root.glob("_quarto*.y*ml"))
    d = src_dir
    chain, extensions = [], []
    while True:
        for name in ("_metadata.yml", "_metadata.yaml"):
            if (d / name).is_file():
                chain.append(d / name)
        extensions += _tree(d / "_extensions")
        if d == root or d.parent == d:
            break
        d = d.parent
    files += reversed(chain)
    extra: list[Path] = []
    queue = [(front, src_dir)] + [(f.read_text(encoding="utf-8", errors="ignore"), f.parent) for f in files]
    seen_q = set(files)
    while queue:
        raw, here = queue.pop(0)
        tokens = re.findall(r"[\w./-]+\.(?:tex|sty|cls|ya?ml|lua|latex)", raw)
        tokens += re.findall(r"\\(?:input|include)\{([^}]+)\}", raw)
        for token in tokens:
            for cand_name in (token, f"{token}.tex"):
                for base in (here, root):
                    cand = (base / cand_name).resolve()
                    if cand.is_file() and cand not in extra and cand not in seen_q:
                        extra.append(cand)
                        if cand.suffix in (".tex", ".sty", ".cls", ".yml", ".yaml"):
                            queue.append((cand.read_text(encoding="utf-8", errors="ignore"), cand.parent))
                            seen_q.add(cand)
                        break
    brand = sorted(root.glob("_brand.y*ml")) + _tree(root / "_brand")
    seen = set(files + extra)
    return files + extra + [p for p in brand + extensions if p not in seen]


def snapshot(root: Path) -> set[Path]:
    seen = set()
    for r, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules")]
        seen.update(Path(r) / x for x in dirs + files)
    return seen


def cleanup(root: Path, before: set[Path], stem: str) -> None:
    """刪掉 quarto render 為暫存檔留下的東西：檔名含 stem 的新檔、.quarto/ 下新出現的檔案（索引、快取）、
    交叉引用索引裡的條目，以及因此變空的新目錄。原本就有的檔案不動。"""
    index = root / ".quarto" / "xref" / "INDEX"
    if index.is_file():
        try:
            data = json.loads(index.read_text(encoding="utf-8"))
            for key in [k for k in data if stem in k]:
                for ref in (data.pop(key) or {}).values():
                    (index.parent / str(ref)).unlink(missing_ok=True)
            if data or index in before:
                index.write_text(json.dumps(data), encoding="utf-8")
            else:
                index.unlink()
        except (OSError, ValueError):
            pass
    cache = root / ".quarto"
    new = snapshot(root) - before
    for p in sorted(new, key=lambda x: len(x.parts), reverse=True):
        try:
            if p.is_dir() and not p.is_symlink():
                if stem in p.name:
                    shutil.rmtree(p, ignore_errors=True)
                elif not any(p.iterdir()):
                    p.rmdir()
            elif stem in p.name or cache in p.parents:
                p.unlink(missing_ok=True)
        except OSError:
            continue


def probe(here: Path, root: Path, front: str, timeout: int) -> dict:
    """在 here（見 `probe_dir`）render 一份空白 .qmd，留下 .tex 取前置與正文開頭，並完整還原 `.quarto/xref/INDEX` 等暫存狀態。
    探針不能以 _ 開頭：Quarto 專案 render 時略過 _ 開頭的檔案（https://quarto.org/docs/projects/quarto-projects.html），
    明指這種檔名 render 時也不套用 `_quarto.yml` 的 `include-in-header`（2026-12-02 以 Quarto 1.11.9 實測）。"""
    quarto = quarto_binary()
    stem = f"{TEMP_PREFIX}{uuid.uuid4().hex[:8]}"
    probe_file = here / f"{stem}.qmd"
    before = snapshot(root)
    index = root / ".quarto" / "xref" / "INDEX"
    index_backup = index.read_bytes() if index.is_file() else None
    try:
        probe_file.write_text(f"---\n{front}\n---\n\n```{{=latex}}\n{BODY_MARK}\n\\null\n```\n", encoding="utf-8")
        done = run([quarto, "render", probe_file.name, "--to", "pdf", "-M", "keep-tex:true", "--quiet"], here, timeout)
        tex = here / f"{stem}.tex"
        if done.returncode != 0 or not tex.is_file():
            tail = "\n".join((done.stderr or done.stdout).strip().splitlines()[-12:])
            raise EnvError(f"quarto render 失敗，取不到專案的 LaTeX 前置：\n{tail}")
        latex = tex.read_text(encoding="utf-8")
        pdfs = [p for p in snapshot(root) - before if p.name == f"{stem}.pdf"]
        producer = ""
        if pdfs:
            import pymupdf

            with pymupdf.open(pdfs[0]) as doc:
                producer = (doc.metadata or {}).get("producer", "") or ""
    finally:
        cleanup(root, before, stem)
        if index_backup is not None:
            try:
                index.parent.mkdir(parents=True, exist_ok=True)
                index.write_bytes(index_backup)
            except OSError:
                pass
        elif index.is_file():
            index.unlink(missing_ok=True)
    m = re.search(r"^\\begin\{document\}", latex, re.MULTILINE)
    if not m:
        raise EnvError("quarto 產生的 .tex 沒有 \\begin{document}")
    head = latex[m.end() :].split(BODY_MARK, 1)[0]
    engine = "lualatex" if "LuaTeX" in producer else "pdflatex" if "pdfTeX" in producer else "xelatex"
    return {"preamble": latex[: m.start()], "body_head": head, "engine": engine}
