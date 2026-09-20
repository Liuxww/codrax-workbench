"""Counterexamples: shared symptoms must not invent causes or multiply benefit."""
from copy import deepcopy
from types import SimpleNamespace
import pytest
from examples.wait_change_fixture import record
from examples.function_change_fixture import call_record
from perfsage.wait_change import enrich_wait_findings, _wait_explanation
from perfsage.function_change import profile, compare_profiles
from perfsage.progressive_facts import validate_call_tree, ProgressiveFactError
from perfsage.active_diagnosis import ActiveDiagnosisOrchestrator

SIG=['wait','main','RenderWorker']

def analyze(pairs):
    cache={}; evidence=[]; matches={}; frames={}
    for i,(target,base) in enumerate(pairs):
        key=str(i); bk='b'+key
        cache[('target',key,'frame_wakeup_tree')]=target
        cache[('baseline',bk,'frame_wakeup_tree')]=base
        evidence.append(dict(frame_key=key,signature=SIG,value_us=30000))
        matches[key]={'baseline_frame_key':bk}
        frames[key]={'function_cost':125}
    return enrich_wait_findings([dict(problem_id='p',evidence=evidence)],SimpleNamespace(_cache=cache),
        dict(matches=matches,target_by_key=frames),'difference')

def test_distinct_upstream_owners_do_not_merge():
    pairs=[]
    for owner in ('OwnerA','OwnerB'):
        target=record([('sleep',30)])
        child=deepcopy(record([('running',30)])['raw_facts'][0]['roots'][0]['children'][0])
        child.update(node_id=owner,thread_id=3,thread_name=owner)
        target['raw_facts'][0]['roots'][0]['children'][0]['children']=[child]
        pairs.append((target,record([('sleep',1)])))
    findings=analyze(pairs)
    assert len(findings)==2
    assert len({p['problem_id'] for p in findings})==2
    assert all(p['affected_jank_frames']==1 for p in findings)
    assert any('OwnerA' in p['title'] for p in findings)
    assert any('OwnerB' in p['title'] for p in findings)

def test_subtype_does_not_borrow_whole_interval_benefit():
    findings=analyze([(record([('running',11),('runnable',29)]),record([('running',10)]))])
    by_kind={p['wait_change_evidence']['kind']:p for p in findings}
    assert by_kind['running_increase']['impact']['expected_benefit_frames']==0
    assert by_kind['runnable_increase']['impact']['expected_benefit_frames']==1

def test_incomplete_dependency_not_explained():
    result=analyze([(record([('running',8)],complete=False),record([('running',4)]))])[0]
    assert result['diagnosis_status']=='needs_more_evidence'
    assert result['wait_cause_evidence']['causal_claim'] is False
    assert result['impact']['expected_benefit_frames'] is None

def test_unowned_files_not_assigned_to_dependency():
    explanation=_wait_explanation('io_increase',{'thread_names':['Worker']},
        {'values':[{'kind':'io','name':'other.db','value':20,'thread_name':'Other'}]})
    assert explanation['io_files']==[]
    assert 'other.db' not in explanation['summary']

def test_priority_outside_supported_range_is_not_interpreted():
    explanation=_wait_explanation('runnable_increase',{'thread_names':['Worker']},
        {'values':[{'kind':'priority','name':'Worker','value':80},
                   {'kind':'priority','name':'App','value':120}]},'App')
    assert explanation['code']=='runnable_unresolved'

def test_function_states_survive_normalization_and_explain_wait():
    target,base=call_record(1,30),call_record(1,10)
    for raw,run,wait in ((target,10,20),(base,10,0)):
        node=raw['raw_facts'][0]['threads'][0]['roots'][0]['children'][0]
        node.update(running_time_ms=run,runnable_time_ms=wait,sleep_time_ms=0,
                    uninterruptible_sleep_time_ms=0,io_wait_time_ms=0)
    sig=['call','main',['doFrame','UI_Measure']]
    t,b=profile(target,sig),profile(base,sig)
    assert t['wait_ms']==20 and t['state_basis']=='function_interval_totals'
    assert compare_profiles(t,b)['state_delta_ms']['runnable']==20
    target['raw_facts'][0]['threads'][0]['roots'][0]['children'][0]['running_time_ms']=float('nan')
    with pytest.raises(ProgressiveFactError): validate_call_tree(target['raw_facts'][0])

def test_single_heavy_call_is_discovered():
    reader=ActiveDiagnosisOrchestrator(analysis_mode='optimization')
    reader._query=lambda *args:dict(status='available',complete=True,features=[dict(
        thread_role='main',path=['doFrame','heavy'],count=1,total_duration_us=150000)])
    values,complete=reader._measure('f','frame_call_tree',{})
    assert complete and values[('call','main',('doFrame','heavy'))]==150000
