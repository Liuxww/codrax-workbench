"""A local Fence-window progress label must retain independent producer facts.

All facts come from legal controlled guest ftrace through execute/receipt/reduce.
No Python code derives the native classification or changes its saved packet.
"""
from contextlib import nullcontext
from copy import deepcopy
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_checkpoints import _save_outcome
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_result_projection import mode_result
from perfsage.vnext.window_report import build_fence_window_payload
from test_native_content_paths import guest_fence_trace
from test_native_parallel_1_sources_scopes import _config, _source


def _asset(directory, identity='video', *, producer=True, linked=True,
           current_ui=False, supported=False):
    directory.mkdir(parents=True, exist_ok=True)
    path = guest_fence_trace(directory / (identity + '.ftrace'))
    text = path.read_text(encoding='utf8')
    if not producer:
        text = text.replace('onFrameAvailable - SurfaceView[com.example.app/Activity]#13(f:0,a:1)',
                            'OrdinaryVideoCallback').replace(
                                'ProducerSurfaceDelegator::QueueBuffer mSurfaceViewId: 2', 'OrdinaryVideoWork')
    if not linked:
        text = text.replace('seq = 8.', 'seq = 999.')
    if current_ui:
        # Extend the original main-thread frame, retaining a legal B/E pair.
        # Unlike end==1150, end==1200 overlaps the requested [1150,1251).
        lines = []
        for line in text.splitlines(True):
            if 'com.example.app-100 ' in line and '1.150000000: print: E' in line:
                line = line.replace('1.150000000:', '1.200000000:')
            if 'com.example.app-100 ' in line and '1.151000000: sched_switch:' in line:
                line = line.replace('1.151000000:', '1.201000000:')
            lines.append(line)
        text = ''.join(lines)
    if supported:
        text += ('com.example.app-100 (100) [000] .... 1.092000000: print: B|100|KnownCompile\n'
                 'com.example.app-100 (100) [000] .... 1.148000000: print: E\n')
    lines = text.splitlines(True)
    lines.sort(key=lambda line: float(re.search(r' (\d+\.\d+):', line).group(1)))
    path.write_text(''.join(lines), encoding='utf8')
    return _source(identity, path, platform='guest', sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def _row(identity='video', number=2):
    return dict(row=number, source_id=identity, kind='fence-gap', start_ms=1150, end_ms=1251,
                platform='guest', thread_id=100, application_name='com.example.app', refresh_hz=60)


def _run(directory, sources, rows):
    config = _config()
    identity = native_unit.implementation_identity()
    manifest = dict(run_id='independent-producer-label', config=config, sources=sources,
                    metrics=[], local_scopes=[], window_rows=rows)
    request = _request(manifest, 'independent-producer-label-unit', 'independent-producer-label-fp',
                       identity, kind='fence-gap', rows=rows)
    request['input_assets'] = [dict(source, cache_directory=str(directory / ('facts-' + source['source_id'])))
                               for source in sources]
    before = deepcopy(request)
    outcome = native_unit.execute(request)
    assert request == before
    reference = _save_outcome(directory / 'receipts', request, outcome, nullcontext, lambda: False)
    reduced = native_unit.reduce(dict(schema='native-analysis-unit-reduce/1', receipts=[reference],
        frozen_input=dict(manifest=manifest, analysis_fingerprint=request['analysis_fingerprint'],
                          implementation=identity, kind='fence-gap')))
    assert reduced['scope_findings'] == outcome['analysis']['scope_findings']
    for initial, saved in zip(outcome['analysis']['window_calculations'], reduced['window_calculations']):
        assert initial['conclusion'] == saved['conclusion']
        assert initial.get('native_window_conclusion') == saved.get('native_window_conclusion')
        assert initial['frame_decision'] == saved['frame_decision']
    return reduced, manifest


def _payload(analysis, manifest, monkeypatch):
    before = deepcopy(analysis)
    result = mode_result(analysis, manifest, 'fence-gap')
    result['trace_count'] = len(manifest['sources'])
    def forbidden(*args, **kwargs):
        raise AssertionError('Saved window report must not reexecute/reduce native analysis')
    monkeypatch.setattr(native_unit, 'execute', forbidden)
    monkeypatch.setattr(native_unit, 'reduce', forbidden)
    payload = build_fence_window_payload(result)
    assert analysis == before
    return payload


def test_confirmed_alternate_submission_replaces_only_unknown_window_label(tmp_path, monkeypatch):
    source = _asset(tmp_path)
    analysis, manifest = _run(tmp_path, [source], [_row()])
    window = analysis['window_calculations'][0]
    decision = window['frame_decision']
    assert decision['kind'] == 'long_frame'
    assert decision['representative']['end_ns'] == window['window']['start_ms'] * 1000000
    summary = decision['content_submission_summaries'][0]
    assert summary['thread_id'] == 102 and summary['thread_name'] == 'VideoOutput'
    assert summary['submitted_frame_count'] == summary['fence_linked_frame_count'] == 1
    assert summary['presentation_claim'] is False
    assert window['conclusion'] == '应用未送显'
    primary = window['native_window_conclusion']
    assert primary['summary'] == '应用未送显' and primary['mechanism'] == 'window_presentation'
    assert primary['causal_claim'] is primary['presentation_claim'] is False
    assert primary['visual_jank_disposition'] == 'unresolved'
    assert 'VideoOutput' in primary['reason'] and '独立提交 Buffer' in primary['reason']
    assert primary['members'][0]['thread_id'] == 102
    assert primary['source_id'] == 'video'
    assert all(item['primary_conclusion']['status'] != 'supported' for item in window['details'])
    payload = _payload(analysis, manifest, monkeypatch)
    item = payload['frame']['items'][0]
    assert item['target']['root_cause'] == '应用未送显'
    view = payload['root_cause_evidence']
    assert [case['title'] for case in view['cases']] == ['应用未送显']
    sample = view['samples'][view['cases'][0]['sample_ids'][0]]
    assert [cause['title'] for cause in sample['causes']] == ['应用未送显']
    assert 'VideoOutput' in sample['causes'][0]['evidence']
    assert view['cases'][0]['causal_claim'] is False


@pytest.mark.parametrize('options', [dict(producer=False), dict(linked=False), dict(current_ui=True)],
                         ids=['no-independent-producer', 'unlinked-buffer-only', 'overlapping-current-ui-frame'])
def test_missing_confirmation_or_current_ui_keeps_unknown(tmp_path, options, monkeypatch):
    source = _asset(tmp_path, **options)
    analysis, manifest = _run(tmp_path, [source], [_row()])
    window = analysis['window_calculations'][0]
    assert window['conclusion'] == '原因待确认'
    assert not window.get('native_window_conclusion')
    if options.get('current_ui'):
        assert window['frame_decision']['representative']['end_ns'] > 1150000000
    payload = _payload(analysis, manifest, monkeypatch)
    assert payload['frame']['items'][0]['target']['root_cause'] != '应用未送显'
    assert not any(case['title'] == '应用未送显' for case in payload['root_cause_evidence']['cases'])


def test_existing_supported_cause_precedes_progress_fallback(tmp_path, monkeypatch):
    source = _asset(tmp_path, supported=True)
    analysis, manifest = _run(tmp_path, [source], [_row()])
    window = analysis['window_calculations'][0]
    main = next(item for item in window['details'] if item['thread_id'] == 100)
    assert main['primary_conclusion']['mechanism'] == 'function_load'
    assert main['primary_conclusion']['status'] == 'supported'
    assert main['primary_conclusion']['function'] == 'KnownCompile'
    assert window['native_window_conclusion'] == main['primary_conclusion']
    assert window['conclusion'] != '应用未送显'
    assert window['frame_decision']['content_submission_summaries']
    payload = _payload(analysis, manifest, monkeypatch)
    assert payload['frame']['items'][0]['target']['root_cause'] != '应用未送显'
    assert all(case['title'] != '应用未送显' for case in payload['root_cause_evidence']['cases'])


def test_same_thread_numbers_in_other_source_cannot_supply_missing_producer(tmp_path, monkeypatch):
    sources = [_asset(tmp_path / 'A', 'A', producer=False), _asset(tmp_path / 'B', 'B')]
    analysis, manifest = _run(tmp_path, sources, [_row('A', 2), _row('B', 3)])
    first, second = analysis['window_calculations']
    assert first['window']['source_id'] == 'A' and first['conclusion'] == '原因待确认'
    assert not first.get('native_window_conclusion')
    assert second['window']['source_id'] == 'B' and second['conclusion'] == '应用未送显'
    assert second['native_window_conclusion']['source_id'] == 'B'
    payload = _payload(analysis, manifest, monkeypatch)
    items = payload['frame']['items']
    assert items[0]['target']['root_cause'] != '应用未送显'
    assert items[1]['target']['root_cause'] == '应用未送显'
