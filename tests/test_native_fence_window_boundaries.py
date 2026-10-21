"""User-authorized Fence bracket and exact frame bounds through the native ABI."""
import hashlib
from pathlib import Path
import pytest
from test_native_parallel_1_sources_scopes import _execute,_source
from perfsage.vnext.native_preview_projection import project_previews
from perfsage.vnext.window_report import build_fence_window_payload


def trace(path,*,harmony=False,ipc=False,rs_id=99,render_id=99,decoy=False,fence_serial_delta=0):
    rows=[]
    names={100:'com.example.app',101:'RenderThread',200:'IPCWorker',300:'render_service',
           301:'OS_IPC',302:'CompThread_0',303:'PresentFence_0',304:'RSUniRenderThre'}
    pids={tid:100 if tid in (100,101) else 200 if tid==200 else 300 for tid in names}
    def event(ms,tid,body):
        rows.append((ms,len(rows),f'{names[tid]}-{tid} ({pids[tid]}) [{tid:03}] .... {1+ms/1000:.9f}: {body}\n'))
    def call(a,b,tid,name):
        event(a,tid,f'print: B|{pids[tid]}|{name}');event(b,tid,'print: E')
    def work(a,b,tid,name):
        event(a-.01,tid,f'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid={tid} next_prio=120')
        call(a,b,tid,name)
        call(a+.1,b-.1,tid,'shader_compile')
        event(b+.01,tid,f'sched_switch: prev_pid={tid} prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    def cycle(a,b,fence_start,serial,vsync):
        work(a,b,302,'H:ProcessComposerFrame screenId:0')
        call(a+.2,b-.2,302,f'H:CommitLayers now:{vsync},vsyncId:{vsync},size:1')
        call(a+1,a+2,302,f'H:PresentFence_0 {serial}')
        call(fence_start,fence_start+3,303,f'H:Waiting for PresentFence_0 {serial+fence_serial_delta}')
    cycle(20,40,50,1,90)
    work(55,105,100,'H:OnVsyncEvent now:1055000000' if harmony else 'Choreographer#doFrame 42')
    if not harmony:work(60,90,101,'DrawFrames 42')
    work(80,85,300,f'H:ReceiveVsync name:rs now:1080000000 vsyncId:{rs_id}')
    work(86,89,304,f'H:Render vsyncId:{render_id}')
    if ipc:
        call(75,75.2,301,'H:RSMainThread::RequestNextVSync')
        for serial,(a,b,sender,receiver,reply) in enumerate([
            (72,73,101,200,0),(74,74.5,200,301,0),(76,76.5,301,200,1),(77,77.5,200,101,1)],1):
            event(a,sender,f'binder_transaction: transaction={serial} dest_proc={pids[receiver]} dest_thread={receiver} reply={reply} flags=0')
            event(b,receiver,f'binder_transaction_received: transaction={serial}')
    if decoy:cycle(95,110,115,2,98)
    cycle(120,140,150,5,99)
    # Starts exactly at window end: excluded from strict predecessor selection.
    cycle(155,159,160,6,100)
    event(180,100,'print: C|100|tail|1')
    path.write_text(''.join(line for _,_,line in sorted(rows)),encoding='utf-8')
    return path


def analyze(tmp_path,*,window_end_ms=1160,**options):
    path=trace(tmp_path/'bracket.ftrace',**options)
    platform='harmony' if options.get('harmony') else 'guest'
    source=_source('bracket',path,platform=platform,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='bracket',kind='fence-gap',start_ms=1060,end_ms=window_end_ms,
             platform=platform,thread_id=100,refresh_hz=60,application_name='com.example.app')
    result=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    return result,project_previews(result['window_calculations'][0])


def test_guest_without_request_uses_first_composition_after_draw_end(tmp_path):
    analysis,window=analyze(tmp_path)
    decision=window['frame_decision']
    assert decision['matching_method']=='fence_frame_pipeline'
    assert decision['frame_match_paths'][0]['matching_method']=='first_composition_after_draw_end'
    assert decision['fence_boundary']['start_ns']==1050000000
    assert decision['fence_boundary']['end_ns']==1153000000
    assert {stage['role'] for stage in decision['pipeline_stages']}=={'application','render','composition'}
    # The 20ms composition remains a saved stage/preview, but is not slower
    # than this frame's 50ms main work, so it receives no separate investigation.
    expected={100:(1055000000,1105000000),101:(1060000000,1090000000)}
    assert {detail['thread_id'] for detail in window['details']}==set(expected)
    for detail in window['details']:assert (detail['start_ns'],detail['end_ns'])==expected[detail['thread_id']]
    assert all((scope['start_ns'],scope['end_ns'])==expected[scope['thread_id']] for scope in analysis['scope_findings'])
    payload=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))
    preview=payload['frame']['items'][0]['trace_evidence']['target']
    events=[event for track in preview['tracks'] if track['kind']=='slice' for event in track.get('events',[])]
    # The authorized raw-Trace view keeps original calls; boundaries are overlays.
    # Do not recreate synthetic renamed slices to satisfy the old display text.
    for marker in decision['fence_markers']:
        event=next(event for event in events if event.get('thread_id')==marker['thread_id'] and
                   event.get('source_call_index')==marker['source_call_index'])
        assert event['name']==marker['name']
        assert event['source_id']=='bracket'
        assert event['original_start_ns']==marker['original_start_ns']
        assert event['original_end_ns']==marker['original_end_ns']
        assert event['original_parent_call_index']==marker['original_parent_call_index']
    assert not any('起点边界' in event['name'] or '终点边界' in event['name'] for event in events)
    region=next(region for region in preview['interval_regions'] if region['label']=='Fence 对齐范围')
    assert preview['start_ns']+round(region['start_ms']*1e6)==decision['fence_boundary']['start_ns']
    assert preview['start_ns']+round(region['end_ms']*1e6)==decision['fence_boundary']['end_ns']
    assert any(marker['label'].startswith('Fence 对齐范围起点') for marker in preview['milestones'])
    assert any(marker['label'].startswith('Fence 对齐范围终点') for marker in preview['milestones'])
    assert decision['threshold_ns']>0


def test_window_end_inside_last_fence_keeps_its_complete_span(tmp_path):
    _,window=analyze(tmp_path,window_end_ms=1151)
    boundary=window['frame_decision']['fence_boundary']
    assert (boundary['start_ns'],boundary['end_ns'])==(1050000000,1153000000)
    assert boundary['half_open'] is True
    assert window['frame_decision']['frame_match_paths'][0]['composition']['start_ns']==1120000000


def test_wrong_fence_identity_never_selects_nearest_composition(tmp_path):
    analysis,window=analyze(tmp_path,fence_serial_delta=100)
    decision=window['frame_decision']
    assert {frame['frame_identity'] for frame in decision['candidate_frames']}=={42}
    assert decision['matching_method']=='time_window'
    assert decision['frame_match_paths']==[]
    assert decision['pipeline_stage_resolution']['gaps']
    assert any(finding['thread_id']==100 for finding in analysis['scope_findings'])


def test_same_boundary_fence_does_not_pull_in_later_composition(tmp_path):
    analysis,window=analyze(tmp_path,window_end_ms=1070)
    decision=window['frame_decision']
    assert (decision['fence_boundary']['start_ns'],decision['fence_boundary']['end_ns'])==(1050000000,1053000000)
    assert {marker['boundary_role'] for marker in decision['fence_markers']}=={'start_end','start_end_composition'}
    assert decision['frame_match_paths']==[]
    # Frame42 ends at1105ms, after this row's1070ms boundary. Preserve the
    # independently observed Fence bracket without inventing a clipped frame.
    assert decision['candidate_frames']==[] and decision['kind']=='no_frame'
    assert window['details']==[]
    assert not any(finding['thread_id']==100 for finding in analysis['scope_findings'])


def test_ipc_request_next_rs_frame_wins_over_earlier_temporal_composition(tmp_path):
    _,window=analyze(tmp_path,ipc=True,decoy=True)
    decision=window['frame_decision'];path=decision['frame_match_paths'][0]
    assert path['matching_method']=='request_next_rs_vsync'
    assert path['rs_main']['start_ns']==1080000000
    assert path['rs_render']['start_ns']==1086000000
    assert path['composition']['start_ns']==1120000000
    assert path['edges'] and path['presentation_claim'] is False
    assert {detail['thread_id'] for detail in window['details']}=={100,101}
    assert all(detail['start_ns']!=1095000000 for detail in window['details'])


@pytest.mark.parametrize('field',['rs_id','render_id'])
def test_broken_proven_next_cycle_keeps_observed_frame_without_false_pipeline(tmp_path,field):
    analysis,window=analyze(tmp_path,ipc=True,decoy=True,**{field:777})
    assert {frame['frame_identity'] for frame in window['frame_decision']['candidate_frames']}=={42}
    assert window['frame_decision']['matching_method']=='time_window'
    assert window['frame_decision']['frame_match_paths']==[]
    assert any(finding['thread_id']==100 for finding in analysis['scope_findings'])
    assert window['frame_decision']['pipeline_stage_resolution']['gaps']


def test_harmony_uses_application_and_three_rs_threads_in_exact_bounds(tmp_path):
    _,window=analyze(tmp_path,harmony=True)
    decision=window['frame_decision']
    assert {stage['role'] for stage in decision['pipeline_stages']}=={'application','rs_main','rs_render','composition'}
    assert decision['pipeline_selection']['stage_mask']==29
    expected={100:(1055000000,1105000000),300:(1080000000,1085000000),304:(1086000000,1089000000)}
    assert {detail['thread_id'] for detail in window['details']}==set(expected)
    for detail in window['details']:assert (detail['start_ns'],detail['end_ns'])==expected[detail['thread_id']]
