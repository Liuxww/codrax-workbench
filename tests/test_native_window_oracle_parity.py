"""Production-ABI window regressions against the retired Python contracts.

Expected bounds come from window_analysis._outside_window_result; Excel startup
start/ownership semantics come from startup_windows._discover_in_window. These
assert the observable contract without importing the retired solver at runtime.
No parser, scope planner or native result is mocked.
The mature 39e508e/9b8f131 UI progress observations remain local observations;
they do not assert target-wide content supply or actual buffer presentation.
"""
import hashlib
from copy import deepcopy
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _execute, _source, _window_startup_trace
from test_native_frame_report_parity import joint_trace


def _source_for(path, source_id='window-source'):
    return _source(source_id, path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def _row(**values):
    return dict(dict(row=2, source_id='window-source', kind='fence-gap',
                     start_ms=1000, end_ms=1100, platform='aosp',
                     application_name='com.example.app'), **values)


def _semantic_result(value, parent=''):
    # Only this acquisition audit value changes saved -> reused. Preserve
    # every other error, truncation, budget and decoding diagnostic.
    if isinstance(value, dict):
        return {key: _semantic_result(item, parent+'.'+key if parent else key)
                for key, item in value.items()
                if not (parent.endswith('source_status.diagnostics') and key == 'recovery_status')}
    if isinstance(value, list):
        return [_semantic_result(item, parent) for item in value]
    return value


@pytest.mark.parametrize('explicit_thread', [False, True])
@pytest.mark.parametrize('start_ms,end_ms,outside', [
    (900, 990, True),       # end equals first event: half-open, no overlap
    (989, 991, False),      # contains first event
    (1110, 1111, False),    # last event is an instant, not an exclusive bound
    (1111, 1120, True),
])
def test_physical_window_bounds_precede_thread_and_fence_scope_selection(
        tmp_path, explicit_thread, start_ms, end_ms, outside):
    source = _source_for(joint_trace(tmp_path / 'bounds.ftrace'))
    row = _row(start_ms=start_ms, end_ms=end_ms)
    if explicit_thread:
        row['thread_id'] = 100
    analysis = _execute(tmp_path, [source], kind='fence-gap', rows=[row])['analysis']
    window = analysis['window_calculations'][0]
    assert window['window'] == row
    assert (window['status'] == 'outside_trace') is outside
    if outside:
        assert window['trace_bounds_ms'] == [990, 1110]
        assert window['frame_count'] == 0
        assert window['details'] == window['findings'] == []
        assert analysis['scope_findings'] == []
    else:
        assert window['status'] == 'analyzed'


@pytest.mark.parametrize('start,end', [(1000, 1000), (1100, 1000), (-1, 1000)])
def test_invalid_half_open_window_never_manufactures_scope_or_cause(tmp_path, start, end):
    source = _source_for(joint_trace(tmp_path / 'invalid-range.ftrace'))
    row = _row(start_ms=start, end_ms=end, thread_id=100)
    analysis = _execute(tmp_path, [source], kind='fence-gap', rows=[row])['analysis']
    window = analysis['window_calculations'][0]
    assert window['status'] == 'invalid_trace'
    assert window['frame_count'] == 0 and not window['details'] and not window['findings']
    assert not analysis['scope_findings']


def test_empty_input_is_skipped_invalid_rather_than_an_unknown_success(tmp_path):
    path = tmp_path / 'empty.ftrace'
    path.write_text('# synthetic empty Trace\n', encoding='utf8')
    source = _source_for(path)
    analysis = _execute(tmp_path, [source], kind='fence-gap', rows=[_row()])['analysis']
    window = analysis['window_calculations'][0]
    assert analysis['sources'][0]['skipped_invalid'] is True
    assert window['status'] == 'skipped_invalid' and window['skipped_invalid'] is True
    assert window['frame_count'] == 0 and not window['findings']


def test_observed_interval_without_application_frame_remains_unresolved(tmp_path):
    path = tmp_path / 'no-app-frame.ftrace'
    path.write_text(
        'com.example.app-100 (100) [000] .... 1.000000: print: B|100|ordinaryWork\n'
        'com.example.app-100 (100) [000] .... 1.100000: print: E\n', encoding='utf8')
    analysis = _execute(tmp_path, [_source_for(path)], kind='fence-gap', rows=[_row()])['analysis']
    window = analysis['window_calculations'][0]
    assert window['status'] == 'analyzed'
    assert window['frame_count'] == 0 and not window['findings']
    assert window['frame_decision']['kind'] == 'no_frame'
    assert window['explanation_coverage']['status'] == 'insufficient'
    assert window['conclusion'] not in ('正常', '已排除', '无异常')


def test_excel_startup_preserves_input_start_and_separate_lifecycle_anchor(tmp_path):
    path = _window_startup_trace(tmp_path / 'startup.ftrace')
    row = _row(kind='startup', application_name='用户应用名', start_ms=1000, end_ms=1500)
    result = _execute(tmp_path, [_source_for(path)], kind='startup', rows=[row])
    calculation = result['analysis']['startup_calculations']
    assert calculation['windows'][0]['status'] == 'matched'
    assert len(calculation['startups']) == 1
    startup = calculation['startups'][0]
    assert startup['application_name'] == row['application_name']
    assert startup['start_us'] == 1_000_000
    assert startup['complete_us'] == 1_500_000
    assert startup['durations_ms']['complete'] == 500
    assert startup['observation']['application_start_ns'] == 1_100_000_000
    assert startup['observation']['start_evidence'] == 'external_Excel_interval_start'
    assert startup['first_frame_endpoint']['presentation_claim'] is False
    recovered = _execute(tmp_path, [_source_for(path)], kind='startup', rows=[row],
                         input_assets=result['continuation']['assets'])
    assert _semantic_result(recovered['analysis']['startup_calculations']) == _semantic_result(calculation)


def test_ambiguous_excel_startup_keeps_unknown_instead_of_picking_a_thread(tmp_path):
    path = _window_startup_trace(tmp_path / 'ambiguous.ftrace', second_application=True)
    row = _row(kind='startup', application_name='显示名称', start_ms=1000, end_ms=1500)
    analysis = _execute(tmp_path, [_source_for(path)], kind='startup', rows=[row])['analysis']
    assert analysis['startup_calculations']['startups'] == []
    assert analysis['startup_calculations']['windows'][0]['status'] == 'application_unresolved'
    resolution = analysis['external_frame_resolution'][0]
    assert resolution['candidate_count'] == 2
    assert resolution['reason'] == 'ambiguous_startups_in_window'


def test_cancelled_window_does_not_invalidate_saved_source_recovery(tmp_path):
    path = joint_trace(tmp_path / 'cancel-recover.ftrace', post_wait=False, render_identity=999)
    source = _source_for(path)
    row = _row(start_ms=1090, end_ms=1105)
    first = _execute(tmp_path, [source], kind='fence-gap', rows=[row])
    manifest = dict(run_id='native-parallel-1', config=_config(), sources=[source],
                    metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'native-parallel-1', 'frozen-test-fingerprint',
                       native_unit.implementation_identity(), kind='fence-gap', rows=[row])
    request['input_assets'] = first['continuation']['assets']
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(request, cancelled=lambda: True)
    recovered = native_unit.execute(request)
    assert _semantic_result(recovered['analysis']['window_calculations']) == \
        _semantic_result(first['analysis']['window_calculations'])
    assert recovered['continuation']['investigation']['dependency_queries'] == \
        first['continuation']['investigation']['dependency_queries']


def _bounded_dependency_request(tmp_path, nodes=1):
    from synthetic_trace_fixture import write_trace
    path = tmp_path / 'dependency.ftrace'
    write_trace(path, 1, 'sleep', 'target')
    # The generic corpus explicitly does not claim its DrawFrame marker is an
    # Android frame. This window/continuation fixture needs a real doFrame and
    # the complete 94us scope asserted below, not an unrelated empty window.
    text=path.read_text(encoding='utf8').replace('worker-','com.example.app-')
    text=text.replace('B|100|DrawFrame','B|100|Choreographer#doFrame 42')
    text=text.replace('1.000080: tracing_mark_write: E','1.000095: tracing_mark_write: E')
    path.write_text(text,encoding='utf8')
    source = _source_for(path)
    config = _config()
    config['budgets']['max_investigation_nodes'] = nodes
    config['thresholds']['sleep_wakeup_min_duration_us'] = 0
    manifest = dict(run_id='window-continuation', config=config, sources=[source],
                    metrics=[], local_scopes=[], comparison_context={})
    row = _row(start_us=1_000_001, end_us=1_000_095, thread_id=10)
    del row['start_ms'], row['end_ms']
    request = _request(manifest, 'window-continuation', 'window-continuation',
                       native_unit.implementation_identity(), kind='fence-gap', rows=[row])
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    return request


def _continue_request(request, result, additional_nodes=4):
    request = deepcopy(request)
    receipts = result['continuation']['investigation']['dependency_queries']
    selected = [key for key, row in receipts.items() if row['frontier']]
    assert selected, 'fixture must exercise an actual resumable native frontier'
    request['continuation'] = dict(previous=result['continuation'], completed_analysis=result['analysis'])
    request['input_assets'] = result['continuation']['assets']
    request['budget_receipt'] = result['continuation']['budget_receipt']
    request['continuation_request'] = dict(generation=2, additional_nodes=additional_nodes,
                                           observation_ids=selected)
    return request


def test_sys_dependency_receipt_authenticates_completed_result(tmp_path):
    from test_sys_native_facts import capture,sw

    # Use a 40 ms Sleep so the one-node budget leaves a real worker frontier.
    path=capture(tmp_path/'dependency.sys',[
        (0,'sched_switch',20,sw(20,10)),
        (1_000_000,'print',10,dict(buffer='B|100|Choreographer#doFrame 42')),
        (10_000_000,'sched_switch',10,sw(10,20,'S')),
        (50_000_000,'sched_wakeup',20,dict(pid=10,success=1)),
        (60_000_000,'sched_switch',20,sw(20,10)),
        (95_000_000,'print',10,dict(buffer='E')),
        (100_000_000,'sched_switch',10,sw(10,20)),
    ],names={10:'com.example.app',20:'worker'},processes={10:100,20:100})
    source=dict(_source_for(path),format='openharmony_sys')
    config=_config()
    config['budgets']['max_investigation_nodes']=1
    config['thresholds']['sleep_wakeup_min_duration_us']=0
    manifest=dict(run_id='sys-resume',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'sys-resume','sys-resume',native_unit.implementation_identity(),
                     kind='fence-gap',rows=[_row(start_ms=1001,end_ms=1095,thread_id=10)])
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    resumed=_continue_request(request,native_unit.execute(request))
    reply=native_unit.execute(resumed)
    queries=reply['continuation']['investigation']['dependency_queries']
    assert next(iter(queries.values()))['generation']==2
    saved=next(iter(resumed['continuation']['previous']['investigation']['dependency_queries'].values()))
    saved['completed']['detail']='changed after signing'
    with pytest.raises(native_unit.NativeUnitRejected,match='integrity'):
        native_unit.execute(resumed)


def test_native_continuation_restores_graph_facts_and_preserves_one_grant_per_generation(tmp_path):
    request = _bounded_dependency_request(tmp_path)
    first = native_unit.execute(request)
    finding = first['analysis']['window_calculations'][0]['details'][0]
    graph = finding['result']['wakeup_source_graph']
    assert graph['status'] == 'budget_exhausted' and len(graph['nodes']) == 1 and graph['frontier']
    protocol = finding['result']['continuation']
    assert protocol['schema'] == 'perfsage-vnext-continuation/1'
    assert protocol['source_snapshot']['sha256'] == request['manifest']['sources'][0]['sha256']
    assert protocol['requested_scope']['start_ns'] == 1_000_001_000
    assert protocol['requested_scope']['end_ns'] == 1_000_095_000
    assert protocol['partial_reasons'][0]['code'] == 'wakeup_node_budget_exhausted'
    resumed_request = _continue_request(request, first)
    stopped = deepcopy(resumed_request)
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(stopped, cancelled=lambda: True)
    resumed = native_unit.execute(resumed_request)
    repeated = native_unit.execute(resumed_request)
    assert repeated['continuation']['investigation'] == resumed['continuation']['investigation']
    assert repeated['continuation']['budget_receipt'] == resumed['continuation']['budget_receipt']
    second_finding = resumed['analysis']['window_calculations'][0]['details'][0]
    second_graph = second_finding['result']['wakeup_source_graph']
    assert second_graph['status'] == 'observed_sources' and len(second_graph['nodes']) == 2
    assert not second_graph['frontier']
    assert second_finding['result']['continuation']['generation'] == 2
    assert second_finding['result']['continuation']['stop_reason'] == 'completed'
    assert second_finding['result']['continuation']['continuation_token'] is None
    # An uninterrupted run has the same graph facts; budget receipts/tokens
    # deliberately record a different execution history.
    complete_request = _bounded_dependency_request(tmp_path, nodes=5)
    complete = native_unit.execute(complete_request)
    complete_graph = complete['analysis']['window_calculations'][0]['details'][0]['result']['wakeup_source_graph']
    assert complete_graph == second_graph


@pytest.mark.parametrize('field', ['token', 'budget', 'frontier', 'visited', 'scope'])
def test_native_continuation_rejects_tampered_receipt_before_using_saved_facts(tmp_path, field):
    request = _bounded_dependency_request(tmp_path)
    first = native_unit.execute(request)
    resumed = _continue_request(request, first)
    query = next(iter(resumed['continuation']['previous']['investigation']['dependency_queries'].values()))
    if field == 'token':
        query['continuation_token'] = 'tampered'
    elif field == 'budget':
        query['effective_budget']['max_dependency_nodes'] += 20
    elif field == 'frontier':
        query['frontier'] = []
    elif field == 'visited':
        query['visited'] = []
    else:
        query['query_identity']['end_ns'] += 1
    with pytest.raises(native_unit.NativeUnitRejected, match='continuation|identity|integrity'):
        native_unit.execute(resumed)


@pytest.mark.parametrize('generation,additional_nodes', [(1, 4), (3, 4), (2, 0), (2, 1_000_001)])
def test_native_continuation_rejects_stale_skipped_or_invalid_grants(tmp_path, generation, additional_nodes):
    request = _bounded_dependency_request(tmp_path)
    resumed = _continue_request(request, native_unit.execute(request))
    resumed['continuation_request'].update(generation=generation, additional_nodes=additional_nodes)
    with pytest.raises(native_unit.NativeUnitRejected, match='generation|additional_nodes'):
        native_unit.execute(resumed)


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys', 'openharmony_sys_export'])
def test_parser_event_budget_has_distinct_native_source_status(tmp_path, format):
    from test_native_parallel_1_sources_scopes import _make_binary_sys, _make_official_export
    if format == 'text_ftrace':
        path = joint_trace(tmp_path / 'budget.ftrace')
    elif format == 'openharmony_sys':
        path = tmp_path / 'budget.sys'
        _make_binary_sys(path)
    else:
        path = tmp_path / 'budget.db'
        _make_official_export(path)
    request = _bounded_dependency_request(tmp_path)
    source = _source_for(path)
    source['format'] = format
    request['manifest']['sources'] = [source]
    request['manifest']['config']['budgets']['max_events_per_trace'] = 1
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'budget-facts'))]
    analysis = native_unit.execute(request)['analysis']
    actual = analysis['sources'][0]
    assert actual['status'] == 'budget_exhausted'
    assert actual['error_code'] == 'parse_budget_exhausted'
    assert 'budget' in actual['error']
    assert not actual.get('skipped_invalid')
    assert not analysis['scope_findings']


@pytest.mark.parametrize('callback_now', [True, False])
def test_harmony_frame_directory_prefers_wm_entry_per_thread_and_keeps_callback_fallback(tmp_path, callback_now):
    events = []
    def event(stamp, tid, payload):
        events.append((stamp, 'com.example.harmony-%d (%d) [000] .... %.9f: print: %s\n' %
                       (tid, tid, stamp, payload)))
    event(1.0, 100, 'B|100|H:ReceiveVsync name:WM_main now:777 vsyncId:42')
    event(1.01, 100, 'B|100|H:OnVsyncEvent now:777')
    event(1.09, 100, 'E')
    event(1.1, 100, 'E')
    # A different application thread has no ReceiveVsync entry. Its callback
    # remains a frame even if the optional now payload is absent.
    event(1.02, 200, 'B|200|H:OnVsyncEvent' + (' now:888' if callback_now else ''))
    event(1.08, 200, 'E')
    path = tmp_path / 'harmony-directory.ftrace'
    path.write_text(''.join(line for _, line in sorted(events)), encoding='utf8')
    source = dict(_source_for(path), platform='openharmony')
    analysis = _execute(tmp_path, [source], kind='fence-gap',
                        rows=[_row(platform='harmony')])['analysis']
    assert analysis['frame_inventory']['frame_count'] == 2
    candidates = analysis['window_calculations'][0]['frame_decision']['candidate_frames']
    # The directory includes both source threads; application selection keeps
    # the WM application's main frame and does not merge another process.
    assert len(candidates) == 1
    by_tid = {row['thread_id']: row for row in candidates}
    assert by_tid[100]['start_ns'] == 1_000_000_000
    assert by_tid[100]['end_ns'] == 1_100_000_000
    assert by_tid[100]['frame_identity'] == 42
    assert 'ReceiveVsync name:WM_' in by_tid[100]['name']
    callback=tmp_path/'callback-only.ftrace'
    callback.write_text(''.join(line for line in path.read_text(encoding='utf8').splitlines(True)
        if 'harmony-200 ' in line),encoding='utf8')
    fallback=_execute(tmp_path, [dict(_source_for(callback),platform='openharmony')],
        kind='fence-gap',rows=[_row(platform='harmony')])['analysis']
    assert fallback['frame_inventory']['frame_count']==1
    callback_frames=fallback['window_calculations'][0]['frame_decision']['candidate_frames']
    assert len(callback_frames)==1 and callback_frames[0]['thread_id']==200
    assert callback_frames[0]['start_ns'] == 1_020_000_000
    assert callback_frames[0]['end_ns'] == 1_080_000_000


def test_fragment_inventory_is_a_coarse_acquisition_pass_with_reusable_assets(tmp_path):
    path = joint_trace(tmp_path / 'fragment-inventory.ftrace')
    source = _source_for(path)
    manifest = dict(run_id='inventory', config=_config('external'), sources=[source],
                    metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'inventory-unit', 'inventory-fingerprint',
                       native_unit.implementation_identity())
    request['planning_mode'] = 'fragment_inventory'
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    first = native_unit.execute(request)
    assert first['schema'] == 'native-analysis-unit-result/1'
    assert first['analysis']['planning_mode'] == 'fragment_inventory'
    assert first['analysis']['status'] == 'succeeded'
    assert first['analysis']['sources'][0]['source_id'] == source['source_id']
    assert first['diagnostics']['scopes'] == 0
    assert not first['analysis'].get('findings')
    assert first['receipt']['payload']['planning_mode'] == 'fragment_inventory'
    assert first['continuation']['investigation']['eligible_observation_ids'] == []
    candidates = first['analysis']['fragment_candidates']
    assert candidates['schema'] == 'native-fragment-candidates/1'
    assert candidates['source_identities']
    assert candidates['rows']
    assert all(row['source_id'] == source['source_id'] for row in candidates['rows'])
    assert first['continuation']['assets']
    request['input_assets'] = first['continuation']['assets']
    second = native_unit.execute(request)
    assert second['analysis']['fragment_candidates'] == candidates
    assert second['diagnostics']['source_diagnostics'][0]['diagnostics']['recovery_status'] == 'reused'
    request['planning_mode'] = 'not-a-planning-mode'
    with pytest.raises(native_unit.NativeUnitRejected, match='planning mode'):
        native_unit.execute(request)


def _short_submission_trace(path, *, submitted=False, render_pid=123, render_id=2,
                            first_render=True, numbered=True):
    rows = []
    def event(stamp, tid, pid, comm, payload):
        rows.append((stamp, '%s-%d (%d) [000] .... %.9f: print: %s\n' %
                     (comm, tid, pid, stamp, payload)))
    for identity, stamp in ((1, 100.01), (2, 100.03)):
        event(stamp, 123, 123, 'com.example.app', 'B|123|Choreographer#doFrame %d' % identity)
        event(stamp+.005, 123, 123, 'com.example.app', 'E')
    if first_render:
        event(100.012, 124, render_pid, 'RenderThread', 'B|%d|DrawFrames 1' % render_pid)
        event(100.014, 124, render_pid, 'RenderThread', 'E')
    stamp = 100.033 if submitted else 100.079
    event(stamp, 124, render_pid, 'RenderThread', 'B|%d|DrawFrames%s' %
          (render_pid, ' %d' % render_id if numbered else ''))
    event(stamp+.003, 124, render_pid, 'RenderThread', 'B|%d|eglSwapBuffersWithDamageKHR' % render_pid)
    event(stamp+.004, 124, render_pid, 'RenderThread', 'E')
    event(stamp+.005, 124, render_pid, 'RenderThread', 'E')
    event(100.10, 123, 123, 'com.example.app', 'B|123|trace-tail')
    event(100.101, 123, 123, 'com.example.app', 'E')
    path.write_text(''.join(line for _, line in sorted(rows)), encoding='utf8')
    return path


@pytest.mark.parametrize('submitted,expected', [(False, '应用未送显'), (True, '前序帧未送显')])
def test_native_short_window_preserves_submission_observations_without_claiming_a_fence_cause(tmp_path, submitted, expected):
    path = _short_submission_trace(tmp_path / 'short.ftrace', submitted=submitted)
    row = _row(start_ms=100010, end_ms=100060)
    result = _execute(tmp_path, [_source_for(path)], kind='fence-gap', rows=[row])
    window = result['analysis']['window_calculations'][0]
    assert window['status'] == 'analyzed' and window['frame_count'] == 2
    assert window['frame_decision']['kind'] == 'short_frames'
    assert window['conclusion'] == expected
    submission = window['renderthread_submission']
    assert submission['attribution'] == 'same_process' and submission['thread_ids'] == [124]
    assert len(submission['markers']) == int(submitted)
    assert len(submission['frame_submissions']) == 2
    assert not window['findings']
    assert any(item.get('source') == 'window_submission' and item['causal_claim'] is False
               for item in window['observations'])
    if submitted:
        assert window['candidate_submission_sequence']['frame_ids'] == ['1']
    else:
        assert window['candidate_submission_classification'] == 'application_not_submitted'
    if submitted:assert window['submission_sequence']['frame_ids'] == ['1']
    else:assert window['submission_sequence'] is None
    assert window['native_window_conclusion']['status'] == 'supported'
    assert window['native_window_conclusion']['causal_claim'] is False
    assert window['explanation_coverage']['status'] == 'insufficient'
    recovered = _execute(tmp_path, [_source_for(path)], kind='fence-gap', rows=[row],
                         input_assets=result['continuation']['assets'])
    assert recovered['analysis']['window_calculations'][0]['renderthread_submission'] == submission


@pytest.mark.parametrize('render_pid,render_id', [(777, 2), (123, 999)])
def test_native_short_window_does_not_use_other_process_or_frame_submission(tmp_path, render_pid, render_id):
    path = _short_submission_trace(tmp_path / 'unrelated.ftrace', submitted=True,
                                   render_pid=render_pid, render_id=render_id)
    window = _execute(tmp_path, [_source_for(path)], kind='fence-gap',
                      rows=[_row(start_ms=100010, end_ms=100060)])['analysis']['window_calculations'][0]
    assert not window['renderthread_submission']['markers']
    assert window['frame_decision']['submission_classification'] != 'submitted'
    assert not window['findings']


def test_native_short_window_missing_render_ids_keeps_submission_unknown(tmp_path):
    path = _short_submission_trace(tmp_path / 'unnumbered.ftrace', submitted=True,
                                   first_render=False, numbered=False)
    window = _execute(tmp_path, [_source_for(path)], kind='fence-gap',
                      rows=[_row(start_ms=100010, end_ms=100060)])['analysis']['window_calculations'][0]
    assert window['renderthread_submission']['window_markers']
    assert not window['renderthread_submission']['markers']
    assert window['frame_decision']['submission_classification'] == 'unknown'
    assert window['diagnostic_reason'] == 'render_frame_id_unavailable'
    assert '待确认' in window['conclusion'] and not window['findings']


def test_native_short_window_preserves_empty_frames_before_the_first_owned_render_draw(tmp_path):
    path = _short_submission_trace(tmp_path / 'first-draw.ftrace', submitted=True, first_render=False)
    window = _execute(tmp_path, [_source_for(path)], kind='fence-gap',
                      rows=[_row(start_ms=100010, end_ms=100060)])['analysis']['window_calculations'][0]
    assert window['candidate_draw_sequence']['frame_ids'] == ['1']
    assert window['candidate_draw_sequence']['first_drawn_frame_id'] == '2'
    assert window['draw_sequence']['frame_ids'] == ['1']
    assert window['frame_decision']['submission_classification'] == 'preceding_not_submitted'
    assert window['submission_sequence']['frame_ids'] == ['1']
    assert window['conclusion'] == '前序帧未送显' and not window['findings']


def test_excel_short_fence_submission_observation_reaches_the_formal_native_report(tmp_path):
    from test_vnext_window_inputs import _workbook
    from perfsage.vnext import tasks
    from perfsage.vnext.window_inputs import read_windows
    from perfsage.vnext.result_store import read_result
    path = _short_submission_trace(tmp_path / 'excel-short.ftrace')
    config = _config('present_fence');config['frame_platform'] = 'guest'
    workbook = tmp_path/'short.xlsx'
    _workbook(workbook,trace=str(path),start=100010,end=100060,include_application=False)
    rows = [dict(row,platform='guest',side='target')
            for row in read_windows(workbook,default_application='com.example.app')]
    workspace = tmp_path / 'formal'
    task = tasks.submit_window_task(workspace, 'short-excel', rows,
                                    kind='fence-gap', configuration=config)
    task = tasks.execute_task(workspace, task['run_id'])
    result = read_result(Path(task['artifacts']['result.json']))
    report = task['artifacts']['report.html']
    assert result['windows'][0]['conclusion'] == '应用未送显'
    assert result['windows'][0]['native_window_conclusion']['causal_claim'] is False
    assert result['windows'][0]['frame_count'] == 2
    assert result['windows'][0]['renderthread_submission']['attribution'] == 'same_process'
    assert Path(report).is_file()


def test_operation_catalogue_bounds_do_not_create_root_scopes_for_normal_frames(tmp_path):
    path = joint_trace(tmp_path / 'normal-operations.ftrace')
    source = dict(_source_for(path), test_case_name='打开页面', test_case_execution_id='run-2')
    config = _config();config['jank_detection']['frame_duration_ms'] = 500
    operation = dict(source_id=source['source_id'], side='target', test_case_name='打开页面',
                     test_case_execution_id='run-2', operation_name='点击', operation_index=1,
                     start_us=990000, end_us=1110000, time_domain='trace')
    manifest = dict(run_id='operation-only', config=config, sources=[source], metrics=[],
                    local_scopes=[operation], comparison_context={})
    request = _request(manifest, 'operation-only', 'operation-only', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    result = native_unit.execute(request)
    assert result['diagnostics']['scopes'] == 0
    assert not result['analysis']['findings']
    assert result['diagnostics']['scope_plan']['operation_catalogue_binding_only_rows'] == 1
    rows = result['analysis']['operation_frame_observations']['rows']
    assert rows and all(row['scope']['operation_name'] == '点击' for row in rows)


def test_explicit_local_analysis_interval_keeps_existing_query_semantics(tmp_path):
    path = joint_trace(tmp_path / 'explicit-local.ftrace')
    source = _source_for(path)
    scope = dict(source_id=source['source_id'], thread_id=100, test_case_name='手工取证',
                 analysis_interval=dict(start_ns=1_000_000_000, end_ns=1_100_000_000))
    manifest = dict(run_id='explicit-local', config=_config(), sources=[source], metrics=[],
                    local_scopes=[scope], comparison_context={})
    request = _request(manifest, 'explicit-local', 'explicit-local', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    result = native_unit.execute(request)
    assert result['diagnostics']['scopes'] >= 1
    assert result['diagnostics']['scope_plan']['operation_catalogue_binding_only_rows'] == 0
    assert any(row['analysis_purpose'] == 'explicit_window' for row in result['analysis']['findings'])


def test_inventory_fact_recovery_preserves_prepared_source_provenance(tmp_path):
    path = joint_trace(tmp_path / 'converted.ftrace')
    source = _source_for(path)
    manifest = dict(run_id='conversion-provenance', config=_config('external'), sources=[source],
                    metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'conversion-provenance', 'conversion-provenance',
                       native_unit.implementation_identity())
    provenance = dict(conversion=dict(status='converted', original_path=str(path), adapter='fixture'),
                      archive_member='captures/converted.ftrace', adapter_caveats=['synthetic adapter'],
                      trace_streamer_identity=dict(adapter='fixture', revision='r1'))
    request['planning_mode'] = 'fragment_inventory'
    request['preparation_identity']['trace_streamer_identity'] = provenance['trace_streamer_identity']
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'), **provenance)]
    first = native_unit.execute(request)
    asset = first['continuation']['assets'][0]
    assert all(asset[key] == value for key, value in provenance.items())
    request['input_assets'] = first['continuation']['assets']
    recovered = native_unit.execute(request)
    for key, value in provenance.items():
        assert recovered['analysis']['sources'][0][key] == value
    assert recovered['analysis']['sources'][0]['path'] == str(path)
    assert recovered['analysis']['sources'][0]['format'] == 'text_ftrace'


def test_bounded_frame_work_facts_reach_native_result_without_raw_trace_projection(tmp_path):
    from test_native_frame_report_parity import execute
    path = joint_trace(tmp_path / 'frame-work.ftrace')
    analysis = execute(tmp_path, [_source_for(path)], 'guest')
    finding = next(row for row in analysis['findings'] if row['metric_kind'] == 'jank')
    facts = finding['native_frame_work_facts']
    assert facts['functions']
    for call in facts['functions']:
        assert call['thread_id'] == 100 and call['id'] is not None
        assert call['start_ns'] < call['end_ns']
        assert sum(call['states_ns'].values()) + call['unknown_ns'] == call['end_ns'] - call['start_ns']
        assert call['complete'] is call['scheduler_coverage_complete']
        assert call['complete'] is (call['unknown_ns'] == 0)
        assert isinstance(call['marker_complete'], bool) and isinstance(call['is_async'], bool)
        assert 'sleep' in call['state_intervals_ns']
    running = facts['resource_context']['target_running_intervals']
    assert running and all(row['cpu'] == 0 and row['start_ns'] < row['end_ns'] for row in running)
    transitions = facts['scheduler_transitions']
    assert transitions['switch_count'] == sum(row['count'] for row in transitions['pairs'])
    assert transitions['short_span_threshold_ns'] == 1_000_000
    assert all(row['from_state'] != row['to_state'] for row in transitions['pairs'])


def test_native_scenario_facts_retain_typed_binder_identity_and_real_worker_state(tmp_path):
    from test_native_frame_report_parity import execute
    path = tmp_path / 'ipc-lifecycle.ftrace'
    events = []
    def event(stamp, tid, name, payload, pid):
        events.append((stamp, f'{name}-{tid} ({pid}) [000] .... {stamp:.9f}: {payload}\n'))
    event(.99, 0, 'swapper', 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120', 0)
    event(.995, 200, 'binder-svc', 'print: B|200|serviceLifetime', 200)
    event(1, 100, 'com.example.app', 'print: B|100|Choreographer#doFrame 42', 100)
    event(1.01, 100, 'com.example.app', 'binder_transaction: transaction=7 dest_proc=200 dest_thread=200 reply=0 flags=0', 100)
    event(1.011, 100, 'com.example.app', 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=binder-svc next_pid=200 next_prio=120', 100)
    event(1.02, 200, 'binder-svc', 'binder_transaction_received: transaction=7', 200)
    event(1.025, 200, 'binder-svc', 'print: B|200|serviceWork', 200)
    event(1.075, 200, 'binder-svc', 'print: E', 200)
    event(1.08, 200, 'binder-svc', 'binder_transaction: transaction=8 dest_proc=100 dest_thread=100 reply=1 flags=0', 200)
    event(1.088, 200, 'binder-svc', 'sched_wakeup: comm=com.example.app pid=100 prio=120 success=1 target_cpu=0', 200)
    event(1.09, 200, 'binder-svc', 'sched_switch: prev_comm=binder-svc prev_pid=200 prev_prio=120 prev_state=S ==> next_comm=com.example.app next_pid=100 next_prio=120', 200)
    event(1.091, 100, 'com.example.app', 'binder_transaction_received: transaction=8', 100)
    event(1.1, 100, 'com.example.app', 'print: E', 100)
    event(1.11, 200, 'binder-svc', 'print: E', 200)
    event(1.12, 100, 'com.example.app', 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120', 100)
    path.write_text(''.join(row for _, row in sorted(events)), encoding='utf8')
    analysis = execute(tmp_path, [_source_for(path)], 'guest')
    finding = next(row for row in analysis['findings'] if row['metric_kind'] == 'jank')
    evidence = finding['native_frame_work_facts']['scenario_evidence']
    record = next(row for row in evidence['records'] if row['family'] == 'ipc')
    assert record['worker_tid'] == 200 and record['reply_to'] == record['id']
    assert record['relationship']['waiting_thread_id'] == 100
    assert record['relationship']['identity'] == record['id']
    assert record['evidence_refs'] and record['source_positions']
    assert record['worker_results'] and record['worker_states']
    assert all(result['unknown_ns'] == 0 for result in record['worker_results'])
    assert any(call['name'] == 'serviceWork' for result in record['worker_results'] for call in result['functions'])
    assert evidence['endpoint_pairs'] and evidence['queries'] <= evidence['max_queries'] == 8


def test_default_core_art_lock_requires_real_owner_wake_and_reuses_worker_facts(tmp_path):
    from test_native_frame_report_parity import execute
    path = tmp_path / 'art-owner.ftrace'
    events = []
    def event(stamp, tid, name, payload):
        events.append((stamp, f'{name}-{tid} (100) [000] .... {stamp:.9f}: {payload}\n'))
    event(.99, 100, 'com.example.app', 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    event(.995, 101, 'Worker', 'print: B|100|workerLifetime')
    event(1, 100, 'com.example.app', 'print: B|100|Choreographer#doFrame 42')
    event(1.009, 100, 'com.example.app', 'print: B|100|Lock contention on InternTable lock (owner tid: 101)')
    event(1.01, 100, 'com.example.app', 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=Worker next_pid=101 next_prio=120')
    event(1.02, 101, 'Worker', 'print: B|100|sqlite3_step')
    event(1.07, 101, 'Worker', 'print: E')
    event(1.08, 101, 'Worker', 'sched_wakeup: comm=com.example.app pid=100 prio=120 success=1 target_cpu=0')
    event(1.085, 101, 'Worker', 'sched_switch: prev_comm=Worker prev_pid=101 prev_prio=120 prev_state=S ==> next_comm=com.example.app next_pid=100 next_prio=120')
    event(1.09, 100, 'com.example.app', 'print: E')
    event(1.1, 100, 'com.example.app', 'print: E')
    event(1.11, 101, 'Worker', 'print: E')
    event(1.12, 100, 'com.example.app', 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path.write_text(''.join(row for _, row in sorted(events)), encoding='utf8')
    analysis = execute(tmp_path, [_source_for(path)], 'guest')
    finding = next(row for row in analysis['findings'] if row['metric_kind'] == 'jank')
    evidence = finding['native_frame_work_facts']['scenario_evidence']
    lock = next(row for row in evidence['records'] if row['family'] == 'lock')
    assert lock['worker_tid'] == 101 and lock['owner_incarnation'] > 0
    assert lock['relationship']['kind'] == 'lock_owner_wakeup'
    assert lock['wake_evidence']['waker_tid'] == 101
    assert lock['marker']['name'].startswith('Lock contention')
    assert any(call['name'] == 'sqlite3_step' for result in lock['worker_results'] for call in result['functions'])
    assert all(result['unknown_ns'] == 0 for result in lock['worker_results'])


@pytest.mark.parametrize('bounds,expected', [
    ([(900, 990), (1111, 1120)], 'failed'),
    ([(900, 990), (1000, 1100)], 'partial'),
    ([(1000, 1100), (1000, 1100)], 'completed'),
])
def test_native_window_execution_status_aggregates_row_outcomes_without_normalizing_unknown(
        tmp_path, bounds, expected):
    source = _source_for(joint_trace(tmp_path / 'window-status.ftrace'))
    rows = [_row(row=index+2, start_ms=a, end_ms=b) for index, (a, b) in enumerate(bounds)]
    analysis = _execute(tmp_path, [source], kind='fence-gap', rows=rows)['analysis']
    assert analysis['window_execution_status'] == expected
    assert analysis['trace_count'] == 1 and analysis['invalid_traces'] == 0
    for window, (a, b) in zip(analysis['window_calculations'], bounds):
        if b <= 990 or a > 1110:
            assert window['status'] == 'outside_trace'
            assert not window['findings'] and not window['details']
