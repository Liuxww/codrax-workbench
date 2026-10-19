"""Whole same-frame pipeline absolute/relative admission through production ABI."""
import hashlib
import json
import os
from pathlib import Path

import pytest

from test_native_parallel_1_sources_scopes import _execute,_source
from perfsage.vnext.window_report import build_fence_window_payload
from perfsage.vnext.native_preview_projection import project_previews


@pytest.fixture(scope='module',autouse=True)
def current_candidate():
    p=Path(os.environ['PERFSAGE_NATIVE_LIBRARY'])
    build=json.loads(p.with_suffix(p.suffix+'.build.json').read_text('utf8'))
    assert hashlib.sha256(p.read_bytes()).hexdigest()==build['artifact_sha256']
    assert all(hashlib.sha256(Path(k).read_bytes()).hexdigest()==v for k,v in build['sources'].items())


def pipeline_trace(path,render_ms,*,main_ms=4,wrong_process=False,duplicate=False,render_offset_ms=1,reuse_identity=False):
    events=[]
    def event(time,tid,pid,comm,body):
        cpu=max(0,tid-100)
        events.append((time,len(events),f'{comm}-{tid} ({pid}) [{cpu:03}] .... {time:.9f}: {body}\n'))
    def span(tid,pid,comm,start,end,name):
        event(start,tid,pid,comm,'print: B|%d|%s'%(pid,name));event(end,tid,pid,comm,'print: E')
    for index,duration in enumerate(render_ms):
        frame_identity=40 if reuse_identity else 40+index
        start=1+index*.04;end=start+main_ms/1000;render_start=start+render_offset_ms/1000;render_end=render_start+duration/1000
        event(start,100,100,'com.example.app','sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
        span(100,100,'com.example.app',start,end,'Choreographer#doFrame '+str(frame_identity))
        span(100,100,'com.example.app',start+.0001,end-.0001,'BusinessWork')
        event(end,100,100,'com.example.app','sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
        for tid,pid in ([(101,999 if wrong_process else 100),(102,100)] if duplicate else [(101,999 if wrong_process else 100)]):
            event(render_start,tid,pid,'RenderThread','sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=RenderThread next_pid=%d next_prio=120'%tid)
            span(tid,pid,'RenderThread',render_start,render_end,'DrawFrame '+str(frame_identity))
            span(tid,pid,'RenderThread',render_start+.0001,render_end-.0001,'shader_compile')
            event(render_end,tid,pid,'RenderThread','sched_switch: prev_comm=RenderThread prev_pid=%d prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120'%tid)
    event(1.3,100,100,'com.example.app','print: C|100|tail|1')
    path.write_text(''.join(row for _,_,row in sorted(events)),encoding='utf8');return path


def analyze(tmp_path,durations,**options):
    path=pipeline_trace(tmp_path/'pipeline.ftrace',durations,**options)
    source=_source('pipeline',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    start=1020+(len(durations)-1)*40
    row=dict(row=2,source_id='pipeline',kind='fence-gap',start_ms=start,end_ms=start+40,
        application_name='com.example.app',platform='guest',refresh_hz=60)
    result=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    return result,project_previews(result['window_calculations'][0])


def test_renderer_34ms_promotes_short_main_and_queries_whole_task(tmp_path):
    analysis,window=analyze(tmp_path,[5,5,5,34])
    decision=window['frame_decision'];proof=decision['pipeline_selection']
    assert decision['kind']=='long_frame' and proof['basis']=='pipeline_absolute_threshold'
    assert analysis['window_calculations'][0]['native_window_conclusion']['summary']
    assert decision['representative']['duration_ns']==4000000
    assert proof['duration_ns']==35000000
    assert proof['accounting']=='stage_wall_interval_union'
    renderer=next(d for d in window['details'] if d['thread_id']==101 and d['end_ns']==1155000000)
    assert renderer['start_ns']==1121000000
    payload=build_fence_window_payload(dict(analysis,windows=[window],trace_count=1))
    assert any(c.get('status')=='supported' for c in payload['frame']['items'][0]['target']['analysis_results'])
    assert payload['frame']['items'][0]['target']['pipeline_selection']==proof
    assert payload['frame']['items'][0]['target']['frame_duration_ms']==4
    assert payload['frame']['items'][0]['target']['duration_label']=='主线程帧时长'
    assert payload['frame']['items'][0]['target']['root_cause'] not in ('原因未明确','原因待确认','BusinessWork高负载')
    from perfsage.reporting import ReportRenderer
    import re
    html=''.join(ReportRenderer().chunks(payload))
    saved=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S).group(1))
    assert saved['frame']['items'][0]['target']['pipeline_selection']==proof
    (tmp_path/'report.html').write_text(html,encoding='utf8')


def test_relative_pipeline_outlier_above_half_threshold(tmp_path):
    _,window=analyze(tmp_path,[5,5,5,20])
    decision=window['frame_decision'];proof=decision['pipeline_selection']
    assert decision['kind']=='long_frame' and proof['basis']=='pipeline_relative_outlier'
    assert proof['duration_ns']==21000000 and proof['peer_median_ns']==6000000
    assert proof['peer_count']==3 and proof['duration_ns']>decision['threshold_ns']/2


@pytest.mark.parametrize('duration',[5,10,15.666666,15.666667])
def test_short_or_half_threshold_pipeline_remains_multi_frame(tmp_path,duration):
    _,window=analyze(tmp_path,[2,2,2,duration])
    assert window['frame_decision']['kind']=='short_frames'
    assert 'pipeline_selection' not in window['frame_decision']


@pytest.mark.parametrize('options',[dict(wrong_process=True),dict(duplicate=True)])
def test_wrong_process_or_ambiguous_renderer_cannot_promote(tmp_path,options):
    _,window=analyze(tmp_path,[5,5,5,34],**options)
    assert window['frame_decision']['kind']=='short_frames'


def test_missing_peers_does_not_fabricate_relative_baseline(tmp_path):
    _,window=analyze(tmp_path,[5,20])
    assert window['frame_decision']['kind']=='short_frames'


def test_uniform_pipeline_work_is_not_a_relative_outlier(tmp_path):
    _,window=analyze(tmp_path,[20,20,20,20])
    assert window['frame_decision']['kind']=='short_frames'


@pytest.mark.parametrize('duration,expected',[(28.9,'short_frames'),(29,'long_frame')])
def test_relative_ratio_boundary(tmp_path,duration,expected):
    _,window=analyze(tmp_path,[19,19,19,duration])
    assert window['frame_decision']['kind']==expected


def test_one_nanosecond_above_half_threshold_can_admit_an_outlier(tmp_path):
    _,window=analyze(tmp_path,[2,2,2,15.666668])
    proof=window['frame_decision']['pipeline_selection']
    assert proof['basis']=='pipeline_relative_outlier'
    assert proof['duration_ns']>window['frame_decision']['threshold_ns']/2


def test_same_frame_renderer_after_main_return_is_not_clipped(tmp_path):
    _,window=analyze(tmp_path,[5,5,5,34],render_offset_ms=5)
    proof=window['frame_decision']['pipeline_selection']
    assert proof['basis']=='pipeline_absolute_threshold' and proof['duration_ns']==38000000
    assert any(d['thread_id']==101 and d['end_ns']-d['start_ns']==34000000 for d in window['details'])


def test_repeated_frame_numbers_use_bounded_local_task_identity(tmp_path):
    _,window=analyze(tmp_path,[5]*99+[34],reuse_identity=True)
    assert window['frame_decision']['kind']=='long_frame'
    assert window['frame_decision']['pipeline_selection']['duration_ns']==35000000


@pytest.mark.parametrize('linked',[True,False])
def test_composition_only_contributes_through_existing_buffer_identity(tmp_path,linked):
    import re
    from test_native_content_paths import guest_fence_trace
    path=guest_fence_trace(tmp_path/'composition.ftrace');lines=[]
    for line in path.read_text('utf8').splitlines(True):
        time=float(re.search(r'(\d+\.\d+):',line)[1]);time=1+(time-1)*.4
        lines.append(re.sub(r'\d+\.\d+:','%.9f:'%time,line,count=1))
    text=''.join(lines)
    if not linked:text=text.replace('AcquireBuffer name: first queueId: 123','AcquireBuffer name: first queueId: 999')
    path.write_text(text,encoding='utf8')
    source=_source('composition',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='composition',kind='fence-gap',start_ms=1072,end_ms=1100.4,
        application_name='com.example.app',platform='guest',refresh_hz=60)
    result=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    decision=result['window_calculations'][0]['frame_decision']
    if linked:
        assert decision['kind']=='long_frame'
        assert decision['pipeline_selection']['duration_ns']==40000000
        assert decision['pipeline_selection']['stage_mask']==7
        assert any(r['thread_id']==302 for r in decision['pipeline_selection']['ranges'])
        assert sum(r['thread_id']==302 for r in decision['pipeline_selection']['ranges'])==1
    else:
        assert decision['kind']=='short_frames'
        assert 'pipeline_selection' not in decision
