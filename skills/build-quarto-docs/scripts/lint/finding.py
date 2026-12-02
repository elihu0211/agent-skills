"""專案自己的檢查（`doc-lint.extra-checks`）取用共用函式的入口：結果的形狀、找庫、讀檔與設定。

這裡只匯集各模組裡給外部檢查用的名稱，實作在 result、files、project、library、settings、pdf；
技能附的檢查直接從那些模組匯入。名稱與用法見 references/checks.md〈專案自己的檢查〉。
"""

from lint.files import Blocked, ConfigError, frontmatter, read_text
from lint.library import (
    LIBRARY_MARK,
    declares_library,
    is_entry,
    libraries_in,
    library_root,
    markdown_sources,
    nearest_library,
    sources,
)
from lint.pdf import pdf_for
from lint.project import NON_CONTENT_DIRS, label, project_config, project_root
from lint.result import Finding, Result
from lint.settings import config

__all__ = [
    "LIBRARY_MARK",
    "NON_CONTENT_DIRS",
    "Blocked",
    "ConfigError",
    "Finding",
    "Result",
    "config",
    "declares_library",
    "frontmatter",
    "is_entry",
    "label",
    "libraries_in",
    "library_root",
    "markdown_sources",
    "nearest_library",
    "pdf_for",
    "project_config",
    "project_root",
    "read_text",
    "sources",
]
