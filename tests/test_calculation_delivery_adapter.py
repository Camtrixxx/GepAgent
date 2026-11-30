"""Executed arithmetic stays distinct from lookup, through UI and model views."""
import json

import pytest

from gep_core.results import ResultCatalog
from gep_web.agent import activity, _model_tool_result


@pytest.mark.parametrize('code,counts', [('RS-3',(1,0)),('REGULATION',(10,0)),('GEP',(10,2))])
def test_execution_coverage_survives_public_event_without_altering_sources(tmp_path, code, counts):
    raw = ResultCatalog(tmp_path).recalculate('haidian-2025-report-v1:'+code)
    event = activity({'name':'mcp_gep_recalculate_result','phase':'end','call_id':'executed',
                      'arguments':{'result_id':raw['result_id']},'result':raw})
    assert event['state'] == 'done'
    assert event['label'] == '计算生态价值'
    assert event['recalculation']['calculation_summary'] == raw['calculation_summary']
    summary = event['calculation']['calculation_summary']
    assert (summary['computed_count'],summary['referenced_count']) == counts
    assert event['calculation']['result'] == raw['result']
    assert event['recalculation']['baseline']['value'] == raw['baseline']['value']
    assert len(event['recalculation']['source_refs']) == len(raw['source_refs'])
    for original, public in zip(raw['source_refs'], event['recalculation']['source_refs']):
        for key in ('source_id','title','location','locator','quote','sha256','hash_scope','url'):
            if key in original:
                assert public[key] == original[key]
    assert len(event['calculation']['steps']) == len(raw['steps'])


def test_lookup_running_and_failed_activity_do_not_claim_executed_coverage(tmp_path):
    raw = ResultCatalog(tmp_path).get_result('haidian-2025-report-v1:RS-3')
    lookup = activity({'name':'mcp_gep_get_result','phase':'end','arguments':{},'result':raw})
    assert not lookup.get('calculation') and not lookup.get('recalculation')
    for phase,result in [('start',None),('end',{'error':'E_MISSING','message':'缺少输入'})]:
        event = activity({'name':'mcp_gep_recalculate_result','phase':phase,
                          'arguments':{'result_id':raw['id']},'result':result})
        assert not event.get('calculation') and not event.get('recalculation')


def test_model_coverage_references_remaining_inputs_and_audited_full_details(tmp_path):
    raw = ResultCatalog(tmp_path).recalculate('haidian-2025-report-v1:GEP',{'carbon_price':120})
    payload = json.dumps(raw,ensure_ascii=False)
    projected = _model_tool_result('mcp_gep_recalculate_result',payload)
    assert len(projected) < 16000
    view = json.loads(projected)
    summary = view['calculation_summary']
    assert summary['computed_items_location'] == 'components'
    assert len(view['components']) == summary['computed_count'] == 10
    assert [r['result_id'] for r in summary['referenced_items']] == [
        'haidian-2025-report-v1:SUPPLY','haidian-2025-report-v1:CULTURE']
    assert summary['referenced_count'] == 2
    assert view['comparison'] == raw['comparison']
    for before,after in zip(raw['calculation_summary']['referenced_items'],summary['referenced_items']):
        assert (before['name'],before['value'],before['unit']) == (after['name'],after['value'],after['unit'])
        assert [s['location'] for s in before['source_refs']] == [s['location'] for s in after['source_refs']]
    # Only the model-facing projection is shortened; raw values and quotations survive.
    assert json.loads(payload) == raw
    assert len(raw['calculation_summary']['computed_items']) == 10
    assert raw['calculation_summary']['referenced_items'][0]['source_refs'][0]['quote']
