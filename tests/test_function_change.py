from types import SimpleNamespace
import pytest
from examples.function_change_fixture import call_record,wake_record,scenarios
from perfsage.function_change import profile,compare_profiles,enrich_function_findings

SIG=['call','main',['doFrame','UI_Measure']]


def test_same_function_same_delta_different_conclusions():
    kinds=[]
    for s in scenarios():
        result=compare_profiles(profile(s['target'],SIG,s['wake_target']),profile(s['baseline'],SIG,s['wake_baseline']))
        kinds.append(result['kind'])
        if result['kind']!='insufficient_evidence':
            assert result['target']['total_ms']-result['baseline']['total_ms']==4
            assert result['count_effect_ms']+result['per_call_effect_ms']==pytest.approx(4)
    assert kinds==['more_calls','slower_calls','slower_calls+more_wait_per_call','insufficient_evidence']


def test_incomplete_slices_do_not_prove_wait():
    target=profile(call_record(2,4),SIG,wake_record(2,4,2,partial=True))
    assert target['wait_ms'] is None


def test_offsets_not_discarded_or_treated_as_benefit():
    result=compare_profiles(profile(call_record(4,1.5),SIG),profile(call_record(2,2),SIG))
    assert result['count_effect_ms']==3.5
    assert result['per_call_effect_ms']==-1.5


def test_same_signature_splits_members_and_actions_without_queries():
    cache={}; matches={}; evidence=[]
    for i,s in enumerate(scenarios()):
        key=str(i); base='b'+key
        matches[key]={'baseline_frame_key':base}
        cache[('target',key,'frame_call_tree')]=s['target']
        cache[('baseline',base,'frame_call_tree')]=s['baseline']
        cache[('target',key,'frame_wakeup_tree')]=s['wake_target']
        cache[('baseline',base,'frame_wakeup_tree')]=s['wake_baseline']
        evidence.append(dict(frame_key=key,signature=SIG,value_us=4000))
    problem=dict(problem_id='same',scope={},evidence=evidence,result_type='phenomenon',verification={'hit_frame_keys':list(matches)})
    results=enrich_function_findings([problem],SimpleNamespace(_cache=cache),{'matches':matches},'difference')
    assert len(results)==4
    assert len({r['action'] for r in results})==4
    assert all(r['impact']['affected_frames']==1 for r in results)
    assert all(r['impact']['expected_benefit_frames'] is None for r in results)
    assert all(len(r['verification']['hit_frame_keys'])==1 for r in results)
    assert all('3' in r['verification']['unknown_frame_keys'] for r in results if r['change_kind']!='insufficient_evidence')
    assert next(r for r in results if r['change_kind']=='insufficient_evidence')['action'] is None
