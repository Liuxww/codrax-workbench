"""Shared GC/JIT decisions and reports through the production native ABI."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source

MS = 1_000_000


def runtime_frame(tmp_path, platform, marker, *, child_ms=0, waiting=False,
                  mode='frame_duration', asynchronous=False, worker=False,
                  child_marker='BusinessWork', report_result=False, runnable=False,
                  object_context=False):
    events = []

    def emit(ms, body, tid=100):
        events.append((ms, len(events), tid, body))

    def span(a, b, name, tid=100):
        emit(a, f'print: B|100|{name}', tid)
        emit(b, 'print: E', tid)

    emit(-20, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    harmony = platform == 'harmony'
    prefix = 'H:ReceiveVsync name:WM_100 now:' if harmony and mode == 'jank_event_sync' else 'H:OnVsyncEvent now:'
    if harmony:
        span(-1, 0, prefix + '999000000 vsyncId:41')
        span(0, 100, prefix + '1000000000 vsyncId:42')
        if mode == 'jank_event_sync':
            span(.1, 99.9, 'H:OnVsyncEvent now:1000000000')
    else:
        span(-1, 0, 'Choreographer#doFrame 41')
        span(0, 100, 'Choreographer#doFrame 42')
    if object_context:
        span(.5, 99.5, 'H:CustomNodeUpdate name:FixtureNode,id:42')
    if asynchronous:
        emit(10, f'print: S|100|{marker}|1')
        emit(90, f'print: F|100|{marker}|1')
    elif worker:
        emit(-10, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=101 next_prio=120', 101)
        span(10, 90, marker, 101)
        emit(110, 'sched_switch: prev_pid=101 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120', 101)
    else:
        span(10, 90, marker)
        if child_ms:
            span(11, 11 + child_ms, child_marker)
    if waiting or runnable:
        emit(20, 'sched_switch: prev_pid=100 prev_prio=120 prev_state=' + ('R' if runnable else 'S') + ' ==> next_pid=0 next_prio=120')
        if waiting:
            emit(80, 'sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=0')
        emit(80, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    if mode == 'jank_event_sync':
        span(95, 96, 'H:JANK_FRAME_UNFILTERED: skipppedFrameTime=150(ms), windowName=app0, filterType=0, pageName=Home, vsyncTime=1000000000(ns)' if harmony else 'jank_event_sync: jank_frames=8')
    emit(110, 'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    path = tmp_path / 'runtime.ftrace'
    path.write_text(''.join(
        f'com.example.app-{tid} (100) [{0 if tid == 100 else 1:03d}] .... {1+ms/1000:.9f}: {body}\n'
        for ms, _, tid, body in sorted(events)), encoding='utf8')
    source = _source('runtime', path, platform='all', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config(mode)
    config['frame_platform'] = platform
    manifest = dict(run_id='runtime', config=config, sources=[source], metrics=[], local_scopes=[])
    request = _request(manifest,
                       'runtime', 'runtime', native_unit.implementation_identity(),
                       output_profile=None if report_result else 'report')
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    if not report_result:
        request.update(final_frame_results=True, frame_cards_only=True)
    analysis = native_unit.execute(request)['analysis']
    findings = [f for f in analysis['findings'] if f['metric_kind'] == 'jank']
    assert len(findings) == 1
    if report_result:
        from perfsage.vnext.native_result_projection import trace_result
        return trace_result(analysis, manifest), findings[0]
    return findings[0]


def causes(frame):
    return {c['root_cause_id']: c for c in frame['native_frame_explanations']}


@pytest.mark.parametrize('platform', ['guest', 'harmony'])
@pytest.mark.parametrize('marker', ['WaitForGC', 'SuspendAll'])
def test_running_wait_label_does_not_become_gc_pause(tmp_path, platform, marker):
    frame = runtime_frame(tmp_path, platform, marker)
    assert frame['states_ns']['sleep'] == 0
    assert not ({'gc_pause', 'runtime_pause', 'gc_completion_wait'} & causes(frame).keys())
    assert not any(h.get('mechanism') == 'runtime_pause' for h in frame['hypotheses'])


@pytest.mark.parametrize('platform', ['guest', 'harmony'])
def test_actual_gc_wait_retains_observed_wait_duration(tmp_path, platform):
    frame = runtime_frame(tmp_path, platform, 'GC: Wait For Completion Alloc', waiting=True)
    row = causes(frame)['gc_pause']
    assert row['impact_duration_ms'] == 60
    assert row['original_root_cause_id'] == 'gc_completion_wait'


@pytest.mark.parametrize('platform', ['guest', 'harmony'])
@pytest.mark.parametrize('marker,identity', [
    ('Alloc young concurrent copying GC', 'gc_execution'),
    ('H:PartialGC::RunPhases0;GCReason0', 'gc_execution'),
    ('H:GC::MarkOldToNew', 'gc_execution'),
    ('H:FullGC::RunPhases;GCReason0', 'gc_execution'),
    ('JIT compiling foo (kind=baseline) from base.dex', 'jit_compile'),
    ('H:JIT::Compiler frontend', 'jit_compile'),
    ('H:JIT::Compiler backend', 'jit_compile'),
])
@pytest.mark.parametrize('child_ms', [70, 79])
def test_runtime_decision_and_report_share_exclusive_amount(tmp_path, platform, marker, identity, child_ms):
    frame = runtime_frame(tmp_path, platform, marker, child_ms=child_ms)
    decisions = [h for h in frame['hypotheses'] if h.get('supplementary') and h.get('mechanism') == identity]
    if child_ms == 79:
        assert identity not in causes(frame)
        assert not decisions
    else:
        row = causes(frame)[identity]
        assert row['impact_duration_ns'] == 10 * MS
        assert row['measurement_basis'] == 'exclusive_running'
        assert len(decisions) == 1 and decisions[0]['impact_ns'] == 10 * MS
        if marker.startswith('H:JIT'):
            assert row['code_provenance']['path'] == 'ecmascript/jit/jit_task.cpp'


@pytest.mark.parametrize('platform', ['guest', 'harmony'])
@pytest.mark.parametrize('mode', ['frame_duration', 'jank_event_sync'])
def test_both_frame_entry_modes_reach_existing_runtime_rules(tmp_path, platform, mode):
    frame = runtime_frame(tmp_path, platform, 'H:GC::MarkOldToNew', mode=mode)
    assert causes(frame)['gc_execution']['impact_duration_ns'] == 80 * MS


@pytest.mark.parametrize('marker', ['H:JIT::Compile:foo', 'H:JIT::Compiler frontend fake', 'Business GC::MarkRoots'])
def test_unreviewed_wrapper_names_are_not_runtime_aliases(tmp_path, marker):
    frame = runtime_frame(tmp_path, 'harmony', marker)
    assert not ({'gc_execution', 'jit_compile'} & causes(frame).keys())


@pytest.mark.parametrize('asynchronous,worker', [(True, False), (False, True)])
@pytest.mark.parametrize('marker,identity', [('H:JIT::Compiler frontend', 'jit_compile'),
                                          ('H:GC::MarkOldToNew', 'gc_execution')])
def test_async_or_unrelated_worker_runtime_is_not_frame_work(tmp_path, asynchronous, worker, marker, identity):
    frame = runtime_frame(tmp_path, 'harmony', marker, asynchronous=asynchronous, worker=worker)
    assert identity not in causes(frame)


@pytest.mark.parametrize('platform', ['guest', 'harmony'])
def test_nested_gc_execution_is_counted_once(tmp_path, platform):
    frame = runtime_frame(tmp_path, platform, 'H:PartialGC::RunPhases0;GCReason0',
                          child_ms=70, child_marker='H:GC::MarkRoots')
    assert causes(frame)['gc_execution']['impact_duration_ns'] == 80 * MS
    rows = [h for h in frame['hypotheses'] if h.get('supplementary') and h.get('mechanism') == 'gc_execution']
    assert len(rows) == 1 and rows[0]['impact_ns'] == 80 * MS


@pytest.mark.parametrize('marker,identity', [('H:GC::MarkOldToNew', 'gc_execution'),
                                          ('H:JIT::Compiler frontend', 'jit_compile')])
def test_runtime_roots_reach_saved_report_without_reanalysis(tmp_path, monkeypatch, marker, identity):
    from perfsage.vnext.legacy_report_adapter import adapt
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.vnext.external_report import project_report

    result, finding = runtime_frame(tmp_path, 'harmony', marker, report_result=True)
    report = adapt(result, explanation_source=lambda *args, **kwargs: {})
    rows = report['frame']['items'][0]['target']['analysis_results']
    assert rows[0]['root_cause_id'] == finding['primary_conclusion']['root_cause_id']
    assert sum(c.get('root_cause_id') == identity for c in rows) == 1
    path = tmp_path / 'analysis.json'
    write_result(path, result)

    def forbidden(*args, **kwargs):
        raise AssertionError('saved report must not reinvestigate')

    monkeypatch.setattr(native_unit, 'execute', forbidden)
    prepare(path)
    with project_report(path) as (saved, _):
        saved_rows = list(saved['frame']['items'])[0]['target']['analysis_results']
        assert saved_rows[0]['root_cause_id'] == rows[0]['root_cause_id']
        assert sum(c.get('root_cause_id') == identity for c in saved_rows) == 1


@pytest.mark.parametrize('marker,identity', [('H:GC::MarkOldToNew', 'gc_execution'),
                                          ('H:JIT::Compiler frontend', 'jit_compile')])
def test_runtime_absorbs_only_exact_secondary_function_work(tmp_path, marker, identity):
    frame = runtime_frame(tmp_path, 'harmony', marker, runnable=True, object_context=True)
    assert frame['primary_conclusion']['mechanism'] != 'function_load'
    secondary = next(h for h in frame['hypotheses'] if h.get('mechanism') == 'function_load')
    assert secondary['status'] == 'not_applicable'
    assert secondary['covered_by_mechanism'] == identity
    assert secondary['function_detail']['exclusive_running_ns'] == 20 * MS
    row = causes(frame)[identity]
    assert row['impact_duration_ns'] == 20 * MS
    assert row['investigation_detail']['covered_functions'][0]['exclusive_running_ns'] == 20 * MS
    original = secondary['function_detail']['object_evidence']
    assert original and original in row['evidence']
    assert row['investigation_detail']['covered_functions'][0]['object_evidence'] == original
