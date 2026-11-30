"""Set PDF metadata and verify every case, follow-up and navigation target.

Run after render_pdf.mjs. Requires PyMuPDF, already in the project environment.
Only changes the generated PDF and writes a document validation record.
"""
import hashlib
import json
from pathlib import Path
import re
import unicodedata

import pymupdf

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
PDF = HERE.parent / 'GEP生态价值助手_使用说明.pdf'
LOG = ROOT / 'logs/manual-20261130'


def normalized(value):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', value))


def main():
    doc = pymupdf.open(PDF)
    metadata = doc.metadata
    metadata.update({
        'title': 'GEP生态价值助手｜使用说明（场景案例版）',
        'author': 'heyuhang',
        'subject': '34页使用说明，80组场景例题、80条追问、真实界面与三个完整演练',
        'keywords': 'GEP,使用说明,生态价值,用户手册,来源追溯,情景分析,报告生成',
    })
    doc.set_metadata(metadata)
    doc.saveIncr()
    doc.close()
    doc = pymupdf.open(PDF)
    cases = json.loads((HERE/'cases.json').read_text())
    pages = json.loads((HERE/'pages.json').read_text())
    assert len(doc) == len(pages) == 34
    assert len(cases) == len({c['id'] for c in cases}) == 80
    all_text = normalized(''.join(p.get_text() for p in doc))
    for index, case in enumerate(cases):
        # Four cases per page, starting with PDF page 13.
        page_text = normalized(doc[12 + index // 4].get_text())
        for key in ('title', 'question', 'followup', 'expected', 'limit'):
            assert normalized(case[key]) in page_text, (case['id'], key)
    for n, meta in enumerate(pages):
        assert normalized(meta['title']) in normalized(doc[n].get_text()), n+1
        assert len(doc[n].get_text()) > 80, n+1
    for value in ['205.94', '14.20', '112.94', '78.80', '15,787.653',
                  '57,888.061', '6,136,134.466', '6,946,567.32', '810,432.854']:
        assert normalized(value) in all_text, value
    toc_links = doc[1].get_links()
    assert len(toc_links) == 22
    assert all(l['kind'] in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED)
               and 0 <= l['page'] < len(doc) for l in toc_links)
    for link in toc_links:
        if link.get('nameddest'):
            assert doc.resolve_link('#' + link['nameddest'])[0] == link['page']
    assert doc.metadata['author'] == 'heyuhang'
    assert len(doc.get_toc()) >= 34
    layout = json.loads((LOG/'layout.json').read_text())
    assert not any(p['overflow'] or p['horizontalOverflow'] for p in layout)
    record = {
        'date': '2026-11-30', 'pdf': str(PDF.relative_to(ROOT)), 'pages': len(doc),
        'cases': len(cases), 'followups': len(cases), 'toc_links': len(toc_links),
        'author': doc.metadata['author'], 'all_case_fields_extractable_on_correct_page': True,
        'layout_overflow': False, 'blank_pages': False,
        'verified_demonstration_values': True, 'pdf_bytes': PDF.stat().st_size,
        'pdf_sha256': hashlib.sha256(PDF.read_bytes()).hexdigest(),
        'screenshot_provenance': 'docs/user_guide/assets/capture.json',
        'review': '实际界面/代码与已有验收记录核对；三演练Decimal独立复算；34页缩略图及关键页目视检查。80条新问法未逐条调用真实模型。',
    }
    LOG.mkdir(exist_ok=True, parents=True)
    (LOG/'verification.json').write_text(json.dumps(record, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(record, ensure_ascii=False))


if __name__ == '__main__':
    main()
