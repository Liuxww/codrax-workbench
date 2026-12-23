"""Production native unit: domain cap mapping and whole-frame counterfactual."""
import hashlib
import io
import json

import pytest

from perfsage import native_unit
from perfsage.vnext.checkpoint_codec import decode
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source


def test_heuristic_supply_report_labels_estimate_and_preserves_legacy():
    from perfsage.vnext.legacy_report_adapter import _hypothesis_detail
    supply=dict(supply_ratio=.5,impact_duration_ns=20_000_000)
    hypothesis=dict(mechanism='cpu_supply',status='supported',supply_counterfactual=supply)
    assert _hypothesis_detail(hypothesis)=='供给 50.0%，影响时长 20.00 ms'
    supply['compute_scale_basis']='heuristic_not_measured'
    detail=_hypothesis_detail(hypothesis)
    assert '影响时长（估算） 20.00 ms' in detail and '按 Trace 频率范围推定' in detail


def test_frame_supply_evidence_distinguishes_unexplained_from_missing_or_zero():
    from perfsage.analysis.results import frame_supply_evidence
    from perfsage.vnext.legacy_report_adapter import _hypothesis_detail
    supply=dict(schema='frame-work-supply/1',impact_duration_ns=7_961_159,
                frequency_total_saved_ns=3_095_159,limit_saved_ns=946_657,ramp_saved_ns=0,
                unexplained_saved_ns=2_148_502,cluster_saved_ns=4_866_000)
    text=frame_supply_evidence(supply)
    assert '频率损失 3.0952 ms（限频 0.9467 ms、未归因 2.1485 ms）' in text
    assert text==_hypothesis_detail(dict(mechanism='cpu_supply',status='supported',supply_counterfactual=supply))
    del supply['unexplained_saved_ns']
    assert '旧记录仅列已归因部分：限频 0.947 ms' in frame_supply_evidence(supply)
    supply.update(frequency_total_saved_ns=0,limit_saved_ns=0,cluster_saved_ns=7_961_159)
    assert '频率损失 0.000 ms，核簇供给损失 7.961 ms' in frame_supply_evidence(supply)
    supply.update(impact_duration_ns=None,known_saved_ns=2_000_000)
    assert '未确认总量' in frame_supply_evidence(supply)


@pytest.mark.parametrize('limit,ramp,unknown,cluster',[
    (0,1_000_000,0,0), (316_644,140_075,99_518,0), (500,500,1,999), (1_000_500,500,0,0)])
def test_frame_supply_display_sums_exactly(limit,ramp,unknown,cluster):
    from decimal import Decimal
    import re
    from perfsage.analysis.results import frame_supply_evidence
    frequency=limit+ramp+unknown
    text=frame_supply_evidence(dict(schema='frame-work-supply/1',impact_duration_ns=frequency+cluster,
        frequency_total_saved_ns=frequency,limit_saved_ns=limit,ramp_saved_ns=ramp,
        unexplained_saved_ns=unknown,cluster_saved_ns=cluster))
    total,freq,*parts,placement=map(Decimal,re.findall(r'([\d.]+) ms',text))
    assert len(parts)==sum(bool(n) for n in (limit,ramp,unknown))
    assert all(parts) and sum(parts)==freq and freq+placement==total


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
    # The preceding closed callback establishes the frame's exact start boundary.
    event(.98, 'print: B|100|Choreographer#doFrame 40')
    event(1., 'print: E')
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
@pytest.mark.parametrize('threshold,supported', [(100, True), (70, False)])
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
    supply_cause=next(h for h in finding['hypotheses'] if h['mechanism']=='cpu_supply')
    assert supply_cause['supply_output_rule']==('threshold_crossing' if supported else 'impact_ranking')
    assert primary['mechanism']=='cpu_supply'
    work=next(h for h in finding['hypotheses'] if h['mechanism']=='function_load')
    assert work['function_detail']['exclusive_running_ns']==99_998_000
    equivalent=99_998_000-int(99_998 * (1-.6667 / 3))*1000
    assert work['function_detail']['equivalent_exclusive_running_ns']==equivalent
    assert work['impact_duration_ns']==equivalent < supply_cause['impact_duration_ns']
    assert [h['impact_duration_ns'] for h in finding['hypotheses'] if h['status']=='supported']==sorted(
        [h['impact_duration_ns'] for h in finding['hypotheses'] if h['status']=='supported'],reverse=True)
    counterfactual = primary['supply_counterfactual']
    assert counterfactual['counterfactual_estimate_ns'] == 72_224_000
    assert counterfactual['observed_duration_ns'] == 150_000_000
    # The other cluster changes the compute coefficient, never the local
    # frequency/cap reference. Non-Running time still cannot be shortened.
    assert counterfactual['impact_duration_ns'] == 77_776_000
    assert counterfactual['frequency_total_saved_ns'] == 66_666_000
    assert counterfactual['compute_scale_basis'] == 'heuristic_not_measured'
    assert counterfactual['reference_policy'] == 'perf-mcp-trace-cluster-scale/1'
    assert [c['compute_scale'] for c in counterfactual['compute_clusters']] == [.6667, 1.]
    assert counterfactual['limit_saved_ns'] == 66_666_000
    assert counterfactual['ramp_saved_ns'] == 0
    assert counterfactual['threshold_ns'] == threshold * 1_000_000
    domain = next(d for d in counterfactual['frequency_domains'] if d['representative_cpu'] == 0)
    assert domain['cpus'] == [0, 1] and domain['reference_frequency'] == 3_000_000
    assert domain['confidence'] == 'inferred'
    if kind == 'trace':
        caps = [row for row in finding['native_frame_explanations'] if row['root_cause_id'] == 'resource_frequency_cap']
        assert len(caps) == 1
        assert caps[0]['impact_duration_ms'] == 66.666
        assert caps[0]['impact_is_additive'] is False


def _source_explanation_finding(tmp_path, monkeypatch, *, rise=False, cap=1_000_000, work=True, wait=True, threshold=100,near_max=False,excluded=(),no_frequency=False):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    path = tmp_path / 'cap-then-ramp.ftrace'
    _trace(path, rise=rise, cap=cap, work=work, wait=wait)
    if near_max:
        path.write_text(''.join(line.replace('cpu_frequency: state=1000000 ',
            'cpu_frequency: state=2990000 ') for line in path.read_text('utf8').splitlines(keepends=True)
            if 'cpu_frequency: state=5000000 cpu_id=9' not in line),encoding='utf8')
    if no_frequency:
        path.write_text(''.join(line for line in path.read_text('utf8').splitlines(keepends=True)
            if 'cpu_frequency:' not in line),encoding='utf8')
    source = _source('domain-source', path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config('frame_duration')
    config['frame_platform'] = 'aosp'
    config['jank_detection']['frame_duration_ms'] = threshold
    if excluded:config['constraints']['exclude_mechanisms']=list(excluded)
    manifest = dict(run_id='frequency-decomposition', config=config, sources=[source], metrics=[],
                    local_scopes=[], comparison_context={})
    request = _request(manifest, 'frequency-decomposition', 'frequency-decomposition', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    return native_unit.execute(request)['analysis']['findings'][0]


def test_card_investigation_retains_supply_and_exports_replayable_budget(tmp_path, monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    path = tmp_path / 'domains.ftrace'
    _trace(path)
    source = _source('domain-source', path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config('frame_duration')
    config['frame_platform'] = 'aosp'
    config['jank_detection']['frame_duration_ms'] = 100
    manifest = dict(run_id='card-budget', config=config, sources=[source], metrics=[],
                    local_scopes=[], comparison_context={})
    request = _request(manifest, 'card-budget', 'card-budget', native_unit.implementation_identity(),
                       output_profile='report')
    request.update(input_assets=[dict(source, cache_directory=str(tmp_path / 'facts'))],
                   final_frame_results=True, frame_cards_only=True, defer_frame_explanations=True)
    with native_unit.execute_owned(request) as owner:
        stream = io.BytesIO()
        owner.write_checkpoint(stream.write, cancelled=lambda: False)
    saved = decode(json.loads(stream.getvalue()))
    budget = saved['receipt']['budget_receipt']
    assert b'"_initial_signature"' not in stream.getvalue()
    assert b'"_pending"' not in stream.getvalue()
    assert saved['continuation']['budget_receipt'] == budget
    queries = budget['native_dependency_continuation']['queries']
    observations = saved['continuation']['investigation']['dependency_queries']
    assert observations
    for receipt in observations.values():
        assert receipt == queries[receipt['query_fingerprint']]['initial_continuation']
    assert queries
    for row in queries.values():
        assert row['initial_outcome'] == row['initial_continuation']['completed']
    exported = saved['analysis']['findings'][0]
    work = exported['native_frame_work_facts']
    sleep = exported['sleep_investigation']
    assert sleep['blocker_ranking']
    assert sleep == work['sleep_investigation'] == exported['result']['sleep_investigation']
    assert b'_sleep_from_finding' not in stream.getvalue()
    assert work['resource_context']['frequency_supply']
    assert 'cpu_frequency_limit_intervals' not in work['resource_context']
    assert not any(r.get('kind') == 'frequency_cap' for r in work['scenario_evidence']['records'])
    assert 'cpu_frequency_intervals' not in work['resource_context']
    with native_unit.execute_owned(dict(request, budget_receipt=budget)) as owner:
        replay = owner.finalize_frames(manifest, lambda: False)
    direct = native_unit.execute(dict(request, defer_frame_explanations=False))
    direct_replay = native_unit.execute(dict(request, defer_frame_explanations=False, budget_receipt=budget))
    fresh = direct['analysis']['findings'][0]
    for result in (replay, direct, direct_replay):
        finding = result['analysis']['findings'][0]
        assert finding['frame_result_complete'] == fresh['frame_result_complete']
        assert finding['completed_evidence_checks'] == fresh['completed_evidence_checks']
        assert finding['frame_trace_window'] == fresh['frame_trace_window']
        assert finding['primary_conclusion'] == fresh['primary_conclusion']
        assert 'sleep_investigation' not in finding
        assert '_sleep_from_finding' not in finding['native_frame_work_facts']
        assert finding['result']['sleep_investigation']['segments'] == sleep['segments']
        caps = [row for row in finding['native_frame_explanations'] if row['root_cause_id'] == 'resource_frequency_cap']
        assert len(caps) == 1
        assert caps[0]['impact_duration_ms'] == 66.666


def test_native_cap_release_then_ramp_has_disjoint_reported_benefits(tmp_path, monkeypatch):
    finding = _source_explanation_finding(tmp_path, monkeypatch, rise=True)
    primary = finding['primary_conclusion']
    assert primary['mechanism'] == 'function_load'  # 130ms remains above the 100ms threshold.
    assert primary['supply_counterfactual']['counterfactual_estimate_ns'] == pytest.approx(103_336_000, abs=2)
    causes = {row['root_cause_id']: row for row in finding['native_frame_explanations']}
    cap, ramp = causes['resource_frequency_cap'], causes['frequency_ramp_delay']
    assert cap['impact_duration_ms'] == 13.333
    assert ramp['impact_duration_ms'] == 6.666
    assert cap['impact_duration_ms'] + ramp['impact_duration_ms'] == pytest.approx(19.999)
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


def test_uninstrumented_work_keeps_ranked_supply_and_candidate_cap_distinct(tmp_path, monkeypatch):
    finding = _source_explanation_finding(tmp_path, monkeypatch, cap=2_000_000, work=False, wait=False, threshold=20)
    assert finding['primary_conclusion']['mechanism'] == 'cpu_supply'
    assert finding['primary_conclusion']['supply_output_rule']=='impact_ranking'
    assert finding['frame_local_conclusion']['eligible'] is False
    assert any(row.get('status') == 'candidate' for row in finding['native_frame_explanations'])


@pytest.mark.parametrize('threshold,supported',[(100,False),(149.8,True)])
def test_submillisecond_supply_requires_deadline_crossing(tmp_path,monkeypatch,threshold,supported):
    from perfsage.vnext.legacy_report_adapter import _saved_frame_conclusions
    finding=_source_explanation_finding(tmp_path,monkeypatch,near_max=True,threshold=threshold)
    causes=[h for h in finding['hypotheses'] if h['mechanism']=='cpu_supply' and h['status']=='supported']
    rows=_saved_frame_conclusions(finding)
    if not supported:
        assert not causes
        assert not any(row.get('root_cause_id')=='cpu_supply' for row in rows)
        assert finding['primary_conclusion']['mechanism']=='function_load'
        return
    cause,=causes
    assert cause['supply_output_rule']=='threshold_crossing'
    assert cause['impact_duration_ns']==333000
    assert cause['impact_threshold_ns']==7_500_000  # 5% of the measured 150 ms window.
    assert cause['impact_admission']=='threshold_crossing'
    assert finding['primary_conclusion']['mechanism']=='function_load'
    displayed=next(row for row in rows if row.get('root_cause_id')=='cpu_supply')
    assert displayed['impact_duration_ns']==cause['impact_duration_ns']
    assert '实测贡献' not in displayed['evidence'] and '估算' in displayed['evidence']


def test_deadline_supply_is_retained_in_capped_impact_ranking():
    from perfsage.vnext.report_conclusions import finalize_conclusions
    causes=[dict(root_cause='work'+str(i),root_cause_id='work'+str(i),rank=i+1,
        impact_duration_ns=(10-i)*1_000_000,status='supported') for i in range(6)]
    causes.append(dict(root_cause='supply',root_cause_id='cpu_supply',rank=7,
        impact_duration_ns=1,status='supported',supply_output_rule='threshold_crossing'))
    rows,primary,omitted=finalize_conclusions(causes,impact_order=True)
    assert len(rows)==5 and omitted==2 and primary==1
    assert rows[-1]['root_cause_id']=='cpu_supply'
    assert [r['impact_duration_ns'] for r in rows]==sorted([r['impact_duration_ns'] for r in rows],reverse=True)


@pytest.mark.parametrize('options',[dict(excluded=('cpu_supply',)),dict(no_frequency=True)])
def test_ranked_supply_still_requires_frequency_evidence_and_respects_constraints(tmp_path,monkeypatch,options):
    finding=_source_explanation_finding(tmp_path,monkeypatch,**options)
    assert not any(h.get('mechanism')=='cpu_supply' and h.get('status')=='supported'
        for h in finding['hypotheses'])
