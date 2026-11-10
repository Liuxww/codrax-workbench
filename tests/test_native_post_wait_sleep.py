"""Retain observed main states while investigating delegated waits only on RT."""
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
        copy.write_bytes(path.read_bytes() + b'\n# tracer: nop\n')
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
def test_delegated_main_sleep_is_only_investigated_on_renderer(tmp_path, wakeup, worker_calls):
    analysis, _ = analyze_wait(tmp_path, wakeup, worker_calls)
    finding = next(f for f in analysis['findings'] + analysis['validation_findings']
                   if f['thread_id'] == 100 and f.get('frame_responsibility_status') == 'linked')
    assert finding['states_ns']['sleep'] == 79_000_000
    assert finding['frame_display_states_ns']['sleep'] == 79_000_000
    assert finding['frame_responsibility']['delegated_sleep_ns'] == 73_000_000
    assert finding['analysis_states_ns']['sleep'] == 6_000_000
    assert not any(h.get('thread_id')==100 and h.get('scheduler_state')=='sleep' and h.get('status')=='supported' for h in finding['hypotheses'])
    assert finding['primary_conclusion']['decision_audit']['coverage']['unknown_ns'] == finding['frame_analysis']['unknown_ns']
    assert (finding.get('sleep_investigation') or {}).get('segments')
    render = finding['frame_components'][0]['finding']
    assert render['thread_id'] == 101
    investigation = render.get('sleep_investigation') or {}
    if wakeup:
        assert render['states_ns']['sleep'] == 57_000_000
        assert investigation.get('segments')

        assert investigation['top_blocker']['thread_id'] == 202
        if not worker_calls:
            detail = next(h for h in render['frame_work_measurements'] if h.get('sleep_detail'))['sleep_detail']['root_cause']
            assert detail['mechanism'] == 'thread_high_load'
            assert detail['causal_claim'] is False


@pytest.mark.parametrize('wakeup', [True, False])
def test_final_renderer_keeps_wait_evidence_without_duplicate_main_chain(tmp_path, wakeup):
    analysis, _ = analyze_wait(tmp_path, wakeup, False, final=True)
    frames = [f for f in analysis['findings'] if f.get('frame_components')]
    assert frames
    for frame in frames:
        # The compact final report need not serialize every dependency segment;
        # its effective main Sleep must still retain the non-overlapping 6 ms.
        assert frame['analysis_states_ns']['sleep'] == 6_000_000
        assert frame['frame_responsibility']['delegated_sleep_ns'] == 73_000_000
        render = frame['frame_components'][0]['finding']
        assert render['thread_id'] == 101
        if wakeup:
            assert (render.get('sleep_investigation') or {}).get('segments')
            assert render['sleep_investigation']['top_blocker']['thread_id'] == 202
        assert all(not (edge['source_thread'] == '101' and edge['target_thread'] == '100')
                   for edge in frame['frame_trace_window'].get('relations', []))


def test_full_renderer_evidence_survives_source_eviction(tmp_path):
    analysis, _ = analyze_wait(tmp_path, True, False, final=True, source_count=6)
    assert len(analysis['sources']) == 6
    findings = [f for f in analysis['findings'] if f.get('frame_components')]
    assert findings
    for frame in findings:
        render = frame['frame_components'][0]['finding']
        assert render['sleep_investigation']['top_blocker']['thread_id'] == 202
        assert frame['frame_responsibility']['render_observed_ns'] == 73_000_000
        for track in frame['frame_trace_window']['tracks']:
            if track['thread_id'] == 101 and track['kind'] == 'state':
                assert track['coverage']['requested_ns'] == 79_000_000
