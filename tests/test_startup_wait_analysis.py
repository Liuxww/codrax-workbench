from copy import deepcopy
import pytest

from perfsage.startup_wait_analysis import explain_startup_waits,wait_evidence_text


def fixture():
    raw=dict(states={'10':[[0,20_000_000,'sleep',1,2,0]],
                     '20':[[0,20_000_000,'running',3,4,0]]},
        functions={'10':[dict(id=0,parent_id=None,name='postAndWait',start_ns=0,end_ns=20_000_000)],
                   '20':[dict(id=0,parent_id=None,name='decodeImage',start_ns=0,end_ns=20_000_000)]},
        thread_names={'10':'app','20':'RenderThread'},
        wakes={'10':[dict(wait_start_ns=0,timestamp_ns=20_000_000,waker_tid=20,exited_state='sleep')]},
        priorities={},cpu_frequencies={},cpu_frequency_limits={},cpu_idle_intervals=[],
        blocked_reasons={},binder_events=[],binder_pairs={'pairs':[],'ambiguous':[]},
        io_intervals=[],filemap_events=[],interrupt_intervals=[],thread_lifecycles={},quality=[],last_ns=20_000_000)
    cost=dict(state='Sleep',duration_ms=20.,intervals_us=[[0.,20_000.]],thread_name='主线程',
              function_name='postAndWait',path=['postAndWait'],count=1,title='postAndWait等待')
    row=dict(thread_id=10,execution_tracks=[],flow_analysis={'stages':[dict(causes=[cost])]},
             time_budget=[dict(cost,start_us=0.,end_us=20_000.,dependency=False)])
    facts=dict(_trace_snapshot=raw,_startup_wait_config=dict(backend='python',thresholds={}))
    return row,facts


def test_wait_uses_shared_frame_blocker_analysis_without_trace_chart():
    row,facts=fixture()
    explain_startup_waits(row,facts)
    cost=row['flow_analysis']['stages'][0]['causes'][0]
    assert cost['title']=='postAndWait被RenderThread阻塞，decodeImage高负载'
    assert cost['impact_ms']==20
    assert 'decodeImage：Running 20.00 ms，调用 1 次' in wait_evidence_text(cost['wait_root_causes'][0])
    assert row['time_budget'][0]['resolved_title']==cost['title']
    again=deepcopy(row)
    explain_startup_waits(again,facts)
    assert again['wait_analysis']['queries']==0  # identical facts/window reused


def test_tiny_attributed_branch_is_pruned_before_deep_query(monkeypatch):
    row,facts=fixture()
    cost=row['flow_analysis']['stages'][0]['causes'][0]
    cost['duration_ms']=1.  # Long containing call, only 1ms attributed work.
    import perfsage.trace_pipeline_vnext as trace
    monkeypatch.setattr(trace,'query_snapshot',lambda *a,**k:(_ for _ in ()).throw(AssertionError('deep query')))
    explain_startup_waits(row,facts)
    assert row['wait_analysis']['queries']==0
    assert row['wait_analysis']['pruning']==dict(threshold_ms=5.,skipped_branches=1,skipped_contribution_ms=1.)
    assert row['flow_analysis']['stages'][0]['causes']==[]


def test_pruning_threshold_can_be_disabled_without_changing_root_rules():
    row,facts=fixture()
    facts['_startup_wait_config']['startup_analysis']=dict(min_branch_impact_ms=0,min_branch_impact_ratio=0)
    explain_startup_waits(row,facts)
    assert row['wait_analysis']['queries']==1
    assert row['flow_analysis']['stages'][0]['causes'][0]['title']=='postAndWait被RenderThread阻塞，decodeImage高负载'


def test_repeated_small_calls_are_not_pruned_when_total_contribution_is_large():
    row,facts=fixture()
    original=row['flow_analysis']['stages'][0]['causes'][0]
    row['flow_analysis']['stages'][0]['causes']=[
        dict(original,duration_ms=3,intervals_us=[[0,3000]]),
        dict(original,duration_ms=3,intervals_us=[[10000,13000]])]
    explain_startup_waits(row,facts)
    assert row['wait_analysis']['pruning']['skipped_branches']==0
    assert row['wait_analysis']['queries']==2


def test_mixed_startup_states_produce_load_and_blocker_roots_in_one_query():
    row,facts=fixture()
    facts['_trace_snapshot']['states']['10']=[
        [0,10_000_000,'running',1,2,0],
        [10_000_000,20_000_000,'sleep',2,3,0]]
    facts['_trace_snapshot']['wakes']['10'][0]['wait_start_ns']=10_000_000
    explain_startup_waits(row,facts)
    roots=row['flow_analysis']['stages'][0]['causes']
    assert {r['title'] for r in roots}=={
        'postAndWait高负载','postAndWait被RenderThread阻塞，decodeImage高负载'}
    assert {r['state'] for r in roots}=={'Running','Sleep'}
    assert row['wait_analysis']['queries']==1
    assert row['wait_analysis']['branches'][0]['state_selections'][0]['selected_states']==['running','sleep']
    assert row['time_budget'][0]['resolved_title']=='postAndWait被RenderThread阻塞，decodeImage高负载'


def test_draw_with_children_outside_sleep_preserves_blocked_function_name():
    row,facts=fixture()
    raw=facts['_trace_snapshot']
    raw['functions']['10']=[dict(id=0,parent_id=None,name='draw',start_ns=0,end_ns=20_000_000),
        dict(id=1,parent_id=0,name='prepare',start_ns=0,end_ns=1_000_000),
        dict(id=2,parent_id=0,name='cleanup',start_ns=19_000_000,end_ns=20_000_000)]
    raw['states']['10']=[[0,1_000_000,'running',1,2,0],
        [1_000_000,19_000_000,'sleep',2,3,0],[19_000_000,20_000_000,'running',3,4,0]]
    raw['wakes']['10']=[dict(wait_start_ns=1_000_000,timestamp_ns=19_000_000,
        waker_tid=20,exited_state='sleep')]
    cost=row['flow_analysis']['stages'][0]['causes'][0]
    cost.update(function_name='draw',path=['draw'])
    explain_startup_waits(row,facts)
    cause=row['flow_analysis']['stages'][0]['causes'][0]
    assert cause['title']=='draw被RenderThread阻塞，decodeImage高负载'
    assert cause['wait_root_causes'][0]['sleep_detail']['blocked_function']=='draw'


def test_unresolved_wait_not_promoted_and_query_budget_is_bounded():
    row,facts=fixture()
    facts['_trace_snapshot']['wakes']={}
    explain_startup_waits(row,facts)
    assert row['flow_analysis']['stages'][0]['causes']==[]
    assert not row['time_budget'][0]['conclusion_supported']
    assert row['wait_analysis']['branches'][0]['unresolved']
    row,facts=fixture()
    facts['_startup_wait_config']['startup_analysis']={'max_wait_queries_per_startup':0}
    explain_startup_waits(row,facts)
    assert row['wait_analysis']['queries']==0
    assert row['wait_analysis']['branches'][0]['unresolved'][0]['reason']=='startup_wait_query_budget'


def test_fractional_microseconds_and_multihop_exclusive_blocker():
    row,facts=fixture()
    raw=facts['_trace_snapshot']
    raw['states']['20']=[[0,20_000_000,'sleep',3,4,0]]
    raw['states']['30']=[[0,20_000_000,'running',5,6,0]]
    raw['functions']['30']=[dict(id=0,parent_id=None,name='loadResource',start_ns=0,end_ns=20_000_000)]
    raw['thread_names']['30']='worker'
    raw['wakes']['20']=[dict(wait_start_ns=0,timestamp_ns=20_000_000,waker_tid=30,exited_state='sleep')]
    row['flow_analysis']['stages'][0]['causes'][0]['intervals_us']=[[.25,19999.75]]
    explain_startup_waits(row,facts)
    assert row['flow_analysis']['stages'][0]['causes'][0]['title']=='postAndWait被worker阻塞，loadResource高负载'


def test_main_running_uses_shared_supply_then_function_load_branch():
    row,facts=fixture()
    raw=facts['_trace_snapshot']
    raw['states']['10']=[[0,20_000_000,'running',1,2,0]]
    cost=row['flow_analysis']['stages'][0]['causes'][0]
    cost.update(state='Running',title='postAndWait执行')
    row['time_budget'][0].update(state='Running')
    explain_startup_waits(row,facts)
    resolved=row['flow_analysis']['stages'][0]['causes'][0]
    assert resolved['title']=='postAndWait高负载'
    assert resolved['conclusion_supported']
    assert resolved['impact_ms']==20
    assert row['time_budget'][0]['resolved_title']=='postAndWait高负载'


def test_main_running_without_function_facts_does_not_emit_generic_execution_cause():
    row,facts=fixture()
    facts['_trace_snapshot']['states']['10']=[[0,20_000_000,'running',1,2,0]]
    facts['_trace_snapshot']['functions']['10']=[]
    row['flow_analysis']['stages'][0]['causes'][0].update(state='Running',title='postAndWait执行')
    explain_startup_waits(row,facts)
    assert row['flow_analysis']['stages'][0]['causes']==[]
    assert row['wait_analysis']['branches'][0]['unresolved']


def test_main_running_supply_insufficiency_precedes_high_load():
    row,facts=fixture()
    raw=facts['_trace_snapshot']
    raw['states']['10']=[[0,20_000_000,'running',1,2,0]]
    raw['cpu_frequencies']={'0':[[0,500,1]],'1':[[0,1000,2]]}
    row['flow_analysis']['stages'][0]['causes'][0].update(state='Running',title='postAndWait执行')
    facts['_startup_wait_config']['thresholds']={'supply_threshold_ms':15}
    explain_startup_waits(row,facts)
    resolved=row['flow_analysis']['stages'][0]['causes'][0]
    assert resolved['title']=='供给不足'
    assert resolved['impact_ms']==10
    assert '供给 50.0%' in wait_evidence_text(resolved['wait_root_causes'][0])


def test_startup_wait_inherits_frame_policy_with_explicit_threshold_override():
    from perfsage.analysis.pipeline import analysis_policy
    cfg=dict(analysis_policy=dict(sleep_supply_ratio_threshold=.4,priority_threshold=120,
                                 supply_threshold_ms=100),
             thresholds=dict(supply_threshold_ms=15,priority_threshold=None))
    policy=analysis_policy(cfg,'startup_wait')
    assert policy['sleep_supply_ratio_threshold']==.4
    assert policy['priority_threshold']==120
    assert policy['supply_threshold_ms']==15


def test_startup_sleep_uses_shared_canonical_result_not_stale_cause_text(monkeypatch):
    from perfsage.analysis import pipeline
    row,facts=fixture()
    original=pipeline.analyze_observation
    def analyze(*args,**kwargs):
        hypotheses,other,audit=original(*args,**kwargs)
        hypotheses[0]['sleep_detail']['cause']='postAndWait等待'
        return hypotheses,other,audit
    monkeypatch.setattr(pipeline,'analyze_observation',analyze)
    explain_startup_waits(row,facts)
    cause=row['flow_analysis']['stages'][0]['causes'][0]
    assert cause['title']=='postAndWait被RenderThread阻塞，decodeImage高负载'


@pytest.mark.parametrize('state',['running','runnable','sleep','d','io','mixed'])
def test_profile_selection_preserves_complete_evidence_root_output(state,monkeypatch):
    import perfsage.startup_wait_analysis as waits
    row,facts=fixture()
    raw=facts['_trace_snapshot']
    raw['states']['10']=([[0,10_000_000,'running',1,2,0],
                         [10_000_000,20_000_000,'sleep',2,3,0]] if state=='mixed'
                        else [[0,20_000_000,state,1,2,0]])
    expected_row,expected_facts=deepcopy(row),deepcopy(facts)
    explain_startup_waits(row,facts)
    monkeypatch.setattr(waits,'_query_profiles',lambda *a,**k:{})
    explain_startup_waits(expected_row,expected_facts)
    assert row==expected_row


def test_state_preselection_is_batched_and_cached_decisions_skip_it(monkeypatch):
    import perfsage.trace_pipeline_vnext as trace
    row,facts=fixture()
    cost=row['flow_analysis']['stages'][0]['causes'][0]
    cost['intervals_us']=[[0,10000],[10000,20000]]
    calls=[]
    original=trace.query_snapshot
    def query(raw,queries,backend):
        calls.append(queries)
        return original(raw,queries,backend)
    monkeypatch.setattr(trace,'query_snapshot',query)
    explain_startup_waits(row,facts)
    assert len(calls[0])==2
    assert all(q['analysis_depth']=='shallow' and q['_skip_scenario_evidence'] for q in calls[0])
    assert [batch[0]['investigation_profile'] for batch in calls[1:]
            if batch[0]['thread_id']==10]==['sleep','sleep']
    assert row['wait_analysis']['queries']==2
    calls.clear()
    explain_startup_waits(deepcopy(row),facts)
    assert calls==[]
