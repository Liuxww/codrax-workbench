import json
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext.operation_frame_work import build_frame_work_comparison


def test_frame_dependency_wait_unions_root_links_and_excludes_worker_subtime():
    def window(start, tid, length, nested, extra, *, include_lock=True):
        def link(family, owner, a, b):
            return dict(family=family, relationship=dict(waiting_thread_id=owner,
                        intervals=[dict(start_ns=start+a,end_ns=start+b)]))
        records = [link('ipc',tid,0,length), link('task',tid+1,0,nested)]
        if include_lock:
            records.append(link('lock',tid,10,nested))
        end = start+length+extra
        return dict(start_ns=start,end_ns=end,operation_scheduler=dict(covered_ns=end-start),
            operation_scheduler_intervals={'sleep_ns': [[start,end]]},
            dependency_records=records, operation_state_slices=[dict(name='postAndWait',
                sleep_ns=end-start,intervals={'sleep_ns': [[start,end]]})])

    focal = dict(in_frame=window(100,1,500,400,100))
    baseline = dict(in_frame=window(5000,2,300,150,50))
    ret = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        operation_frame_work_pairs=[dict(id='frame',focal_thread_id=1,candidate_thread_ids=[2],
            focal=focal,candidates=[baseline]),dict(id='partial',focal_thread_id=1,candidate_thread_ids=[2],
            focal=focal,candidates=[dict(in_frame=window(5000,2,300,150,50,include_lock=False))])]))
    row,partial = ret['rows']
    chain = row['dependency_chain']
    assert chain['status']=='measured' and chain['families']==['ipc','lock']
    assert [side['wait_ns'] for side in chain['sides']]==[500,300]
    assert [side['overlap_removed_ns'] for side in chain['sides']]==[390,140]
    outside = row['in_frame']['work'][0]['outside_dependency']
    assert (outside['focal_ns'],outside['max_ns'])==(100,50)
    assert partial['dependency_chain']['status']=='partial'
    assert partial['dependency_chain']['families']==['ipc']


def window(start, duration, *, running=None, slices=(), recorded=(), edges=()):
    running = duration if running is None else running
    return dict(start_ns=start, end_ns=start + duration,
                operation_scheduler=dict(covered_ns=duration, running_ns=running,
                                         runnable_ns=0, sleep_ns=duration-running, blocked_ns=0),
                operation_state_slices=list(slices), capture_points=list(recorded),
                window_points=[item['name'] for item in slices], wakeup_observations=list(edges))


def test_ipc_lifecycle_compares_whole_role_and_requires_control_observation_coverage():
    identity='transact[android.view.IWindowSession:14]'

    def observed(start, tid, count=1, service='system_server', service_ns=30):
        focal=window(start,1000)
        focal['window_points']=[identity]
        focal['operation_closed_calls']={identity:count}
        focal['dependency_records']=[]
        for index in range(count):
            request=start+index*100+10
            chain=dict(identity=identity,request_ns=request,receive_ns=request+5,
                reply_send_ns=request+5+service_ns,reply_receive_ns=request+10+service_ns,
                wake_ns=request+6+service_ns,resume_ns=request+8+service_ns,client_wait_ns=service_ns,
                worker_process_name=service,worker_tid=tid+10,
                anchor_start_ns=request-1,anchor_end_ns=request+11+service_ns)
            focal['dependency_records'].append(dict(family='ipc',operation_lifecycle=chain))
        return focal

    target=observed(100,1,2)
    baseline=observed(2000,2,2,'system_service_b',20)
    absent=window(3000,1000,recorded=[identity])
    unknown=window(4000,1000)
    unclosed=observed(5000,2,1)
    unclosed['operation_closed_calls'][identity]=2
    lost=dict(absent,trace_integrity={'status':'loss_observed'})
    requests=[dict(id=str(i),focal_thread_id=1,candidate_thread_ids=[2],
                   focal={'in_frame':target},candidates=[{'in_frame':peer}])
              for i,peer in enumerate((baseline,absent,unknown,unclosed,lost))]
    rows=native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        operation_frame_work_pairs=requests))['rows']
    exact,new,*insufficient=[row['dependency_chain']['comparisons'][0] for row in rows]
    assert exact['status']=='measured' and exact['phase']=='in_frame'
    assert exact['identity']==identity and exact['worker_process_comparison']=='different'
    assert exact['metrics']['calls']==dict(focal_ns=2,min_ns=2,max_ns=2,delta_ns=0)
    assert exact['metrics']['client_wait_ns']['delta_ns']==20
    assert exact['metrics']['service_ns']['delta_ns']==20
    assert exact['metrics']['resume_after_wake_ns']['delta_ns']==0
    assert len(exact['focal']['episodes'])==len(exact['candidates'][0]['episodes'])==2
    assert new['status']=='measured' and new['new_in_window'] is True
    assert new['candidates'][0]['status']=='not_observed_in_window'
    assert all(row['status']=='insufficient' and 'metrics' not in row for row in insufficient)

    controls = [observed(10000,2,2),observed(12000,3,2)]
    for sample in [target,*controls]:
        for site, record in zip(('relayout','focus'),sample['dependency_records'],strict=True):
            record['operation_lifecycle'].update(call_site=site,
                server_work=dict(points=[],blocked=[]))
    # A repeated parent site on the second candidate is ambiguous.
    controls[1]['dependency_records'][1]['operation_lifecycle']['call_site']='relayout'
    row, = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        operation_frame_work_pairs=[dict(id='worker-candidates',focal_thread_id=1,candidate_thread_ids=[2,3],
            focal={'in_frame':target},candidates=[{'in_frame':sample} for sample in controls])]))['rows']
    call, = row['dependency_chain']['comparisons']
    assert [(x['candidate_index'],x['call_site']) for x in call['server_pairings']]==[(0,'relayout'),(0,'focus')]


def test_native_compares_verified_lock_worker_by_lock_name():
    def observe(start, caller, owner, duration):
        work = window(start,1000)
        work['operation_scheduler_intervals']={'sleep_ns':[[start,start+duration]]}
        work['dependency_records']=[dict(family='lock',id=f'lock-{owner}',worker_tid=owner,
            worker_thread_name='worker',marker={'name':f'Lock contention on InternTable lock (owner tid: {owner})'},
            relationship=dict(waiting_thread_id=caller,intervals=[dict(start_ns=start,end_ns=start+duration)]),
            worker_results=[dict(start_ns=start,end_ns=start+duration,unknown_ns=0,
                states_ns=dict(running=duration-2,runnable=2,sleep=0,d=0,io=0))])]
        return {'in_frame':work}

    row, = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        operation_frame_work_pairs=[dict(id='lock-worker',focal_thread_id=1,candidate_thread_ids=[2],
            focal=observe(100,1,72,50),candidates=[observe(2000,2,91,30)])]))['rows']
    lock, = row['dependency_chain']['worker_dependencies']
    assert lock['status']=='measured' and lock['identity']=='InternTable lock'
    assert (lock['focal']['worker_tid'],lock['candidates'][0]['worker_tid'])==(72,91)
    assert (lock['focal']['states_ns']['running'],lock['candidates'][0]['states_ns']['running'])==(48,28)


@pytest.mark.parametrize('waker,interruption,nested', [
    (200,None,False), (300,None,False), (200,'R+',False), (200,'S',False), (200,None,True),
])
def test_operation_frame_scan_preserves_linked_ipc_reply_wake_and_recovery(tmp_path,waker,interruption,nested):
    from test_native_parallel_1_sources_scopes import _config
    app,service='com.example.app','system_server'
    names={100:app,200:service,300:'other'}
    trace=tmp_path/'binder.ftrace'
    events=[]

    def emit(ms,tid,body):
        events.append((ms,len(events),tid,body))

    def mark(ms,tid,name=None):
        emit(ms,tid,'print: E' if name is None else f'print: B|{tid}|{name}')

    def switch(ms,tid,previous,state,following):
        emit(ms,tid,f'sched_switch: prev_comm={names.get(previous,"idle")} prev_pid={previous} '
             f'prev_prio=120 prev_state={state} ==> next_comm={names.get(following,"idle")} '
             f'next_pid={following} next_prio=120')

    for tid in names:
        switch(-20,tid,0,'R',tid)
        mark(-19,tid,'identity')
        mark(-18,tid)
        switch(210,tid,tid,'S',0)
    mark(0,100,'Choreographer#doFrame 42')
    identity='transact[android.view.IWindowSession:14]'
    mark(10,100,identity)
    emit(11,100,'binder_transaction: transaction=7 dest_proc=200 dest_thread=200 reply=0 flags=0')
    switch(12,100,100,'S',0)
    emit(20,200,'binder_transaction_received: transaction=7')
    mark(25,200,'performSurfacePlacement')
    mark(40,200)
    if nested:
        emit(44,200,'binder_transaction: transaction=9 dest_proc=300 dest_thread=300 reply=0 flags=0')
        switch(45,200,200,'S',0)
        emit(47,300,'binder_transaction_received: transaction=9')
        emit(69,300,'binder_transaction: transaction=10 dest_proc=200 dest_thread=200 reply=1 flags=0')
        emit(70,300,f'sched_wakeup: comm={service} pid=200 prio=120 target_cpu=1 success=1')
        switch(71,200,0,'R',200)
        emit(72,200,'binder_transaction_received: transaction=10')
    emit(95,200,'binder_transaction: transaction=8 dest_proc=100 dest_thread=100 reply=1 flags=0')
    emit(96,waker,f'sched_wakeup: comm={app} pid=100 prio=120 target_cpu=0 success=1')
    switch(97,100,0,'R',100)
    if interruption:
        switch(98,100,100,interruption,0)
        if interruption=='S':
            emit(98.5,200,f'sched_wakeup: comm={app} pid=100 prio=120 target_cpu=0 success=1')
        switch(99,100,0,'R',100)
    emit(101,100,'binder_transaction_received: transaction=8')
    mark(110,100)
    mark(200,100)
    trace.write_text(''.join(
        f'{names[tid]}-{tid} ({tid}) [{(tid//100)-1:03}] .... {2+ms/1000:.9f}: {body}\n'
        for ms,_,tid,body in sorted(events)),encoding='utf8')
    config=_config()
    config['frame_platform']='aosp'
    start,end=1_990_000_000,2_205_000_000
    request=dict(schema='native-summary-frame-scan-request/1',
        source=dict(source_id='target',path=str(trace),platform='aosp',format='text_ftrace',side='target'),
        catalogue_application=app,configuration=config,thread_id=0,start_ns=start,end_ns=end,
        exhaustive_operation=True,operation_frame_requests=[],operation_work_frames=[
            dict(id='frame',thread_id=100,start_ns=2_000_000_000,frame_id=42,
                 stage_start_ns=start,stage_end_ns=end)])
    result=native_unit.execute(request)
    work,=result['frame_work']
    record,=[row for row in work['in_frame']['dependency_records'] if row['family']=='ipc']
    depth=native_unit.execute(dict(schema=request['schema'],source=request['source'],configuration=config,
        thread_id=0,catalogue_application=app,start_ns=start,end_ns=end,
        operation_resource_windows=[dict(id='t',start_ns=start,end_ns=end,evidence_only=1,
            frames=[dict(observation_id='t',thread_id=100,start_ns=2_000_000_000,end_ns=2_200_000_000,frame_depth=1)])]
        ))['windows'][0]['frames'][0]['depth']
    ipc=depth['dependencies']['ipc']
    for platform in ('guest','host','harmony'):
        other=native_unit.execute(dict(schema=request['schema'],source=dict(request['source'],platform=platform),
            configuration=dict(config,frame_platform='harmony' if platform=='host' else platform),
            thread_id=0,catalogue_application=app,
            start_ns=start,end_ns=end,operation_resource_windows=[dict(id='t',start_ns=start,end_ns=end,
                evidence_only=1,frames=[dict(observation_id='t',thread_id=100,start_ns=2_000_000_000,
                end_ns=2_200_000_000,frame_depth=1)])]))['windows'][0]['frames'][0]['depth']
        checked=other['dependencies']['ipc']
        assert checked['linked_calls']==ipc['linked_calls']
        assert other['account']['linked_wait_ns']==depth['account']['linked_wait_ns']
        if platform!='harmony':
            assert checked['scope']=='same_trace'
            if checked['linked_calls']:
                assert checked['largest_wait']['service'] is None
                if nested:assert checked['largest_wait']['server_work']['downstream_wait_ns']==25_000_000
    if waker==200 and interruption!='S':
        assert (ipc['queue_ns'],ipc['service_ns'],ipc['reply_ns'])==(9_000_000,75_000_000,6_000_000)
        assert depth['account']['linked_wait_ns']==84_000_000
        if nested:assert ipc['largest_wait']['server_work']['downstream_wait_ns']==25_000_000
    else:
        assert ipc['linked_calls']==0 and depth['account']['linked_wait_ns']==0
    query=dict(id='query',caller_tid=100,start_ns=work['in_frame']['start_ns'],
               end_ns=work['in_frame']['end_ns'],request_ns=2_011_000_000)
    independent=native_unit.execute(dict(
        {key:request[key] for key in ('schema','source','configuration','thread_id','start_ns','end_ns')},
        operation_binder_downstream_requests=[query]))
    assert independent['schema']=='native-operation-binder-downstream/1'
    answer,=independent['rows']
    assert answer['id']=='query'
    if waker!=200 or interruption=='S':
        assert 'operation_lifecycle' not in record
        assert answer['status']=='outer_call_unverified'
        return
    chain=record['operation_lifecycle']
    assert chain['identity']==identity and chain['worker_tid']==200
    assert chain['client_wait_ns']==84_000_000
    assert [chain[key] for key in ('request_ns','receive_ns','reply_send_ns','wake_ns','resume_ns','reply_receive_ns')]==[
        2_011_000_000,2_020_000_000,2_095_000_000,2_096_000_000,2_097_000_000,2_101_000_000]
    assert len(chain['source_positions'])==4 and chain['wake_source_line']!=chain['resume_source_line']
    work=chain['server_work']
    assert work['running_ns']==(49_000_000 if nested else 75_000_000) and work['blocked']==[]
    assert (work['runnable_ns'],work['sleep_ns'],work['blocked_ns'])==(
        (1_000_000,25_000_000,0) if nested else (0,0,0))
    if nested:
        assert work['nested_ipc']['observed_wait_ns']==25_000_000
        call,=work['nested_ipc']['episodes']
        assert call['worker_tid']==300 and len(call['source_positions'])==4
        assert answer['status']=='measured' and answer['nested_ipc']==work['nested_ipc']
        deferred=native_unit.execute(dict(request,defer_binder_downstream=True))
        deferred_work,=deferred['frame_work']
        deferred_record,=[row for row in deferred_work['in_frame']['dependency_records'] if row['family']=='ipc']
        assert deferred_record['operation_lifecycle']['server_work']=={
            key:value for key,value in work.items() if key!='nested_ipc'}
    else:
        assert 'nested_ipc' not in work
        assert answer['status']=='no_server_wait'
    point,=work['points']
    assert (point['name'],point['running_ns'])==('performSurfacePlacement',15_000_000)


def test_native_compares_every_admitted_control_and_preserves_net_delta():
    points = [
        dict(name=name, running_ns=duration, runnable_ns=0, sleep_ns=0, blocked_ns=0,
             intervals=dict(running_ns=[(start, start + duration)]))
        for name, start, duration in [('layout', 100, 1014000), ('measure', 1014100, 691000)]
    ]
    focal = window(100, 20000000, slices=points)
    focal['operation_closed_calls'] = dict(layout=1, measure=2)
    baselines = [window(100, duration, recorded=['measure', 'layout'])
                 for duration in [19720000, 19724000]]
    for reference in baselines:
        reference['operation_closed_calls'] = {}
    result = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        operation_frame_work_pairs=[
            dict(id='4206', focal=dict(in_frame=focal), candidates=[dict(in_frame=w) for w in baselines]),
            dict(id='missing', focal=dict(in_frame=focal), candidates=[dict(in_frame=baselines[0]), {}]),
        ]))['rows']
    measured = result[0]['in_frame']
    assert measured['duration']['delta_ns'] == 278000
    assert [(p['name'], p['kind'], p['delta_ns']) for p in measured['work']] == [
        ('layout', 'new_in_window', 1014000), ('measure', 'new_in_window', 691000)]
    assert [(p['name'], p['sample_count'], p['delta_count']) for p in measured['closed_calls']] == [
        ('layout', 2, 1), ('measure', 2, 2)]
    missing = result[1]['in_frame']
    assert missing['status'] == 'candidate_window_missing'
    assert missing['expected_sample_count'] == 2
    assert missing['duration']['sample_count'] == 1
    assert all(p['kind'] == 'observed_only' for p in missing['work'])


def test_work_stage_binds_both_directions_and_keeps_wakeup_gap(tmp_path,monkeypatch):
    sources = {'a': dict(side='target'), 'b': dict(side='baseline')}
    frames = {
        'a-observation': dict(source_id='a', thread_id=10, start_ns=300000000, end_ns=330000000, vsync_id=2236),
        'b-observation': dict(source_id='b', thread_id=20, start_ns=320000000, end_ns=325000000, vsync_id=2763),
    }
    reviews = [
        dict(observation_id=identity, execution_id='execution', side=sources[row['source_id']]['side'],
             frame_id=row['vsync_id'], decision='retain', admitted=[dict(
                 frame_id=peer['vsync_id'], thread_id=peer['thread_id'], start_ns=peer['start_ns'],
                 end_ns=peer['end_ns'], state=1)])
        for (identity, row), peer in zip(frames.items(), reversed(frames.values()))
    ]
    bounds = {'a': (100000000, 400000000), 'b': (100000000, 400000000)}
    plan = SimpleNamespace(directory=tmp_path, rows=frames, sources=sources, frame=frames.__getitem__,
        input_sha256='frozen-operation',
        admitted_stages=[dict(execution_id='execution', index=2, windows=bounds)],
        application_review_threads={'a': 10, 'b': 20})
    (tmp_path / 'operation-frame-candidate-review.json').write_text(
        json.dumps(dict(input_sha256=plan.input_sha256, rows=reviews)), encoding='utf8')
    wake = dict(start_ns=150000000, end_ns=300204000, waker_tid=23, waker_name='play_thread_1_p',
                state_source_line=5, wakeup_source_line=50)
    saved = {
        ('a', 10, 300000000, 2236, *bounds['a']): dict(state=1, in_frame=window(300000000, 30000000)),
        ('b', 20, 320000000, 2763, *bounds['b']): dict(state=1, in_frame=window(320000000, 5000000),
            before_frame=window(150000000, 170000000, running=19800000, edges=[wake])),
    }
    result = build_frame_work_comparison(plan, lambda: None, saved_work=saved)
    target, baseline = result['rows']
    assert target['reciprocal_pair'] == baseline['reciprocal_pair']
    assert target['reference_only_for_count'] and baseline['reference_only_for_count']
    assert target['comparison']['in_frame']['duration']['delta_ns'] == 25000000
    assert baseline['comparison']['before_frame']['wake_closed_wait']['focal_ns'] == 150204000
    wakes = [item for item in result['focus_windows'] if item['reason'] == 'closing_wakeup_origin_unconfirmed']
    assert len(wakes) == 1 and wakes[0]['evidence']['waker_tid'] == 23

    from perfsage.vnext import operation_frame_work
    sources['a']['source_id']='a'
    sources['b']['source_id']='b'
    plan.operation=dict(app_name='app')
    plan.operation_configuration={}
    calls=[]

    def capture(source, configuration, application, start, end, scratch, *, work_frames, **options):
        sid=source['source_id']
        calls.append(sid)
        return dict(status='measured',frame_work=[dict(saved[(sid,r['thread_id'],r['start_ns'],r['frame_id'],*bounds[sid])],
            id=r['id']) for r in work_frames])

    monkeypatch.setattr(operation_frame_work,'investigate_capture',capture)
    first=build_frame_work_comparison(plan,lambda:None)
    assert calls == ['a','b']
    calls.clear()
    assert build_frame_work_comparison(plan,lambda:None,previous_work=first) == first
    assert calls == []
    different=dict(first,source_windows=dict(first['source_windows'], b=[bounds['b'][0]+1,bounds['b'][1]]))
    assert build_frame_work_comparison(plan,lambda:None,previous_work=different) == first
    assert calls == ['b']


def test_milestone_comparison_requires_same_window_and_full_scheduler_coverage():
    def milestone(start, duration, running, *, window_name='MainActivity', complete=True):
        sample = window(start, duration, running=running)
        if not complete:
            sample['operation_scheduler']['covered_ns'] -= 1000
            sample['operation_scheduler']['sleep_ns'] -= 1000
        return dict(milestones={'layout_to_draw': dict(sample, window=window_name, status='observed')})

    focal = milestone(100_000, 100_000, 80_000)
    baseline = milestone(1000_000, 70_000, 50_000)
    alternatives = [
        ('measured', [baseline, milestone(5000_000, 61_000, 45_000)]),
        ('partial_scheduler', [milestone(1000_000, 70_000, 50_000, complete=False)]),
        ('candidate_milestone_unavailable', [milestone(1000_000, 70_000, 50_000, window_name='OtherActivity')]),
    ]
    result = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        operation_frame_work_pairs=[dict(id=status, focal=focal, candidates=controls)
                                    for status, controls in alternatives]))
    observed, incomplete, mismatch = [row['milestones'][0] for row in result['rows']]
    assert observed['status'] == 'measured'
    assert observed['duration'] == dict(focal_ns=100_000,sample_count=2,min_ns=61_000,max_ns=70_000,mean_ns=65_000,delta_ns=35_000)
    assert observed['scheduler']['running_ns']['max_ns'] == 50_000
    assert observed['focal']['start_ns'] == 100_000
    assert [item['start_ns'] for item in observed['candidates']] == [1000_000,5000_000]
    assert incomplete['status'] == 'partial_scheduler'
    assert 'scheduler' not in incomplete
    assert incomplete['scheduler_bounds']['running_ns'] == dict(focal_observed_ns=80_000,focal_uncovered_ns=0,
        candidate_lower_ns=50_000,candidate_upper_ns=51_000,delta_lower_ns=29_000,delta_upper_ns=30_000)
    assert mismatch['status'] == 'candidate_milestone_unavailable'
    assert 'duration' not in mismatch


def test_work_stage_uses_reviewed_marker_without_replacing_observation_span(tmp_path):
    lo,hi = 10_000,400_000
    frames = {'observed': dict(source_id='target',thread_id=10,start_ns=100_000,end_ns=200_000,vsync_id=4)}
    plan = SimpleNamespace(directory=tmp_path, rows=frames, frame=frames.__getitem__,
        sources={'target':dict(side='target'),'baseline':dict(side='baseline')},
        admitted_stages=[dict(execution_id='run',index=0,windows={'target':(lo,hi),'baseline':(lo,hi)})])
    review = dict(observation_id='observed', execution_id='run', side='target', frame_id=4, decision='retain',
        focal_start_ns=150_000, focal_end_ns=200_000, focal_thread_id=10,
        admitted=[dict(frame_id=7,thread_id=20,start_ns=220_000,end_ns=260_000,state=0)])

    def measured(start,end,running):
        return dict(window(start,end-start,running=running), status='observed', window='MainActivity',
                    start_point='layout', end_point='draw-VRI[MainActivity]', start_line=1, end_line=2,
                    line_basis='measurement_input')

    saved = {
        ('target',10,150_000,4,lo,hi):dict(state=1, in_frame=window(150_000,50_000),
            milestones={'layout_to_draw':measured(160_000,190_000,25_000)}),
        ('baseline',20,220_000,7,lo,hi):dict(state=0, in_frame=window(220_000,40_000),
            milestones={'layout_to_draw':measured(230_000,250_000,15_000)}),
    }
    result=build_frame_work_comparison(plan, lambda:None, frame_reviews=[review], saved_work=saved)
    focal=result['rows'][0]['focal']
    assert (focal['observation_id'],focal['start_ns'],focal['end_ns']) == ('observed',100_000,200_000)
    milestone,=result['rows'][0]['comparison']['milestones']
    assert milestone['duration']['delta_ns']==10_000
    assert [(x['source_id'],x['start_ns'],x['end_ns']) for x in result['focus_windows']
            if x['reason']=='aligned_frame_milestone'] == [('target',160_000,190_000),('baseline',230_000,250_000)]

    mismatch=dict(review,focal_thread_id=99)
    rejected=build_frame_work_comparison(plan, lambda:None, frame_reviews=[mismatch], saved_work=saved)['rows'][0]
    assert rejected['focal']['gap']=='reviewed_focal_scope_mismatch'
    assert 'comparison' not in rejected


@pytest.mark.parametrize('width,minimum',[
    (50_000_000,500_000),(50_001_000,501_000),(100_000_000,1_000_000),(250_000_000,1_000_000)])
def test_frame_detail_min_uses_full_frame_and_one_millisecond_cap(width,minimum):
    from perfsage.vnext.operation_frame_work import detail_window_min_ns

    assert detail_window_min_ns(dict(start_ns=123,end_ns=123+width))==minimum


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_native_work_scan_preserves_raw_frame_endpoint(tmp_path, platform, capfd):
    from test_native_parallel_1_sources_scopes import _config

    marker = ('H:ReceiveVsync name:WM_app dataCount: 24bytes now:10101 vsyncId:4, fd:17'
              if platform == 'harmony' else 'Choreographer#doFrame 4')
    nested = ('H:JANK_FRAME_UNFILTERED: filterType=0,skipppedFrameTime=130(ms)'
              if platform == 'harmony' else 'layout')
    app = 'com.example.app'
    prefix = f'{app}-100 (100) [000] .... '
    path = tmp_path / 'frame.ftrace'
    if platform == 'harmony':
        frame_points = (f'{prefix}1.016000000: print: B|100|{nested}\n'
                        f'{prefix}1.017000000: print: E\n')
    else:
        frame_points = (f'{prefix}1.015500000: print: B|100|traversal\n'
                        f'{prefix}1.015700000: print: B|100|layout callback crossing milestone start\n'
                        f'{prefix}1.016000000: print: B|100|layout\n'
                        f'{prefix}1.017000000: print: E\n'
                        f'{prefix}1.017050000: print: E\n'
                        f'{prefix}1.017100000: print: B|100|Lcom/example/Foo;\n'
                        f'{prefix}1.017200000: print: B|100|Lock contention on InternTable lock\n'
                        f'{prefix}1.017400000: print: E\n'
                        f'{prefix}1.017800000: print: E\n'
                        f'{prefix}1.018000000: print: B|100|draw-VRI[MainActivity]\n'
                        f'{prefix}1.018500000: print: E\n'
                        f'{prefix}1.019000000: print: E\n'
                        f'{prefix}1.019500000: print: B|100|jank_event_sync: start_ts=1005000000, end_ts=1019500000, jank_frames=9\n'
                        f'{prefix}1.019600000: print: E\n')
    path.write_text(
        f'{prefix}0.899000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm={app} next_pid=100 next_prio=120\n'
        f'{prefix}0.900000000: print: B|100|setup\n'
        f'{prefix}0.901000000: print: E\n'
        f'{prefix}1.015000000: print: B|100|{marker}\n'
        +frame_points+
        f'{prefix}1.020000000: print: E\n'
        f'{prefix}1.021000000: sched_switch: prev_comm={app} prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n'
        f'{prefix}1.040000000: print: B|100|DispatchTouchEvent type:1\n'
        f'{prefix}1.041000000: print: E\n', encoding='utf8')
    configuration = _config('jank_event_sync')
    configuration['frame_platform'] = platform
    lo, hi = 1_000_000_000, 1_030_000_000
    request = dict(schema='native-summary-frame-scan-request/1',
        source=dict(source_id='one', path=str(path), platform=platform, format='text_ftrace', side='target'),
        catalogue_application=app, configuration=configuration, thread_id=0, start_ns=lo, end_ns=hi,
        exhaustive_operation=True, operation_frame_requests=[], operation_work_frames=[
            dict(id='frame', thread_id=100, start_ns=1_015_000_000, frame_id=4,
                 stage_start_ns=lo, stage_end_ns=hi)])
    output = native_unit.execute(request)
    bounded=dict(request,operation_work_frames=[dict(request['operation_work_frames'][0],detail_min_ns=1_000_000)])
    [work_receipt]=native_unit.execute(bounded)['frame_work']
    [work_unpruned]=output['frame_work']
    assert work_receipt['in_frame']['operation_scheduler']==work_unpruned['in_frame']['operation_scheduler']
    spans=[(span[1]-span[0]) for row in work_receipt['in_frame']['operation_state_slices']
           for group in row['intervals'].values() for span in group]
    assert 1_000_000 in spans and min(spans)==1_000_000
    with native_unit.summary_fact_cache(tmp_path) as execute:
        assert execute(request, cancelled=lambda: False) == output
        assert execute(request, cancelled=lambda: False) == output
    from perfsage.vnext.summary_sources import SummarySourceInputs

    capfd.readouterr()
    inputs = SummarySourceInputs(tmp_path, dict(sources=[request['source']], config=configuration))
    base = {key:request[key] for key in ('schema','source','configuration','thread_id','start_ns','end_ns')}
    stage = dict(id=1,start_ns=lo,end_ns=hi,frames=[])
    with inputs.cached():
        behavior = inputs.execute(dict(base,operation_behavior_only=True),cancelled=lambda:False)
        assert behavior == native_unit.execute(dict(base,operation_behavior_only=True))
        assert inputs.execute(request,cancelled=lambda:False) == output
        resources = inputs.execute(dict(base,catalogue_application=app,operation_resource_windows=[stage]),
                                   cancelled=lambda:False)
        assert resources['windows'][0]['id'] == 1
    log = capfd.readouterr().err
    assert log.count('[native_summary_shared_store_build]') == 1
    assert log.count('[native_summary_fact_cache] status=hit') == 2
    assert '[native_summary_text_index] status=built' not in log
    receipt, = output['frame_work']
    assert receipt['status'] == 'measured'
    assert receipt['in_frame']['end_ns'] == 1_020_000_000
    assert receipt['in_frame']['operation_closed_calls'][nested] == 1
    milestone=receipt['milestones']['layout_to_draw']
    radar=receipt['radar_before_frame']
    if platform=='harmony':
        assert radar['status']=='radar_window_crosses_stage'
        assert milestone['status']=='platform_milestone_not_defined'
        assert 'cpu_work' not in milestone
    else:
        assert (radar['start_ns'],radar['end_ns'],radar['radar_end_ns'])==(
            1_005_000_000,1_015_000_000,1_019_500_000)
        assert radar['operation_scheduler']['running_ns']==10_000_000
        assert milestone['status']=='observed'
        assert milestone['window']=='MainActivity'
        assert (milestone['start_ns'],milestone['end_ns'])==(1_017_000_000,1_018_000_000)
        work=milestone['cpu_work']
        assert work['unmarked_running_ns']==0
        assert {point['category']:(point['running_ns'],point['closed_count']) for point in work['points']} == {
            'traversal':(250_000,0), 'other':(50_000,0),
            'class_definition':(500_000,1), 'art_contention':(200_000,1),
        }
    assert 'before_frame' not in receipt
