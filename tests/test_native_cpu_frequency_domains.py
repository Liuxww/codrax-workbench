"""Production native unit: domain cap mapping and whole-frame counterfactual."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source


def _trace(path, *, rise=False, cap=1_000_000, work=True, wait=True):
    events = []

    def event(t, text, cpu=1, tid=100):
        events.append((t, 'com.example.app-%d (100) [%03d] .... %.9f: %s\n' % (tid, cpu, t, text)))

    for cpu in (0, 1):
        for t, frequency in ((.5, 2000000), (.6, 1500000), (.7, 1000000), (1.3, 3000000)):
            event(t, 'cpu_frequency: state=%d cpu_id=%d' % (frequency, cpu), cpu)
    event(.7, 'cpu_frequency: state=5000000 cpu_id=9', 9)
    event(.7, 'cpu_frequency_limits: min=300000 max=%d cpu_id=0' % cap, 0)
    if rise:
        event(1.02, 'cpu_frequency_limits: min=300000 max=3000000 cpu_id=0', 0)
        for cpu in (0, 1):
            event(1.03, 'cpu_frequency: state=3000000 cpu_id=%d' % cpu, cpu)
    for stamp in (1.06, 1.08):
        event(stamp, 'cpu_frequency_limits: min=300000 max=%d cpu_id=0' % (3000000 if rise else cap), 0)
    event(1.2, 'cpu_frequency_limits: min=300000 max=3000000 cpu_id=0', 0)
    event(.9, 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> '
          'next_comm=com.example.app next_pid=100 next_prio=120')
    event(1., 'print: B|100|Choreographer#doFrame 41')
    if work:
        event(1.000001, 'print: B|100|KnownWork')
    if wait:
        event(1.05, 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> '
              'next_comm=worker next_pid=200 next_prio=120')
        event(1.1, 'sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=1', tid=200)
        event(1.1, 'sched_switch: prev_comm=worker prev_pid=200 prev_prio=120 prev_state=S ==> '
              'next_comm=com.example.app next_pid=100 next_prio=120', tid=200)
    if work:
        event(1.149999, 'print: E')
    event(1.15, 'print: E')
    event(1.16, 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> '
          'next_comm=swapper next_pid=0 next_prio=120')
    path.write_text(''.join(line for _, line in sorted(events, key=lambda row: row[0])), encoding='utf8')


@pytest.mark.parametrize('kind', ['trace', 'startup'])
@pytest.mark.parametrize('threshold,supported', [(100, True), (80, False)])
def test_native_full_frame_uses_domain_reference_and_representative_cap(tmp_path, monkeypatch, kind, threshold, supported):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    path = tmp_path / 'domains.ftrace'
    _trace(path)
    source = _source('domain-source', path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config('frame_duration')
    config['frame_platform'] = 'aosp'
    config['thresholds']['supply_threshold_ms'] = threshold
    config['thresholds']['frame_duration_ms'] = threshold
    config['jank_detection']['frame_duration_ms'] = threshold
    config['analysis_policy']['explanation_min_duration_ms'] = 1
    manifest = dict(run_id='frequency-domains', config=config, sources=[source], metrics=[],
                    local_scopes=[], comparison_context={})
    rows = [dict(source_id=source['source_id'], kind='startup', thread_id=100,
                 start_ns=1_000_000_000, end_ns=1_150_000_000, first_frame_us=1_150_000,
                 application_name='com.example.app')] if kind == 'startup' else []
    request = _request(manifest, 'frequency-domains', 'frequency-domains',
                       native_unit.implementation_identity(), kind=kind, rows=rows)
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    analysis = native_unit.execute(request)['analysis']
    findings = analysis['startup_calculations']['findings'] if kind == 'startup' else analysis['findings']
    finding = next(f for f in findings if f.get('primary_conclusion'))
    primary = finding['primary_conclusion']
    assert (primary['mechanism'] == 'cpu_supply') is supported
    counterfactual = primary['supply_counterfactual']
    assert counterfactual['counterfactual_estimate_ns'] == pytest.approx(83_333_333, abs=2)
    assert counterfactual['observed_duration_ns'] == 150_000_000
    # The 5GHz CPU in another domain must not be used as this frame's reference.
    assert counterfactual['impact_duration_ns'] == pytest.approx(66_666_667, abs=2)
    assert counterfactual['limit_saved_ns'] == pytest.approx(66_666_667, abs=2)
    assert counterfactual['ramp_saved_ns'] == 0
    assert counterfactual['threshold_ns'] == threshold * 1_000_000
    domain = next(d for d in counterfactual['frequency_domains'] if d['representative_cpu'] == 0)
    assert domain['cpus'] == [0, 1] and domain['reference_frequency'] == 3_000_000
    assert domain['confidence'] == 'inferred'
    if kind == 'trace':
        caps = [row for row in finding['native_frame_explanations'] if row['root_cause_id'] == 'resource_frequency_cap']
        assert len(caps) == 1
        assert caps[0]['impact_duration_ms'] == pytest.approx(66.666667, abs=.000002)
        assert caps[0]['impact_is_additive'] is False


def _source_explanation_finding(tmp_path, monkeypatch, *, rise=False, cap=1_000_000, work=True, wait=True, threshold=100):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    path = tmp_path / 'cap-then-ramp.ftrace'
    _trace(path, rise=rise, cap=cap, work=work, wait=wait)
    source = _source('domain-source', path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config('frame_duration')
    config['frame_platform'] = 'aosp'
    config['jank_detection']['frame_duration_ms'] = threshold
    manifest = dict(run_id='frequency-decomposition', config=config, sources=[source], metrics=[],
                    local_scopes=[], comparison_context={})
    request = _request(manifest, 'frequency-decomposition', 'frequency-decomposition', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    return native_unit.execute(request)['analysis']['findings'][0]


def test_native_cap_release_then_ramp_has_disjoint_reported_benefits(tmp_path, monkeypatch):
    finding = _source_explanation_finding(tmp_path, monkeypatch, rise=True)
    primary = finding['primary_conclusion']
    assert primary['mechanism'] == 'function_load'  # 130ms remains above the 100ms threshold.
    assert primary['supply_counterfactual']['counterfactual_estimate_ns'] == 130_000_000
    causes = {row['root_cause_id']: row for row in finding['native_frame_explanations']}
    cap, ramp = causes['resource_frequency_cap'], causes['frequency_ramp_delay']
    assert cap['impact_duration_ms'] == pytest.approx(13.333333, abs=.000002)
    assert ramp['impact_duration_ms'] == pytest.approx(6.666667, abs=.000002)
    assert cap['impact_duration_ms'] + ramp['impact_duration_ms'] == pytest.approx(20)
    for left in cap['investigation_detail']['intervals']:
        for right in ramp['investigation_detail']['intervals']:
            assert left['end_ns'] <= right['start_ns'] or right['end_ns'] <= left['start_ns']


def test_native_nonbinding_limit_is_observation_without_claimed_savings(tmp_path, monkeypatch):
    finding = _source_explanation_finding(tmp_path, monkeypatch, cap=2_000_000)
    primary = finding['primary_conclusion']
    assert primary['mechanism'] == 'cpu_supply'
    assert primary['supply_counterfactual']['limit_saved_ns'] == 0
    cap, = [row for row in finding['native_frame_explanations']
            if row['root_cause_id'] == 'resource_frequency_cap' and row['thread_id'] == 100]
    assert cap['status'] == 'candidate' and cap['causal_claim'] is False
    assert cap['impact_duration_ms'] == 0
    assert cap['investigation_detail']['optimization_benefit_ms'] is None
    assert cap['investigation_detail']['active_limit_overlap_ns'] == 100_000_000


def test_candidate_cap_does_not_hide_observed_thread_load(tmp_path, monkeypatch):
    finding = _source_explanation_finding(tmp_path, monkeypatch, cap=2_000_000, work=False, wait=False, threshold=40)
    assert finding['primary_conclusion']['mechanism'] != 'cpu_supply'
    assert finding['frame_local_conclusion']['eligible'] is True
    assert any(row.get('status') == 'candidate' for row in finding['native_frame_explanations'])
