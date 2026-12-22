"""稽核結果：共用四欄（`_doc_checker.Finding`）加上 `level`。"""

from __future__ import annotations

from dataclasses import dataclass

import _doc_checker as dc


@dataclass(frozen=True)
class AuditFinding(dc.Finding):
    level: str = "error"  # error 一律失敗；warning 只在 --strict 時失敗


def error(rule: str, file: str, message: str, line: int | None = None) -> AuditFinding:
    return AuditFinding(rule, file, line, message)


def warning(rule: str, file: str, message: str, line: int | None = None) -> AuditFinding:
    return AuditFinding(rule, file, line, message, "warning")
