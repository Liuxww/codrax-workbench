"""Run special frame tags through the production native investigation entry point."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source


JIT = 'JIT compiling foo (kind=baseline) from base.dex'
GC = 'Background young concurrent copying GC'
ACCESSIBILITY = 'android.view.accessibility.IAccessibilityManager'
MS = 1_000_000


def tagged_frame(tmp_path, platform, scenario, *, context_enabled=True, windowed=False, radar=False):
    events = []
    threads = {
        100: ('com.example.app', 100, 0),
        101: ('application-worker', 100, 1),
        102: ('RenderThread', 100, 1),
        103: ('second-application-worker', 100, 2),
        200: ('android.accessibility', 200, 2),
        201: ('binder:200_1', 200, 2),
        300: ('bisheng_cakend_compilation', 300, 2),
    }
    if scenario.startswith('harmony_'):
        threads[200] = ('accessibility', 200, 2)
        threads[201] = ('OS_IPC_1_201', 200, 2)
    if scenario.startswith('rs_shader'):
        threads[300] = ('render_service', 300, 2)
        threads[301] = ('RSUniRenderThre', 300, 2)
        threads[302] = ('RSUniRenderThre', 300, 3)
    if scenario == 'accessibility_process_only':
        threads[100] = ('com.example.accessibility', 100, 0)
    if scenario == 'dumper_thread':
        threads[101] = ('HiDuMpEr-worker', 100, 1)

    def emit(ms, tid, event):
        name, pid, cpu = threads[tid]
        events.append((ms, len(events), f'{name}-{tid} ({pid}) [{cpu:03d}] .... '
                       f'{1+ms/1000:.9f}: {event}\n'))

    def span(start, end, tid, name):
        marker_pid = 950 if scenario.startswith('background_guest_pid') else threads[tid][1]
        emit(start, tid, f'print: B|{marker_pid}|{name}')
        emit(end, tid, 'print: E')

    def switch(ms, tid, before, after, state='S'):
        emit(ms, tid, f'sched_switch: prev_pid={before} prev_prio=120 prev_state={state} '
             f'==> next_pid={after} next_prio=120')

    switch(-90, 100, 0, 100)
    if platform == 'harmony':
        marker = 'ReceiveVsync name:WM_Target' if radar or scenario in ('first_draw', 'not_first_draw') else 'OnVsyncEvent'
        span(-1, 0, 100, f'H:{marker} now:999000000 vsyncId:41')
        span(0, 100, 100, f'H:{marker} now:1000000000 vsyncId:42')
    else:
        previous = -500 if scenario == 'activity_resume_outside_window' else -1
        span(previous, previous+1, 100, 'Choreographer#doFrame 41')
        span(0, 100, 100, 'Choreographer#doFrame 42')

    if scenario.startswith('source_'):
        harmony = platform == 'harmony'
        submit_tid = 100 if harmony else 102
        submit = 'H:MarshRSTransactionData transactionFlag:[100,1] timestamp:10' if harmony else 'eglSwapBuffers'
        if scenario == 'source_later_coverage':
            span(108.1, 108.4, submit_tid, submit)
        elif scenario != 'source_no_coverage':
            span(-0.8, -0.4, submit_tid, submit)
        if not harmony and scenario != 'source_no_renderer':
            span(101, 105, 102, 'DrawFrames 42')
            if scenario == 'source_ambiguous':
                span(101, 106, 103, 'DrawFrames 42')
        if scenario == 'source_submitted':
            span(50 if harmony else 102, 51 if harmony else 103, submit_tid, submit)
        if scenario == 'source_independent':
            span(101, 102, 101, 'NativeWindowFlushBuffer')
        if scenario != 'source_trace_tail':
            span(108, 109, 100, f'H:{marker} now:1108000000 vsyncId:43' if harmony else 'Choreographer#doFrame 43')
    if scenario.startswith('background'):
        if platform == 'harmony':
            span(-420, -419, 100, 'H:void OHOS::AbilityRuntime::JsUIAbility::OnStart(const Want &)|I31')
            span(-410, -409, 100, 'H:virtual void OHOS::AbilityRuntime::JsUIAbility::OnForeground(const Want &)|I31')
            span(-400, -399, 100, 'H:virtual void OHOS::AbilityRuntime::JsUIAbility::OnBackground()|I31')
            if scenario == 'background_recovered':
                span(45, 46, 100, 'H:JsUIAbility::OnForeground')
        else:
            marker_pid = 950 if scenario.startswith('background_guest_pid') else 100
            emit(-400, 100, f'print: I|{marker_pid}|VRI[Target] visibilityChanged oldVisibility=true newVisibility=false')
            if scenario.endswith('recovered'):
                emit(45, 100, f'print: I|{marker_pid}|VRI[Target] visibilityChanged oldVisibility=false newVisibility=true')
            window = 'Other' if scenario.endswith('unrelated') else 'Target'
            if scenario.startswith('background_guest_pid'):
                span(50, 55, 100, f'VRI[{window}]-relayoutWindow#first=false/resize=false/vis=true/params=false/force=false')
            else:
                span(50, 55, 100, f'draw-VRI[{window}]')
    if scenario == 'dumper_call':
        span(10, 18, 100, 'prepare HiDuMpEr details')
    if scenario == 'dumper_instant':
        emit(10, 100, 'print: I|100|invoked HIDUMPER')
    if scenario == 'dumper_unrelated':
        span(10, 18, 101, 'prepare HiDuMpEr details')
    if scenario == 'first_draw':
        span(11, 12, 100, 'H:UIVsyncTask[vsyncID:42][firstDrawFrame:1]' if platform == 'harmony'
             else 'FIRST_DRAW_FRAME')
    if scenario == 'activity_resume':
        span(-0.5, -0.25, 100, 'activityResume')
    if scenario == 'activity_resume_normal_first':
        span(-20, -10, 100, 'activityResume')
    if scenario == 'activity_resume_other_thread':
        span(-0.5, -0.25, 101, 'ActivityResume')
    if scenario.startswith('lifecycle_'):
        if scenario == 'lifecycle_foreign':
            span(-450, -449, 200, 'activityResume')
        if scenario != 'lifecycle_unknown':
            span(-550, -549, 100, 'bindApplication')
        span(-520, -519, 100, 'performStart:example.Page')
        if scenario == 'lifecycle_switch':
            span(-490, -489, 100, 'performStart:example.Second')
        span(-480, -479, 100, 'performStop:example.Page')
    if scenario.startswith('foreign_'):
        span(-550, -549, 200, 'ActivityResume')
        if scenario == 'foreign_visible':
            emit(-400, 100, 'print: I|100|VRI[Target] visibilityChanged oldVisibility=false newVisibility=true')
            span(50, 55, 100, 'draw-VRI[Target]')
        if scenario == 'foreign_switch_inside':
            span(40, 45, 100, 'activityResume')
    if scenario == 'activity_resume_outside_window':
        span(-360, -350, 100, 'ActivityResume')
    if radar:
        if platform == 'guest' and scenario in ('activity_resume', 'activity_resume_normal_first', 'background_guest_pid'):
            span(98, 105, 102, 'DrawFrames 42')
        span(96, 97, 100, 'H:JANK_FRAME_UNFILTERED: skipppedFrameTime=130(ms), filterType=0' if platform == 'harmony'
             else 'jank_event_sync: jank_frames=8')
    if scenario == 'not_first_draw':
        span(11, 12, 100, 'H:UIVsyncTask[vsyncID:42][firstDrawFrame:0]')
        span(13, 14, 100, 'H:UIVsyncTask[vsyncID:41][firstDrawFrame:1]')
        span(16, 17, 101, 'FIRST_DRAW_FRAME')
        span(105, 106, 100, 'FIRST_DRAW_FRAME')
    if scenario.startswith('buffer_'):
        span(10, 18, 100, 'H:NativeWindowFlushBuffer')
        span(11, 15, 100, 'H:FlushBuffer name: Target queueId: 123 sequence: 7')
        span(12, 13, 100, 'H:DoFlushBuffer name: Target queueId: 123 seq: 7')
        if scenario == 'buffer_consumed':
            span(103, 106, 101, 'H:AcquireBuffer name: Target queueId: 123')
            span(104, 105, 101, 'H:acquire buffer sequence: 7 desiredPresentTimestamp: 0 isAutoTimestamp: 1')
        stamp=108 if scenario == 'buffer_consumed' else 104
        queue=124 if scenario == 'buffer_unrelated' else 123
        span(stamp, stamp+1, 101, f'H:DropBuffer name: Target queueId: {queue} buffer seq: 7')
    if scenario in ('markers', 'report'):
        span(5, 6, 100, ACCESSIBILITY + '::sendAccessibilityEvent')
        span(7, 8, 100, 'glCompileShader')
        span(9, 10, 100, GC)
        span(40, 60, 101, JIT)
        span(45, 55, 103, JIT)
    if scenario == 'overlap_exclusions':
        span(100, 105, 101, JIT)
        span(9, 15, 300, JIT)
        switch(4, 101, 0, 101)
        span(10, 80, 101, GC)
        switch(95, 101, 101, 0)
    if scenario in ('harmony_runtime', 'harmony_report'):
        span(7, 9, 100, 'H:glCompileShader|I38')
        span(9, 11, 100, 'H:[616e656c75646f6,1a7434,6]#FullGC::RunPhases;GCReason2;Sensitive0|M47')
        span(30, 60, 101, 'H:JIT::Compiler frontend|D47')
        span(50, 70, 103, 'H:JIT::Compiler backend|D47')
    if scenario.startswith('rs_shader'):
        if scenario != 'rs_shader_unlinked':
            span(50, 51, 100, 'H:MarshRSTransactionData cmdCount:1, transactionFlag:[100,7] timestamp:1000000000')
        span(110, 118, 300, 'H:ReceiveVsync name:rs now:1110000000 vsyncId:99')
        span(111, 114, 300, 'H:RSMainThread::ProcessCommandUni [100,7]')
        vsync = 98 if scenario == 'rs_shader_wrong_vsync' else 99
        span(120, 140, 301, f'H:Render vsyncId:{vsync}|M0538')
        if scenario == 'rs_shader_ambiguous':
            span(121, 139, 302, 'H:Render vsyncId:99|M0538')
        span(122, 126, 301, 'H:shader_cache: load/compile shaders, use_cache:1|I38')
        span(145, 149, 301, 'H:shader_cache: load/compile shaders, use_cache:1|I38')
        emit(151, 300, 'print: C|300|tail|1')
    if scenario == 'harmony_exclusions':
        span(4, 5, 100, 'H:ssm:NotifyAllAccessibilityInfo|I48')
        span(5, 6, 100, 'H:DDGR CreateShaderModules pipelineKey = 15161147685179328723|I38')
        span(8, 10, 101, 'H:PartialGC::RunPhases0;GCReason12|M47')
        span(10, 11, 100, 'H:JIT::Compile')
        span(40, 50, 300, 'H:JIT::Compiler frontend')
        span(100, 105, 101, 'H:JIT::Compiler backend')
        span(-20, -18, 201, 'binder reply')
    if scenario == 'render_shader':
        switch(79, 102, 0, 102)
        span(80, 120, 102, 'DrawFrames 42')
        span(100, 110, 102, 'glCompileShader')
        switch(121, 102, 102, 0)
    if scenario.startswith('reply'):
        span(-78, -77, 200, 'ServiceWork')
        span(-76, -73 if scenario == 'reply_outside' else -67, 201, 'binder reply')
    if scenario in ('gc_wait', 'harmony_gc_wait'):
        marker = 'H:SuspendTime::WaitGCFinished|M47' if scenario == 'harmony_gc_wait' else 'GC: Wait For Completion Alloc'
        span(10, 90, 100, marker)
        switch(20, 100, 100, 0)
        emit(88, 101, 'sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=0')
        switch(90, 100, 0, 100)
    if scenario in ('accessibility_wake', 'harmony_accessibility_wake', 'compiler_dependency',
                    'gc_dependency', 'harmony_gc_dependency', 'dumper_thread', 'dumper_dependency'):
        blocker = 300 if scenario == 'compiler_dependency' else (
            201 if scenario in ('accessibility_wake', 'harmony_accessibility_wake') else 101)
        if blocker == 201:
            span(5, 6, 200, 'ServiceWork')
        switch(12, blocker, 0, blocker)
        switch(20, 100, 100, 0)
        if scenario == 'gc_dependency':
            span(21, 89, blocker, GC)
        if scenario == 'harmony_gc_dependency':
            span(21, 89, blocker, 'H:PartialGC::RunPhases0;GCReason12|M47')
        if scenario == 'dumper_dependency':
            span(21, 30, blocker, 'prepare hIdUmPeR details')
        emit(88, blocker, 'sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=0')
        switch(90, blocker, blocker, 0)
        switch(90, 100, 0, 100)
    switch(110, 100, 100, 0)

    path = tmp_path / 'frame.ftrace'
    path.write_text(''.join(event for _, _, event in sorted(events)), encoding='utf8')
    source = _source('tags', path, platform='all', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config('jank_event_sync') if radar else _config()
    config['frame_platform'] = platform
    config.setdefault('analysis_policy', {})['frame_context_tags'] = context_enabled
    manifest = dict(run_id='tags', config=config, sources=[source], metrics=[], local_scopes=[])
    full_report = scenario in ('report', 'harmony_report')
    request = _request(manifest, 'tags', 'tags', native_unit.implementation_identity(),
                       output_profile=None if full_report else 'report')
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    if not full_report:
        request.update(final_frame_results=True, frame_cards_only=True)
    if windowed:
        request['frame_fact_window_ms'] = 200
    analysis = native_unit.execute(request)['analysis']
    frame, = (row for row in analysis['findings'] if row['metric_kind'] == 'jank')
    if full_report:
        from perfsage.vnext.legacy_report_adapter import adapt
        from perfsage.vnext.native_result_projection import trace_result
        report = adapt(trace_result(analysis, manifest))
        return report['frame']['items'][0]['target']
    return frame


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_frame_tags_are_independent_of_root_thresholds(tmp_path, platform):
    frame = tagged_frame(tmp_path, platform, 'markers')
    assert tags(frame) == dict(accessibility_wakeup='frame_interface', shader_compile='frame_shader',
                               jit_compile='process_overlap', gc_activity='frame_gc')
    assert all(row['root_cause_id'] not in tags(frame) for row in frame['native_frame_explanations'])


@pytest.mark.parametrize('scenario', ['harmony_runtime', 'harmony_report'])
def test_harmony_runtime_tags_and_report_projection(tmp_path, scenario):
    frame = tagged_frame(tmp_path, 'harmony', scenario, context_enabled=False)
    assert tags(frame) == dict(shader_compile='frame_shader', jit_compile='process_overlap', gc_activity='frame_gc')
    assert {tag['id']: tag['duration_ns'] for tag in frame['special_frame_tags']} == {
        'shader_compile': 2 * MS, 'jit_compile': 40 * MS, 'gc_activity': 2 * MS,
    }


@pytest.mark.parametrize('scenario,expected', [
    ('harmony_accessibility_wake', {'accessibility_wakeup': 'wakeup_chain'}),
    ('harmony_gc_dependency', {'gc_activity': 'gc_dependency'}),
    ('harmony_gc_wait', {'gc_activity': 'gc_wait'}),
    ('compiler_dependency', {'shader_compile': 'compilation_dependency'}),
    ('harmony_exclusions', {}),
])
def test_harmony_runtime_requires_frame_evidence(tmp_path, scenario, expected):
    assert tags(tagged_frame(tmp_path, 'harmony', scenario)) == expected


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_ark_jit_markers_do_not_tag_android_frames(tmp_path, platform):
    frame = tagged_frame(tmp_path, platform, 'harmony_runtime')
    assert 'jit_compile' not in tags(frame)


@pytest.mark.parametrize('platform,scenario,radar,expected', [
    ('harmony', 'rs_shader', False, {'shader_compile': 'rs_shader_cache'}),
    ('harmony', 'rs_shader', True, {'shader_compile': 'rs_shader_cache'}),
    ('harmony', 'rs_shader_unlinked', False, {}),
    ('harmony', 'rs_shader_wrong_vsync', False, {}),
    ('harmony', 'rs_shader_ambiguous', False, {}),
    ('aosp', 'rs_shader', False, {}),
    ('guest', 'rs_shader', False, {}),
])
def test_rs_shader_cache_requires_the_render_cycle_that_consumed_the_frame(tmp_path, platform, scenario, radar, expected):
    frame = tagged_frame(tmp_path, platform, scenario, windowed=True, radar=radar)
    assert tags(frame) == expected
    if expected:
        tag, = frame['special_frame_tags']
        assert tag['duration_ns'] == 4 * MS


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
@pytest.mark.parametrize('scenario,expected', [
    ('foreign_resume', {}),
    ('foreign_visible', {}),
    ('foreign_switch_inside', {}),
    ('lifecycle_stopped', {'background_frame': 'activities_stopped'}),
    ('lifecycle_foreign', {'background_frame': 'activities_stopped'}),
    ('lifecycle_unknown', {}),
    ('lifecycle_switch', {}),
])
def test_catalogue_activity_coverage(tmp_path, platform, scenario, expected):
    frame = tagged_frame(tmp_path, platform, scenario, windowed=True)
    assert tags(frame) == expected
    if scenario == 'lifecycle_foreign':
        tag, = frame['special_frame_tags']
        assert (tag['resumed_process_id'], tag['resume_end_ns']) == (200, 551 * MS)


def tags(frame):
    return {row['id']: row['evidence'] for row in frame.get('special_frame_tags', [])}


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('scenario', ['source_absent', 'source_later_coverage', 'source_submitted', 'source_independent',
                                      'source_no_coverage', 'source_trace_tail'])
def test_source_submission_tag(tmp_path, platform, scenario):
    evidence = tags(tagged_frame(tmp_path, platform, scenario, windowed=True)).get('not_presented_frame')
    expected = 'no_rs_transaction' if platform == 'harmony' else 'no_render_submission'
    assert evidence == (expected if scenario in ('source_absent', 'source_later_coverage') else None)


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
@pytest.mark.parametrize('scenario', ['source_no_renderer', 'source_ambiguous'])
def test_unresolved_renderer_is_unknown(tmp_path, platform, scenario):
    assert 'not_presented_frame' not in tags(tagged_frame(tmp_path, platform, scenario))


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('scenario', ['source_absent', 'source_submitted'])
def test_radar_source_submission_uses_linked_callback(tmp_path, platform, scenario):
    frame = tagged_frame(tmp_path, platform, scenario, radar=True, windowed=True)
    assert ('not_presented_frame' in tags(frame)) == (scenario == 'source_absent')


@pytest.mark.parametrize(('platform', 'scenario', 'expected'), [
    ('harmony', 'markers', {'shader_compile': 'frame_shader'}),
    ('guest', 'overlap_exclusions', {}),
    ('aosp', 'accessibility_process_only', {}),
    ('aosp', 'accessibility_wake', {'accessibility_wakeup': 'wakeup_chain'}),
    ('aosp', 'reply', {'accessibility_wakeup': 'binder_reply_70ms'}),
    ('aosp', 'reply_outside', {}),
    ('guest', 'compiler_dependency', {'shader_compile': 'compilation_dependency'}),
    ('guest', 'render_shader', {'shader_compile': 'frame_shader'}),
    ('aosp', 'gc_dependency', {'gc_activity': 'gc_dependency'}),
    ('aosp', 'gc_wait', {'gc_activity': 'gc_wait'}),
])
def test_tag_evidence_and_platform_boundaries(tmp_path, platform, scenario, expected):
    assert tags(tagged_frame(tmp_path, platform, scenario)) == expected


def test_tags_survive_report_projection(tmp_path):
    frame=tagged_frame(tmp_path, 'guest', 'report')
    assert tags(frame) == dict(
        accessibility_wakeup='frame_interface', shader_compile='frame_shader',
        jit_compile='process_overlap', gc_activity='frame_gc')
    assert {tag['id']:tag['duration_ns'] for tag in frame['special_frame_tags']} == {
        'accessibility_wakeup': MS, 'shader_compile': MS, 'jit_compile': 20*MS, 'gc_activity': MS}


def test_binder_reply_duration_is_time_to_frame(tmp_path):
    frame=tagged_frame(tmp_path, 'aosp', 'reply')
    assert frame['special_frame_tags'][0]['duration_ns'] == 67*MS


@pytest.mark.parametrize('scenario,expected', [
    ('first_draw', {'first_frame': 'first_draw_marker'}),
    ('not_first_draw', {}),
])
def test_harmony_first_draw_tag_requires_same_application_frame(tmp_path, scenario, expected):
    frame=tagged_frame(tmp_path, 'harmony', scenario, windowed=True)
    assert tags(frame) == expected
    assert all('duration_ns' not in row for row in frame.get('special_frame_tags', []))


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('scenario,evidence', [
    ('background', None),
    ('background_recovered', None),
    ('dumper_call', 'hidumper_frame_call'),
    ('dumper_instant', 'hidumper_frame_call'),
    ('dumper_thread', 'hidumper_dependency_thread'),
    ('dumper_dependency', 'hidumper_dependency_call'),
    ('dumper_unrelated', None),
])
def test_context_tags_on_each_application_platform(tmp_path, platform, scenario, evidence):
    frame = tagged_frame(tmp_path, platform, scenario, windowed=scenario.startswith('background'))
    if scenario == 'background':
        assert tags(frame) == {'background_frame': 'ability_background' if platform == 'harmony' else 'window_hidden'}
    elif evidence:
        assert tags(frame) == {'test_influenced_frame': evidence}
        if scenario == 'dumper_instant':
            assert 'duration_ns' not in frame['special_frame_tags'][0]
    else:
        assert tags(frame) == {}


def test_context_switch_and_unrelated_window(tmp_path):
    assert tags(tagged_frame(tmp_path, 'guest', 'background_unrelated')) == {}
    assert tags(tagged_frame(tmp_path, 'guest', 'dumper_call', context_enabled=False)) == {}
    assert 'shader_compile' in tags(tagged_frame(tmp_path, 'guest', 'markers', context_enabled=False))


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
@pytest.mark.parametrize('scenario', ['activity_resume', 'activity_resume_outside_window',
                                      'activity_resume_normal_first', 'activity_resume_other_thread', 'first_draw'])
def test_activity_resume_tags_only_the_first_observed_application_frame(tmp_path, platform, scenario):
    frame = tagged_frame(tmp_path, platform, scenario, windowed=True)
    expected = {'first_frame': 'activity_resume_first_frame'} if scenario in (
        'activity_resume', 'activity_resume_outside_window') else {}
    assert tags(frame) == expected


@pytest.mark.parametrize('scenario', ['activity_resume', 'activity_resume_normal_first', 'background_guest_pid'])
def test_guest_radar_special_tags_use_the_application_frame(tmp_path, scenario):
    frame = tagged_frame(tmp_path, 'guest', scenario, windowed=True, radar=True)
    assert tags(frame) == {
        'activity_resume': {'first_frame': 'activity_resume_first_frame'},
        'activity_resume_normal_first': {},
        'background_guest_pid': {'background_frame': 'window_hidden'},
    }[scenario]


@pytest.mark.parametrize('scenario', ['background_guest_pid', 'background_guest_pid_recovered',
                                      'background_guest_pid_unrelated'])
def test_guest_window_visibility_uses_trace_emitter(tmp_path, scenario):
    frame = tagged_frame(tmp_path, 'guest', scenario, windowed=True)
    expected = {'background_frame': 'window_hidden'} if scenario == 'background_guest_pid' else {}
    assert tags(frame) == expected


@pytest.mark.parametrize('platform', ['guest', 'harmony'])
@pytest.mark.parametrize('scenario', ['buffer_dropped', 'buffer_unrelated', 'buffer_consumed'])
def test_raw_buffer_drop_requires_owned_submission_generation(tmp_path, platform, scenario):
    frame = tagged_frame(tmp_path, platform, scenario, windowed=True)
    expected = {'not_presented_frame': 'dropped_buffer_generation'} if scenario == 'buffer_dropped' else {}
    assert tags(frame) == expected
