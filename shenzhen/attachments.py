"""Bounded, request-only reading of ordinary chat documents. No report storage."""

import io
import re
import unicodedata
from contextlib import closing
from heapq import nlargest
from pathlib import Path
from tempfile import TemporaryDirectory

from nanobot.utils.document import open_document_line_source

TEXT = {".txt", ".md", ".csv", ".json"}
FORMATS = TEXT | {".docx", ".pdf", ".xlsx", ".pptx"}
LIMIT = 10 * 1024 * 1024
MAX_FILES = 3


def _lines(raw, suffix):
    if suffix in TEXT:
        if b"\x00" in raw:
            raise ValueError("请使用 UTF-8 文本")
        with io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8-sig") as source:
            for i, line in enumerate(source, 1):
                yield f"第 {i} 行", line
        return
    # nanobot requires a path. Never use the client filename as a path.
    with TemporaryDirectory(prefix="gep-attachment-") as tmp:
        path = Path(tmp) / ("document" + suffix)
        path.write_bytes(raw)
        with closing(open_document_line_source(path)) as source:
            if source.continuation:
                raise ValueError("请将 PDF 拆分为每份不超过 100 页")
            for line in source.lines:
                if line.searchable:
                    yield line.locator or f"第 {line.extracted_line} 行", line.text


def _terms(text):
    words = re.findall(
        r"[a-z0-9]+|[\u4e00-\u9fff]+", unicodedata.normalize("NFKC", text).lower()
    )
    return {
        part
        for word in words
        for part in (
            [word]
            if word.isascii() or len(word) < 3
            else [word[i : i + 2] for i in range(len(word) - 1)]
        )
    }


def _excerpt(raw, suffix, question, budget):
    # Keep the header for spreadsheets and show hits in document order.
    terms = _terms(question[:200])
    rows = []
    total = 0
    width = min(480, budget // 3)
    with closing(_lines(raw, suffix)) as lines:
        for loc, text in lines:
            total += len(text)
            if total > 2_000_000 or len(rows) >= 50000:
                raise ValueError("提取内容过长，请拆分为 200 万字、5 万行以内的文件")
            text = text.strip()
            for offset in range(0, len(text), width):
                block = text[offset : offset + width]
                score = len(terms & _terms(block))
                rows.append((score, len(rows), f"〔{loc}〕{block}"))
    if not rows:
        raise ValueError("未找到可读文字，扫描件请先做 OCR")
    chosen = [rows[0]]
    used = len(rows[0][2])
    for row in nlargest(min(len(rows), budget), rows[1:], key=lambda r: (r[0], -r[1])):
        if used + len(row[2]) + 1 > budget:
            break
        chosen.append(row)
        used += len(row[2]) + 1
    text = "\n".join(r[2] for r in sorted(chosen, key=lambda r: r[1]))
    if len(chosen) < len(rows):
        text += "\n（仅列出部分原文，可用更具体的关键词继续查找。）"
    return text


def excerpts(files, question, online):
    if not 1 <= len(files) <= MAX_FILES:
        raise ValueError("每次可添加 1 至 3 个文件")
    remaining = LIMIT
    results = []
    for file in files:
        name = Path((file.filename or "").replace("\\", "/")).name
        suffix = Path(name).suffix.lower()
        if suffix not in FORMATS or len(name) > 200 or not name.isprintable():
            raise ValueError(
                "请选择 PDF、DOCX、XLSX、PPTX、CSV、TXT、Markdown 或 JSON 文件"
            )
        raw = file.file.read(remaining + 1)
        remaining -= len(raw)
        if remaining < 0:
            raise ValueError("附件合计不能超过 10 MB")
        if not raw:
            raise ValueError(f"{name} 是空文件")
        try:
            text = _excerpt(
                raw, suffix, question, (10000 if online else 2600) // len(files)
            )
        except UnicodeError as exc:
            raise ValueError(f"{name} 请转成 UTF-8 编码") from exc
        except ValueError as exc:
            if any("\u4e00" <= c <= "\u9fff" for c in str(exc)):
                raise ValueError(f"{name} · {exc}") from exc
            raise ValueError(f"无法读取 {name}，请检查文件格式及加密状态") from exc
        except Exception as exc:
            raise ValueError(f"无法读取 {name}，请检查文件格式及加密状态") from exc
        results.append(f"《{name}》\n{text}")
    return "\n\n".join(results)
