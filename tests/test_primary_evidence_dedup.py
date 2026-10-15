from copy import deepcopy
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
