"""簡報規格的佔位符：`deck.yml` 以 `facts: 模組:函式` 宣告數字由誰供應，引擎解析 YAML 前把 `{名稱}` 換成供應的值。

數字寫死在規格裡，程式一改就和投影片對不上；改寫成佔位符、由專案的函式算出，建置時填入，就只有一個來源。
`facts` 的值是 `套件.模組:函式`（從建置環境匯入）或 `相對簡報目錄的路徑.py:函式`；函式不帶參數，回傳 {名稱: 文字}。
文字原樣插入規格（可以是一段 YAML，例如接在表頭後的一串表格列），所以填值發生在解析之前。
佔位符與供應的名稱必須一一對上：規格用到卻沒供應、供應了卻沒用到，都停下，不建出半對半錯的簡報。
"""

from __future__ import annotations

import importlib
import importlib.util
import re
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import cast

from . import yamlio
from .spec import SpecError

#: `{名稱}`：小寫英數與底線；YAML 的流式對應（`{block: x}`）帶冒號與空白，不會被當成佔位符
PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_]*)\}")


def names(text: str) -> set[str]:
    """規格文字裡用到的佔位符名稱。"""
    return set(PLACEHOLDER.findall(text))


def fill(text: str, values: Mapping[str, str]) -> str:
    """把 `{名稱}` 換成 values 的文字；名稱對不上（缺或沒用到）就停。"""
    used = names(text)
    missing, unused = sorted(used - values.keys()), sorted(values.keys() - used)
    if missing or unused:
        raise SpecError(f"佔位符與供應的數字對不上：規格缺 {missing or '無'}，規格沒用到 {unused or '無'}")
    return PLACEHOLDER.sub(lambda m: str(values[m.group(1)]), text)


def resolve(ref: str, base: Path) -> Callable[[], Mapping[str, str]]:
    """`模組:函式` 或 `路徑.py:函式`（相對簡報目錄）→ 可呼叫的供值函式。"""
    target, sep, attr = ref.partition(":")
    if not sep or not target or not attr:
        raise SpecError(f"facts 要寫成「模組:函式」或「路徑.py:函式」，這裡是 {ref!r}")
    if target.endswith(".py"):
        path = (base / target).resolve()
        if not path.is_file():
            raise SpecError(f"facts 指的檔案不存在：{target}（相對於 {base}）")
        spec = importlib.util.spec_from_file_location(f"deckstyle_facts_{path.stem}", path)
        if spec is None or spec.loader is None:
            raise SpecError(f"facts 載入不了 {target}")
        module = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(path.parent))  # 讓供值檔匯入同目錄的模組
        try:
            spec.loader.exec_module(module)
        finally:
            sys.path.remove(str(path.parent))
    else:
        try:
            module = importlib.import_module(target)
        except ImportError as e:
            raise SpecError(f"facts 匯入不了模組 {target}：{e}（建置環境要裝得到它）") from None
    fn = getattr(module, attr, None)
    if not callable(fn):
        raise SpecError(f"facts 在 {target} 找不到函式 {attr}")
    return cast(Callable[[], Mapping[str, str]], fn)


def load_text(path: Path) -> str:
    """讀規格文字；宣告了 `facts` 就呼叫供值函式並填好佔位符，否則原樣回傳。"""
    text = path.read_text(encoding="utf-8")
    try:
        raw = yamlio.loads(text, path.name)
    except yamlio.YamlError:
        return text  # 語法錯誤交給正式解析回報
    ref = raw.get("facts") if isinstance(raw, dict) else None
    if ref is None:
        return text
    if not isinstance(ref, str):
        raise SpecError(f"{path.name}：facts 要是「模組:函式」字串")
    values = resolve(ref, path.parent)()
    if not isinstance(values, Mapping):
        raise SpecError(f"{path.name}：facts 的函式要回傳 {{名稱: 文字}}")
    return fill(text, values)
