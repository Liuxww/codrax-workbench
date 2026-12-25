"""Real native Trace -> production case scheduler -> checkpoint -> saved HTML."""
from contextlib import nullcontext
from hashlib import sha256
import json
import subprocess
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

import pytest

from perfsage.analysis_execution_policy import deterministic_configuration
from perfsage.vnext.native_execution import run_trace
from perfsage.vnext.result_store import write_result
from perfsage.vnext.frame_card_report import render_chunks
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture, sw


TITLE = '未知CPU执行耗时(函数覆盖不足)'
LOAD_TITLE = '高负载·' + TITLE


def trace_file(path, format, *, duration=100_000_000, frames=1, known_every=0, platform='aosp'):
    events = [(0, 'sched_switch', 100, sw(0, 100))]
    def marker(stamp, name):
        events.append((stamp, 'print', 100, dict(buf=name)))
    marker(10_000_000, 'B|100|ActivityResume')
    marker(10_100_000, 'E')
    frame_marker = 'Choreographer#doFrame %d' if platform == 'aosp' else 'H:ReceiveVsync name:WM_app vsyncId:%d'
    marker(20_000_000, 'B|100|' + frame_marker % 41)
    marker(21_000_000, 'E')
    for index in range(frames):
        start = 21_000_000 + index * duration
        marker(start, 'B|100|' + frame_marker % (42 + index))
        known = known_every and (index + 1) % known_every == 0
        marker(start + 1_000_000, 'B|100|' + ('measure' if known else 'smallWork'))
        marker(start + (11_000_000 if known else 2_000_000), 'E')
        marker(start + duration, 'E')
    events.append((21_000_000 + frames * duration + 1_000_000,
                   'sched_switch', 100, sw(100, 0, 'S')))
    events.sort(key=lambda row: row[0])
    if format == 'openharmony_sys':
        return capture(path, events, names={100: 'com.example.app'}, processes={100: 100})
    rows = []
    for stamp, kind, tid, fields in events:
        body = fields['buf'] if kind == 'print' else ' '.join('%s=%s' % p for p in fields.items())
        rows.append('com.example.app-%d (%d) [000] .... %.9f: %s: %s\n' %
                    (tid, tid, 1 + stamp / 1e9, kind, body))
    path.write_text(''.join(rows), encoding='utf8')
    return path


def context(tmp_path, format, comparison, window, *, frames=1, known_every=0, platform='aosp'):
    config = deterministic_configuration(_config())
    config['frame_platform'] = platform
    config['frame_fact_window_ms'] = window
    sources, operations = [], []
    for side in ('target', 'baseline') if comparison != 'single' else ('target',):
        duration = 20_000_000 if side == 'baseline' and comparison == 'baseline_normal' else 100_000_000
        path = trace_file(tmp_path / (side + ('.sys' if format == 'openharmony_sys' else '.ftrace')),
                          format, duration=duration, frames=frames, known_every=known_every, platform=platform)
        source = _source(side, path, side=side, format=format, platform=platform,
                         test_case_name='case', test_case_execution_id='A',
                         sha256=sha256(path.read_bytes()).hexdigest())
        sources.append(source)
        operations.append(dict(source_id=side, side=side, application_name='com.example.app',
                               test_case_name='case', test_case_execution_id='A', operation_index=1,
                               operation_name='open', start_us=0, end_us=10_000_000, time_domain='trace'))
    manifest = dict(run_id='unknown-cpu-production', config=config, sources=sources, metrics=[],
                    local_scopes=operations, comparison_context={}, cache_scope='run')
    run = tmp_path / 'run'
    run.mkdir()
    return SimpleNamespace(run=run, manifest=manifest, config=config, workers=2,
                           analysis_fingerprint='unknown-cpu-production', source_lifecycle=None,
                           publication_guard=nullcontext, started=perf_counter())


def publish_html(ctx, *, resume=False):
    def publish(result, unused):
        write_result(ctx.run / 'analysis.json', result)
        html = ''.join(render_chunks(ctx.run / 'analysis.json'))
        (ctx.run / 'analysis.html').write_text(html, encoding='utf8')
        data = json.JSONDecoder().raw_decode(html.split('const REPORT_DATA = ', 1)[1])[0]
        return result, data
    return run_trace(ctx, load_history=lambda *a, **kw: None, publish=publish, resume=resume)


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('comparison', ['single', 'baseline_normal', 'baseline_jank'])
@pytest.mark.parametrize('window', [None, 500])
def test_single_and_paired_production_publication_and_resume(tmp_path, monkeypatch, format, comparison, window):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    ctx = context(tmp_path, format, comparison, window)
    result, data = publish_html(ctx)
    try:
        assert list((ctx.run / 'completed-frames').glob('*.sqlite'))
        card = next(f for f in data['frame']['items'] if f['target'].get('vsync_id') == 42)
        assert card['conclusion_mode'] == 'target'
        if comparison != 'single':
            assert card['baseline_match']['matched'] is True
            assert card['baseline']['vsync_id'] == 42
        local = card['target']['frame_local_observation']
        assert local['root_cause'] == TITLE and local['coverage_ratio'] == .01
        assert local['impact_duration_ns'] is None and local['causal_claim'] is False
        roots = {r['root_cause']: r for r in data['overview']['root_cause_distribution']}
        assert roots[LOAD_TITLE]['affected_frames'] == 1
        if comparison == 'baseline_jank':
            assert roots[LOAD_TITLE]['baseline_count'] == 1
            assert card['baseline']['frame_local_observation']['root_cause'] == TITLE
        else:
            assert data['overview']['version_comparison']['baseline_frame_count'] == 0
        assert sum(r['affected_frames'] for r in roots.values()) == 1
        issue = data['overview']['core_issues'][0]['root_cause']
        assert issue == LOAD_TITLE
        ui = subprocess.run(['node', str(Path(__file__).with_name('unknown_cpu_production_ui.test.cjs')),
                             str(ctx.run / 'analysis.html')], capture_output=True, text=True)
        assert ui.returncode == 0, ui.stdout + ui.stderr
    finally:
        result['findings'].close()
    from test_report_count_conservation import guard_saved_frame_projection
    guard_saved_frame_projection(monkeypatch)
    resumed, replay = publish_html(ctx, resume=True)
    try:
        assert any(r.get('cache_hit') for r in resumed['stage_metrics'])
        assert replay['overview']['root_cause_distribution'] == data['overview']['root_cause_distribution']
        for source in ctx.manifest['sources']:
            assert sha256(Path(source['path']).read_bytes()).hexdigest() == source['sha256']
    finally:
        resumed['findings'].close()


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
def test_batch_keeps_known_roots_and_counts_every_sparse_frame(tmp_path, monkeypatch, format):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    ctx = context(tmp_path, format, 'single', 500, frames=30, known_every=5)
    result, data = publish_html(ctx)
    try:
        roots = {r['root_cause']: r['affected_frames'] for r in data['overview']['root_cause_distribution']}
        # The unmarked portion (90 or 99 ms) leads on every frame. Check the
        # measured 10 ms functions independently of the first-cause chart.
        assert roots == {LOAD_TITLE: 30}
        ledgers=[card['target']['frame_information']['frame_attribution'] for card in data['frame']['items']]
        assert sum(any(f['raw_name']=='measure' and f['load_us']==10000 for f in l['functions']) for l in ledgers)==6
        assert data['overview']['version_comparison']['target_frame_count'] == 30
    finally:
        result['findings'].close()


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('comparison', ['single', 'baseline_normal', 'baseline_jank'])
def test_harmony_receive_envelope_does_not_absorb_unscaled_load(tmp_path, monkeypatch, format, comparison):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    # ReceiveVsync is the frame boundary. Only smallWork marks business time.
    ctx = context(tmp_path, format, comparison, 500, platform='harmony')
    result, data = publish_html(ctx)
    try:
        card = next(f for f in data['frame']['items'] if f['target'].get('vsync_id') == 42)
        assert card['target']['frame_display_name'] == 'vsyncId:42'
        local = card['target'].get('frame_local_observation') or {}
        assert local['root_cause_id']=='unknown_cpu_execution'
        assert local['covered_running_ns']==1_000_000
        info=card['target']['frame_information']
        if 'frame_attribution_ref' in info:
            section, index, side = info['frame_attribution_ref']
            info = data['frame'][section][index][side]['frame_information']
        ledger=info['frame_attribution']
        assert ledger['unscaled_running_us']['main']==ledger['totals_us']['load']==100000
        assert ledger['sparse_work']['main']['load_us']==99000
        roots = data['overview']['root_cause_distribution']
        assert roots[0]['root_cause']==LOAD_TITLE
        assert sum(r['affected_frames'] for r in roots) == 1
    finally:
        result['findings'].close()
