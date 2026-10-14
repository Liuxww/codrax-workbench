"""Sleep of an attributed blocker remains part of the shared root investigation."""
from copy import deepcopy

import pytest

from perfsage.analysis.rules import analyze_observation
from perfsage.analysis.results import _hypothesis_title
from perfsage.trace_pipeline_vnext import query_snapshot, _sleep_investigations

MS=1_000_000


def raw_chain():
    # Missing exited_state must not make a Sleep blocker a terminal unknown.
    return dict(states={'10':[[0,50*MS,'sleep',1,2,0]],
                        '20':[[0,50*MS,'sleep',3,4,0]],
                        '30':[[0,50*MS,'running',5,6,0]]},
        functions={str(tid):[dict(id=tid,parent_id=None,name=name,start_ns=0,end_ns=50*MS)]
                   for tid,name in ((10,'draw'),(20,'waitForWorker'),(30,'decode'))},
        thread_names={'10':'app.main','20':'RenderThread','30':'worker'},
        wakes={'10':[dict(wait_start_ns=0,timestamp_ns=50*MS,waker_tid=20)],
               '20':[dict(wait_start_ns=0,timestamp_ns=50*MS,waker_tid=30)]},
        priorities={},cpu_frequencies={},cpu_frequency_limits={},cpu_idle_intervals=[],
        blocked_reasons={},binder_events=[],binder_pairs={'pairs':[],'ambiguous':[]},
        io_intervals=[],filemap_events=[],interrupt_intervals=[],thread_lifecycles={},
        quality=[],first_ns=0,last_ns=50*MS)


@pytest.mark.parametrize('mixed',[False,True])
def test_running_blocker_skips_only_unused_intermediate_function_tree(monkeypatch,mixed):
    from perfsage import trace_pipeline_vnext as pipeline
    raw=raw_chain()
    if mixed:raw['states']['30']=[[0,25*MS,'running',5,6,0],[25*MS,50*MS,'sleep',6,7,0]]
    merge=pipeline._merge_interval_results
    def former(results,*,prepared_functions=None):
        result=merge(results)
        if prepared_functions is not None:result['functions']=prepared_functions
        return result
    monkeypatch.setattr(pipeline,'_merge_interval_results',former)
    query=dict(thread_id=10,start_time_us=0,end_time_us=50000,investigation_profile='sleep')
    expected=pipeline.query_snapshot(deepcopy(raw),[query],'numpy')[0]
    calls=[]
    def current(results,*,prepared_functions=None):
        calls.append(prepared_functions is not None)
        return merge(results,prepared_functions=prepared_functions)
    monkeypatch.setattr(pipeline,'_merge_interval_results',current)
    actual=pipeline.query_snapshot(deepcopy(raw),[query],'numpy')[0]
    assert actual==expected
    assert calls==([False,False] if mixed else [False,True])


def investigate(raw,**query):
    facts,=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=50000,
                                  investigation_profile='sleep',**query)],'python')
    roots,_,_=analyze_observation(dict(observation_id='frame',thread_id=10,
                                      start_ns=0,end_ns=50*MS),facts)
    return facts,roots[0]


@pytest.mark.parametrize('state,mechanism',[('running','function_load'),('runnable','cpu_scheduling_delay'),
                                          ('d','lock_contention'),('io','io_blocking')])
def test_sleep_blocker_follows_upstream_and_reuses_state_rules(state,mechanism):
    raw=raw_chain();raw['states']['30'][0][2]=state
    if state=='d':
        raw['blocked_reasons']={'30':[dict(timestamp_ns=0,caller='io_schedule',source_line=7,
                                         wait_start_ns=0,wait_end_ns=50*MS)]}
    if state=='io':
        raw['filemap_events']=[dict(issuer_tid=30,timestamp_ns=MS,dev='8:0',ino='123',
                                   source_line=7)]
    facts,root=investigate(raw)
    detail=root['sleep_detail']
    assert detail['analysis_diagnostic']['states_ns']['sleep']==50*MS
    assert detail['analysis_diagnostic']['excluded_sleep_ns']==0
    assert root['status']=='supported'
    upstream=detail['root_cause']['sleep_detail']['root_cause']
    assert upstream['mechanism']==mechanism
    assert 'draw被RenderThread阻塞，waitForWorker被worker阻塞' in _hypothesis_title(root)
    assert detail['contribution_ns']==50*MS
    assert facts['sleep_investigation']['top_blocker']['result']['sleep_investigation']['top_blocker']['thread_id']==30


def test_no_upstream_evidence_is_explicit_not_excluded_sleep():
    raw=raw_chain();raw['wakes'].pop('20')
    _,root=investigate(raw)
    assert root['status']=='insufficient'
    assert '唤醒关系不足' in root['reason']
    assert '已排除' not in root['reason']


@pytest.mark.parametrize('options,reason',[({'max_wakeup_depth':1},'深度预算'),
                                         ({'max_wakeup_nodes':1},'节点预算')])
def test_upstream_query_budget_stops_with_a_specific_gap(options,reason):
    _,root=investigate(raw_chain(),**options)
    assert root['status']=='insufficient'
    assert reason in root['reason']


def test_cyclic_payload_is_bounded_without_mutating_facts():
    a=dict(states_ns={'sleep':50*MS});b=dict(states_ns={'sleep':50*MS})
    def top(tid,name,result):
        return dict(thread_id=tid,thread_name=name,contribution_ns=50*MS,result=result)
    a['sleep_investigation']={'top_blocker':top(20,'worker',b)}
    b['sleep_investigation']={'top_blocker':top(10,'main',a)}
    root=analyze_observation(dict(observation_id='cycle',thread_id=10),a)[0][0]
    assert root['status']=='insufficient' and '线程循环' in root['reason']
    assert a['states_ns']['sleep']==50*MS and b['states_ns']['sleep']==50*MS


def test_cyclic_raw_wakeup_chain_does_not_requery_forever():
    raw=raw_chain();raw['wakes']['20'][0]['waker_tid']=10
    _,root=investigate(raw)
    assert root['status']=='insufficient' and '线程循环' in root['reason']


def test_disjoint_intervals_retain_upstream_facts_from_both_windows():
    raw=raw_chain();original=deepcopy(raw)
    analysis=_sleep_investigations(raw,20,0,50*MS,raw['functions']['20'],'python',{},
        dict(_sleep_scope_intervals=[(0,10*MS),(30*MS,50*MS)]))
    top=analysis['top_blocker']
    assert top['contribution_ns']==30*MS
    assert top['result']['states_ns']['running']==30*MS
    assert len(top['intervals'])==2 and raw==original


@pytest.mark.parametrize('backend',['python','numpy'])
def test_sub_microsecond_scope_is_not_expanded_into_other_states(backend):
    raw=raw_chain()
    raw['states']['20']=[[0,50*MS+900,'sleep',3,4,0]]
    raw['states']['30']=[[0,900,'d',7,8,0],[900,50*MS+100,'running',5,6,0],
                         [50*MS+100,50*MS+900,'d',9,10,0]]
    raw['wakes']['20'][0]['timestamp_ns']=50*MS+100
    analysis=_sleep_investigations(raw,20,900,50*MS+100,raw['functions']['20'],backend,{}, {})
    facts=analysis['top_blocker']['result']
    assert facts['states_ns']['d']==0
    assert facts['states_ns']['running']==50*MS-800
    assert not any(key.startswith('_sleep_') for key in facts)
