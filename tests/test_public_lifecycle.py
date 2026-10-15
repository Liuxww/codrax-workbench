"""Typed source facts through the actual public-lifecycle C++ source and query path."""
from copy import deepcopy
import pytest
from perfsage.analysis.public_lifecycle import Source,context
from perfsage.analysis.explanations import collect_evidence,investigate
from perfsage.trace_pipeline_vnext import query_snapshot
from test_deterministic_explanations import fixture
from test_public_mechanisms import MS


def raw_source():
    _,_,raw=fixture('binder transaction','sleep')
    raw['functions']={str(t):[dict(id=0,parent_id=None,name='sqlite3_step' if t==30 else 'HandleRequest',
        start_ns=0,end_ns=20*MS,source_lines=[1,2])] for t in (10,20,30)}
    raw['functions']['10'][0]['name']='binder transaction'
    raw['states']={'10':[[0,20*MS,'sleep',1,2,0]],
        '20':[[2*MS,5*MS,'running',1,2,1],[5*MS,16*MS,'sleep',2,3,1],[16*MS,18*MS,'running',3,4,1]],
        '30':[[6*MS,15*MS,'running',1,2,2]]}
    raw['thread_process_ids']={str(t):t for t in (10,20,30)}
    raw['thread_lifecycles']={str(t):[dict(start_ns=0,end_ns=None,incarnation=1)] for t in (10,20,30)}
    raw['thread_names'].update({'10':'app.main','20':'service','30':'database'})
    raw['first_ns']=0;raw['last_ns']=20*MS;raw['binder_events']=[]
    return raw


def event(stamp,tid,transaction,*,receive=False,reply=0,dest=0,flags=0):
    return dict(timestamp_ns=stamp*MS,emitter_tid=tid,transaction=transaction,source_line=stamp+1,
        event='binder_transaction_received' if receive else 'binder_transaction',reply=reply,
        dest_thread=dest,dest_proc=dest,flags=flags)


def call(raw,caller,worker,identity,sent,received,replied,done,flags=0):
    raw['binder_events'].extend([event(sent,caller,identity,dest=worker,flags=flags),
        event(received,worker,identity,receive=True),event(replied,worker,identity+1000,reply=1,dest=caller),
        event(done,caller,identity+1000,receive=True)])


def nested():
    raw=raw_source();call(raw,10,20,1,1,2,18,19);call(raw,20,30,2,5,6,15,16)
    return raw


def test_typed_ipc_native_chain_is_wait_intersection_not_nearby_busy_thread():
    raw=nested();before=deepcopy(raw);source=Source(raw)
    outer=source.query(10,0,20*MS)['records'][0]
    assert outer['worker_tid']==20 and outer['start_ns']==2*MS and outer['end_ns']==18*MS
    assert outer['relationship']['intervals']==[dict(start_ns=MS,end_ns=19*MS)]
    inner=source.query(20,0,20*MS)['records'][0]
    assert inner['worker_tid']==30
    assert inner['relationship']['intervals']==[dict(start_ns=5*MS,end_ns=16*MS)]
    assert raw==before
    raw['states']['10']=[[0,20*MS,'running',1,2,0]]
    assert Source(raw).query(10,0,20*MS)['records']==[]


@pytest.mark.parametrize('mutation',['oneway','missing_flags','missing_receive','missing_reply','wrong_destination','wrong_process','actor_reuse','ambiguous_id'])
def test_ipc_missing_and_conflicting_identity_never_becomes_wait_owner(mutation):
    raw=raw_source();call(raw,10,20,1,1,2,18,19)
    if mutation=='oneway':raw['binder_events'][0]['flags']=1
    elif mutation=='missing_flags':raw['binder_events'][0].pop('flags')
    elif mutation=='missing_receive':raw['binder_events'].pop(1)
    elif mutation=='missing_reply':raw['binder_events'].pop(2)
    elif mutation=='wrong_destination':raw['binder_events'][0]['dest_thread']=30
    elif mutation=='wrong_process':raw['binder_events'][0]['dest_proc']=30
    elif mutation=='actor_reuse':raw['thread_lifecycles']['10']=[dict(start_ns=0,end_ns=10*MS,incarnation=1),dict(start_ns=10*MS,end_ns=None,incarnation=2)]
    else:raw['binder_events'].append(event(1,30,1,dest=20))
    assert Source(raw).query(10,0,20*MS)['records']==[]


def test_nonoverlapping_transaction_id_reuse_and_half_open_query():
    raw=raw_source();call(raw,10,20,1,1,2,4,5);call(raw,10,20,1,10,11,15,16)
    source=Source(raw)
    assert len(source.query(10,0,20*MS)['records'])==2
    assert source.query(10,5*MS,10*MS)['records']==[]
    assert len(source.query(10,10*MS,20*MS)['records'])==1


def test_explicit_compatible_lifecycle_is_not_derived_twice():
    raw=raw_source();call(raw,10,20,1,1,2,18,19)
    raw['scenario_records']=[dict(family='ipc',id='provided',worker_tid=20,sent_ns=MS,received_ns=2*MS,
        start_ns=3*MS,end_ns=18*MS,reply_received_ns=19*MS,reply_to='provided',evidence_refs=['tool:1'],
        relationship=dict(kind='await_result',waiting_thread_id=10,identity='provided',
            intervals=[dict(start_ns=MS,end_ns=19*MS)]))]
    assert Source(raw).query(10,0,20*MS)['records']==[]
    evidence=collect_evidence(raw,10,0,20*MS,{'max_explanation_queries':0},'python',query_snapshot)
    assert [row['id'] for row in evidence['records']]==['provided']


def test_missing_nested_context_cannot_reassign_reply_to_outer_request():
    raw=raw_source();call(raw,10,20,1,1,2,18,19)
    raw['binder_events'].append(event(10,20,77,receive=True))
    assert Source(raw).query(10,0,20*MS)['records']==[]


def test_nested_callback_is_valid_and_ancestry_stops_revisiting_outer_wait():
    raw=raw_source();call(raw,10,20,1,1,2,18,19);call(raw,20,10,2,5,6,8,9)
    source=Source(raw);outer=source.query(10,0,20*MS)['records'][0]
    callback=source.query(20,0,20*MS)['records'][0]
    assert callback['worker_tid']==10
    assert source.query(10,6*MS,8*MS,(outer['public_lifecycle_id'],callback['public_lifecycle_id']))['records']==[]


def test_collection_materializes_sleeping_servers_upstream_with_one_shared_budget():
    raw=nested()
    evidence=collect_evidence(raw,10,0,20*MS,{'max_explanation_queries':8},'python',query_snapshot)
    outer=evidence['records'][0];worker=outer['worker_results'][0]
    inner=worker['scenario_evidence']['records'][0]
    assert inner['worker_tid']==30 and inner['worker_results']
    assert evidence['queries']==2
    limited=collect_evidence(raw,10,0,20*MS,{'max_explanation_queries':1},'python',query_snapshot)
    inner=limited['records'][0]['worker_results'][0]['scenario_evidence']['records'][0]
    assert not inner.get('worker_results') and limited['queries']==1


def test_real_shared_query_and_native_investigation_tree_reaches_upstream_cpu():
    raw=nested();result=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=20_000,analysis_depth='deep')],'python')[0]
    assert result['scenario_evidence']['records']
    finding=dict(observation_id='native-ipc-chain',thread_id=10,start_ns=0,end_ns=20*MS,result=result)
    output=investigate(finding,include_existing=False)
    assert any(row.get('root_cause_id')=='database_query' and row.get('investigation_parent',{}).get('worker_tid')==30 for row in output['causes'])
    cause=next(row for row in output['causes'] if row.get('root_cause_id')=='database_query')
    assert [item['worker_tid'] for item in cause['investigation_path']]==[20,30]
    assert cause['investigation_detail']['dependency_path']==cause['investigation_path']


def test_explicit_task_lifecycle_can_continue_through_worker_ipc_sleep():
    raw=nested();raw['binder_events']=raw['binder_events'][4:]
    raw['functions']['10'][0]['name']='ffrt::wait'
    raw['scenario_records']=[dict(family='task',id='ffrt-task',worker_tid=20,
        submitted_ns=0,ready_ns=MS,start_ns=2*MS,end_ns=18*MS,evidence_refs=['task:1'],
        relationship=dict(kind='await_result',waiting_thread_id=10,identity='ffrt-task',
            intervals=[dict(start_ns=0,end_ns=20*MS)]))]
    result=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=20_000,analysis_depth='deep')],'python')[0]
    output=investigate(dict(observation_id='task-ipc-chain',thread_id=10,start_ns=0,end_ns=20*MS,result=result),include_existing=False)
    cause=next(row for row in output['causes'] if row.get('root_cause_id')=='database_query')
    assert [item['family'] for item in cause['investigation_path']]==['task','ipc']
    assert cause['investigation_parent']['worker_tid']==30


def ffrt_source():
    raw=raw_source();raw['binder_events']=[]
    raw['thread_process_ids']['20']=10
    raw['functions']['10']=[dict(id=0,parent_id=None,name='P[sq_4]|18446744073709551615',start_ns=MS,end_ns=MS+1,
        marker_complete=True,source_lines=[1,2])]
    raw['functions']['20']=[dict(id=0,parent_id=None,name='FFRTwork|18446744073709551615',start_ns=2*MS,end_ns=5*MS,
        marker_complete=True,source_lines=[3,4]),dict(id=1,parent_id=None,name='FFRTwork|18446744073709551615',
        start_ns=10*MS,end_ns=15*MS,marker_complete=True,source_lines=[5,6])]
    return raw


def test_ffrt_cross_thread_task_lifecycle_preserves_segments_without_inventing_ready_or_done():
    raw=ffrt_source();tasks=Source(raw).query(20,0,20*MS)['task_lifecycles']
    assert len(tasks)==2 and tasks[0]['identity']==tasks[1]['identity']
    assert [task['execution_start_ns'] for task in tasks]==[2*MS,10*MS]
    assert all(task['submitted_ns']==MS and task['readiness']=='unobserved' and task['completion']=='unobserved' for task in tasks)


@pytest.mark.parametrize('mutation',['different_process','missing_process_lifetime','duplicate_submit','overlapping_execution','async_execution','malformed_gid'])
def test_ffrt_ambiguous_task_identity_and_concurrent_execution_are_rejected(mutation):
    raw=ffrt_source()
    if mutation=='different_process':raw['thread_process_ids']['20']=20
    elif mutation=='missing_process_lifetime':raw['thread_lifecycles'].pop('10')
    elif mutation=='duplicate_submit':raw['functions']['10'].append(dict(raw['functions']['10'][0]))
    elif mutation=='overlapping_execution':raw['functions']['20'][1]['start_ns']=4*MS
    elif mutation=='async_execution':
        for row in raw['functions']['20']:row['async_marker']=True
    else:raw['functions']['10'][0]['name']='P[sq_4]|18446744073709551616'
    assert Source(raw).query(20,0,20*MS)['task_lifecycles']==[]


def test_ffrt_slice_crossing_process_lifetime_is_not_linked():
    raw=ffrt_source()
    raw['thread_lifecycles']['10']=[dict(start_ns=0,end_ns=3*MS,incarnation=1),dict(start_ns=3*MS,end_ns=None,incarnation=2)]
    assert Source(raw).query(20,0,20*MS)['task_lifecycles']==[]


def test_source_index_reuse_and_pickle_do_not_persist_native_handles():
    import pickle
    from perfsage.fact_query_index import FactQueryIndex
    raw=nested();raw['_fact_query_index']=FactQueryIndex()
    source=context(raw);assert context(raw) is source
    restored=pickle.loads(pickle.dumps(raw['_fact_query_index']))
    assert restored._public_lifecycle_source is None
    raw['binder_events']=list(raw['binder_events'])
    assert context(raw) is not source


def test_ffrt_lifecycle_identity_does_not_depend_on_marker_container_order():
    raw=ffrt_source()
    raw['functions']['10'].append(dict(id=1,parent_id=None,name='P 1',start_ns=MS,end_ns=MS+1,marker_complete=True))
    raw['functions']['20'].append(dict(id=2,parent_id=None,name='FFRTother|1',start_ns=6*MS,end_ns=8*MS,marker_complete=True))
    expected=Source(raw).query(20,0,20*MS)['task_lifecycles']
    raw['functions']={tid:list(reversed(rows)) for tid,rows in reversed(list(raw['functions'].items()))}
    assert Source(raw).query(20,0,20*MS)['task_lifecycles']==expected


def add_wake(raw,stamp=8*MS,name='FFWK|18446744073709551615',tid='10',**extra):
    raw['functions'].setdefault(tid,[]).append(dict(id=9,parent_id=None,name=name,start_ns=stamp,
        end_ns=stamp+1,marker_complete=True,source_lines=[9,10],**extra))


def test_native_ffrt_wake_context_is_process_scoped_and_not_ready_or_completion():
    raw=ffrt_source();add_wake(raw)
    tasks=Source(raw).query(20,10*MS,15*MS)['task_lifecycles']
    assert len(tasks)==1
    task=tasks[0]
    assert task['process_id']==10 and task['process_incarnation']==1
    assert task['previous_execution']==dict(start_ns=2*MS,end_ns=5*MS,evidence=[3,4])
    assert task['wake_observation_count']==1 and task['wake_observation']['timestamp_ns']==8*MS
    assert task['wake_observation']['semantics']=='wake_path_marker_not_ready_or_dependency'
    assert task['readiness']==task['completion']=='unobserved'
    assert 'queue_delay_ns' not in task and 'blocking_thread_id' not in task


@pytest.mark.parametrize('mutation',['foreign_process','wrong_gid','overflow','signed_gid','suffix',
    'async','incomplete','inside_previous_run','after_run_start','prior_to_submission','unknown_actor'])
def test_ffrt_wake_cannot_cross_identity_completeness_or_execution_gap(mutation):
    raw=ffrt_source();add_wake(raw)
    wake=raw['functions']['10'][-1]
    if mutation=='foreign_process':
        raw['functions']['30']=[raw['functions']['10'].pop()]
    elif mutation=='wrong_gid':wake['name']='FFWK|77'
    elif mutation=='overflow':wake['name']='FFWK|18446744073709551616'
    elif mutation=='signed_gid':wake['name']='FFWK|-1'
    elif mutation=='suffix':wake['name']+='x'
    elif mutation=='async':wake['async_marker']=True
    elif mutation=='incomplete':wake['marker_complete']=False
    elif mutation=='inside_previous_run':wake.update(start_ns=3*MS,end_ns=3*MS+1)
    elif mutation=='after_run_start':wake.update(start_ns=11*MS,end_ns=11*MS+1)
    elif mutation=='prior_to_submission':wake.update(start_ns=0,end_ns=1)
    else:
        raw['functions']['40']=[raw['functions']['10'].pop()];raw['thread_process_ids']['40']=10
    task=Source(raw).query(20,10*MS,15*MS)['task_lifecycles'][0]
    assert task['wake_observation_count']==0 and task['wake_observation'] is None


def test_multiple_wakes_are_observed_but_not_arbitrarily_selected():
    raw=ffrt_source();add_wake(raw);add_wake(raw,9*MS)
    task=Source(raw).query(20,10*MS,15*MS)['task_lifecycles'][0]
    assert task['wake_observation_count']==2 and task['wake_observation'] is None
    assert task['readiness']=='unobserved'


def test_wake_never_creates_execution_or_wait_dependency_by_itself():
    raw=ffrt_source();raw['functions'].pop('20');add_wake(raw)
    result=Source(raw).query(10,0,20*MS)
    assert result['task_lifecycles']==result['records']==[]


def test_wake_context_survives_actual_common_query_and_public_explanation_path():
    from perfsage.analysis.public_mechanisms import explain
    raw=ffrt_source();add_wake(raw,name='H:FFWK|18446744073709551615')
    raw['states']['20']=[[2*MS,15*MS,'running',1,2,1]]
    result=query_snapshot(raw,[dict(thread_id=20,start_time_us=10_000,end_time_us=15_000,analysis_depth='deep')],'python')[0]
    tasks=result['scenario_evidence']['task_lifecycles']
    assert tasks[0]['wake_observation']['timestamp_ns']==8*MS
    causes=explain(dict(thread_id=20,start_ns=10*MS,end_ns=15*MS,result=result))
    cause=next(row for row in causes if row['root_cause_id']=='oh_ffrt_executor_cpu')
    assert cause['investigation_detail']['task_lifecycles']==tasks
    assert cause['impact_duration_ms']==5


def block_source(name='FFBKmtx|18446744073709551615',stamp=4*MS):
    raw=ffrt_source()
    raw['functions']['20'].append(dict(id=7,parent_id=0,name=name,start_ns=stamp,end_ns=stamp+100,
        marker_complete=True,source_lines=[7,8]))
    return raw


@pytest.mark.parametrize('tag',['dep','chd','dat','fd','mtx','smx','slp','yld','cnd','cnt'])
def test_r03_reviewed_block_site_tags_are_observations_not_waits(tag):
    raw=block_source('H:FFBK'+tag+'|18446744073709551615')
    before=deepcopy(raw);result=Source(raw).query(20,0,20*MS)
    observation=result['task_block_observations'][0]
    assert observation['tag']==tag and observation['timestamp_ns']==4*MS
    assert observation['identity']==result['task_lifecycles'][0]['identity']
    assert observation['source_reference']['commit']=='8b65fe29a1faf6f3dc98532e2b67929cd3e9a33b'
    assert observation['source_reference']['applicability']=='upstream_reference_not_vendor_build_mapping'
    assert observation['causal_claim'] is False and observation['evidence']==[7,8]
    assert observation['semantics']=='block_site_observation_not_wait_or_dependency'
    assert not {'wait_interval','owner_tid','target_gid','ready_ns','impact_duration_ns'}&observation.keys()
    assert result['records']==[] and raw==before


@pytest.mark.parametrize('name',['FFBK|1','FFBKunknown|1','FFBKmtx|-1','FFBKmtx|1x',
    'FFBKmtx|18446744073709551616','FFBKmtx|1|2','FFBK mtx|1','notFFBKmtx|1'])
def test_r03_bad_block_sites_never_become_task_work_or_dependency(name):
    from perfsage.analysis.public_mechanisms import needs_states
    result=Source(block_source(name)).query(20,0,20*MS)
    assert result['task_block_observations']==[] and result['records']==[]
    assert not needs_states(name)


def test_r03_block_site_missing_submit_run_does_not_invent_lifecycle():
    raw=block_source('FFBKdep|71');raw['functions']['10']=[]
    raw['functions']['20']=raw['functions']['20'][-1:]
    result=Source(raw).query(20,0,20*MS)
    assert len(result['task_block_observations'])==1
    assert result['task_lifecycles']==result['records']==[]


@pytest.mark.parametrize('changes',[{'async_marker':True},{'marker_complete':False},{'complete':False}])
def test_r03_block_site_requires_complete_synchronous_evidence(changes):
    raw=block_source();raw['functions']['20'][-1].update(changes)
    assert Source(raw).query(20,0,20*MS)['task_block_observations']==[]


def test_r03_block_observation_is_half_open_bounded_and_keeps_duplicate_occurrences():
    raw=block_source();raw['functions']['20'].append(dict(raw['functions']['20'][-1]))
    source=Source(raw)
    assert source.query(20,0,4*MS)['task_block_observations']==[]
    result=source.query(20,4*MS,5*MS)
    assert len(result['task_block_observations'])==2
    limited=source.query(20,4*MS,5*MS,limit=1)
    assert len(limited['task_block_observations'])==1
    assert any(row['reason']=='public_ffrt_block_site_budget' for row in limited['audit'])
    assert source.query(20,4*MS+1,5*MS)['task_block_observations']==[]


def test_r03_foreign_process_block_site_does_not_attach_to_same_gid_task():
    raw=block_source();raw['functions']['30']=[raw['functions']['20'].pop()]
    source=Source(raw);task=source.query(20,0,20*MS)['task_lifecycles'][0]
    site=source.query(30,0,20*MS)['task_block_observations'][0]
    assert task['identity']!=site['identity'] and task['process_id']!=site['process_id']


def test_r03_block_site_without_observed_actor_lifetime_is_not_admitted():
    raw=block_source();raw['thread_lifecycles'].pop('20')
    assert Source(raw).query(20,0,20*MS)['task_block_observations']==[]


def test_r03_actual_query_retains_block_only_evidence_without_new_root_or_query_cost():
    from perfsage.analysis.public_mechanisms import explain
    raw=block_source('FFBKdep|71');raw['functions']['10']=[]
    raw['functions']['20']=raw['functions']['20'][-1:]
    result=query_snapshot(raw,[dict(thread_id=20,start_time_us=0,end_time_us=20_000,analysis_depth='deep')],'python')[0]
    evidence=result['scenario_evidence']
    assert evidence['task_block_observations'][0]['tag']=='dep'
    assert evidence['queries']==0 and evidence['records']==[]
    assert explain(dict(thread_id=20,start_ns=0,end_ns=20*MS,result=result))==[]


def test_r03_block_context_survives_public_cpu_explanation_without_changing_measured_cpu():
    from perfsage.analysis.public_mechanisms import explain
    raw=block_source();raw['states']['20']=[[2*MS,15*MS,'running',1,2,1]]
    result=query_snapshot(raw,[dict(thread_id=20,start_time_us=2_000,end_time_us=5_000,analysis_depth='deep')],'python')[0]
    cause=next(row for row in explain(dict(thread_id=20,start_ns=2*MS,end_ns=5*MS,result=result))
        if row['root_cause_id']=='oh_ffrt_executor_cpu')
    assert cause['impact_duration_ms']==3
    assert cause['investigation_detail']['task_block_observations'][0]['tag']=='mtx'
    assert not any('lock' in row.get('root_cause_id','') for row in explain(dict(thread_id=20,start_ns=2*MS,end_ns=5*MS,result=result)))
