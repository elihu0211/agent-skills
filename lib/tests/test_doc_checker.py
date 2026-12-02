"""doc_checker：四支文件檢查器共用的圍欄掃描、設定檔驗證與輸出合約。"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import doc_checker as dc  # noqa: E402


def test_fences_backtick_tilde_nested_and_unclosed():
    lines = ["a", "````markdown", "```mermaid", "x", "```", "````", "~~~", "y", "~~~", "```", "open"]
    got = [(f.start, f.end, f.info, f.closed) for f in dc.fences(lines)]
    assert got == [(1, 5, "markdown", True), (6, 8, "", True), (9, 10, "", False)]
    assert dc.fences(lines)[2].body(lines) == ["open"]


def test_backtick_info_with_backtick_is_inline_code_not_a_fence():
    assert dc.fences(["```a``` b", "[[x]]"]) == []


def test_indented_fence_inside_a_list_item_is_skipped():
    text = "1. step\n\n     ```bash\n     [[ -t 1 ]]\n     ```\n[[real]]\n"
    assert [t for _, t in dc.prose_lines(text)] == ["1. step", "", "[[real]]"]


def test_prose_lines_strip_inline_code_and_keep_line_numbers():
    assert dc.prose_lines("a `[[x]]` b\n```\n[[y]]\n```\n``[[z]]`` [[w]]") == [(1, "a  b"), (5, " [[w]]")]


SCHEMA = {"names": "list[str]", "depth": "int|null", "flag": "bool", "mode": ("a", "b")}


def write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "cfg.json"
    p.write_text(text, encoding="utf-8")
    return p


def test_config_missing_file_is_empty_unless_required(tmp_path: Path):
    assert dc.load_json_config(tmp_path / "none.json", SCHEMA) == {}
    with pytest.raises(dc.UsageError, match="找不到設定檔"):
        dc.load_json_config(tmp_path / "none.json", SCHEMA, required=True)


@pytest.mark.parametrize(
    ("text", "needle"),
    [
        ("{bad", "JSON 格式錯誤（第 1 行"),
        ("[]", "最上層須為 JSON 物件"),
        ('{"nmaes": []}', "不認得的鍵 'nmaes'"),
        ('{"mode": "A"}', "'mode' 須為 'a' 或 'b'"),
        ('{"names": "x"}', "'names' 須為字串陣列"),
        ('{"depth": true}', "'depth' 須為整數或 null"),
    ],
)
def test_config_errors_are_usage_errors(tmp_path: Path, text: str, needle: str):
    with pytest.raises(dc.UsageError, match=needle.replace("(", r"\(")):
        dc.load_json_config(write(tmp_path, text), SCHEMA)


def test_config_valid(tmp_path: Path):
    data = {"names": ["a"], "depth": None, "flag": False, "mode": "b"}
    assert dc.load_json_config(write(tmp_path, json.dumps(data)), SCHEMA) == data


@dataclass(frozen=True)
class Extra:
    file: str
    line: int | None
    rule: str
    message: str
    level: str


def test_json_report_lists_everything_and_keeps_extra_fields(capsys: pytest.CaptureFixture[str]):
    found = [dc.Finding("r", f"f{i}.md", i or None, "m") for i in range(3)] + [Extra("g.md", None, "x", "y", "warning")]
    assert dc.emit_report(found, as_json=True, summary="s", limit=1, extra={"files": 4}) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False and data["count"] == 4 and data["files"] == 4
    assert data["findings"][0] == {"rule": "r", "file": "f0.md", "line": None, "message": "m"}
    assert list(data["findings"][3]) == ["rule", "file", "line", "message", "level"]


def test_text_report_goes_to_stdout_and_limit_truncates_text_only(capsys: pytest.CaptureFixture[str]):
    found = [dc.Finding("r", "a.md", 3, "m1"), dc.Finding("r", "b.md", None, "m2")]
    assert dc.emit_report(found, as_json=False, summary="2 筆", limit=1) == 1
    out = capsys.readouterr()
    assert out.out.splitlines() == ["a.md:3: [r] m1", "…另有 1 筆（--limit 0 顯示全部）", "FAIL：2 筆"]
    assert out.err == ""
    assert dc.emit_report([], as_json=False, summary="0 筆") == 0
    assert capsys.readouterr().out == "OK：0 筆\n"


def test_run_turns_usage_errors_into_exit_2(capsys: pytest.CaptureFixture[str]):
    def bad() -> int:
        raise dc.UsageError("找不到路徑：x")

    assert dc.run(bad) == 2
    assert "找不到路徑：x" in capsys.readouterr().err
    assert dc.run(lambda: 1) == 1
