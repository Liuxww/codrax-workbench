"""Keep observed main waits after postAndWait responsibility accounting."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request

from test_native_parallel_1_sources_scopes import _source, _config
from test_native_report_chain_repairs import _blocking_trace


def analyze_wait(tmp_path, wakeup, worker_calls, *, final=False, source_count=1):
    path = _blocking_trace(tmp_path / 'wait.ftrace', wakeup)
    # Repeated population clues select the production deep-investigation path.
    original = path.read_text(encoding='utf8')
    if not worker_calls:
        original = ''.join(line for line in original.splitlines(keepends=True)
                           if not ('ResourceWorker-202' in line and 'print:' in line))
    repeated = re.sub(r'(\d+\.\d{9}):', lambda m: f'{float(m[1]) + .2:.9f}:', original)
    repeated = repeated.replace('doFrame 42', 'doFrame 43').replace('DrawFrames 42', 'DrawFrames 43')
    path.write_text(original + repeated, encoding='utf8')
    source = _source('wait', path, platform='all', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config()
    config['frame_platform'] = 'aosp'
    sources = [source]
    for number in range(1, source_count):
        copy = tmp_path / f'wait-{number}.ftrace'
        copy.write_bytes(path.read_bytes() + f'\n# source {number}\n'.encode())
        sources.append(_source(f'wait-{number}', copy, platform='all',
                               sha256=hashlib.sha256(copy.read_bytes()).hexdigest()))
    manifest = dict(run_id='wait', config=config, sources=sources, metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'wait', 'wait', native_unit.implementation_identity())
    request['input_assets'] = [dict(row, cache_directory=str(tmp_path / 'facts' / row['source_id'])) for row in sources]
    request['execution_slots'] = 1
    if final:
        request.update(final_frame_results=True, output_profile='report')
    analysis = native_unit.execute(request)['analysis']
    return analysis, manifest


@pytest.mark.parametrize('wakeup', [True, False])
@pytest.mark.parametrize('worker_calls', [True, False])
def test_delegated_main_sleep_still_investigates_original_wait(tmp_path, wakeup, worker_calls):
    analysis, _ = analyze_wait(tmp_path, wakeup, worker_calls)
    finding = next(f for f in analysis['findings'] + analysis['validation_findings']
                   if f['thread_id'] == 100 and f.get('frame_responsibility_status') == 'linked')
    assert finding['frame_responsibility_status'] == 'linked'
    assert finding['states_ns']['sleep'] == 0
    assert finding['frame_display_states_ns']['sleep'] > 0
    investigation = finding.get('sleep_investigation') or {}
    assert investigation.get('segments'), investigation
    assert investigation['top_blocker']['thread_id'] == (202 if wakeup else 101)
    if wakeup:
        worker = investigation['top_blocker']
        assert worker['thread_id'] == 202
        if not worker_calls:
            result = worker['result']
            assert result['primary_conclusion']['mechanism'] == 'thread_high_load'
            assert result['primary_conclusion']['causal_claim'] is False
            assert result['blocker_state_observation']['selected_states'] == ['running']


@pytest.mark.parametrize('wakeup', [True, False])
def test_final_sparse_blocker_names_waiter_and_draws_observed_wakeup_path(tmp_path, wakeup):
    from perfsage.vnext.native_result_projection import trace_result
    from perfsage.vnext.legacy_report_adapter import adapt
    from test_native_multihop_preview import rendered_threads_and_arrows

    analysis, manifest = analyze_wait(tmp_path, wakeup, False, final=True)
    causes = [c for finding in analysis['findings']
              for c in finding.get('native_frame_explanations', [])
              if c.get('root_cause_id', '').startswith('sparse_blocker_running_')]
    if not wakeup:
        assert not causes
        assert all(not (edge['source_thread'] == '202' and edge['target_thread'] == '101')
                   for finding in analysis['findings']
                   for edge in finding.get('frame_trace_window', {}).get('relations', []))
        return
    assert causes
    expected = 'com.example.app被ResourceWorker阻塞，ResourceWorker高负载'
    assert all(c['root_cause'] == expected for c in causes)
    assert all(c['root_cause_display']['title'] == expected for c in causes)
    assert all(c['investigation_detail']['specific_function_root_confirmed'] is False for c in causes)
    payload = adapt(trace_result(analysis, manifest))
    charts = [item['trace_evidence']['target'] for item in payload['frame']['items']
              if item.get('trace_evidence') and any(
                  row.get('root_cause') == expected for row in item['target'].get('analysis_results', []))]
    assert charts
    for chart in charts:
        assert {(202, 101), (101, 100)} <= {
            (int(edge['source_thread']), int(edge['target_thread'])) for edge in chart['relations']}
        rendered = rendered_threads_and_arrows(chart)
        assert {100, 101, 202} <= set(rendered['threads'])
        assert rendered['arrows'] >= 2


def test_final_sparse_wakeup_paths_survive_source_eviction(tmp_path):
    analysis, _ = analyze_wait(tmp_path, True, False, final=True, source_count=6)
    findings = [f for f in analysis['findings'] if any(
        c.get('root_cause_id', '').startswith('sparse_blocker_running_')
        for c in f.get('native_frame_explanations', []))]
    assert len(analysis['sources']) == 6
    # The existing population plan chooses representatives; do not promote
    # other sources just to draw their unselected candidate dependencies.
    assert findings
    for finding in findings:
        preview = finding['frame_trace_window']
        assert {(202, 101), (101, 100)} <= {
            (int(edge['source_thread']), int(edge['target_thread'])) for edge in preview['relations']}
        assert all(edge['source_id'] == finding['source_id'] for edge in preview['relations'])
