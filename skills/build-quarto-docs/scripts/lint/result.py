"""每支檢查回報的形狀：一處違規（Finding）與一支檢查在一個庫上的結果（Result）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Finding:
    """一處違規。file/line 有值時指到該行。"""

    message: str
    file: Path | None = None
    line: int | None = None

    def rel(self) -> str:
        if self.file is None:
            return ""
        try:
            return str(self.file.resolve().relative_to(Path.cwd().resolve()))
        except ValueError:
            return str(self.file)

    def human(self) -> str:
        loc = self.rel()
        if loc and self.line:
            loc = f"{loc}:{self.line}"
        return f"{loc} {self.message}".strip()


@dataclass
class Result:
    """一支檢查在一個文件庫（或專案）上的結果。

    blocked 與 findings 是不同的事：前者是「這道檢查跑不起來」（檔案讀不到、產物尚未產出、缺少外部工具），
    後者是「內容違規」，故在型別上就分開。skipped 是前提不成立而沒跑；summary 是通過時印出的一句話。
    """

    check: str
    library: str
    findings: list[Finding] = field(default_factory=list)
    blocked: str | None = None
    skipped: str | None = None
    summary: str = ""

    @property
    def ok(self) -> bool:
        return not self.findings and not self.blocked

    def exit_code(self) -> int:
        if self.blocked:
            return 2
        return 1 if self.findings else 0

    def as_dict(self) -> dict:
        return {
            "check": self.check, "library": self.library, "ok": self.ok, "summary": self.summary,
            "blocked": self.blocked, "skipped": self.skipped,
            "findings": [{"file": f.rel() or None, "line": f.line, "message": f.message} for f in self.findings],
        }
