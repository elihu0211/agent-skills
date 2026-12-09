"""hook.py：doclint 的結束碼是「最糟的那個」，跑不起來的檢查不能蓋掉別支檢查已查到的違規。"""

from __future__ import annotations

from pathlib import Path

import hook
import pytest
from lint.result import Finding, Result


def _run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *results: Result) -> int:
    doc = tmp_path / "a.qmd"
    doc.write_text("x\n", encoding="utf-8")
    code = max(r.exit_code() for r in results)
    monkeypatch.setattr(hook, "_run_doclint", lambda *_: (code, [r.as_dict() for r in results], ""))
    return hook.main(["--adapter", "claude", "--files", str(doc)])


def test_findings_block_even_when_another_check_cannot_run(monkeypatch, tmp_path, capsys):
    rc = _run(
        monkeypatch,
        tmp_path,
        Result("glyph-coverage", "docs", blocked="讀不到字型"),
        Result("links", "docs", findings=[Finding("連結指向不存在的檔案")]),
    )
    err = capsys.readouterr().err
    assert rc == 2
    assert "連結指向不存在的檔案" in err and "讀不到字型" in err


def test_findings_are_listed_before_blocked_checks(monkeypatch, tmp_path, capsys):
    blocked = [Result(f"c{i}", "docs", blocked="跑不起來") for i in range(hook.LIMIT)]
    assert _run(monkeypatch, tmp_path, *blocked, Result("links", "docs", findings=[Finding("死連結")])) == 2
    assert "死連結" in capsys.readouterr().err


def test_only_blocked_checks_warn_without_blocking(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, Result("glyph-coverage", "docs", blocked="讀不到字型")) == 0
    assert "systemMessage" in capsys.readouterr().out


def test_a_run_that_checked_nothing_does_not_claim_a_pass(monkeypatch, tmp_path, capsys):
    doc = tmp_path / "README.md"
    doc.write_text("x\n", encoding="utf-8")
    monkeypatch.setattr(hook, "_run_doclint", lambda *_: (0, [], ""))
    assert hook.main(["--adapter", "claude", "--files", str(doc)]) == 0
    assert not capsys.readouterr().out.strip()
