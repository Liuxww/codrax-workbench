from copy import deepcopy
import pytest
from perfsage.analysis.evidence_dedup import primary_function_evidence
from perfsage.analysis.explanations import append_explanations


def primary():
    finding=dict(thread_id=7,start_ns=0,end_ns=100_000_000,result=dict(functions=[
        dict(name='RV CreateView',thread_id=7,start_ns=0,end_ns=30_000_000),
        dict(name='RV CreateView',thread_id=7,start_ns=40_000_000,end_ns=70_000_000)]))
    hypothesis=dict(mechanism='function_load',function='RV CreateView')
    return dict(root_cause='RV CreateView高负载',root_cause_id='function_load',rank=1,
                impact_duration_ms=23.34,**primary_function_evidence(finding,hypothesis))


def supplemental(markers):
    return dict(root_cause='视图创建/布局膨胀占用关键帧',root_cause_id='android_rv_create',
                source='trace_mechanism',impact_duration_ms=60,trace_markers=markers)


def test_same_calls_different_wall_metric_are_not_second_conclusion():
    first=primary();before=deepcopy(first)
    extra=supplemental(first['primary_function_markers'][:1])
    output=append_explanations([first],[extra])
    assert len(output)==1 and output[0]['root_cause']==first['root_cause']
    assert output[0]['root_cause_id']=='android_rv_create' and output[0]['original_root_cause_id']=='function_load'
    assert output[0]['impact_duration_ms']==23.34
    assert first==before and first['impact_duration_ms']==23.34


def test_new_calls_or_threads_are_not_removed_by_same_function_name():
    first=primary()
    for tid,start in [(7,75_000_000),(8,0)]:
        extra=supplemental([dict(name='RV CreateView',thread_id=tid,start_ns=start,end_ns=start+5_000_000)])
        assert len(append_explanations([first],[extra]))==2


def test_more_specific_causal_explanation_at_same_call_is_preserved():
    first=primary()
    extra=dict(supplemental(first['primary_function_markers']),root_cause='创建视图时等待锁',
               wait_detail=dict(owner_tid=8,impact_duration_ns=10_000_000))
    assert len(append_explanations([first],[extra]))==2


def test_child_decode_is_not_duplicate_of_parent_createview():
    first=primary()
    extra=dict(supplemental([dict(name='doDecode',thread_id=7,start_ns=0,end_ns=20_000_000)]),
               root_cause='图片解码',root_cause_id='image_decode')
    assert len(append_explanations([first],[extra]))==2


def test_native_call_facts_restore_provenance_from_grouped_report():
    calls = primary()['primary_function_markers']
    finding = dict(thread_id=7, start_ns=10_000_000, end_ns=60_000_000,
        result=dict(functions=[dict(name='RV CreateView', calls=2)]),
        native_frame_work_facts=dict(functions=calls))
    before = deepcopy(finding)
    evidence = primary_function_evidence(finding, dict(mechanism='function_load', function='RV CreateView'))
    assert evidence['primary_function_markers'] == [
        dict(calls[0], start_ns=10_000_000), dict(calls[1], end_ns=60_000_000)]
    assert finding == before
    finding['native_frame_work_facts']['functions'] = []
    finding['result']['functions'] = calls
    assert primary_function_evidence(finding, dict(mechanism='function_load',
        function='RV CreateView'))['primary_function_markers'] == []


def test_same_call_rarity_merges_evidence_without_reclassifying_primary():
    first = primary()
    first.update(impact_duration_ns=23_340_000, evidence='本帧 Running 23.34 ms')
    extra = dict(supplemental(first['primary_function_markers']),
        root_cause_id='rare_work_saved', root_cause=first['root_cause'],
        evidence='历史 1521 帧出现 325 帧', impact_duration_ms=60)
    before = deepcopy([first, extra])
    output = append_explanations([first], [extra])
    assert len(output) == 1
    for key in ('root_cause', 'root_cause_id', 'rank', 'impact_duration_ns', 'impact_duration_ms'):
        assert output[0][key] == first[key]
    assert extra['evidence'] in output[0]['evidence']
    assert append_explanations(output, [extra]) == output
    assert [first, extra] == before


@pytest.mark.parametrize('change', [
    dict(trace_markers=[dict(name='RV CreateView', thread_id=8, start_ns=0, end_ns=30_000_000)]),
    dict(trace_markers=[dict(name='RV CreateView', thread_id=7, start_ns=75_000_000, end_ns=80_000_000)]),
    dict(trace_markers=[dict(name='doDecode', thread_id=7, start_ns=0, end_ns=30_000_000)]),
    dict(trace_markers=[]), dict(status='candidate'),
    dict(wait_detail=dict(owner_tid=8)),
])
def test_rarity_is_not_deduplicated_without_same_complete_call_proof(change):
    first = primary()
    extra = dict(supplemental(first['primary_function_markers']), root_cause_id='rare_work_saved')
    extra.update(change)
    assert len(append_explanations([first], [extra])) == 2
