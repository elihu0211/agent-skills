"""問題清單的文字格式：check.py 印到終端機、hook.py 回饋給 agent，兩邊長得一樣。"""

from __future__ import annotations


def issue_line(issue: dict) -> str:
    """check.py 報告裡的一個問題：檔案:行號 標籤 [規則] 訊息。"""
    label = f" {issue['label']}" if issue["label"] else ""
    return f"{issue['file']}:{issue['line']}{label} [{issue['rule']}] {issue['message']}"


def omitted_line(count: int) -> str:
    return f"… 另有 {count} 個問題未列出（--limit 0 列出全部）"
