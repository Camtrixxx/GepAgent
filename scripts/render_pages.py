"""Render the two standards to per-page PNG + text layer under gep_core/kb/pages/.

The pages are only used to check transcribed formulas by eye; they are not in git.
Usage: python scripts/render_pages.py
"""

from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "gep_core" / "kb" / "pages"
SOURCES = [
    ("GBT 46869-2025  生态系统评估 陆域生态产品总值核算技术指南(1).pdf", "GB", range(8, 67)),
    ("北京市生态产品总值核算技术规范(1).pdf", "DB11", range(8, 55)),
]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for fname, tag, pages in SOURCES:
        doc = pymupdf.open(ROOT / fname)
        for n in pages:
            page = doc[n - 1]
            page.get_pixmap(dpi=150).save(OUT / f"{tag}_p{n:02d}.png")
            (OUT / f"{tag}_p{n:02d}.txt").write_text(page.get_text())
    print(f"rendered to {OUT}")


if __name__ == "__main__":
    main()
