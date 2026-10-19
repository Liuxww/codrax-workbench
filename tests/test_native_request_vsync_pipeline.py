"""Synthetic scheduling witnesses through the production C++ entry."""
import hashlib

import pytest

from test_native_parallel_1_sources_scopes import _execute, _source
from perfsage.vnext.native_preview_projection import project_previews
from perfsage.vnext.window_report import build_fence_window_payload


def request_trace(path, *, binder=False, broken=False, unrelated=False,slow_bridge=False):
    rows=[]
    names={100:'com.example.app',101:'RenderThread',200:'IPCWorker',300:'render_service'}
    pids={100:100,101:100,200:200,300:300}
    def event(ms,tid,body):
        rows.append((ms,len(rows),f'{names[tid]}-{tid} ({pids[tid]}) [{tid:03}] .... {1+ms/1000:.9f}: {body}\n'))
    def call(a,b,tid,name):
        event(a,tid,f'print: B|{pids[tid]}|{name}');event(b,tid,'print: E')
    def running(a,b,tid):
        event(a,tid,f'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid={tid} next_prio=120')
        event(b,tid,f'sched_switch: prev_pid={tid} prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    call(0,4,100,'Choreographer#doFrame 42');running(0,4,100)
    call(1,60 if binder else 6,101,'DrawFrames 42')
    running(1,60 if binder else 6,101)
    call(41.5 if slow_bridge else 5.5,42 if slow_bridge else 50,300,'H:RSMainThread::RequestNextVSync')
    if not slow_bridge:call(5.6,49.9,300,'shader_compile')
    if not unrelated:running(41 if slow_bridge else 5,43 if slow_bridge else 51,300)
    if binder:
        for serial,(a,b,sender,receiver,reply) in enumerate([
            (2,3,101,200,0),(4,5,200,300,0),
            (51,52,300,200,1),(55,56,200,101,1)],1):
            if broken and serial==2:continue
            event(a,sender,f'binder_transaction: transaction={serial} dest_proc={pids[receiver]} dest_thread={receiver} reply={reply} flags=0')
            event(b,receiver,f'binder_transaction_received: transaction={serial}')
    else:
        running(-2,-1,200);running(-2,-1,300);running(3,40.5 if slow_bridge else 4.5,200)
        if slow_bridge:call(3.1,39.9,200,'shader_compile')
        event(2,101,'sched_wakeup: comm=IPCWorker pid=200 prio=120 target_cpu=200')
        if not broken:
            event(40 if slow_bridge else 4,200,'sched_wakeup: comm=render_service pid=300 prio=120 target_cpu=300')
        if unrelated:
            # A second activation invalidates continuity from the original wake.
            running(5,5.1,300);running(5.4,51,300)
    event(80,100,'print: C|100|tail|1')
    path.write_text(''.join(row for _,_,row in sorted(rows)),encoding='utf8')
    return path


def analyze(tmp_path,*,end=1070,**options):
    path=request_trace(tmp_path/'request.ftrace',**options)
    source=_source('request',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='request',kind='fence-gap',start_ms=1005,end_ms=end,
        application_name='com.example.app',platform='guest',refresh_hz=60)
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    return analysis,project_previews(analysis['window_calculations'][0])


@pytest.mark.parametrize('binder',[False,True])
def test_multihop_request_enters_common_root_engine(tmp_path,binder):
    analysis,window=analyze(tmp_path,binder=binder)
    decision=window['frame_decision']
    assert decision['kind']=='long_frame'
    assert decision['pipeline_selection']['stage_mask'] & 32
    path=decision['request_vsync_paths'][0]
    assert len(path['edges'])==2 and path['presentation_claim'] is False
    assert path['application_frame']['thread_id']==100
    assert any(d['thread_id']==300 and d['start_ns']<=1005500000 and
               d['end_ns']==1050000000 and d['primary_conclusion']['status']=='supported'
               for d in window['details'])
    payload=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))
    target=payload['frame']['items'][0]['target']
    assert target['root_cause'] not in ('原因未明确','原因待确认','长帧原因待确认')
    assert any(c.get('root_cause')=='shader_compile高负载' for c in target['analysis_results'])
    preview=payload['frame']['items'][0]['trace_evidence']['target']
    links=[r for r in preview['relations'] if r['evidence_id'].startswith('request-vsync:')]
    assert len(links)==2
    assert all(r['evidence_id'] in preview['selection_relations'] for r in links)
    assert {'101','200','300'} <= {str(t['thread_key']) for t in preview['tracks']}


def test_long_intermediate_ipc_work_is_not_hidden_by_short_request(tmp_path):
    analysis,window=analyze(tmp_path,slow_bridge=True)
    decision=window['frame_decision']
    assert decision['kind']=='long_frame'
    assert decision['pipeline_selection']['duration_ns']==42000000
    stage=next(d for d in window['details'] if d['thread_id']==200)
    assert (stage['start_ns'],stage['end_ns'])==(1002000000,1040000000)
    assert stage['primary_conclusion']['status']=='supported'
    request=decision['request_vsync_paths'][0]['request']
    assert request['end_ns']-request['start_ns']==500000
    target=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))['frame']['items'][0]['target']
    assert any(c.get('root_cause')=='shader_compile高负载' for c in target['analysis_results'])


@pytest.mark.parametrize('options',[dict(broken=True),dict(unrelated=True)])
def test_missing_wake_or_intervening_sleep_does_not_inherit_request(tmp_path,options):
    _,window=analyze(tmp_path,**options)
    assert window['frame_decision']['kind']=='short_frames'
    assert not window['frame_decision'].get('request_vsync_paths')
    assert 300 not in {d['thread_id'] for d in window['details']}


def test_broken_binder_chain_does_not_admit_rs_request(tmp_path):
    _,window=analyze(tmp_path,binder=True,broken=True)
    assert not window['frame_decision'].get('request_vsync_paths')
    assert 300 not in {d['thread_id'] for d in window['details']}


def test_request_at_exclusive_window_end_is_not_admitted(tmp_path):
    _,window=analyze(tmp_path,end=1005.5)
    assert not window['frame_decision'].get('request_vsync_paths')


def test_request_chain_does_not_bypass_ambiguous_render_frame(tmp_path):
    path=request_trace(tmp_path/'duplicate.ftrace')
    rows=path.read_text('utf8').splitlines(True)
    import re
    for line in list(rows):
        if 'RenderThread-101' in line and 'sched_wakeup:' not in line:
            rows.append(line.replace('RenderThread-101','RenderThread-102')
                        .replace('next_pid=101','next_pid=102').replace('prev_pid=101','prev_pid=102')
                        .replace('[101]','[102]'))
    path.write_text(''.join(sorted(rows,key=lambda line:float(re.search(r'(\d+\.\d+):',line)[1]))),encoding='utf8')
    source=_source('duplicate',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='duplicate',kind='fence-gap',start_ms=1005,end_ms=1070,
        application_name='com.example.app',platform='guest',refresh_hz=60)
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    window=analysis['window_calculations'][0]
    assert window['frame_decision']['kind']=='short_frames'
    assert 300 not in {d['thread_id'] for d in window['details']}


def test_long_window_does_not_query_or_merge_independent_frames(tmp_path):
    from test_native_pipeline_long_frame import pipeline_trace
    path=pipeline_trace(tmp_path/'frames.ftrace',[5,5],main_ms=35)
    path.write_text(path.read_text('utf8').replace('BusinessWork','OldFrameOnly',1),encoding='utf8')
    source=_source('frames',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='frames',kind='fence-gap',start_ms=1060,end_ms=1090,
        application_name='com.example.app',platform='guest',refresh_hz=60)
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    window=project_previews(analysis['window_calculations'][0]);decision=window['frame_decision']
    assert len(decision['candidate_frames'])==2
    assert decision['kind']=='long_frame' and decision['representative']['frame_identity']==41
    assert decision['conclusion_scope']=='selected_frame_and_linked_pipeline'
    assert not any(d['thread_id']==100 and d['start_ns']==1000000000 for d in window['details'])
    target=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))['frame']['items'][0]['target']
    assert all('OldFrameOnly' not in c['root_cause'] for c in target['analysis_results'])
    # Saved window-wide progress remains available in raw results, but must
    # not add a separate producer's observation to selected-frame conclusions.
    window['frame_decision']['content_submission_summaries']=[dict(
        root_cause='Unrelated producer',root_cause_id='content_submission_observed',status='observed',
        submitted_frame_count=2,evidence='whole-window progress')]
    target=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))['frame']['items'][0]['target']
    assert not any(c.get('root_cause')=='Unrelated producer' for c in target['analysis_results'])
