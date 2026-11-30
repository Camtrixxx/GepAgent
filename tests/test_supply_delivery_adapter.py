"""Preserve the difference between statistical reference, sum and GEP value."""
import json

from gep_core.results import ResultCatalog, REPORT_DATASET, SUPPLY_STATISTICS
from gep_core.reporting import blocks, build_brief, render_docx, render_html
from gep_web.agent import activity, _model_tool_result


def test_zero_supplement_survives_public_lookup_without_becoming_a_calculation(tmp_path):
    source = ResultCatalog(tmp_path).get_result(REPORT_DATASET + ':MP-4')
    source['supplementary_results'][0]['private'] = 'secret-internal-path'
    event = activity({'name': 'mcp_gep_get_result', 'phase': 'end', 'result': source})
    record = event['query_result']['results'][0]
    assert record['value'] is None
    reference = record['supplementary_results'][0]
    assert reference['value'] == 0 and reference['year'] == 2025
    assert reference['kind'] == 'statistical_reference'
    assert reference['supplements_result_id'] == source['id']
    assert 'calculation' not in event and 'secret-internal-path' not in str(event)


def test_statistical_sum_keeps_kind_and_all_raw_sources_through_model_and_browser(tmp_path):
    raw = ResultCatalog(tmp_path).recalculate(SUPPLY_STATISTICS + ':SUPPLY')
    payload = json.dumps(raw, ensure_ascii=False)
    projected = _model_tool_result('mcp_gep_recalculate_result', payload)
    assert len(projected) < 16000
    compact = json.loads(projected)
    assert compact['source_refs'] == raw['source_refs']
    assert compact['inputs'] == raw['inputs'] and compact['steps'] == raw['steps']
    assert compact['result']['value'] == 452703000
    assert compact['calculation_summary']['computed_count'] == 0
    assert compact['calculation_summary']['referenced_count'] == 4
    assert json.loads(payload) == raw
    event = activity({'name': 'mcp_gep_recalculate_result', 'phase': 'end', 'result': raw})
    assert event['label'] == '核对统计合计'
    assert event['calculation']['kind'] == 'statistical_aggregation'
    assert event['calculation']['result'] == raw['result']
    assert '非GEP' in event['calculation']['method']
    assert event['recalculation']['calculation_summary'] == raw['calculation_summary']


def test_supply_export_keeps_original_and_supplement_in_separate_tables(tmp_path):
    catalog = ResultCatalog(tmp_path)
    original = catalog.get_result(REPORT_DATASET + ':SUPPLY')
    supplement = catalog.get_result(SUPPLY_STATISTICS + ':SUPPLY')
    payload = build_brief('供给参考', [original, supplement], [])
    assert [r['id'] for r in payload['results']].count(supplement['id']) == 1
    tables = [value for kind, value in blocks(payload) if kind == 'table']
    assert len(tables) == 2
    assert len(tables[0][1]) == len(tables[1][1]) == 1
    assert tables[0][1][0][2] == '14.2 亿元/年'
    assert tables[1][1][0][2] == '452,703,000 元/年'
    assert ('heading', '补充统计参考（不计入原GEP）') in list(blocks(payload))
    assert ('heading', '本次计算摘要') not in list(blocks(payload))


def test_statistical_reconciliation_export_never_invents_scenario_or_growth_rate(tmp_path):
    import io
    from docx import Document
    calculation = ResultCatalog(tmp_path).recalculate(SUPPLY_STATISTICS + ':SUPPLY')
    analysis = {'id': 'supply', 'title': '统计核对', 'region': '海淀', 'year': 2025,
                'status': 'complete', 'calculations': [calculation]}
    payload = build_brief('统计核对', [], [analysis])
    html = render_html(payload).decode()
    word = '\n'.join(p.text for p in Document(io.BytesIO(render_docx(payload))).paragraphs)
    for text in (html, word):
        assert '同表已公布统计合计（保持不变）' in text
        assert '与同表统计合计的核对差额：0 元/年' in text
        assert '报告原值（保持不变）' not in text
        assert '复算基准' not in text and '变化率：' not in text
