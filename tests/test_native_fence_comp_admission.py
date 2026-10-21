"""Fence composition investigation is independent of saved preview context.

These controlled ftrace cases exercise the actual native planning/execution
entry. A matching rebuilt library is required; collection is not ABI validation.
"""
import hashlib

import pytest

from perfsage.vnext.native_preview_projection import project_previews
from test_native_parallel_1_sources_scopes import _execute,_source


def fixture(path,main_ms=50,render_ms=30,comp_ms=80,linked=True,harmony=False,shared_render=False):
    rows=[];names={100:'com.example.app',101:'RenderThread',300:'render_service',302:'CompThread_0',303:'PresentFence_0'}
    pids={100:100,101:100,300:300,302:300,303:300}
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
        call(70,71,100,'H:MarshRSTransactionData cmdCount:1, transactionFlag:[100,7] timestamp:1055000000')
        work(110,120,300,'H:ReceiveVsync name:rs now:111 vsyncId:99')
        call(111,119,300,'H:RSMainThread::ProcessCommandUni [100,7]')
        if shared_render:work(121,181,302,'H:Render vsyncId:99')
    elif render_ms is not None:work(60,60+render_ms,101,'DrawFrames 42')
    comp_start=max(130 if harmony else 120,(60+render_ms+10) if render_ms is not None else 120)
    if shared_render:comp_start=190
    comp_end=comp_start+comp_ms;fence=comp_end+10
    cycle(comp_start,comp_end,fence,5,99)
    window_end=1000+fence+10
    # Begins at the requested half-open end: not a later associated stage.
    cycle(fence+10,fence+14,fence+15,6,100)
    event(fence+25,100,'print: C|100|tail|1')
    path.write_text(''.join(line for _,_,line in sorted(rows)),encoding='utf-8')
    return window_end


def run(tmp_path,**options):
    path=tmp_path/'comp.ftrace';end=fixture(path,**options)
    platform='harmony' if options.get('harmony') else 'guest'
    source=_source('comp-admission',path,platform=platform,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id=source['source_id'],kind='fence-gap',start_ms=1060,end_ms=end,
             application_name='com.example.app',platform=platform,thread_id=100,refresh_hz=60)
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    return analysis,project_previews(analysis['window_calculations'][0])


@pytest.mark.parametrize('main_ms,render_ms,comp_ms,expected',[
    (50,30,80,True),       # slower than both associated application stages
    (20,12,80,False),      # short frame never admits composition investigation
    (50,30,20,False),      # composition shorter than main
    (50,30,50,False),      # exact main-duration tie is not strictly greater
    (50,90,80,False),      # composition shorter than associated RenderThread
    (50,80,80,False),      # exact RenderThread tie is not strictly greater
])
def test_only_long_and_strictly_slowest_associated_composition_is_investigated(
        tmp_path,main_ms,render_ms,comp_ms,expected):
    analysis,window=run(tmp_path,main_ms=main_ms,render_ms=render_ms,comp_ms=comp_ms)
    decision=window['frame_decision']
    assert decision['kind']==('short_frames' if main_ms==20 else 'long_frame')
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
