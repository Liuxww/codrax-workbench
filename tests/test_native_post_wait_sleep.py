"""Retain observed main states while investigating delegated waits only on RT."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request

from test_native_parallel_1_sources_scopes import _source, _config
from test_native_report_chain_repairs import _blocking_trace


def analyze_wait(tmp_path, wakeup, worker_calls, *, final=False, source_count=1, render_d=False,
                 platform='aosp', upstream=False):
    path = _blocking_trace(tmp_path / 'wait.ftrace', wakeup)
    # Repeated population clues select the production deep-investigation path.
    original = path.read_text(encoding='utf8')
    if render_d:
        original = original.replace('prev_pid=101 prev_prio=120 prev_state=S ==> next_pid=202',
                                    'prev_pid=101 prev_prio=120 prev_state=D ==> next_pid=202')
        original = original.replace('1.015000000: print: B|100|slowResourceRead',
            '1.014100000: sched_blocked_reason: pid=101 iowait=0 caller=mutex_lock_slowpath\n'
            'ResourceWorker-202 (100) [000] .... 1.015000000: print: B|100|slowResourceRead')
        if upstream:
            original = (
                'com.example.app-100 (100) [000] .... 0.980000000: cpu_frequency: state=1500000 cpu_id=0\n'
                'com.example.app-100 (100) [000] .... 0.981000000: cpu_frequency_limits: min=300000 max=2000000 cpu_id=0\n'
                + original)
            original = original.replace('1.070000000: print: E',
                '1.020000000: sched_switch: prev_pid=202 prev_prio=120 prev_state=D ==> next_pid=303 next_prio=120\n'
                'Upstream-303 (100) [000] .... 1.021000000: print: B|100|decodeResource\n'
                'Upstream-303 (100) [000] .... 1.064000000: print: E\n'
                'Upstream-303 (100) [000] .... 1.065000000: sched_wakeup: comm=ResourceWorker pid=202 prio=120 target_cpu=0\n'
                'Upstream-303 (100) [000] .... 1.066000000: sched_switch: prev_pid=303 prev_prio=120 prev_state=S ==> next_pid=202 next_prio=120\n'
                'ResourceWorker-202 (100) [000] .... 1.070000000: print: E')
    if not worker_calls:
        original = ''.join(line for line in original.splitlines(keepends=True)
                           if not ('ResourceWorker-202' in line and 'print:' in line))
    if platform == 'harmony':
        original = original.replace('Choreographer#doFrame 42',
            'H:ReceiveVsync name:WM_100 now:1000000000 vsyncId:42')
        original = original.replace('prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=101',
                                    'prev_pid=100 prev_prio=120 prev_state=D ==> next_pid=101')
    repeated = re.sub(r'(\d+\.\d{9}):', lambda m: f'{float(m[1]) + .2:.9f}:', original)
    repeated = repeated.replace('doFrame 42', 'doFrame 43').replace('DrawFrames 42', 'DrawFrames 43')
    repeated = repeated.replace('now:1000000000 vsyncId:42', 'now:1200000000 vsyncId:43')
    path.write_text(original + repeated, encoding='utf8')
    source = _source('wait', path, platform='all', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config()
    config['frame_platform'] = platform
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
        if render_d:
            request['frame_cards_only'] = True
    return native_unit.execute(request), manifest


@pytest.mark.parametrize('wakeup', [True, False])
def test_d_wait_keeps_original_verdict_and_appends_measured_waker(tmp_path, wakeup):
    from perfsage.vnext.frame_card_records import prepare

    outcome, manifest = analyze_wait(tmp_path, wakeup, True, final=True, render_d=True)
    analysis = outcome['analysis']
    frame = next(f for f in analysis['findings'] if f.get('frame_components'))
    render = frame['frame_components'][0]['finding']
    card = next(f['frame_card'] for f in prepare(outcome, manifest)['analysis']['findings']
                if (f.get('frame_card') or {}).get('frame_key') == frame['observation_id'])
    roots = card['target']['analysis_results']
    extra = [row for row in roots if row['root_cause_id'].startswith('d_wakeup_dependency_')]
    if wakeup:
        investigation = render['d_wakeup_investigation']
        ledger = frame['frame_attribution']
        assert ledger['totals_us']['d'] == 57000
        assert [(r['thread_id'], r['impact_us']) for r in ledger['wait_rows']['d']] == [(202, 57000)]
        assert render['states_ns']['d'] == 57_000_000
        assert any(h['mechanism'] == 'lock_contention' and h['scheduler_state'] == 'd'
                   for h in render['hypotheses'])
        assert roots[0]['root_cause_id'] == 'lock_contention'
        assert investigation['top_blocker']['thread_id'] == 202
        assert investigation['segments'][0]['wakeup_source_graph']['edges'][0]['wait_state'] == 'd'
        assert extra and extra[0] != roots[0]
        assert 'slowResourceRead' in extra[0]['root_cause']
    else:
        # The text parser has no measured wait end without the wake event.
        assert render['states_ns']['d'] == 0
        assert not extra


def test_guest_d_chain_attributes_nested_wait_to_upstream(tmp_path):
    outcome, _ = analyze_wait(tmp_path, True, True, final=True, render_d=True,
                              platform='guest', upstream=True)
    frame = next(f for f in outcome['analysis']['findings'] if f.get('frame_components'))
    record = frame['frame_components'][0]['finding']['d_wakeup_investigation']
    assert frame['result']['frame_components'] == frame['frame_components']
    ledger = frame['frame_attribution']
    contributions = ledger['wait_rows']['d']
    assert {r['thread_id']: r['other_functions'][0]['function_name']
            for r in contributions if r['part'] == 'blocker_load'} == {202: 'slowResourceRead', 303: 'decodeResource'}
    assert all('other_functions' not in r for r in contributions if r['part'] != 'blocker_load')
    assert sum(r['impact_us'] for r in contributions) == ledger['totals_us']['d'] == 57000
    assert sum(r['impact_us'] for r in contributions if r['thread_id'] == 303) == 45000
    assert sum(r['impact_us'] for r in contributions if r['thread_id'] == 202) == 12000
    edges = record['segments'][0]['wakeup_source_graph']['edges']
    assert [(e['wakee_tid'], e['waker_tid'], e['wait_state']) for e in edges] == [
        (101, 202, 'd'), (202, 303, 'd')]
    assert record['top_blocker']['thread_id'] == 303
    assert {r['thread_id']: r['contribution_ns'] for r in record['blocker_ranking']} == {
        303: 45_000_000, 202: 12_000_000}
    worker = next(row for row in record['blocker_ranking'] if row['thread_id'] == 202)
    context = worker['result']['resource_context']
    assert context['cpu_frequency_intervals'][0]['frequency'] == 1_500_000
    assert context['cpu_frequency_limit_intervals'][0]['max_frequency'] == 2_000_000


def test_harmony_d_wait_uses_receive_vsync_thread(tmp_path):
    outcome, _ = analyze_wait(tmp_path, True, True, final=True, render_d=True, platform='harmony')
    frame = next(f for f in outcome['analysis']['findings'] if f.get('d_wakeup_investigation'))
    assert frame['scope']['platform'] == 'openharmony'
    assert frame['result']['d_wakeup_investigation'] == frame['d_wakeup_investigation']
    ledger = frame['frame_attribution']
    assert sum(r['impact_us'] for r in ledger['wait_rows']['d']) == ledger['totals_us']['d'] == 79000
    segment = frame['d_wakeup_investigation']['segments'][0]
    assert (segment['start_ns'], segment['end_ns']) in (
        (1_011_000_000, 1_090_000_000), (1_211_000_000, 1_290_000_000))
    assert {(e['wakee_tid'], e['waker_tid']) for e in segment['wakeup_source_graph']['edges']} == {
        (100, 101), (101, 202)}


@pytest.mark.parametrize('wakeup', [True, False])
@pytest.mark.parametrize('worker_calls', [True, False])
def test_delegated_main_sleep_is_only_investigated_on_renderer(tmp_path, wakeup, worker_calls):
    outcome, _ = analyze_wait(tmp_path, wakeup, worker_calls)
    analysis = outcome['analysis']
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
    outcome, _ = analyze_wait(tmp_path, wakeup, False, final=True)
    analysis = outcome['analysis']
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
    outcome, _ = analyze_wait(tmp_path, True, False, final=True, source_count=6)
    analysis = outcome['analysis']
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
