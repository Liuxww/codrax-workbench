"""Content associations use the production native entry, never Python facts."""
import hashlib
import pytest
from test_native_parallel_1_sources_scopes import _execute, _source, _config


def content_trace(path, independent=True):
    rows = []
    def event(t, tid, name, body, pid=100):
        rows.append((t, f'{name}-{tid} ({pid}) [000] .... {t:.9f}: {body}\n'))
    event(.99, 0, 'swapper', 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120', 0)
    event(1, 100, 'com.example.app', 'print: B|100|Choreographer#doFrame 42')
    event(1.01, 100, 'com.example.app', 'print: B|100|jank_event_sync: jank_frames=8 appid=synthetic')
    event(1.011, 100, 'com.example.app', 'print: E')
    event(1.02, 102, 'VideoOutput', 'print: B|100|' + (
        'onFrameAvailable - SurfaceView[com.example.app/Activity]#13(f:0,a:1)' if independent else 'ordinaryWork'))
    event(1.021, 102, 'VideoOutput', 'print: B|100|ProducerSurfaceDelegator::QueueBuffer mSurfaceViewId: 2')
    event(1.022, 102, 'VideoOutput', 'print: E')
    event(1.023, 102, 'VideoOutput', 'print: E')
    event(1.1, 100, 'com.example.app', 'print: E')
    event(1.11, 100, 'com.example.app', 'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    path.write_text(''.join(row for _, row in sorted(rows)), encoding='utf8')
    return path


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_radar_independent_submission_is_shared_and_cannot_clear_unverified_jank(tmp_path, platform):
    path = content_trace(tmp_path / 'content.ftrace')
    source = _source('content', path, platform=platform, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    analysis = _execute(tmp_path, [source], mode='jank_event_sync')['analysis']
    findings = analysis['findings']
    assert findings and analysis['metrics']
    classification = findings[0]['content_path_validation']
    assert classification['classification_id'] == 'target_content_presented'
    assert classification['status'] == 'independent_submission_observed'
    assert classification['visual_jank_disposition'] == 'unresolved'
    assert classification['presentation_claim'] is False
    assert classification['paths'][0]['description'] == 'VideoOutput 线程通过 SurfaceView／BLAST 独立提交 Buffer'
    assert findings[0]['result']['content_path_validation'] == classification
    assert findings[0]['primary_conclusion']['root_cause_id'] != 'target_content_presented'
    from perfsage.vnext.native_result_projection import trace_result
    from perfsage.vnext.legacy_report_adapter import adapt
    manifest=dict(run_id='content-report',config=_config('jank_event_sync'),sources=[source])
    payload=adapt(trace_result(analysis,manifest),explanation_source=lambda *a,**k:{})
    assert payload['frame']['items'][0]['content_path_validation']==classification
    summary=findings[0]['content_submission_summaries']
    assert len(summary)==1 and summary[0]['submitted_frame_count']==1
    target=payload['frame']['items'][0]['target']
    assert target['analysis_results'][-1]['root_cause']==classification['paths'][0]['description']
    assert target['analysis_results'][-1]['submitted_frame_count']==1
    assert target['analysis_results'][-1]['causal_claim'] is False
    assert '未丢帧' not in target['analysis_results'][-1]['root_cause']
    before = findings[0]['primary_conclusion']
    content_trace(path, independent=False)
    source['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    original = _execute(tmp_path / 'without-content', [source], mode='jank_event_sync')['analysis']
    after=original['findings'][0]['primary_conclusion']
    # The changed source hash can legitimately change audit identities.
    for key in ('root_cause_id','mechanism','status','state','reason','observed_ns','impact_ns','function'):
        assert after.get(key)==before.get(key)
    assert [(m['count'],m['duration_ns']) for m in original['metrics']] == [
        (m['count'],m['duration_ns']) for m in analysis['metrics']]
    assert 'content_path_validation' not in original['findings'][0]


def guest_fence_trace(path):
    rows = []
    names = {100: 'com.example.app', 101: 'RenderThread', 102: 'VideoOutput',
             200: 'Bridge', 300: 'OS_IPC', 301: 'render_service', 302: 'CompThread_0', 303: 'PresentFence_0'}
    pids = {100:100,101:100,102:100,200:200,300:300,301:300,302:300,303:300}
    def event(ms, tid, body, cpu=2):
        t = 1 + ms/1000
        rows.append((t, f'{names[tid]}-{tid} ({pids[tid]}) [{cpu:03}] .... {t:.9f}: {body}\n'))
    def call(a, b, tid, name):
        event(a, tid, f'print: B|{pids[tid]}|{name}')
        event(b, tid, 'print: E')
    call(90,150,100,'Choreographer#doFrame 42')
    call(100,148,101,'DrawFrames 42')
    call(110,145,101,'ProducerSurfaceDelegator::QueueBuffer mWindowId: 1')
    call(151,180,102,'onFrameAvailable - SurfaceView[com.example.app/Activity]#13(f:0,a:1)')
    call(153,178,102,'ProducerSurfaceDelegator::QueueBuffer mSurfaceViewId: 2')
    call(128,131,300,'H:FlushBuffer name: ShellAssistantAnco_1Surface queueId: 123 sequence: 7')
    call(168,171,300,'H:FlushBuffer name: ShellAssistantAnco_2_SurfaceViewSurface queueId: 124 sequence: 8')
    call(182,183,301,'H:ReceiveVsync name:rs now:999 vsyncId:44')
    call(184,185,301,'H:AcquireBuffer name: first queueId: 123')
    call(186,187,301,'H:RsDebug surfaceHandler(id: 1) AcquireBuffer success, acquireTimeStamp = 999, seq = 7.')
    call(188,189,301,'H:AcquireBuffer name: second queueId: 124')
    call(190,191,301,'H:RsDebug surfaceHandler(id: 2) AcquireBuffer success, acquireTimeStamp = 999, seq = 8.')
    call(200,240,302,'H:ProcessComposerFrame screenId:0')
    call(201,202,302,'H:CommitLayers rate:30,now:999,vsyncId:44,size:2,Names:ShellAssistantAnco_1Surface,zorder: 1,ShellAssistantAnco_2_SurfaceViewSurface,zorder: 0,')
    event(220,302,'print: S|300|H:PresentFence_0 5|5')
    event(221,302,'print: F|300|H:PresentFence_0 5|5')
    call(222,250,303,'H:Waiting for PresentFence_0 5')
    for serial,(a,b,sender,receiver,reply) in enumerate([
        (112,114,101,200,0),(120,122,200,300,0),(132,134,300,200,1),(140,142,200,101,1),
        (155,157,102,200,0),(160,162,200,300,0),(172,174,300,200,1),(176,177,200,102,1)],1):
        event(a,sender,f'binder_transaction: transaction={serial} dest_proc={pids[receiver]} dest_thread={receiver} reply={reply} flags=0')
        event(b,receiver,f'binder_transaction_received: transaction={serial}')
    event(89,100,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120',0)
    event(151,100,'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120',0)
    event(150,102,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=102 next_prio=120',1)
    event(181,102,'sched_switch: prev_pid=102 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120',1)
    call(251,252,100,'endOfTrace')
    path.write_text(''.join(line for _,line in sorted(rows,key=lambda r:r[0])),encoding='utf8')
    return path


def test_fence_native_planner_investigates_real_independent_producer(tmp_path):
    path=guest_fence_trace(tmp_path/'dual.ftrace')
    source=_source('content',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='content',kind='fence-gap',start_ms=1180,end_ms=1251,
             platform='guest',application_name='com.example.app',refresh_hz=30)
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    findings=analysis['scope_findings']
    assert any(f['thread_id']==100 and f.get('content_paths') for f in findings)
    independent=[f for f in findings if f['thread_id']==102]
    assert len(independent)==1
    assert independent[0]['content_paths'][0]['queue_id']==124
    assert independent[0]['content_paths'][0]['buffer_sequence']==8
    assert independent[0]['hypotheses'], 'the existing native root engine must investigate this producer'
    assert independent[0]['analysis_purpose']=='fence_content_producer'
    assert independent[0]['result']['frame_trace_window']['frame_links']==[], 'no fabricated doFrame'
    assert analysis['window_calculations'][0]['native_window_conclusion']['summary'] != '应用未送显'


@pytest.mark.parametrize('platform', ['harmony', 'openharmony'])
def test_native_window_fence_uses_real_client_and_shared_root_engine(tmp_path, platform):
    path=guest_fence_trace(tmp_path/'native-window.ftrace')
    text=path.read_text(encoding='utf8')
    for original in ('ProducerSurfaceDelegator::QueueBuffer mWindowId: 1',
                     'ProducerSurfaceDelegator::QueueBuffer mSurfaceViewId: 2'):
        text=text.replace(original,'H:[a,b,c]#NativeWindowFlushBuffer|I62|custom=value')
    text=text.replace('Choreographer#doFrame 42','ordinaryMainWork').replace('DrawFrames 42','nativeRenderWork')
    text=text.replace('onFrameAvailable - SurfaceView[com.example.app/Activity]#13(f:0,a:1)','nativeWork')
    path.write_text(text,encoding='utf8')
    source=_source('content',path,platform=platform,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='content',kind='fence-gap',start_ms=1180,end_ms=1251,
             platform=platform,application_name='com.example.app',refresh_hz=30)
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    producers=[f for f in analysis['scope_findings'] if f.get('content_paths')]
    assert {f['thread_id'] for f in producers}=={101,102}
    for finding in producers:
        evidence=finding['content_paths'][0]
        assert evidence['path']=='oh_native_window'
        assert evidence['submission_witness']=='consumer_acquired'
        assert evidence['presentation_claim'] is False
        assert finding['hypotheses']
        assert finding['analysis_purpose']=='fence_content_producer'
        assert finding['result']['frame_trace_window']['frame_links']==[]


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_egl_native_radar_path_does_not_claim_glsurfaceview_or_presentation(tmp_path, platform):
    path=content_trace(tmp_path/'egl.ftrace')
    text=path.read_text(encoding='utf8').replace(
        'onFrameAvailable - SurfaceView[com.example.app/Activity]#13(f:0,a:1)',
        'eglSwapBuffers').replace('ProducerSurfaceDelegator::QueueBuffer mSurfaceViewId: 2','queueBuffer')
    path.write_text(text,encoding='utf8')
    source=_source('egl',path,platform=platform,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    result=_execute(tmp_path,[source],mode='jank_event_sync')['analysis']
    validation=result['findings'][0]['content_path_validation']
    assert validation['paths'][0]['path']=='native_egl'
    assert validation['paths'][0]['description']=='VideoOutput 线程通过 EGL 交换提交 Buffer'
    assert validation['visual_jank_disposition']=='unresolved'
    assert validation['presentation_claim'] is False
    assert result['findings'][0]['primary_conclusion']['root_cause_id']!='target_content_presented'


def test_multiple_submissions_in_one_callback_are_one_native_range_conclusion(tmp_path):
    path=content_trace(tmp_path/'two.ftrace')
    text=path.read_text(encoding='utf8').replace('1.023000000: print: E',
        '1.022100000: print: B|100|ProducerSurfaceDelegator::QueueBuffer mSurfaceViewId: 2\n'
        'VideoOutput-102 (100) [000] .... 1.022900000: print: E\n'
        'VideoOutput-102 (100) [000] .... 1.023000000: print: E')
    path.write_text(text,encoding='utf8')
    source=_source('content',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    result=_execute(tmp_path,[source],mode='jank_event_sync')['analysis']
    summaries=result['findings'][0]['content_submission_summaries']
    assert len(summaries)==1
    assert summaries[0]['submitted_frame_count']==2
    assert summaries[0]['start_ns']==result['findings'][0]['start_ns']
    assert summaries[0]['end_ns']==result['findings'][0]['end_ns']


def test_fence_range_has_one_saved_submission_summary_and_keeps_original_primary(tmp_path):
    path=guest_fence_trace(tmp_path/'fence-summary.ftrace')
    source=_source('content',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='content',kind='fence-gap',start_ms=1150,end_ms=1251,
             platform='guest',application_name='com.example.app',refresh_hz=30)
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    calculation=analysis['window_calculations'][0]
    summaries=calculation['frame_decision']['content_submission_summaries']
    assert len(summaries)==1
    assert summaries[0]['submitted_frame_count']==1
    assert summaries[0]['fence_linked_frame_count']==1
    assert summaries[0]['presentation_claim'] is False
    from perfsage.vnext.window_report import build_fence_window_payload
    from perfsage.vnext.native_result_projection import mode_result
    published=mode_result(analysis,dict(window_rows=[calculation['window']]),'fence-gap')
    payload=build_fence_window_payload(dict(published,trace_count=1))
    results=payload['frame']['items'][0]['target']['analysis_results']
    assert results[-1]['root_cause']==summaries[0]['root_cause']
    assert results[-1]['submitted_frame_count']==1
    assert results[0]['root_cause_id']!='content_submission_observed'
