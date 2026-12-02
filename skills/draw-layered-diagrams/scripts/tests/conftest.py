"""測試共用：把 scripts/ 放上匯入路徑，提供範例目錄、假的瀏覽器，以及在同一個行程裡跑 draw.py 的捷徑。"""

from __future__ import annotations

import json
import struct
import sys
import zlib
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
SKILL = SCRIPTS.parent
EXAMPLES = SKILL / "assets" / "examples"
sys.path.insert(0, str(SCRIPTS))

import draw

FAKE_CHROME = """\
#!/usr/bin/env python3
# 把一張 1×1 PNG 寫到 --screenshot 指定的位置
import struct, sys, zlib
def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
out = next(a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--screenshot="))
head = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
body = chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(b"\\0\\xff\\xff\\xff")) + chunk(b"IEND", b"")
open(out, "wb").write(b"\\x89PNG\\r\\n\\x1a\\n" + body)
"""


def tiny_png() -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    body = chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(b"\0\xff\xff\xff")) + chunk(b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + body


@pytest.fixture
def fake_chrome(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("chrome") / "fake-chrome"
    path.write_text(FAKE_CHROME, encoding="utf-8")
    path.chmod(0o755)
    return path


def run_draw(capsys, *argv) -> tuple[int, list[dict], str]:
    """在同一個行程跑 draw.py；加了 --json 時回傳每一行 JSON，另回傳 stderr。"""
    rc = draw.main([str(a) for a in argv])
    out = capsys.readouterr()
    records = [json.loads(line) for line in out.out.splitlines() if line.startswith("{")]
    return rc, records, out.err


def write_spec(path: Path, spec) -> Path:
    """寫一份規格（字串原樣寫入；對照表寫成 JSON，YAML 讀得懂）。"""
    path.write_text(spec if isinstance(spec, str) else json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    return path
