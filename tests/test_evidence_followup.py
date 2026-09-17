from types import SimpleNamespace
from examples.function_change_fixture import call_record,wake_record
from perfsage.evidence_followup import follow_up_functions


def fixture(wait=3, baseline=True):
    calls=[]
    cache={('target','t','frame_call_tree'):call_record(2,4),
           ('baseline','b','frame_call_tree'):call_record(2,2)}
    def query(side,key,fact,data):
        calls.append((side,key,fact))
        value=wake_record(2,4,2) if side=='target' else wake_record(2,2)
        cache[(side,key,fact)]=value
        return value
    reader=SimpleNamespace(_cache=cache,_query=query,_trace=lambda *a,**k:None,_events=[])
    data=dict(target_jank_keys={'t'},matches={'t':{'baseline_frame_key':'b'}} if baseline else {},
        target_by_key={'t':{'sleep_time':wait}},baseline_by_key={'b':{'sleep_time':0}})
    problems=[{'evidence':[{'frame_key':'t','signature':['call','main',['doFrame','UI_Measure']]}]}]
    return calls,reader,data,problems


def test_measured_wait_and_per_call_growth_trigger_precise_followup_once():
    calls,reader,data,problems=fixture()
    decisions=follow_up_functions(problems*2,reader,data,'difference')
    assert len(decisions)==1 and len(calls)==2
    assert all(c[2]=='frame_wakeup_tree' for c in calls)


def test_no_wait_evidence_no_speculative_tree_switch():
    calls,reader,data,problems=fixture(wait=0)
    assert follow_up_functions(problems,reader,data,'difference')==[]
    assert calls==[]


def test_unmatched_frame_no_baseline_probe():
    calls,reader,data,problems=fixture(baseline=False)
    assert follow_up_functions(problems,reader,data,'difference')==[]
    assert calls==[]


def test_normal_target_never_deep_queried():
    calls,reader,data,problems=fixture()
    data['target_jank_keys']=set()
    assert follow_up_functions(problems,reader,data,'difference')==[]
    assert calls==[]
