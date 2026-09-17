from copy import deepcopy
from types import SimpleNamespace
import pytest
from examples.function_change_fixture import child_scenarios
from perfsage.function_change import profile,enrich_function_findings
from perfsage.call_breakdown import compare_breakdowns

SIG=['call','main',['doFrame','UI_Measure']]


def test_child_and_uncovered_deltas_equal_parent_delta():
    for sample in child_scenarios():
        t,b=profile(sample['target'],SIG),profile(sample['baseline'],SIG)
        result=compare_breakdowns(t['breakdown'],b['breakdown'])
        assert sum(r['delta_ms'] for r in result['children'])+result['uncovered_delta_ms']==pytest.approx(t['total_ms']-b['total_ms'])


def test_different_child_growth_not_merged():
    cache={}; evidence=[]; matches={}
    for i,sample in enumerate(child_scenarios()):
        key=str(i); base='b'+key
        matches[key]={'baseline_frame_key':base}
        cache[('target',key,'frame_call_tree')]=sample['target']
        cache[('baseline',base,'frame_call_tree')]=sample['baseline']
        evidence.append(dict(frame_key=key,signature=SIG,value_us=4000))
    results=enrich_function_findings([dict(problem_id='p',evidence=evidence)],SimpleNamespace(_cache=cache),{'matches':matches},'difference')
    assert len(results)==2
    assert len({r['action'] for r in results})==2
    assert all(r['impact']['affected_frames']==1 for r in results)
    assert 'measureText' in results[0]['action']
    assert 'calculateChildBounds' in results[1]['action']


def test_overlapping_children_do_not_produce_false_accounting():
    raw=deepcopy(child_scenarios()[0]['target'])
    node=raw['raw_facts'][0]['threads'][0]['roots'][0]['children'][0]
    node['children'][1]['start_time_us']=node['children'][0]['start_time_us']
    assert profile(raw,SIG)['breakdown'] is None


def test_grandchild_not_counted_twice():
    raw=deepcopy(child_scenarios()[0]['target'])
    child=raw['raw_facts'][0]['threads'][0]['roots'][0]['children'][0]['children'][0]
    child['children']=[dict(node_id='nested',event_name='nestedText',start_time_us=child['start_time_us'],duration_us=500,children=[])]
    result=profile(raw,SIG)['breakdown']
    assert 'nestedText' not in result['children']
    assert result['children']['measureText']['duration_ms']==3
