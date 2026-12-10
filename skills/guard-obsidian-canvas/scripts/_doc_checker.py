"""文件檢查器共用的 Markdown 掃描、設定檔讀取與命令列輸出合約（只用標準函式庫）。

由 repo 的 `scripts/sync.py` 複製成 audit-obsidian-vault、draw-mermaid-diagrams、name-files、
structure-docs 的 `scripts/_doc_checker.py`；技能執行期只匯入自己目錄內的副本。

- 掃描：`fences` 找程式碼圍欄（``` 與 ~~~），`prose_lines` 給出圍欄以外、去掉行內程式碼的行，
  連結檢查才不會把程式碼裡的 `[[ -t 1 ]]` 或範例連結當真。
- 設定：`load_json_config` 依鍵名與型別驗證 JSON 設定檔；格式錯、鍵名打錯或型別不對都丟 `UsageError`，
  不默默改用預設值。
- 輸出合約（四支檢查器一致）：文字模式逐筆印到 stdout，`--limit` 只截斷文字；`--json` 印
  `{"ok", "count", "findings": [{"rule", "file", "line", "message"}]}`，列出全部；
  結束碼 0 無問題、1 有問題、2 用法或環境錯誤（路徑不存在、設定檔格式錯誤）。
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, is_dataclass
from pathlib import Path
from typing import Any, Protocol

# 清單項目裡的圍欄常縮排超過 3 格，所以不套 CommonMark 頂層的 0–3 格限制：掃連結時寧可多略過
FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
INLINE_CODE = re.compile(r"(`+)(?:(?!\1).)+?\1")
FIELDS = ("rule", "file", "line", "message")
JSON_HELP = "印出 JSON：{ok, count, findings: [{rule, file, line, message}]}，列出全部、不受 --limit 截斷"


class UsageError(Exception):
    """用法或環境錯誤：命令列印到 stderr 並以結束碼 2 結束。"""


@dataclass(frozen=True)
class Fence:
    start: int  # 開頭圍欄行（0-based）
    end: int  # 收尾圍欄行；沒收尾時是最後一行
    info: str
    closed: bool

    def body(self, lines: Sequence[str]) -> list[str]:
        return list(lines[self.start + 1 : self.end if self.closed else self.end + 1])


def fences(lines: Sequence[str]) -> list[Fence]:
    """頂層程式碼圍欄；沒收尾的圍欄延伸到檔尾（CommonMark 的行為）。"""
    out: list[Fence] = []
    i = 0
    while i < len(lines):
        m = FENCE.match(lines[i])
        # info string 含反引號的 ``` 是行內程式碼，不是圍欄（CommonMark 4.5）
        if not m or (m.group(1)[0] == "`" and "`" in m.group(2)):
            i += 1
            continue
        mark = m.group(1)
        close = re.compile(rf"^[ \t]*{re.escape(mark[0])}{{{len(mark)},}}[ \t]*$")
        j = i + 1
        while j < len(lines) and not close.match(lines[j]):
            j += 1
        closed = j < len(lines)
        out.append(Fence(i, j if closed else len(lines) - 1, m.group(2).strip(), closed))
        i = j + 1
    return out


def prose_lines(text: str) -> list[tuple[int, str]]:
    """[(1-based 行號, 去掉行內程式碼的行)]，略過程式碼圍欄內的行（含圍欄本身）。"""
    lines = text.splitlines()
    inside: set[int] = set()
    for f in fences(lines):
        inside.update(range(f.start, f.end + 1))
    return [(i + 1, INLINE_CODE.sub("", ln)) for i, ln in enumerate(lines) if i not in inside]


# ---- 設定檔 ----

_KINDS: dict[str, tuple[str, Callable[[Any], bool]]] = {
    "str": ("字串", lambda v: isinstance(v, str)),
    "bool": ("true 或 false", lambda v: isinstance(v, bool)),
    "int": ("整數", lambda v: isinstance(v, int) and not isinstance(v, bool)),
    "int|null": ("整數或 null", lambda v: v is None or (isinstance(v, int) and not isinstance(v, bool))),
    "list[str]": ("字串陣列", lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v)),
    "dict[str,list[str]]": (
        "物件（值為字串陣列）",
        lambda v: isinstance(v, dict) and all(isinstance(x, list) and all(isinstance(s, str) for s in x) for x in v.values()),
    ),
}


def load_json_config(path: Path, schema: Mapping[str, str | tuple[str, ...]], *, required: bool = False) -> dict[str, Any]:
    """讀 JSON 設定檔並依 `schema` 驗證。

    `schema` 的值是 `_KINDS` 的型別名稱，或允許值的 tuple。檔案不存在時回傳 `{}`；
    `required=True`（使用者用參數指定的檔）時改丟 `UsageError`。
    """
    if not path.is_file():
        if required:
            raise UsageError(f"找不到設定檔：{path}")
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise UsageError(f"{path}：JSON 格式錯誤（第 {e.lineno} 行第 {e.colno} 欄）：{e.msg}") from None
    except (OSError, UnicodeDecodeError) as e:
        raise UsageError(f"讀不到設定檔 {path}：{e}") from None
    if not isinstance(data, dict):
        raise UsageError(f"{path}：最上層須為 JSON 物件")
    problems: list[str] = []
    for key, value in data.items():
        kind = schema.get(key)
        if kind is None:
            problems.append(f"不認得的鍵 {key!r}（可用：{', '.join(schema)}）")
        elif isinstance(kind, tuple):
            if value not in kind:
                problems.append(f"{key!r} 須為 {' 或 '.join(map(repr, kind))}，實際為 {value!r}")
        elif not _KINDS[kind][1](value):
            problems.append(f"{key!r} 須為{_KINDS[kind][0]}，實際為 {json.dumps(value, ensure_ascii=False)}")
    if problems:
        raise UsageError(f"{path}：" + "；".join(problems))
    return data


def require_path(path: Path, what: str = "路徑") -> Path:
    if not path.exists():
        raise UsageError(f"找不到{what}：{path}")
    return path


# ---- 輸出合約 ----


class FindingLike(Protocol):
    rule: str
    file: str
    line: int | None
    message: str


@dataclass(frozen=True)
class Finding:
    rule: str
    file: str
    line: int | None
    message: str


def finding_dict(f: FindingLike) -> dict[str, Any]:
    """共用四欄在前；dataclass 多出的欄位（如稽核的 level）接在後面。"""
    out = {k: getattr(f, k) for k in FIELDS}
    if is_dataclass(f):
        out.update({k: v for k, v in asdict(f).items() if k not in out})
    return out


def format_finding(f: FindingLike) -> str:
    where = f"{f.file}:{f.line}" if f.line else f.file
    return f"{where}: [{f.rule}] {f.message}"


def print_json(findings: Sequence[FindingLike], *, ok: bool, extra: Mapping[str, Any] | None = None) -> None:
    payload = {"ok": ok, "count": len(findings), "findings": [finding_dict(f) for f in findings], **(extra or {})}
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def emit_report(
    findings: Sequence[FindingLike],
    *,
    as_json: bool,
    summary: str,
    limit: int = 0,
    extra: Mapping[str, Any] | None = None,
) -> int:
    """依合約輸出並回傳結束碼（0 無問題、1 有問題）。`limit` 只截斷文字輸出，0 為全部。"""
    ok = not findings
    if as_json:
        print_json(findings, ok=ok, extra=extra)
    else:
        shown = findings if limit <= 0 else findings[:limit]
        for f in shown:
            print(format_finding(f))
        if len(shown) < len(findings):
            print(f"…另有 {len(findings) - len(shown)} 筆（--limit 0 顯示全部）")
        print(f"{'OK' if ok else 'FAIL'}：{summary}")
    return 0 if ok else 1


def run(main: Callable[[], int]) -> int:
    """執行命令列主程式；`UsageError` 印到 stderr 並以結束碼 2 結束。"""
    try:
        return main()
    except UsageError as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 2
