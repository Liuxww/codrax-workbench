"""Frame-local native evidence, without an agent or model."""
import pytest

from perfsage import native_unit
from test_native_parallel_1_sources_scopes import _config


def scan(tmp_path,rows,platform='aosp',tid=12,first=0,last=20,identity='t',anchor=None):
    trace=tmp_path/(identity+'.ftrace')
    trace.write_text(''.join(f'app-{t} (12) [{cpu:03}] .... {1+stamp/1000:.9f}: {event}\n'
                             for stamp,t,cpu,event in sorted(rows,key=lambda r:r[0])),encoding='utf8')
    bounds=dict(start_ns=1_000_000_000+first*1_000_000,end_ns=1_000_000_000+last*1_000_000)
    query=dict(schema='native-summary-frame-scan-request/1',configuration=_config(),thread_id=0,
               source=dict(source_id=identity,path=str(trace),format='text_ftrace',platform=platform),
               catalogue_application='app',**bounds,operation_resource_windows=[dict(id=identity,**bounds,
               evidence_only=1,frames=[dict(observation_id=identity,thread_id=tid,frame_depth=1,depth_anchor=anchor,**bounds)])])
    frame=native_unit.execute(query)['windows'][0]['frames'][0]
    assert frame['scheduler']['intervals']==[]
    return frame['depth']


def switch(ms,prev,state,nxt,cpu=0):
    return ms,nxt or prev,cpu,(f'sched_switch: prev_comm=app prev_pid={prev} prev_prio=120 prev_state={state} '
                               f'==> next_comm=app next_pid={nxt} next_prio=120')


def functions(count,ms,root='layout'):
    events=[switch(-1,0,'R',12),(0,12,0,'print: B|12|'+root),(20,12,0,'print: E|12'),switch(21,12,'S',0)]
    for n in range(count):
        events.extend([(1+n*5,12,0,'print: B|12|measure'),(1+n*5+ms,12,0,'print: E|12')])
    return events


def compare(t,b):
    reply=native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                   frame_depth_pairs=[dict(target=t,baseline=b)]))
    return reply['results'][t['observation_id']]


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_exclusive_count_cost_and_coverage(tmp_path,platform):
    t=scan(tmp_path,functions(3,3),platform)
    b=scan(tmp_path,functions(2,2),platform,identity='b')
    assert t['account']['marked_running_ns']==20_000_000
    assert all('call_wall_by_anchor' not in point for point in t['work']['paths'])
    assert t['account']['unexplained_ns']==0
    comparison=compare(t,b)
    assert comparison['delta']['duration_ns']==0
    rows={r['path'][-1]:r for r in comparison['functions']}
    row=rows['measure']
    assert (row['target_calls'],row['baseline_calls'])==(3,2)
    assert (row['delta_ns'],row['count_effect_ns'],row['unit_cost_effect_ns'])==(5_000_000,2_000_000,3_000_000)
    assert rows['layout']['delta_ns']==-row['delta_ns']


@pytest.mark.parametrize('platform,wrapper',[
    ('aosp','Choreographer#doFrame {}'),('guest','Choreographer#doFrame - resynced to {} in 9ms'),
    ('harmony','H:ReceiveVsync name:WM_1 now:123 vsyncId:{}')])
def test_frame_envelope_is_neither_business_work_nor_path_identity(tmp_path,platform,wrapper):
    t=scan(tmp_path,functions(3,3,wrapper.format(1689)),platform)
    b=scan(tmp_path,functions(2,2,wrapper.format(1812)),platform,identity='b')
    assert t['account']['marked_running_ns']==9_000_000
    assert t['account']['unmarked_running_ns']==11_000_000
    row,=compare(t,b)['functions']
    assert row['path']==['measure'] and row['delta_ns']==5_000_000


def test_harmony_same_path_ignores_only_declared_marker_metadata(tmp_path):
    t=scan(tmp_path,functions(3,3,'H:UIVsyncTask[timestamp:123][vsyncID:18][instanceID:1]'),'harmony')
    b=scan(tmp_path,functions(2,2,'H:UIVsyncTask[timestamp:321][vsyncID:23][instanceID:7]'),'harmony',identity='b')
    assert len(compare(t,b)['functions'])==2
    other=scan(tmp_path,functions(2,2,'H:UIVsyncTask2[timestamp:321]'),'harmony',identity='c')
    assert not compare(t,other)['functions']


def test_no_zero_imputation_or_cross_scope_alignment(tmp_path):
    t=scan(tmp_path,functions(1,3))
    b=scan(tmp_path,functions(1,3),first=2,identity='b')
    assert not compare(t,b)['functions']
    c=scan(tmp_path,functions(1,2,'other'),identity='c')
    assert not compare(t,c)['functions']
    assert compare(t,dict(b,platform='guest'))['status']=='insufficient'
    assert compare(t,dict(c,status='partial'))['status']=='insufficient'


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
def test_unmarked_run_split_excludes_named_work_and_waits(tmp_path,platform):
    events=[switch(-1,0,'R',12),switch(8,12,'S',18),
            (12,18,0,'sched_wakeup: comm=app pid=12 prio=120 target_cpu=000'),
            switch(13,18,'S',12),switch(21,12,'S',0),
            (3,12,0,'print: B|12|measure'),(6,12,0,'print: E|12')]
    q=scan(tmp_path,events,platform,anchor=dict(tid=12,frame_id=99,start_ns=1_005_000_000,end_ns=1_017_000_000))
    parts=q['work']['unmarked_by_anchor']
    assert (parts['before_ns'],parts['inside_ns'],parts['after_ns'])==(3_000_000,6_000_000,3_000_000)
    assert q['account']['unmarked_running_ns']==12_000_000
    assert q['work']['paths'][0]['call_wall_by_anchor']==dict(before_ns=2_000_000,inside_ns=1_000_000,after_ns=0)
    longest=q['work']['longest_unmarked_run']
    assert (longest['start_ns'],longest['end_ns'])==(1_013_000_000,1_020_000_000)
    assert q['wait_context']['longest']['waker_tid']==18
    assert q['wait_context']['observed_wake_ns']==q['account']['unlinked_wait_ns']==4_000_000
    assert q['account']['linked_wait_ns']==0
    clipped=scan(tmp_path,events,platform,first=9,identity='clip')
    assert not clipped['wait_context']['longest']
    assert 'unmarked_by_anchor' not in clipped['work']


def test_anchor_is_not_a_new_measurement_window(tmp_path):
    rows=[switch(-1,0,'R',12),switch(21,12,'S',0)]
    for after in (False,True):
        a=1_022_000_000 if after else 980_000_000
        result=scan(tmp_path,rows,anchor=dict(tid=12,frame_id=40,start_ns=a,end_ns=a+2_000_000))
        parts=result['work']['unmarked_by_anchor']
        assert parts['inside_ns']==0 and parts['before_ns' if after else 'after_ns']==20_000_000
        assert result['account']['duration_ns']==20_000_000


def test_unknown_scheduler_and_unmarked_running_are_not_explained(tmp_path):
    receipt=scan(tmp_path,[switch(5,0,'R',12),switch(20,12,'S',0)])
    assert receipt['status']=='partial'
    assert receipt['account']['missing_state_ns']==5_000_000
    assert receipt['account']['unmarked_running_ns']==15_000_000
    assert receipt['account']['unexplained_ns']==20_000_000


@pytest.mark.parametrize('guest',[False,True])
def test_nested_owner_chain_keeps_root_wait_only(tmp_path,guest):
    events=[]
    for cpu,tid in enumerate([12,20,30]):
        events.extend([switch(-1,0,'R',tid,cpu),switch(21,tid,'S',0,cpu)])
    for cpu,tid,owner,start,end in [(0,12,20,2,18),(1,20,30,5,15)]:
        events.extend([(start-1,tid,cpu,f'print: B|12|Lock contention on InternTable lock (owner tid: {owner})'),
            switch(start,tid,'S',0,cpu),
            (end,owner,cpu+1,f'sched_wakeup: comm=app pid={tid} prio=120 target_cpu={cpu} success=1'),
            switch(end,0,'R',tid,cpu),(end+1,tid,cpu,'print: E|12')])
    receipt=scan(tmp_path,events,platform='guest' if guest else 'aosp')
    chain=receipt['dependencies']['longest_lock_chain']
    if guest:
        assert chain['stop']=='guest_peer_not_bound' and len(chain['hops'])==1
        assert receipt['account']['linked_wait_ns']==0
    else:
        assert [h['peer_tid'] for h in chain['hops']]==[20,30]
        assert chain['hops'][1]['sampled_owner_work']['running_ns']==10_000_000
        assert receipt['account']['linked_wait_ns']==16_000_000
        assert 'wait_context' not in receipt


@pytest.mark.parametrize('platform',['guest','harmony','aosp'])
def test_wake_chain_is_observed_inside_wait_without_imputing_ownership(tmp_path,platform):
    rows=[]
    for cpu,tid in enumerate([12,20,30]):
        rows.extend([switch(-1,0,'R',tid,cpu),switch(21,tid,'S',0,cpu)])
    for cpu,tid,waker,start,end in [(0,12,20,2,18),(1,20,30,5,15)]:
        rows.extend([switch(start,tid,'S',0,cpu),
            (end,waker,cpu+1,f'sched_wakeup: comm=app pid={tid} prio=120 target_cpu={cpu} success=1'),
            switch(end,0,'R',tid,cpu)])
    rows.extend([(17,20,1,'print: B|12|FullSuspendCheck'),(19,20,1,'print: E|12'),
                 (18.1,12,0,'print: B|12|SuspendThreadByThreadId suspended'),(18.2,12,0,'print: E|12')])
    q=scan(tmp_path,rows,platform)
    chain=q['wait_context']['wake_chain']
    outer,inner=chain['hops']
    assert outer['waker_tid']==20 and inner['waker_tid']==30
    assert outer['work']['sleep_ns']==10_000_000
    assert inner['work']['running_ns']==10_000_000
    assert outer['suspend_check']['line']<outer['wake_line']<outer['caller_suspend_marker']['line']
    assert q['account']['unlinked_wait_ns']==16_000_000 and q['account']['linked_wait_ns']==0
    assert chain['stop']=='no_nested_wait'


def test_depth_projection_is_measurement_only(tmp_path):
    from perfsage.reporting import _project_codrax_reports
    from perfsage.vnext.frame_investigation import depth_measurements
    from perfsage.vnext.operation_summary import _claim_supported

    t=scan(tmp_path,functions(3,3))
    b=scan(tmp_path,functions(2,2),identity='b')
    item=dict(vsync=11,probe={'t':dict(source_id='s',depth=t)},comparison=compare(t,b))
    roster=dict(schema='frame-decisions/2',decisions={'t':item})
    single,pair=depth_measurements(roster)
    assert single['scope']=='single_side' and pair['scope']=='paired_frame'
    assert '次数贡献 2.000 ms' in pair['observation'] and '单次成本贡献 3.000 ms' in pair['observation']
    for fact in (single,pair):
        assert _claim_supported('measurement',fact) and not _claim_supported('frame_cause',fact)
    raw=dict(agent_analysis=dict(frame_decisions=roster))
    projected=_project_codrax_reports(dict(operation_comparison=dict(rows=[raw])),True,lambda _:None)
    view=projected['operation_comparison']['rows'][0]['agent_analysis']
    assert [r['text'] for r in view['depth_rows']]==[single['observation'],pair['observation']]
    assert 'frame_decisions' not in view and raw['agent_analysis']['frame_decisions'] is roster
