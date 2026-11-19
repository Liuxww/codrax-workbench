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


def tagged_frame(tmp_path, platform, scenario):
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
    if scenario == 'accessibility_process_only':
        threads[100] = ('com.example.accessibility', 100, 0)

    def emit(ms, tid, event):
        name, pid, cpu = threads[tid]
        events.append((ms, len(events), f'{name}-{tid} ({pid}) [{cpu:03d}] .... '
                       f'{1+ms/1000:.9f}: {event}\n'))

    def span(start, end, tid, name):
        emit(start, tid, f'print: B|{threads[tid][1]}|{name}')
        emit(end, tid, 'print: E')

    def switch(ms, tid, before, after, state='S'):
        emit(ms, tid, f'sched_switch: prev_pid={before} prev_prio=120 prev_state={state} '
             f'==> next_pid={after} next_prio=120')

    switch(-90, 100, 0, 100)
    if platform == 'harmony':
        span(-1, 0, 100, 'H:OnVsyncEvent now:999000000 vsyncId:41')
        span(0, 100, 100, 'H:OnVsyncEvent now:1000000000 vsyncId:42')
    else:
        span(-1, 0, 100, 'Choreographer#doFrame 41')
        span(0, 100, 100, 'Choreographer#doFrame 42')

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
    if scenario == 'render_shader':
        switch(79, 102, 0, 102)
        span(80, 120, 102, 'DrawFrames 42')
        span(100, 110, 102, 'glCompileShader')
        switch(121, 102, 102, 0)
    if scenario.startswith('reply'):
        span(-78, -77, 200, 'ServiceWork')
        span(-76, -73 if scenario == 'reply_outside' else -67, 201, 'binder reply')
    if scenario == 'gc_wait':
        span(10, 90, 100, 'GC: Wait For Completion Alloc')
        switch(20, 100, 100, 0)
        emit(88, 101, 'sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=0')
        switch(90, 100, 0, 100)
    if scenario in ('accessibility_wake', 'compiler_dependency', 'gc_dependency'):
        blocker = 300 if scenario == 'compiler_dependency' else 201 if scenario == 'accessibility_wake' else 101
        if blocker == 201:
            span(5, 6, 200, 'ServiceWork')
        switch(12, blocker, 0, blocker)
        switch(20, 100, 100, 0)
        if scenario == 'gc_dependency':
            span(21, 89, blocker, GC)
        emit(88, blocker, 'sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=0')
        switch(90, blocker, blocker, 0)
        switch(90, 100, 0, 100)
    switch(110, 100, 100, 0)

    path = tmp_path / 'frame.ftrace'
    path.write_text(''.join(event for _, _, event in sorted(events)), encoding='utf8')
    source = _source('tags', path, platform='all', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config()
    config['frame_platform'] = platform
    manifest = dict(run_id='tags', config=config, sources=[source], metrics=[], local_scopes=[])
    request = _request(manifest, 'tags', 'tags', native_unit.implementation_identity(),
                       output_profile=None if scenario == 'report' else 'report')
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    if scenario != 'report':
        request.update(final_frame_results=True, frame_cards_only=True)
    analysis = native_unit.execute(request)['analysis']
    frame, = (row for row in analysis['findings'] if row['metric_kind'] == 'jank')
    if scenario == 'report':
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


def tags(frame):
    return {row['id']: row['evidence'] for row in frame.get('special_frame_tags', [])}


@pytest.mark.parametrize(('platform', 'scenario', 'expected'), [
    ('harmony', 'markers', {}),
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
