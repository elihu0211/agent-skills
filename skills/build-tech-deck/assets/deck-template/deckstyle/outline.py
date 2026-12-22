"""規格 → Markdown 大綱：簡報內容的純文字孿生，供 diff、審稿與全文檢索。

不依賴 python-pptx 的部分只有本檔的輔助函式；每個區塊輸出成哪一段 Markdown 寫在區塊自己的模組（`Block.outline`），
所以 `export` 執行時會載入區塊登記表。內容與 PPTX 同源（都讀同一份規格），改規格後大綱跟著變；PPTX 是二進位檔，
審稿與 git diff 看這份。講稿備註放在頁末的引言區塊。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from .config import format_author, normalize_authors
from .spec import as_lines, kebab, slides_of, validate


def _cell(value: Any) -> str:
    text = value[0] if isinstance(value, list) else str(value)
    return text.replace("|", "\\|").replace("\n", " ")


def md_table(rows: Sequence[Sequence[Any]]) -> str:
    """Markdown 管線表：首列是欄名；`[文字, kind]` 的儲存格只取文字。"""
    head, *body = rows
    out = ["| " + " | ".join(_cell(c) for c in head) + " |", "|" + " --- |" * len(head)]
    out += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in body]
    return "\n".join(out)


def md_titled(items: Sequence[Mapping[str, Any]], body_key: str = "body") -> str:
    """一組「**標題**：說明」條列。"""
    out = []
    for it in items:
        body = "；".join(as_lines(it.get(body_key)))
        mark = f"（{it['badge']}）" if it.get("badge") else ""
        out.append(f"- **{it['title']}**{mark}" + (f"：{body}" if body else ""))
    return "\n".join(out)


def md_parts(*parts: str, side: Sequence[Mapping[str, Any]] | None = None) -> str:
    """區塊大綱的各段以空行相接（空的略過），右側卡片欄的論證接在最後。"""
    return "\n\n".join(p for p in (*parts, md_titled(side or ())) if p)


def md_refs(refs: Sequence[Mapping[str, Any]] | None, name: str = "參考線") -> str:
    """參考線或標線的一段：「參考線：名稱（數值）、…」；沒有就是空字串。"""
    return f"{name}：" + "、".join(f"{r['label']}（{r['at']}）" for r in refs) if refs else ""


def md_edges(names: Mapping[str, str], edges: Sequence[Mapping[str, Any]] | None) -> str:
    """節點圖的連線，一條一行：「- 甲 → 乙（標籤）」。"""
    return "\n".join(
        f"- {names.get(e['from'], e['from'])} → {names.get(e['to'], e['to'])}"
        + (f"（{e['label']}）" if e.get("label") else "")
        for e in edges or ()
    )


#: 主題式標題的開頭：只說要談什麼，沒說結論（本技能的經驗規則，不是出自某份標準）
_VAGUE = re.compile(r"^(探討|審視|考量|概述|簡介|介紹|關於|淺談|分析)")


#: 短標題裡出現這些字，多半已是斷言（「乙是甲的兩倍」「成本降三成」）
_CLAIM = re.compile(r"[，：；、,:;\d是會能可讓把比達降升增減多少高低]")


def topic_like(title: str) -> bool:
    """標題像主題而不是結論：以空泛動詞開頭，或是八個字以內、看不出斷言的名詞片語（如「市場成長」「參考文獻」）。"""
    return bool(_VAGUE.match(title)) or (len(title) <= 8 and not _CLAIM.search(title))


def storyline(spec: Mapping[str, Any]) -> str:
    """故事線：封面的主張、章節與每頁的行動標題，依頁序一頁一行（先驗證規格）。

    只讀這份就要講得完整個論證（橫向邏輯）；每行尾的〔…〕是該頁依序疊放的區塊（`banner`、`note` 這類固定位置的
    輔助區塊不列）。這些情況在行尾標 ⚠ 提醒複查，不擋建置：分隔頁與結語頁（鋪陳，不帶資訊）、沒有圖或表的頁
    （只有卡片、條列這類文字區塊）、超過一張主圖（`Block.exhibit`；同答一個問題的小圖可以留）、畫數據的區塊
    （`Block.data`）所在的頁沒寫 `source`，以及像主題的標題（含封面標題）。頁碼與建置訊息相同，封面是第 1 頁。
    """
    from .blocks import REGISTRY  # 延後匯入，理由同 export

    validate(spec)
    flat = str(spec["title"]).replace("\n", "")
    head = f"# {flat}　⚠ 封面標題像主題：寫成整份簡報的主張" if topic_like(flat) else f"# {flat}"
    out = [head, "", f"{spec['subtitle']}", ""]
    for n, page in enumerate(slides_of(spec), 2):
        title = page["title"].replace("\n", "")
        if page["type"] == "divider":
            sub = f"　{page['sub']}" if page["sub"] else ""
            out += ["", f"## {title}{sub}　⚠ 分隔頁不帶資訊：段落用 ref 標示，刪掉這頁", ""]
            continue
        if page["type"] == "closing":
            out.append(f"{n}. （結語）{title}　⚠ 結語頁不帶資訊：請求寫進摘要與最後一頁，刪掉這頁")
            continue
        flow = [name for name, _ in page["blocks"] if REGISTRY[name].placement == "flow"]
        main = [name for name in flow if REGISTRY[name].exhibit]
        tag = f"〔{'、'.join(kebab(m) for m in flow)}〕" if flow else ""
        warn = [f"{len(main)} 張主圖：同答一個問題才留，否則拆頁"] if len(main) > 1 else []
        if not main:
            warn.append("沒有圖或表：主圖改成圖表、表格或圖解，文字移到備註或輔助區塊")
        if not page["source"] and any(REGISTRY[m].data for m in flow):
            warn.append("有數據沒寫資料來源（source）")
        if topic_like(title):
            warn.append("像主題標題：寫成這頁的結論句")
        ref = f"【{page['ref']}】" if page["ref"] else ""
        out.append(f"{n}. {ref}{title}{tag}" + "".join(f"　⚠ {w}" for w in warn))
    return "\n".join(out).rstrip() + "\n"


def export(spec: Mapping[str, Any]) -> str:
    """回傳完整的 Markdown 大綱（先驗證規格）。"""
    from .blocks import REGISTRY  # 延後匯入：區塊模組匯入本檔的輔助函式

    validate(spec)
    out = [f"# {str(spec['title']).replace(chr(10), '')}", "", f"{spec['subtitle']}", ""]
    meta = [f"作者：{format_author(normalize_authors(spec['author']))}"]
    meta += [f"{k}：{spec[k]}" for k in ("date",) if spec.get(k)]
    out += ["　".join(meta), ""]
    if "cover_figure" in spec:
        from .cover import outline as cover_outline  # 延後匯入：cover 匯入本檔的輔助函式

        out += [cover_outline(spec["cover_figure"]), ""]
    if "legend" in spec:
        from .legend import outline as legend_outline  # 延後匯入：legend 匯入 spec，與本檔同層

        out += [legend_outline(spec["legend"]), ""]
    if spec.get("notes"):
        out += [f"> 講稿：{spec['notes']}", ""]
    for page in slides_of(spec):
        label = f"{page['ref']}　" if page["ref"] else ""
        out += [f"## {label}{page['title']}", ""]
        if page.get("lede"):
            out += [page["lede"], ""]
        if page["type"] == "divider" and page["sub"]:
            out += [page["sub"], ""]
        if page["type"] == "closing":
            out += [x for x in (page["sub"], page["meta"]) if x] + [""]
        for kind, kw in page["blocks"]:
            out += [REGISTRY[kind].outline(kw), ""]
        if page["source"]:
            out += [f"<small>{page['source']}</small>", ""]
        if page["notes"]:
            out += [f"> 講稿：{page['notes']}".replace("\n", "\n> "), ""]
    return "\n".join(out).rstrip() + "\n"
