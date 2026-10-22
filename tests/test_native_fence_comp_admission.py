"""Fence composition investigation is independent of saved preview context.

These controlled ftrace cases exercise the actual native planning/execution
entry. A matching rebuilt library is required; collection is not ABI validation.
"""
import hashlib

import pytest

from perfsage.vnext.native_preview_projection import project_previews
from test_native_parallel_1_sources_scopes import _execute,_source


def fixture(path,main_ms=50,render_ms=30,comp_ms=80,linked=True,harmony=False,shared_render=False,
            ipc=False,harmony_render_ms=None):
    rows=[];names={100:'com.example.app',101:'RenderThread',300:'render_service',302:'CompThread_0',303:'PresentFence_0'}
    pids={100:100,101:100,300:300,302:300,303:300}
    names.update({200:'ComposerService',301:'OS_IPC',304:'RSUniRenderThre'})
    pids.update({200:200,301:300,304:300})
    def event(ms,tid,body):
        rows.append((ms,len(rows),'%s-%d (%d) [%03d] .... %.9f: %s\n'%(
            names[tid],tid,pids[tid],tid,1+ms/1000,body)))
    def call(a,b,tid,name):
        event(a,tid,'print: B|%d|%s'%(pids[tid],name));event(b,tid,'print: E')
    def work(a,b,tid,name):
        event(a-.01,tid,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=%d next_prio=120'%tid)
        call(a,b,tid,name);call(a+.1,b-.1,tid,'MeasuredWork')
        event(b+.01,tid,'sched_switch: prev_pid=%d prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120'%tid)
    def cycle(a,b,fence,serial,identity):
        work(a,b,302,'H:ProcessComposerFrame screenId:0')
        call(a+.2,b-.2,302,'H:CommitLayers now:%d,vsyncId:%d,size:1'%(identity,identity))
        call(a+1,a+2,302,'H:PresentFence_0 %d'%serial)
        call(fence,fence+3,303,'H:Waiting for PresentFence_0 %d'%(serial if linked else serial+100))
    cycle(20,40,50,1,90)
    work(55,55+main_ms,100,'H:OnVsyncEvent now:1055000000' if harmony else 'Choreographer#doFrame 42')
    if harmony:
        marshal=55+min(main_ms/2,15)
        call(marshal,marshal+.2,100,'H:MarshRSTransactionData cmdCount:1, transactionFlag:[100,7] timestamp:1055000000')
        work(110,120,300,'H:ReceiveVsync name:rs now:111 vsyncId:99')
        call(111,119,300,'H:RSMainThread::ProcessCommandUni [100,7]')
        if shared_render:work(121,181,302,'H:Render vsyncId:99')
        elif harmony_render_ms is not None:work(121,121+harmony_render_ms,304,'H:Render vsyncId:99')
    elif render_ms is not None:work(60,60+render_ms,101,'DrawFrames 42')
    if ipc:
        work(80,85,300,'H:ReceiveVsync name:rs now:1080000000 vsyncId:99')
        work(86,89,304,'H:Render vsyncId:99')
        call(61.4,61.5,301,'H:RSMainThread::RequestNextVSync')
        for serial,(a,b,sender,receiver,reply) in enumerate([
            (61,61.1,101,200,0),(61.2,61.3,200,301,0),
            (61.6,61.7,301,200,1),(61.8,61.9,200,101,1)],1):
            event(a,sender,'binder_transaction: transaction=%d dest_proc=%d dest_thread=%d reply=%d flags=0'%(
                serial,pids[receiver],receiver,reply))
            event(b,receiver,'binder_transaction_received: transaction=%d'%serial)
    comp_start=max(130 if harmony else 120,(60+render_ms+10) if render_ms is not None else 120)
    if harmony_render_ms is not None:comp_start=max(comp_start,121+harmony_render_ms+10)
    if shared_render:comp_start=190
    comp_end=comp_start+comp_ms;fence=comp_end+10
    cycle(comp_start,comp_end,fence,5,99)
    window_end=1000+fence+10
    # Begins at the requested half-open end: not a later associated stage.
    cycle(fence+10,fence+14,fence+15,6,100)
    event(fence+25,100,'print: C|100|tail|1')
    path.write_text(''.join(line for _,_,line in sorted(rows)),encoding='utf-8')
    return window_end


def run(tmp_path,*,refresh_hz=60,**options):
    path=tmp_path/'comp.ftrace';end=fixture(path,**options)
    platform='harmony' if options.get('harmony') else 'guest'
    source=_source('comp-admission',path,platform=platform,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id=source['source_id'],kind='fence-gap',start_ms=1060,end_ms=end,
             application_name='com.example.app',platform=platform,thread_id=100,refresh_hz=refresh_hz)
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    return analysis,project_previews(analysis['window_calculations'][0])


@pytest.mark.parametrize('main_ms,render_ms,comp_ms,expected,kind',[
    (50,30,80,True,'long_frame'),
    (20,12,80,True,'long_frame'), # A short main callback cannot suppress the slowest composition.
    (50,30,20,False,'long_frame'),
    (50,30,50,False,'long_frame'),
    (50,90,80,False,'long_frame'),
    (50,80,80,False,'long_frame'),
    (15,5,20,True,'long_frame'),   # One display period, below the guest's two-period threshold.
    (20,12,20,False,'short_frames'), # Equal to main: not strictly longest.
    (8,20,20,False,'short_frames'),  # Equal to render: not strictly longest.
    (8,5,16,False,'short_frames'),
    (8,5,16.666667,False,'short_frames'),
    (8,5,16.666668,True,'long_frame'),
    (20,35,30,False,'long_frame'), # Render alone is long; composition remains context.
])
def test_only_long_and_strictly_slowest_associated_composition_is_investigated(
        tmp_path,main_ms,render_ms,comp_ms,expected,kind):
    analysis,window=run(tmp_path,main_ms=main_ms,render_ms=render_ms,comp_ms=comp_ms)
    decision=window['frame_decision']
    assert decision['kind']==kind
    if expected and main_ms<33 and render_ms<33:
        assert decision['basis']=='pipeline_stage_duration'
        assert decision['pipeline_selection']['threshold_ns']==16666667
        assert decision['pipeline_selection']['trigger_duration_ns']==round(comp_ms*1000000)
        assert decision['frame_match_paths'][0]['matching_method']=='first_composition_after_draw_end'
    assert decision['frame_match_paths'], 'the excluded-stage cases still have a real pipeline association'
    assert any(stage['role']=='composition' and stage['thread_id']==302 for stage in decision['pipeline_stages'])
    assert any(detail['thread_id']==302 for detail in window['details']) is expected
    assert any(scope['thread_id']==302 for scope in analysis['scope_findings']) is expected
    raw=window['raw_trace_window']
    assert any(track['thread_id']==302 and track['kind']=='slice' and any(
        event['name']=='H:ProcessComposerFrame screenId:0' for event in track['events']) for track in raw['tracks'])
    assert any(marker['thread_id']==302 for marker in decision['fence_markers'])


def test_unlinked_composition_cannot_be_admitted_only_because_it_is_slow(tmp_path):
    analysis,window=run(tmp_path,main_ms=50,render_ms=30,comp_ms=80,linked=False)
    assert window['frame_decision']['kind']=='long_frame'
    assert not window['frame_decision']['frame_match_paths']
    assert 302 not in {row['thread_id'] for row in window['details']}
    assert 302 not in {row['thread_id'] for row in analysis['scope_findings']}


def test_missing_guest_drawframe_is_not_a_proven_composition_association(tmp_path):
    analysis,window=run(tmp_path,main_ms=50,render_ms=None,comp_ms=80)
    assert window['frame_decision']['kind']=='long_frame'
    assert 101 not in {row['thread_id'] for row in window['details']}
    assert 302 not in {row['thread_id'] for row in window['details']}
    assert 302 not in {row['thread_id'] for row in analysis['scope_findings']}


def test_missing_harmony_render_witness_does_not_invent_composition_association(tmp_path):
    analysis,window=run(tmp_path,harmony=True,main_ms=50,render_ms=None,comp_ms=80)
    decision=window['frame_decision']
    assert decision['kind']=='long_frame'
    assert not any(stage['role'] in ('render','render_thread','rs_render') for stage in decision['pipeline_stages'])
    assert not any(stage['role']=='composition' and stage['thread_id']==302 for stage in decision['pipeline_stages'])
    assert not decision['frame_match_paths']
    assert 302 not in {detail['thread_id'] for detail in window['details']}
    assert 302 not in {scope['thread_id'] for scope in analysis['scope_findings']}
    assert any(track['thread_id']==302 and track['events'] for track in window['raw_trace_window']['tracks'])


def test_same_physical_render_and_composition_thread_cannot_drop_render_comparator(tmp_path):
    analysis,window=run(tmp_path,harmony=True,main_ms=50,render_ms=None,comp_ms=80,shared_render=True)
    decision=window['frame_decision'];assert decision['kind']=='long_frame'
    stages=decision['pipeline_stages']
    # The exact path retains its independent render witness even where the
    # compact per-thread stage label also owns the later composition role.
    assert any(path.get('rs_render',{}).get('thread_id')==302 or any(
        stage.get('thread_id')==302 and stage.get('role')=='rs_render'
        for stage in path.get('pipeline_stages',[])) for path in decision['frame_match_paths'])
    assert any(stage['thread_id']==302 and stage['role']=='composition' for stage in stages)
    # Both role witnesses refer to one thread's union workload, so strict >
    # cannot compare the composition union to a fabricated absent render load.
    def independent_comp(value):
        return value['thread_id']==302 and value['start_ns']==1_190_000_000 and value['end_ns']==1_270_000_000
    assert not any(independent_comp(detail) for detail in window['details'])
    assert not any(independent_comp(scope) for scope in analysis['scope_findings'])
    names={event['name'] for track in window['raw_trace_window']['tracks']
           if track['thread_id']==302 and track['kind']=='slice' for event in track['events']}
    assert {'H:Render vsyncId:99','H:ProcessComposerFrame screenId:0'}<=names



def test_short_guest_frame_reaches_slowest_comp_by_proven_ipc_path(tmp_path):
    _,window=run(tmp_path,main_ms=15,render_ms=5,comp_ms=20,ipc=True)
    decision=window['frame_decision']
    assert decision['kind']=='long_frame'
    assert decision['frame_match_paths'][0]['matching_method']=='request_next_rs_vsync'
    assert decision['pipeline_selection']['threshold_ns']==16666667
    assert any(detail['thread_id']==302 for detail in window['details'])


@pytest.mark.parametrize('refresh_hz,main_ms,render_ms,comp_ms,threshold',[
    (90,8,5,12,11111111),(120,4,3,9,8333333)])
def test_comp_uses_window_display_period_instead_of_guest_callback_threshold(
        tmp_path,refresh_hz,main_ms,render_ms,comp_ms,threshold):
    _,window=run(tmp_path,refresh_hz=refresh_hz,main_ms=main_ms,render_ms=render_ms,comp_ms=comp_ms)
    decision=window['frame_decision']
    assert decision['kind']=='long_frame'
    assert decision['pipeline_selection']['threshold_ns']==threshold
    assert decision['threshold_ns']==2*threshold
    assert any(detail['thread_id']==302 for detail in window['details'])


@pytest.mark.parametrize('render_ms,comp_ms,expected_comp',[(30,10,False),(30,20,False),(5,20,True)])
def test_harmony_render_and_comp_share_the_single_frame_longest_gate(
        tmp_path,render_ms,comp_ms,expected_comp):
    _,window=run(tmp_path,harmony=True,main_ms=10,render_ms=None,
                 harmony_render_ms=render_ms,comp_ms=comp_ms)
    decision=window['frame_decision']
    assert decision['kind']=='long_frame'
    assert decision['frame_match_paths']
    assert decision['basis']=='pipeline_stage_duration'
    assert decision['pipeline_selection']['trigger_duration_ns']==round((comp_ms if expected_comp else render_ms)*1000000)
    assert any(detail['thread_id']==304 for detail in window['details'])
    assert any(detail['thread_id']==302 for detail in window['details']) is expected_comp
