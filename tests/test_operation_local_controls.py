"""Local controls use verified stage windows, never synthetic frame pairs."""
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from perfsage.vnext.operation_summary_tools import evidence_tools
from perfsage.vnext.summary_lock_work import lock_group_facts


def test_followup_selection_keeps_its_own_validator_under_graph(monkeypatch):
    from perfsage.vnext import summary_agent, operation_summary_followup

    async def select(settings,prompt,evidence,check,**options):
        assert evidence==[{'ref':'q1'}]
        assert 'agent_validator' not in options and 'graph_repair_tokens' not in options
        return dict(requests=['q1','q1'])
    monkeypatch.setattr(summary_agent,'request_operation_json',select)
    assert operation_summary_followup.choose_requests(
        dict(operation_harness='langgraph'),'', [dict(ref='q1')],lambda:None)==['q1']


def test_native_stage_search_and_lock_drilldown_without_saved_frames(tmp_path):
    from perfsage import native_unit
    from test_native_small_lock_wait import wait_trace
    from test_native_parallel_1_sources_scopes import _config

    sources={}
    for sid,lock_ms in [('target',8),('baseline',3)]:
        folder=tmp_path/sid
        folder.mkdir()
        trace=wait_trace(folder,'text_ftrace',lock_ms)
        sources[sid]=dict(source_id=sid,side=sid,path=str(trace),format='text_ftrace',platform='aosp')
    stage=dict(index=0,windows={sid:[990000000,1110000000] for sid in sources})
    run=dict(status='comparable',execution_id='1',paired_sources={sid:sid for sid in sources},stages=[stage])
    inputs=SimpleNamespace(configuration=dict(_config(),frame_platform='aosp'),sources=sources,
        borrow=lambda ids,check:nullcontext(sources),execute_catalogue=native_unit.execute)
    row=dict(app_name='com.example.app',operation_evidence=dict(execution_flow=dict(executions=[run])))
    tools,_=evidence_tools(row,{},[],{},lambda:None,inputs,saved_frames={},discovery=True)
    read={t.__name__:t for t in tools}
    series=read['compare_frame_series'](['postAndWait'],execution_id='1',stage_index=0)
    waits={}
    for result in series['results']:
        fact=result['evidence']
        assert fact['comparison']=='independent'
        example,=fact['examples']
        detail=read['inspect_frame_window'](example['observation_id'],'lock')
        waits[fact['side']]=detail['results'][0]['evidence']['detail']['wait_ns']
    assert waits==dict(target=8000000,baseline=3000000)


@pytest.mark.parametrize('platform,code',[('aosp',1),('harmony',2),('guest',1)])
def test_search_without_baseline_anchor_and_read_selected_window(monkeypatch,platform,code):
    from perfsage.vnext import operation_series, operation_resources

    stage=dict(index=2,windows={'a':(10,40),'b':(100,130)})
    run=dict(execution_id='1',status='comparable',paired_sources={'target':'a','baseline':'b'},stages=[stage])
    row=dict(app_name='app',operation_evidence=dict(execution_flow=dict(executions=[run])))
    calls=[]
    def catalogue(request,cancelled):
        sid=request['source']['source_id']
        lo,hi=stage['windows'][sid]
        assert (request['start_ns'],request['end_ns'])==(lo,hi)
        return dict(scan_complete=True,sequences=[dict(thread_id=5,frames=[
            [20,lo,lo+10,int(sid=='a'),0,0,code],[21,lo+10,hi,0,0,0,code],
            [22,hi-1,hi+1,0,0,0,code],[23,hi,hi+1,0,0,0,code]])])
    def measure(inputs,app,requests,check):
        (sid,queries),=requests.items()
        calls.append((sid,len(queries)))
        records={}
        for q in queries:
            f,=q['frames']
            if f.get('lock_detail'):
                assert sid=='b' and (q['start_ns'],q['end_ns'])==(100,110)
                sample=dict(scheduler=dict(covered_ns=10),families={},lock_observations=[
                    dict(thread_id=8,waiting_thread_id=5,owner_source='wakeup_edge',wait_ns=4)])
            else:
                sample=dict(points=dict(draw=dict(scan_complete=True,observed_calls=int(q['id']=='0'),
                    exclusive_running_ns=3)))
            records[q['id']]=dict(frames=[sample])
        return {sid:records},{sid:{}}
    monkeypatch.setattr(operation_series,'_measure_windows',measure)
    monkeypatch.setattr(operation_resources,'_measure_windows',measure)
    inputs=SimpleNamespace(configuration=dict(frame_platform=platform),execute_catalogue=catalogue,
        sources={s:dict(source_id=s) for s in ('a','b')},borrow=lambda ids,check:nullcontext({s:dict(source_id=s) for s in ids}))
    facts={}
    def build():
        tools,inventory=evidence_tools(row,{},[],facts,lambda:None,inputs,saved_frames={},discovery=True)
        return {t.__name__:t for t in tools},inventory
    tools,inventory=build()
    scope,=inventory['comparable_stages']
    search=tools['compare_frame_series']
    assert search(['draw'],execution_id='2',stage_index=2)['status']=='unverified_stage'
    result=search(['draw'],**scope)
    assert calls==[('a',2),('b',2)]
    baseline=result['results'][1]['evidence']
    assert baseline['platform']==platform and baseline['comparison']=='independent'
    assert baseline['selected']=='2 帧' and baseline['observed']=='1 帧'
    sample,=baseline['examples']
    assert sample['detection_state']==0
    deep=tools['inspect_frame_window'](sample['observation_id'],'lock')
    assert 'paired_baseline' not in deep
    assert deep['window']['evidence']['stage_index']==2
    assert deep['results'][0]['evidence']['detail']['owner_source']=='wakeup_edge'
    run['status']='unverified'
    assert 'compare_frame_series' not in build()[0]


def test_lock_facts_retain_scheduling_coverage_and_provenance():
    def work(begin,runnable):
        return dict(interval_ns=(begin,begin+3000000),elapsed_ns=3000000,running_ns=1000000,
                    runnable_ns=runnable,scheduler_complete=True,frequency_khz=1000000)
    side=dict(vsync_id=1,thread_id=5,holder_tid=8,holder_source='contention_payload',
              source_id='a',lock_interval=(0,8000000),wait_ns=8000000)
    calls=dict(name='bind',target=[work(0,2000000),work(4000000,2000000)],
               baseline=[work(0,1000000),work(4000000,1000000)])
    sample=dict(comparison_id='p',delta_ns=1000000,target=side,baseline=dict(side,source_id='b',wait_ns=7000000),
                work=[calls])
    group=dict(kind='monitor',wait_site='wait',holder_site='worker',topic='lock',samples=[sample],representative='p')
    fact,=lock_group_facts([group])
    assert fact['target']['holder_source']=='contention_payload'
    assert fact['work'][0]['runnable_difference']=='+2.000 ms'
    assert fact['work'][0]['running_difference']=='+0.000 ms'
    calls['target'][1]['scheduler_complete']=False
    assert 'runnable_difference' not in next(lock_group_facts([group]))['work'][0]
    calls['target'][1]=work(1000,2000000)
    assert 'runnable_difference' not in next(lock_group_facts([group]))['work'][0]


def test_local_control_is_not_a_pair_and_priority_event_is_not_a_donor():
    pytest.importorskip('langgraph.graph')
    from perfsage.vnext.operation_graph import _check_finding, _chart_context, _chart_copy_issue
    facts={'T1': dict(side='baseline',comparison='independent',scope='stage_frame_series',function='draw'),
           'T2': dict(side='target',family='lock',detail=dict(thread_id=15,owner_source='wakeup_edge',
               peer_priority_observations=[dict(source='sched_pi_setprio',priority=100)]))}
    finding=dict(refs=list(facts),examples=[1],basis='paired')
    assert _check_finding(finding,facts,{1:dict(status='normal',baseline=2)})[0]=='basis'
    row=_chart_context(dict(refs=list(facts),difference_category='锁阻塞'),facts,{})
    assert row['量测']['T2']['锁对照依据']['detail']['thread_id']==15
    assert _chart_copy_issue('对端继承了主线程的优先级',row)
    assert not _chart_copy_issue('无法证明对端继承了主线程的优先级',row)
    assert not _chart_copy_issue('对端优先级发生变化，来源未确认。',row)


@pytest.mark.parametrize(('format','platform','owner'),[
    ('text_ftrace','aosp','contention_payload'),('text_ftrace','aosp','wakeup_edge'),
    ('openharmony_sys','guest','wakeup_edge')])
def test_native_lock_window_keeps_owner_source_and_scheduler_scope(tmp_path,format,platform,owner):
    from test_native_small_lock_wait import wait_trace
    from test_native_parallel_1_sources_scopes import _config

    path=wait_trace(tmp_path,format,8)
    if platform=='aosp':
        # Java's reported ID is not a Linux TID. Only the explicit ART payload binds the owner.
        data=path.read_text(encoding='utf8')
        if owner=='contention_payload':
            data=data.replace('monitor contention with owner Worker (200)',
                              'Lock contention on InternTable lock (owner tid: 200)')
        events=data.splitlines(True)
        index=next(i for i,line in enumerate(events) if '1.010000000:' in line)
        events.insert(index,'worker-200 (100) [001] .... 1.006000000: sched_pi_setprio: comm=worker pid=200 oldprio=120 newprio=110\n')
        path.write_text(''.join(events),encoding='utf8')
    source=dict(source_id='s',path=str(path),format=format,platform=platform)
    inputs=SimpleNamespace(configuration=dict(_config(),frame_platform=platform),
                           borrow=lambda ids,check:nullcontext({'s':source}))
    # capture() adds the SYS page clock base to each timestamp in wait_trace.
    start=2_000_000_000 if format=='openharmony_sys' else 1_000_000_000
    frame=dict(identity='f',source_id='s',side='target',jank=1,thread_id=100,
               frame_id=42,start_ns=start,end_ns=start+100_000_000)
    row=dict(app_name='com.example.app',operation_evidence=dict(comparison_ledger=dict(frames=[frame])))
    tools,_=evidence_tools(row,{},[],{},lambda:None,inputs,discovery=True)
    result=next(f for f in tools if f.__name__=='inspect_frame_window')('f','lock')
    assert result['window']['evidence']['family_total_count']==1
    edge=result['results'][0]['evidence']['detail']
    assert edge['wait_ns']==8000000 and edge['waiting_thread_id']==100
    assert edge['owner_source']==owner and edge['thread_id']==200
    if platform=='guest':
        assert 'peer_scheduler' not in edge and edge['scheduler_scope']=='host_guest_identity_unverified'
    else:
        assert edge['peer_scheduler']['running_ns']==8000000
        assert any(p['phase']=='during' and p['source']=='sched_pi_setprio' and p['priority']==110
                   for p in edge['peer_priority_observations'])


@pytest.mark.parametrize('format,platform',[('text_ftrace','aosp'),('openharmony_sys','guest')])
def test_native_lock_probe_unions_only_admitted_waits(tmp_path,format,platform):
    from test_native_small_lock_wait import wait_trace
    from test_native_parallel_1_sources_scopes import _config
    from perfsage.vnext.operation_resources import _measure_windows
    path=wait_trace(tmp_path,format,8)
    source=dict(source_id='s',path=str(path),format=format,platform=platform)
    inputs=SimpleNamespace(configuration=dict(_config(),frame_platform=platform),
                           borrow=lambda ids,check:nullcontext({'s':source}))
    start=2_000_000_000 if format=='openharmony_sys' else 1_000_000_000
    frames=[dict(observation_id=str(n),thread_id=100,start_ns=start,end_ns=start+100_000_000,
                 scheduler_only=1,lock_scan=1,lock_wait_min_ns=n) for n in (8000000,8000001)]
    window=dict(id='w',start_ns=start,end_ns=start+100_000_000,evidence_only=1,frames=frames)
    results,_=_measure_windows(inputs,'com.example.app',{'s':[window]},lambda:None)
    accepted,filtered=results['s']['w']['frames']
    assert accepted['lock_wait_groups']==[dict(group=accepted['lock_hits'][0]['group'],wait_ns=8_000_000)]
    assert not filtered['lock_wait_groups']
