"""建置、檢查與過期比對串成一步：`deckstyle build`（含 `--check`、`--json`）與專案自己的建置腳本共用。

規格要先分層合併（`config.resolve` 或 `cli.load_spec`）；這裡建出 .pptx、照規格的 `lint` 名單跑零折行與白話命名檢查，
`check` 另把結果與交付檔逐成員比對。結果是一個 `Result`：給人看的是 `issues()`（每處違規一行）與 `summary()`，給程式讀的是 `as_dict()`。
"""

from __future__ import annotations

import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import engine, lint, verify
from .theme import Theme

__all__ = ["Result", "build", "check"]


@dataclass(frozen=True)
class Result:
    output: Path  # 建出的 .pptx；`check` 時是比對的交付檔
    pages: int
    wrap: list[dict[str, Any]] = field(default_factory=list)  # 零折行的違規
    names: list[dict[str, Any]] = field(default_factory=list)  # 白話命名的違規
    overlap: list[dict[str, Any]] = field(default_factory=list)  # 文字互壓的違規
    stale: str | None = None  # `check`：交付檔不是現在建得出來的那一份的原因

    @property
    def ok(self) -> bool:
        return not self.wrap and not self.names and not self.overlap and not self.stale

    def issues(self) -> list[str]:
        """每處違規一行（第幾頁、哪裡、什麼問題）。"""
        return lint.issue_lines(self.wrap, self.names, self.overlap)

    def summary(self) -> list[str]:
        """三項檢查各一行總結。"""
        return lint.summary_lines(self.wrap, self.names, self.overlap)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "output": str(self.output),
            "pages": self.pages,
            "wrap": self.wrap,
            "names": self.names,
            "overlap": self.overlap,
            "issues": self.issues(),  # 給 hook 等外部流程直接印：新增的檢查跟著進來，呼叫端不必逐項認得
            "stale_reason": self.stale,
        }


def _lint(
    spec: Mapping[str, Any], pptx: Path
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    cfg = spec.get("lint", {})
    return (
        lint.lint_wrap(pptx),
        lint.lint_names(pptx, cfg.get("deny", ()), cfg.get("allow", ()), True),
        lint.lint_overlap(pptx),
    )


def build(spec: Mapping[str, Any], out: Path, base: Path, *, run_lint: bool = True) -> Result:
    """建出 `out` 並跑檢查（`run_lint=False` 只建置）。`base` 是簡報目錄：圖片路徑與品牌都從這裡找。"""
    pages = engine.build(spec, out, base, Theme.load(base, spec["lang"]))
    wrap, names, overlap = _lint(spec, out) if run_lint else ([], [], [])
    return Result(out, pages, wrap, names, overlap)


def check(spec: Mapping[str, Any], delivered: Path, base: Path, *, run_lint: bool = True) -> Result:
    """建到暫存檔跑同樣的檢查，再與交付檔 `delivered` 逐成員比對；不寫入 `delivered`。"""
    with tempfile.TemporaryDirectory(prefix="deck-check-") as tmp:
        built = build(spec, Path(tmp) / "check.pptx", base, run_lint=run_lint)
        stale = verify.stale_reason(built.output, delivered)
    return Result(delivered, built.pages, built.wrap, built.names, built.overlap, stale)
