"""Fence application and RS stages use the real shared native investigation."""
import hashlib
import json
import os
import re
from copy import deepcopy
from pathlib import Path

import pytest

from test_native_parallel_1_sources_scopes import _execute,_source
from test_native_content_paths import guest_fence_trace
from perfsage.vnext.native_preview_projection import project_previews
from perfsage.vnext.window_report import build_fence_window_payload


@pytest.fixture(scope='module',autouse=True)
def exact_native_build():
    library=Path(os.environ['PERFSAGE_NATIVE_LIBRARY'])
    build=json.loads(library.with_suffix('.dll.build.json').read_text('utf8'))
    assert hashlib.sha256(library.read_bytes()).hexdigest()==build['artifact_sha256']
    assert all(hashlib.sha256(Path(k).read_bytes()).hexdigest()==v for k,v in build['sources'].items())


def execute(tmp_path,path,platform,start,end):
    source=_source('pipeline',path,platform=platform,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='pipeline',kind='fence-gap',start_ms=start,end_ms=end,
        application_name='com.example.app',platform=platform,refresh_hz=60)
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    return analysis,project_previews(analysis['window_calculations'][0])


@pytest.mark.parametrize('scale',[1,.3])
def test_guest_composition_is_not_investigated_for_short_or_unlinked_long_main(tmp_path,scale):
    path=guest_fence_trace(tmp_path/'guest.ftrace')
    if scale!=1:
        text=re.sub(r'(\d+\.\d+):',lambda m:'%.9f:'%(1+(float(m[1])-1)*scale),path.read_text('utf8'))
        path.write_text(text,encoding='utf8')
    analysis,window=execute(tmp_path,path,'guest',1000+180*scale,1000+251*scale)
    decision=window['frame_decision']
    assert decision['kind']==('long_frame' if scale==1 else 'short_frames')
    assert not decision.get('pipeline_selection')
    # The confirmed selected-long-frame policy excludes an independently
    # observed Fence batch unless it is linked to that application frame.
    expected={'application','render'} if scale==1 else {'application','render','composition'}
    assert {r['role'] for r in decision['pipeline_stages']}==expected
    assert not any(d['thread_id']==302 for d in window['details'])
    assert not any(d['thread_id']==302 and d['analysis_purpose']=='fence_pipeline_stage' for d in analysis['scope_findings'])
    before=deepcopy(window)
    payload=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))
    assert len(payload['frame']['items'])==1
    assert payload['frame']['overview']['target_frame_count']==1
    assert 'application_frame_evidence' not in payload['frame']['items'][0]['target']
    assert any(track['thread_key']=='302' and track['kind']=='slice'
               for track in payload['frame']['items'][0]['trace_evidence']['target']['tracks'])
    assert window==before


def harmony_trace(path,*,transaction=True,render_vsync=99,render_pid=300,duplicate=False,rs_main=True):
    events=[]
    names={100:'com.example.app',300:'render_service',301:'RSUniRenderThre',302:'CompThread_0',303:'PresentFence_0',304:'RSUniRenderThre2'}
    pids={100:100,300:300,301:render_pid,302:300,303:300,304:300}
    def event(ms,tid,body):
        events.append((ms,len(events),'%s-%d (%d) [%03d] .... %.9f: %s\n'%(
            names[tid],tid,pids[tid],tid,1+ms/1000,body)))
    def span(a,b,tid,name):
        event(a,tid,'print: B|%d|%s'%(pids[tid],name));event(b,tid,'print: E')
    def task(a,b,tid,name,work=None):
        event(a-.01,tid,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=%d next_prio=120'%tid)
        span(a,b,tid,name)
        if work:span(a+.1,b-.1,tid,work)
        event(b+.01,tid,'sched_switch: prev_pid=%d prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120'%tid)
    task(0,4,100,'H:OnVsyncEvent now:1000000000','BusinessWork')
    span(2,3,100,'H:MarshRSTransactionData cmdCount:1, transactionFlag:[100,7] timestamp:1000000000')
    if rs_main:
        task(10,20,300,'H:ReceiveVsync name:rs now:111 vsyncId:99')
        span(11,19,300,'H:RSMainThread::ProcessCommandUni [100,%d]'%(7 if transaction else 8))
    task(21,45,301,'H:Render vsyncId:%d'%render_vsync,'shader_compile')
    if duplicate:task(21,45,304,'H:Render vsyncId:99','shader_compile')
    task(46,60,302,'H:ProcessComposerFrame screenId:0')
    span(47,59,302,'H:CommitLayers rate:60,now:111,vsyncId:99,size:1')
    span(50,51,302,'H:PresentFence_0 5')
    task(52,65,303,'H:Waiting for PresentFence_0 5')
    path.write_text(''.join(line for _,_,line in sorted(events)),encoding='utf8')
    return path


def test_guest_unlinked_fence_batch_is_not_attributed_to_selected_long_frame(tmp_path):
    path=guest_fence_trace(tmp_path/'no-buffer-link.ftrace')
    path.write_text(path.read_text('utf8').replace('QueueBuffer','UnknownQueue')
        .replace('FlushBuffer','UnknownFlush').replace('AcquireBuffer','UnknownAcquire'),encoding='utf8')
    _,window=execute(tmp_path,path,'guest',1180,1251)
    decision=window['frame_decision']
    assert not decision.get('content_paths')
    assert decision['kind']=='long_frame'
    assert decision['conclusion_scope']=='selected_frame_and_linked_pipeline'
    assert 302 not in {d['thread_id'] for d in window['details']}
    assert decision['pipeline_stage_resolution']['application_association']=='unresolved'


def test_unmatched_fence_does_not_pick_nearest_rs_threads(tmp_path):
    path=harmony_trace(tmp_path/'wrong-fence.ftrace')
    path.write_text(path.read_text('utf8').replace('|H:PresentFence_0 5','|H:PresentFence_0 6'),encoding='utf8')
    _,window=execute(tmp_path,path,'harmony',1045,1066)
    decision=window['frame_decision']
    assert {s['role'] for s in decision['pipeline_stages']}=={'application'}
    assert decision['pipeline_stage_resolution']['reason']=='submission_present_fence_key_unmatched'
    assert {d['thread_id'] for d in window['details']}=={100}


def test_harmony_four_stages_form_one_pipeline_and_one_report(tmp_path):
    analysis,window=execute(tmp_path,harmony_trace(tmp_path/'oh.ftrace'),'harmony',1045,1066)
    decision=window['frame_decision'];stages=decision['pipeline_stages']
    # The independently saved wait witness must enter the authoritative raw
    # preview before report projection; the consumer cannot invent a missing tid.
    assert decision['pipeline_stage_resolution']['present_fence_wait']['thread_id']==303
    native_raw=analysis['window_calculations'][0]['raw_trace_window']
    assert 303 in native_raw['preview_selection']['fixed_thread_ids']
    assert any(int(t['thread_id'])==303 for t in native_raw['tracks'])
    assert {r['role'] for r in stages}=={'application','rs_main','rs_render','composition'}
    # Restored main-only classification does not turn this 4ms application
    # frame into a long frame using the observed 52ms RS pipeline.
    assert decision['kind']=='short_frames' and not decision.get('pipeline_selection')
    assert decision['candidate_frames'][0]['duration_ns']==4000000
    assert {(s['role'],s['start_ns'],s['end_ns']) for s in stages}=={
        ('application',1000000000,1004000000),('rs_main',1010000000,1020000000),
        ('rs_render',1021000000,1045000000),('composition',1046000000,1060000000)}
    assert {d['thread_id'] for d in window['details']}=={100,300,301}
    renderer=next(d for d in window['details'] if d['thread_id']==301)
    assert renderer['analysis_status']=='measured' and renderer['analysis_depth']=='window'
    assert renderer['states_ns']['running']>0
    assert not renderer['primary_conclusion'] and renderer['hypotheses']==[]
    assert all(not detail.get('primary_conclusion') and not detail.get('hypotheses')
               for detail in window['details'])
    # This saved stage ends at the requested window start. Keep its original
    # call facts in the stage preview without expanding the raw window to it.
    render_preview=next(detail for detail in analysis['window_calculations'][0]['details']
                        if detail['thread_id']==301)['frame_trace_window']
    assert (render_preview['start_ns'],render_preview['end_ns'])==(1021000000,1045000000)
    assert any(event.get('name')=='shader_compile' and
               (event['start_ns'],event['end_ns'])==(1021100000,1044900000)
               for track in render_preview['tracks'] for event in track.get('events') or [])
    payload=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))
    assert len(payload['frame']['items'])==1
    target=payload['frame']['items'][0]['target']
    assert target['frame_duration_ms']==21  # displayed [1045,1066) window, not an invented 52ms frame
    assert target['pipeline_stages']==stages
    assert not any(c.get('state_hypothesis',{}).get('thread_id')==301 or c.get('thread_id')==301
                   for c in target['analysis_results'])
    assert target['root_cause']==window['conclusion']
    from perfsage.analysis.impact import measured_impact_order
    assert target['analysis_results']==measured_impact_order(target['analysis_results'])
    from perfsage.reporting import ReportRenderer
    html=''.join(ReportRenderer().chunks(payload))
    saved=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S).group(1))
    assert saved['frame']['items'][0]['target']['pipeline_stages']==stages
    preview=payload['frame']['items'][0]['trace_evidence']['target']
    assert (preview['start_ns'],preview['end_ns'])==(1045000000,1066000000)
    assert 301 in preview['preview_selection']['fixed_thread_ids']
    assert any(track['thread_key']=='301' and track['kind']=='state' and track['events']
               for track in preview['tracks'])
    fence=next(t for t in preview['tracks'] if t['thread_key']=='303' and t['kind']=='slice')
    assert fence['thread_role']=='present'
    assert 'PresentFence' in fence['thread_name']
    assert any(e['name']=='H:Waiting for PresentFence_0 5' for e in fence['events'])
    assert not any('CompThread' in gap for gap in preview['pipeline_gaps'])
    assert '按时间定位的应用帧分析' not in html
    (tmp_path/'report.html').write_text(html,encoding='utf8')


def test_unlinked_application_does_not_inherit_rs_work_for_long_admission(tmp_path):
    _,window=execute(tmp_path,harmony_trace(tmp_path/'wrong-tx.ftrace',transaction=False),'harmony',1045,1066)
    assert window['frame_decision']['kind']=='short_frames'
    assert not window['frame_decision'].get('pipeline_selection')
    assert {d['thread_id'] for d in window['details']}=={100,300,301}
    assert window['frame_decision']['pipeline_stage_resolution']['application_association']=='unresolved'


@pytest.mark.parametrize('options',[dict(render_vsync=98),dict(render_pid=999),dict(duplicate=True)])
def test_wrong_process_cycle_and_ambiguity_do_not_add_rs_renderer(tmp_path,options):
    _,window=execute(tmp_path,harmony_trace(tmp_path/'invalid.ftrace',**options),'harmony',1045,1066)
    decision=window['frame_decision']
    assert 'rs_render' not in {s['role'] for s in decision['pipeline_stages']}
    assert any(g['role']=='rs_render' for g in decision['pipeline_stage_resolution']['gaps'])
    assert 301 not in {d['thread_id'] for d in window['details']}
    assert decision['kind']=='short_frames' and not decision.get('pipeline_selection')
    assert decision['candidate_frames'][0]['duration_ns']==4000000
    assert {(stage['role'],stage['start_ns'],stage['end_ns']) for stage in decision['pipeline_stages']}=={
        ('application',1000000000,1004000000),('rs_main',1010000000,1020000000),
        ('composition',1046000000,1060000000)}


def test_missing_rs_main_keeps_known_stages_and_gap(tmp_path):
    _,window=execute(tmp_path,harmony_trace(tmp_path/'partial.ftrace',rs_main=False),'harmony',1045,1066)
    decision=window['frame_decision']
    assert {s['role'] for s in decision['pipeline_stages']}=={'application','rs_render','composition'}
    assert any(g['role']=='rs_main' for g in decision['pipeline_stage_resolution']['gaps'])
    assert not decision.get('pipeline_selection')
