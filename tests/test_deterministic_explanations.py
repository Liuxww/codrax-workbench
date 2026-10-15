"""Critical-path investigations and frozen first-cause semantics."""
from copy import deepcopy
from pathlib import Path
import runpy

import pytest

from perfsage.analysis.explanations import investigate, append_explanations, mark_explanations
from perfsage.analysis.pipeline import analyze_observation
from perfsage.analysis.startup_explanations import explain_startup
from perfsage.trace_pipeline_vnext import query_snapshot
from perfsage.vnext.legacy_report_adapter import adapt

MS=1_000_000


def fixture(name='JSON.parse',state='running'):
    row,facts=runpy.run_path(str(Path(__file__).with_name('test_startup_wait_analysis.py')))['fixture']()
    raw=facts['_trace_snapshot']
    raw['functions']['10']=[dict(id=0,parent_id=None,name=name,start_ns=0,end_ns=20*MS,source_lines=[1,2])]
    raw['states']['10']=[[0,20*MS,state,1,2,0]];raw['wakes']={}
    raw['priorities']={'10':[[0,120]],'20':[[0,130]]}
    return row,facts,raw


def finding(raw,**extras):
    query=dict(thread_id=10,start_time_us=0,end_time_us=20_000,include_frame_trace=True)
    result=query_snapshot(raw,[dict(query,**extras)],'python')[0]
    return dict(observation_id='explain',thread_id=10,start_ns=0,end_ns=20*MS,
        metric_kind='jank',side='target',metric_id='metric-explain',count=1,
        scope=dict(platform='android'),result=result)


def linked(family,identity='task-a',**fields):
    kinds={'task':'await_result','ipc':'await_result','presentation':'frame_submission',
        'input':'input_frame','runtime':'gc_pause','resource_limit':'resource_limit'}
    return dict(family=family,id=identity,evidence_refs=['trace:1','trace:2'],
        relationship=dict(kind=kinds[family],waiting_thread_id=10,identity=identity,
            intervals=[dict(start_ns=0,end_ns=20*MS)]),**fields)


def roots(f):
    return {c['root_cause_id']:c for c in investigate(f)['causes']}


@pytest.mark.parametrize('name,state,key',[
    ('sqlite3_step','running','database_query'),
    ('SQLiteConnectionPool.waitForConnection','sleep','database_lock'),
    ('fdatasync','io','storage_sync'),
    ('sqlite3BtreeCommitPhaseOne','running','database_commit'),
    ('JSON.parse','running','json_parse'),('JSON.stringify','running','data_serialize'),
    ('ZSTD_compress','running','compression'),('EVP_EncryptUpdate','running','crypto'),
    ('std::sort','running','data_sort'),('ObjectFactory::NewJSObject','running','object_allocation'),
    ('WaitForGcToComplete','sleep','runtime_pause'),('handle_mm_fault','running','memory_page_fault'),
    ('try_to_free_pages','running','memory_direct_reclaim')])
def test_explicit_synchronous_work_uses_scheduler_intervals(name,state,key):
    _,_,raw=fixture(name,state)
    f=finding(raw);first=deepcopy(analyze_observation(f,f['result'])[0][0])
    assert roots(f)[key]['impact_duration_ms']==20
    assert analyze_observation(f,f['result'])[0][0]==first


def test_async_function_or_name_without_states_is_not_a_cause():
    _,_,raw=fixture();raw['functions']['10'][0]['async_marker']=True
    assert 'json_parse' not in roots(finding(raw))
    _,_,raw=fixture();f=finding(raw)
    f['result']['functions'][0].pop('state_intervals_ns')
    result=investigate(f)
    assert not any(c['root_cause_id']=='json_parse' for c in result['causes'])
    assert any(d['reason']=='function_state_intervals_missing' for d in result['diagnostics'])


def test_nested_calls_count_actual_running_interval_once():
    _,_,raw=fixture()
    raw['functions']['10'].append(dict(raw['functions']['10'][0],id=1,parent_id=0,start_ns=5*MS,end_ns=15*MS))
    cause=roots(finding(raw))['json_parse']
    assert cause['impact_duration_ms']==20 and cause['investigation_detail']['calls']==2


def task():
    return linked('task',submitted_ns=0,ready_ns=3*MS,start_ns=8*MS,end_ns=20*MS,worker_tid=20)


def test_task_ready_queue_and_worker_work_are_separate_and_bounded():
    _,_,raw=fixture('ffrt::wait','sleep');raw['scenario_records']=[task()]
    raw['functions']['20'][0]['name']='JSON.parse'
    causes=roots(finding(raw))
    assert causes['task_dependency_wait']['impact_duration_ms']==3
    assert causes['task_queue_wait']['impact_duration_ms']==5
    assert causes['task_worker_running']['impact_duration_ms']==12
    assert causes['json_parse']['impact_duration_ms']==12
    assert causes['json_parse']['investigation_parent']['worker_tid']==20
    assert causes['json_parse']['trace_markers'][0]['thread_id']==20


def test_missing_task_ready_time_is_not_reported_as_queue_delay():
    _,_,raw=fixture('ffrt::wait','sleep');record=task();record.pop('ready_ns')
    raw['scenario_records']=[record];result=investigate(finding(raw))
    assert not any(c['root_cause_id']=='task_queue_wait' for c in result['causes'])
    assert any(d['reason']=='scenario_evidence_incomplete' for d in result['diagnostics'])


def test_unrelated_worker_is_never_queried_or_attributed():
    _,_,raw=fixture('ffrt::wait','sleep');record=task();record['relationship']['waiting_thread_id']=30
    raw['scenario_records']=[record];f=finding(raw)
    assert not f['result'].get('scenario_evidence')
    result=investigate(f)
    assert not any(c['root_cause_id']=='task_worker_running' for c in result['causes'])
    assert any(d.get('query_plan',{}).get('action')=='query_task_lifecycle' for d in result['diagnostics'])


def test_worker_query_budget_applies_to_every_disjoint_span():
    _,_,raw=fixture('ffrt::wait','sleep');record=task()
    record['relationship']['intervals']=[dict(start_ns=a*MS,end_ns=b*MS) for a,b in [(8,10),(12,14),(16,20)]]
    raw['scenario_records']=[record]
    f=finding(raw,max_explanation_queries=1)
    assert f['result']['scenario_evidence']['queries']==1
    result=investigate(f)
    assert any(d['reason']=='explanation_query_budget' for d in result['diagnostics'])
    assert roots(f)['task_worker_running']['impact_duration_ms']==2


@pytest.mark.parametrize('priority,expected',[(130,'异步任务优先级反转'),(110,'异步任务CPU调度延迟')])
def test_proven_task_dependency_reuses_priority_rule(priority,expected):
    _,_,raw=fixture('ffrt::wait','sleep');raw['scenario_records']=[task()]
    raw['states']['20']=[[0,20*MS,'runnable',1,2,0]]
    raw['priorities']['20']=[[0,priority]]
    cause=roots(finding(raw))['task_worker_runnable']
    assert cause['root_cause']==expected


def ipc():
    return linked('ipc',identity='request-a',sent_ns=0,received_ns=2*MS,start_ns=5*MS,
        end_ns=15*MS,reply_received_ns=20*MS,reply_to='request-a',worker_tid=20)


def test_ipc_service_queue_processing_and_reply_have_exact_request_identity():
    _,_,raw=fixture('BinderProxy.transact','sleep');raw['scenario_records']=[ipc()]
    raw['functions']['20'][0]['name']='sqlite3_step'
    causes=roots(finding(raw))
    assert causes['ipc_delivery']['impact_duration_ms']==2
    assert causes['ipc_service_queue']['impact_duration_ms']==3
    assert causes['ipc_worker_running']['impact_duration_ms']==10
    assert causes['ipc_reply']['impact_duration_ms']==5
    assert causes['database_query']['impact_duration_ms']==10
    raw['scenario_records'][0]['reply_to']='other-request'
    assert not any(c['root_cause_id']=='ipc_reply' for c in investigate(finding(raw))['causes'])


def test_binder_endpoint_pair_only_explains_delivery_not_full_service():
    _,_,raw=fixture('BinderProxy.transact','sleep')
    raw['binder_pairs']['pairs']=[dict(transaction=42,start_ns=2*MS,end_ns=8*MS,
        sender_tid=10,receiver_tid=20,evidence_lines=[1,2])]
    result=investigate(finding(raw))
    cause=next(c for c in result['causes'] if c['root_cause_id']=='ipc_delivery')
    assert cause['impact_duration_ms']==6
    assert not any(c['root_cause_id']=='ipc_worker_running' for c in result['causes'])
    assert any(d.get('query_plan',{}).get('action')=='query_ipc_service_lifecycle' for d in result['diagnostics'])


@pytest.mark.parametrize('family,stage,association,extra,key',[
    ('presentation','gpu','submission_fence_identity',dict(fence_id='fence-a'),'presentation_gpu'),
    ('input','input_queue','event_frame_identity',dict(event_id='event-a'),'input_input_queue')])
def test_gpu_and_input_need_frame_identity_and_have_independent_tracks(family,stage,association,extra,key):
    _,_,raw=fixture('postAndWait','sleep')
    raw['scenario_records']=[linked(family,identity='frame-a',frame_id=42,association=association,
        stages=[dict(kind=stage,start_ns=2*MS,end_ns=12*MS)],**extra)]
    f=finding(raw);f['scope']['do_frame_vsync_id']=42
    causes=roots(f);assert causes[key]['impact_duration_ms']==10
    chart=mark_explanations(dict(tracks=[],evidence_events=[]),0,20*MS,list(causes.values()))
    assert chart['tracks'][0]['thread_key'].startswith('explanation:')
    assert chart['tracks'][0]['thread_key']!='10'
    f['scope']['do_frame_vsync_id']=43
    assert key not in roots(f)


def test_gc_requires_an_actual_pause_of_the_critical_thread():
    _,_,raw=fixture('postAndWait','sleep')
    raw['scenario_records']=[linked('runtime',kind='stop_the_world',affected_tids=[10],start_ns=3*MS,end_ns=13*MS)]
    assert roots(finding(raw))['runtime_gc_pause']['impact_duration_ms']==10
    raw['scenario_records'][0]['kind']='concurrent_gc'
    assert 'runtime_gc_pause' not in roots(finding(raw))


@pytest.mark.parametrize('kind,state,event,key',[
    ('thermal','running','thermal_frequency_limit','resource_thermal'),
    ('power_cap','running','power_frequency_limit','resource_power_cap'),
    ('cpu_quota','runnable','cgroup_cpu_throttled','resource_cpu_quota')])
def test_resource_limits_require_typed_events_and_thread_or_cpu_overlap(kind,state,event,key):
    _,_,raw=fixture('work',state)
    raw['scenario_records']=[linked('resource_limit',kind=kind,evidence_kind=event,start_ns=2*MS,
        end_ns=12*MS,cpus=[0],frequency_cap=1000,reference_frequency=2000)]
    assert roots(finding(raw))[key]['impact_duration_ms']==10
    raw['scenario_records'][0]['evidence_kind']='cpu_frequency'
    assert key not in roots(finding(raw))
    raw['scenario_records'][0]['evidence_kind']=event;raw['scenario_records'][0]['cpus']=[1]
    if kind!='cpu_quota':assert key not in roots(finding(raw))


def test_new_explanations_do_not_rewrite_primary_or_startup_statistics():
    row,facts,raw=fixture('JSON.parse','running');f=finding(raw)
    first=analyze_observation(f,f['result'])[0][0]
    f['hypotheses']=[first]
    wrapper=runpy.run_path(str(Path(__file__).with_name('test_vnext_frame_mechanisms.py')))['_result']
    frame=adapt(wrapper(f))['frame']['items'][0]
    assert frame['target']['root_cause']=='JSON.parse高负载'
    assert frame['target']['analysis_results'][0]['root_cause']=='JSON.parse高负载'
    assert [item['root_cause'] for item in frame['target']['analysis_results']]==['JSON.parse高负载']
    before=deepcopy(row)
    explain_startup(row,facts)
    assert row['flow_analysis']==before['flow_analysis'] and row['time_budget']==before['time_budget']
    assert row['supplementary_explanations'][0]['root_cause']=='JSON解析耗时'


def test_unknown_placeholder_is_removed_when_supported_explanation_exists():
    _,_,raw=fixture('JSON.parse','running');f=finding(raw)
    first=dict(mechanism='unknown',status='insufficient',reason='legacy')
    f['hypotheses']=[first]
    wrapper=runpy.run_path(str(Path(__file__).with_name('test_vnext_frame_mechanisms.py')))['_result']
    frame=adapt(wrapper(f))['frame']['items'][0]
    assert frame['target']['root_cause']=='JSON解析耗时'
    assert frame['target']['analysis_results'][0]['root_cause']=='JSON解析耗时'
    assert frame['target']['analysis_results'][0]['rank']==1
    assert all(item['root_cause']!='原因待确认' for item in frame['target']['analysis_results'])


def test_append_is_idempotent_and_preserves_original_object():
    first=dict(root_cause='供给不足',root_cause_id='cpu_supply',rank=1,evidence='original')
    new=dict(root_cause='JSON解析耗时',root_cause_id='json_parse',rank=99,evidence='more')
    result=append_explanations([first],[new,new])
    assert result[0] is first and result[0]==first and result[1]['rank']==2
    assert append_explanations(result,[new])==result


def test_unknown_placeholder_retained_without_valid_supplement():
    first=dict(root_cause='原因未明确',root_cause_id='unknown',rank=1)
    assert append_explanations([first],[])==[first]
    candidate=dict(root_cause='候选机制',root_cause_id='candidate',status='insufficient')
    assert append_explanations([first],[candidate])[0] is first


def test_supplements_replace_only_unknown_placeholder_without_mutation():
    first=dict(root_cause='原因未明确',root_cause_id='unknown',rank=1)
    causes=[dict(root_cause='图片解码',root_cause_id='decode'),
            dict(root_cause='shader编译',root_cause_id='shader')]
    result=append_explanations([first],causes)
    assert [item['root_cause'] for item in result]==['图片解码','shader编译']
    assert [item['rank'] for item in result]==[1,2]
    assert first['rank']==1 and all('rank' not in item for item in causes)
    assert append_explanations(result,causes)==result


def test_constraints_exclude_additional_investigations():
    _,_,raw=fixture();f=finding(raw)
    f['constraints']=dict(exclude_mechanisms=['json_parse'])
    assert 'json_parse' not in roots(f)
    f['constraints']=dict(allowed_thread_ids=[20])
    assert not investigate(f)['causes']


@pytest.mark.parametrize('marker',['S','F','C'])
def test_non_stack_marker_is_never_reconstructed_as_a_call(marker):
    _,_,raw=fixture('JSON.parse','running')
    raw['functions']['10'][0]['marker_type']=marker
    result=investigate(finding(raw))
    assert not result['causes']


def test_proven_wakeup_blocker_gets_the_same_database_explanation():
    row,facts=runpy.run_path(str(Path(__file__).with_name('test_startup_wait_analysis.py')))['fixture']()
    raw=facts['_trace_snapshot'];raw['functions']['20'][0]['name']='sqlite3_step'
    f=finding(raw)
    original=deepcopy(analyze_observation(f,f['result'])[0][0])
    assert original['mechanism']=='sleep_dependency'
    assert roots(f)['blocker_database_query']['impact_duration_ms']==20
    assert analyze_observation(f,f['result'])[0][0]==original


def test_disjoint_worker_intervals_survive_blocker_merge():
    from perfsage.trace_pipeline_vnext import _merge_interval_results
    _,_,raw=fixture('ffrt::wait','sleep');raw['scenario_records']=[task()]
    results=query_snapshot(raw,[dict(thread_id=10,start_time_us=a,end_time_us=b)
        for a,b in [(8000,10000),(16000,20000)]],'python')
    merged=_merge_interval_results(results)
    causes=roots(dict(finding(raw),result=merged))
    assert causes['task_worker_running']['impact_duration_ms']==6


def test_worker_chart_only_inserts_proven_synchronous_slices():
    _,_,raw=fixture('ffrt::wait','sleep');raw['scenario_records']=[task()]
    raw['functions']['20'][0]['name']='JSON.parse'
    causes=list(roots(finding(raw)).values())
    chart=mark_explanations(dict(tracks=[],evidence_events=[]),0,20*MS,causes)
    worker=next(track for track in chart['tracks'] if track['thread_key']=='20')
    assert [event['name'] for event in worker['events']]==['JSON.parse']
    assert worker['events'][0]['start_ms']==8
    assert mark_explanations(chart,0,20*MS,causes)==chart


@pytest.mark.parametrize('refs',[[],[True],[''],[0]])
def test_linked_records_require_actual_event_references(refs):
    _,_,raw=fixture('ffrt::wait','sleep')
    record=task();record['evidence_refs']=refs;raw['scenario_records']=[record]
    result=investigate(finding(raw))
    assert not any(c['root_cause_id'].startswith('task_') for c in result['causes'])


def test_reused_thread_identity_cannot_be_merged_into_an_explanation():
    _,_,raw=fixture();f=finding(raw)
    f['result']['thread_identity']=dict(status='multiple_incarnations')
    result=investigate(f)
    assert not result['causes']
    assert result['diagnostics'][0]['reason']=='thread_identity_ambiguous'


def test_startup_supplement_query_failure_preserves_original_results(monkeypatch):
    row,facts,_=fixture();before=deepcopy(row)
    def fail(*args,**kwargs):raise ValueError('missing evidence')
    monkeypatch.setattr('perfsage.trace_pipeline_vnext.query_snapshot',fail)
    explain_startup(row,facts)
    assert row['flow_analysis']==before['flow_analysis']
    assert row['time_budget']==before['time_budget']
    assert row['explanation_audit']['diagnostics'][0]['reason']=='startup_explanation_query_failed'
