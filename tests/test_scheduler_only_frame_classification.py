"""Explicit external frame bounds; Trace has scheduler events and no calls at all."""
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
import subprocess
from time import perf_counter
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.analysis_execution_policy import deterministic_configuration
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture, sw
from test_unknown_cpu_production_flow import publish_html, LOAD_TITLE, TITLE
from test_report_count_conservation import guard_saved_frame_projection


def scheduler_only(path, format, *, wakeups=True, tail_doframe=False, runnable_ns=1_000_000,
                   io_ns=1_000_000, mixed=True):
    events = [(0, 'sched_switch', 100, sw(0, 100))]
    for cycle in range(4 if mixed else 0):
        for index, state in enumerate(('R', 'S', 'D', 'D')):
            start = 10_000_000 + cycle * 20_000_000 + index * 5_000_000
            gap = runnable_ns if state == 'R' else io_ns if index == 3 else 1_000_000
            events.append((start, 'sched_switch', 100, sw(100, 200, state)))
            if index == 3:
                events.append((start + 100_000, 'sched_blocked_reason', 100,
                               dict(pid=100, iowait=1, caller='io_schedule')))
            if wakeups:
                events.append((start + gap, 'sched_wakeup', 200,
                               dict(pid=100, prio=120, success=1, target_cpu=0)))
            events.append((start + gap, 'sched_switch', 200, sw(200, 100, 'S')))
    if tail_doframe:
        events.extend([(99_500_000, 'print', 100, dict(buf='B|100|Choreographer#doFrame 42')),
                       (100_000_000, 'print', 100, dict(buf='E'))])
    events.append((110_000_000, 'sched_switch', 100, sw(100, 0, 'S')))
    events.sort(key=lambda row: row[0])
    assert sum(kind == 'print' for _, kind, _, _ in events) == (2 if tail_doframe else 0)
    if format == 'openharmony_sys':
        return capture(path, events, names={100: 'app', 200: 'worker'}, processes={100: 100, 200: 200})
    rows = []
    for stamp, kind, tid, fields in events:
        name = 'app' if tid == 100 else 'worker'
        body = fields['buf'] if kind == 'print' else ' '.join('%s=%s' % item for item in fields.items())
        rows.append('%s-%d (%d) [000] .... %.9f: %s: %s\n' %
                    (name, tid, tid, 1 + stamp / 1e9, kind, body))
    path.write_text(''.join(rows), encoding='utf8')
    return path


def external_context(tmp_path, format, paired, wakeups, *, tail_doframe=False,
                     runnable_ns=1_000_000, io_ns=1_000_000, mixed=True):
    config = deterministic_configuration(_config('external'))
    config.setdefault('inputs', {})['unlabelled_fallback'] = False
    sources, metrics = [], []
    for side in ('target', 'baseline') if paired else ('target',):
        path = scheduler_only(tmp_path / (side + ('.sys' if format == 'openharmony_sys' else '.ftrace')),
                              format, wakeups=wakeups, tail_doframe=tail_doframe,
                              runnable_ns=runnable_ns if side == 'target' else 1_000_000,
                              io_ns=io_ns if side == 'target' else 1_000_000, mixed=mixed)
        sources.append(_source(side, path, side=side, format=format,
                               test_case_name='case', test_case_execution_id='A',
                               sha256=sha256(path.read_bytes()).hexdigest()))
        # Frame identity/bounds are declared input, never inferred from CPU occupancy.
        metrics.append(dict(source_id='external', metric_id=side + '-frame', record_id=side + '-frame',
                            side=side, metric_kind='jank', metric_definition_id='external',
                            definition_revision='1', count=1, scope={},
                            locations=[dict(trace_id=side, unit='ns', start=1_000_000_000,
                                            end=1_100_000_000, thread_id=100)]))
    run = tmp_path / 'run'
    run.mkdir()
    manifest = dict(run_id='scheduler-only', config=config, sources=sources, metrics=metrics,
                    local_scopes=[], comparison_context={}, cache_scope='run')
    return SimpleNamespace(run=run, manifest=manifest, config=config, workers=2,
                           analysis_fingerprint='scheduler-only', source_lifecycle=None,
                           publication_guard=nullcontext, started=perf_counter())


@pytest.mark.parametrize('platform,format', [('aosp', 'text_ftrace'), ('guest', 'text_ftrace'),
                                            ('harmony', 'openharmony_sys')])
@pytest.mark.parametrize('before,after', [(100_000_000, 0), (0, 59_999_000), (100_000_000, 59_999_000), (0, 0)])
def test_frame_capture_bounds(tmp_path, platform, format, before, after):
    ctx = external_context(tmp_path, format, False, True)
    ctx.manifest['sources'][0]['platform'] = platform
    ctx.manifest['metrics'][0]['locations'][0].update(start=1_000_000_000-before, end=1_110_001_000+after)
    request = _request(ctx.manifest, 'scheduler-only', 'scheduler-only', native_unit.implementation_identity())
    request['input_assets'] = [dict(ctx.manifest['sources'][0], cache_directory=str(tmp_path / 'facts'))]
    finding, = native_unit.execute(request)['analysis']['findings']
    assert finding['states_ns']['running'] == 94_000_000
    ledger = finding['frame_attribution']
    if not before and not after:
        assert 'trace_truncation' not in ledger
        return
    cut = ledger['trace_truncation']
    assert (cut['trace_start_ns'], cut['trace_end_ns']) == (1_000_000_000, 1_110_001_000)
    assert (cut['missing_before_ns'], cut['missing_after_ns']) == (before, after)
    assert cut['impact_duration_ns'] == before + after
    assert ledger['totals_us']['trace_truncated'] == (before + after) // 1000
    assert ledger['breakdown_us']['unresolved']['missing'] == 1
    assert sum(ledger['totals_us'].values()) == ledger['duration_us']
    assert sum(r[4]-r[3] for r in ledger['trace_ranges_us'] if r[0]=='trace_truncated') == (before+after)//1000


@pytest.mark.parametrize('side', ['target', 'baseline'])
def test_truncated_frame_publication(tmp_path, monkeypatch, side):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    ctx = external_context(tmp_path, 'text_ftrace', True, True)
    next(m for m in ctx.manifest['metrics'] if m['side'] == side)['locations'][0]['start'] = 900_000_000
    result, data = publish_html(ctx)
    try:
        card, = data['frame']['items']
        frame = card['target'] if side == 'target' else data['frame']['baseline_items'][0]['target']
        title = 'Trace 截断'
        assert frame['root_cause'] == title
        assert frame['analysis_results'][0]['root_cause'] == title
        assert frame['analysis_results'][0]['impact_duration_ms'] == 100
        assert '帧头缺失 100.000 ms' in frame['analysis_results'][0]['evidence']
        assert all('原因待确认' not in r['root_cause'] for r in frame['analysis_results'])
        if side == 'target':
            assert frame['frame_information']['frame_attribution_difference']['status'] == 'trace_truncated'
            assert not card.get('difference_results')
        counts = next(r for r in data['overview']['root_cause_distribution'] if r['root_cause'] == title)
        assert counts['affected_frames' if side == 'target' else 'baseline_count'] == 1
    finally:
        result['findings'].close()


@pytest.mark.parametrize('gap_ms', [2, 30])
def test_truncated_frame_keeps_observed_io(tmp_path, monkeypatch, gap_ms):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    ctx = external_context(tmp_path, 'text_ftrace', False, True, io_ns=4_000_000)
    ctx.manifest['metrics'][0]['locations'][0]['start'] -= gap_ms * 1_000_000
    result, data = publish_html(ctx)
    try:
        target = data['frame']['items'][0]['target']
        causes = target['analysis_results']
        ids = [r.get('root_cause_id') for r in causes]
        assert ids.count('trace_truncated') == 1
        assert (ids.index('trace_truncated') < ids.index('io_blocking')) == (gap_ms > 16)
        ledger = target['frame_information']['frame_attribution']
        assert ledger['totals_us']['io'] == 16_000
        assert ledger['totals_us']['trace_truncated'] == gap_ms * 1000
    finally:
        result['findings'].close()


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('paired', [False, True])
@pytest.mark.parametrize('wakeups', [True, False])
@pytest.mark.parametrize('tail_doframe', [False, True])
def test_scheduler_only_external_frame_classification(tmp_path, monkeypatch, format, paired, wakeups, tail_doframe):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    ctx = external_context(tmp_path, format, paired, wakeups, tail_doframe=tail_doframe)
    request = _request(ctx.manifest, 'scheduler-only', 'scheduler-only', native_unit.implementation_identity())
    request['input_assets'] = [dict(s, cache_directory=str(tmp_path / 'facts' / s['source_id']))
                               for s in ctx.manifest['sources']]
    native = native_unit.execute(request)['analysis']
    finding = next(f for f in native['findings'] if f.get('side') == 'target')
    assert [f['name'] for f in finding['functions']] == (['Choreographer#doFrame 42'] if tail_doframe else [])
    assert finding['start_ns'] == 1_000_000_000 and finding['end_ns'] == 1_100_000_000
    assert finding['states_ns']['running'] == 84_000_000
    local = finding['frame_local_conclusion']
    if wakeups:
        assert finding['unknown_ns'] == 0
        assert finding['states_ns'] == dict(running=84_000_000, runnable=4_000_000,
                                            sleep=4_000_000, d=4_000_000, io=4_000_000)
    else:
        assert finding['unknown_ns'] > 0
    # Missing wakeups do not extend the measured Running spans.
    ledger = finding['frame_attribution']
    assert ledger['unscaled_running_us']['main'] == ledger['totals_us']['load'] == 84_000
    assert ledger['totals_us']['unresolved'] == finding['unknown_ns'] // 1000
    assert local['eligible'] is True
    assert local['conclusion']['root_cause_id'] == 'unknown_cpu_execution'
    assert local['conclusion']['covered_running_ns'] == 0
    assert local['conclusion']['unexplained_running_ns'] == 84_000_000
    assert local['conclusion']['coverage_ratio'] == 0
    result, data = publish_html(ctx)
    try:
        assert data['overview']['version_comparison']['target_frame_count'] == 1
        card = data['frame']['items'][0]
        saved = card['target'].get('frame_local_observation')
        assert saved['root_cause_id'] == 'unknown_cpu_execution'
        assert saved['observed_work_ns'] == 84_000_000
        assert saved['covered_running_ns'] == 0 and saved['coverage_ratio'] == 0
        assert saved['unexplained_running_ns'] == 84_000_000
        assert saved['impact_duration_ns'] is None and saved['causal_claim'] is False
        roots = {r['root_cause']: r for r in data['overview']['root_cause_distribution']}
        assert roots[LOAD_TITLE]['affected_frames'] == 1
        if paired:
            assert roots[LOAD_TITLE]['baseline_count'] == 1
        ui = subprocess.run(['node', str(Path(__file__).with_name('unknown_cpu_production_ui.test.cjs')),
                             str(ctx.run / 'analysis.html')], capture_output=True, text=True)
        assert ui.returncode == 0, ui.stdout + ui.stderr
    finally:
        result['findings'].close()
    guard_saved_frame_projection(monkeypatch)
    replay, saved_data = publish_html(ctx, resume=True)
    try:
        assert any(m.get('cache_hit') for m in replay['stage_metrics'])
        assert saved_data['overview']['root_cause_distribution'] == data['overview']['root_cause_distribution']
        assert len(saved_data['frame']['items']) == 1
    finally:
        replay['findings'].close()


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('paired', [False, True])
@pytest.mark.parametrize('cause', ['runnable', 'io'])
def test_scheduler_only_confirmed_wait_roots_keep_priority(tmp_path, monkeypatch, format, paired, cause):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    ctx = external_context(tmp_path, format, paired, True,
                           runnable_ns=4_000_000 if cause == 'runnable' else 1_000_000,
                           io_ns=4_000_000 if cause == 'io' else 1_000_000)
    request = _request(ctx.manifest, 'wait-priority', 'wait-priority', native_unit.implementation_identity())
    request['input_assets'] = [dict(s, cache_directory=str(tmp_path / 'facts' / s['source_id']))
                               for s in ctx.manifest['sources']]
    raw = native_unit.execute(request)['analysis']
    finding = next(f for f in raw['findings'] if f['side'] == 'target')
    assert finding['functions'] == [] and finding['states_ns']['running'] == 72_000_000
    expected = 'cpu_scheduling_delay' if cause == 'runnable' else 'io_blocking'
    assert any(h.get('mechanism') == expected and h.get('status') == 'supported' for h in finding['hypotheses'])
    assert finding['frame_local_conclusion']['eligible'] is False
    result, data = publish_html(ctx)
    try:
        target = data['frame']['items'][0]['target']
        assert not target.get('frame_local_observation')
        assert target['analysis_results'][0]['root_cause_id'] == expected
    finally:
        result['findings'].close()


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('paired', [False, True])
def test_tiny_tail_doframe_with_otherwise_uninstrumented_running(tmp_path, monkeypatch, format, paired):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    ctx = external_context(tmp_path, format, paired, True, tail_doframe=True, mixed=False)
    request = _request(ctx.manifest, 'tail-frame', 'tail-frame', native_unit.implementation_identity())
    request['input_assets'] = [dict(s, cache_directory=str(tmp_path / 'facts' / s['source_id']))
                               for s in ctx.manifest['sources']]
    finding = next(f for f in native_unit.execute(request)['analysis']['findings'] if f['side'] == 'target')
    assert [f['name'] for f in finding['functions']] == ['Choreographer#doFrame 42']
    assert finding['functions'][0]['wall_ns'] == 500_000
    assert finding['states_ns']['running'] == 100_000_000 and finding['unknown_ns'] == 0
    assert finding['start_ns'] == 1_000_000_000 and finding['end_ns'] == 1_100_000_000
    cause = finding['frame_local_conclusion']['conclusion']
    assert cause['root_cause_id'] == 'unknown_cpu_execution' and cause['covered_running_ns'] == 0
    assert cause['unexplained_running_ns'] == 100_000_000
    result, data = publish_html(ctx)
    try:
        card = data['frame']['items'][0]
        assert card['target']['frame_duration_ms'] == 100
        assert card['target']['frame_local_observation']['root_cause'] == TITLE
        roots = data['overview']['root_cause_distribution']
        assert next(r for r in roots if r['root_cause'] == LOAD_TITLE)['affected_frames'] == 1
        ui = subprocess.run(['node', str(Path(__file__).with_name('unknown_cpu_production_ui.test.cjs')),
                             str(ctx.run / 'analysis.html')], capture_output=True, text=True)
        assert ui.returncode == 0, ui.stdout + ui.stderr
    finally:
        result['findings'].close()
    guard_saved_frame_projection(monkeypatch)
    replay, saved = publish_html(ctx, resume=True)
    try:
        assert saved['overview']['root_cause_distribution'] == data['overview']['root_cause_distribution']
        assert saved['frame']['items'][0]['target']['frame_duration_ms'] == 100
    finally:
        replay['findings'].close()
