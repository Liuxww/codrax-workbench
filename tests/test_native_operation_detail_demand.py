"""Actual native calls: healthy operations and normal target frames stay light."""
import pytest

from perfsage import native_unit
from test_native_frame_matching_m02 import actual_m02_candidate, run_raw
from test_native_comparison_measurements_m03 import request_for


@pytest.fixture(autouse=True)
def isolated_history(tmp_path, monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))


@pytest.mark.parametrize('operations', [False, True])
def test_normal_target_only_counts_baseline_without_queries_or_work_indexes(tmp_path, operations):
    outcome, analysis, matching = run_raw(tmp_path, [
        ('target', 'target', [(41, 1., .01, ('NormalWork',)),
                              (42, 1.4, .01, ('OtherNormalWork',))]),
        ('baseline', 'baseline', [(901, 1., .08, ('BaselineProblem',)),
                                  (902, 1.4, .01, ('OtherBaseline',))])], operations=operations)
    assert outcome['diagnostics']['scopes'] == 0
    demand = outcome['diagnostics']['scope_plan']['operation_detail_demand']
    assert demand['baseline_root_scopes_skipped'] == 1
    assert demand['count_only_frames'] == 4
    assert demand['deferred_query_sources'] == 2
    assert outcome['receipt']['payload']['query_request_ledger'] == []
    assert matching['rows'] == [] and matching['baseline_references'] == []
    measured = analysis['comparison_contract']['comparison_measurements']
    assert measured['status'] == 'count_only'
    assert measured['population']['baseline']['anomaly_frames'] == 1
    assert measured['population']['target']['normal_frames'] == 2
    assert measured['measurements'] == [] and measured['pair_comparisons'] == []
    assert measured['query_budget']['attempted_owner_queries'] == 0
    assert measured['query_budget']['granted_owner_queries'] == 0
    assert measured['index_cost']['peak_bytes'] == 0
    observations = analysis['operation_frame_observations']
    assert observations['count_only_baseline_frames'] == 2
    assert all(row['side'] == 'target' for row in observations['rows'])
    assert len(observations['rows']) == 2
    assert all(row.get('name') and row['duration_ns'] == 10_000_000 for row in observations['rows'])
    assert not any(row.get('side') == 'baseline' for row in analysis['findings'])


def scoped_request(tmp_path):
    target = [(41, 1_000_000_000, 10_000_000, [('NormalA', 1_000_000)]),
              (42, 2_000_000_000, 80_000_000, [('ProblemB', 40_000_000)]),
              (43, 2_200_000_000, 10_000_000, [('NormalB', 1_000_000)])]
    baseline = [(901, 1_000_000_000, 80_000_000, [('ProblemA', 40_000_000)]),
                (902, 2_000_000_000, 70_000_000, [('ProblemB', 40_000_000)])]
    request, manifest = request_for(tmp_path, target, baseline)
    manifest['local_scopes'] = [dict(source_id=source['source_id'], side=source['side'],
        application_name='com.example.app', test_case_name='case', test_case_execution_id='A',
        operation_index=index, operation_name=name, start_us=start, end_us=end, time_domain='trace')
        for source in manifest['sources'] for index, name, start, end in (
            (1, 'open', 900_000, 1_300_000), (2, 'scroll', 1_800_000, 2_500_000))]
    request['manifest'] = manifest
    return request


def test_mixed_batch_only_problem_operation_gets_baseline_details(tmp_path):
    outcome = native_unit.execute(scoped_request(tmp_path))
    demand = outcome['diagnostics']['scope_plan']['operation_detail_demand']
    assert demand['baseline_root_scopes_skipped'] == 1
    assert demand['count_only_frames'] == 3  # target A, target normal B, baseline A.
    ledger = outcome['receipt']['payload']['query_request_ledger']
    assert ledger
    assert all(span['start_ns'] >= 1_800_000_000 for row in ledger for span in row['ranges'])
    assert not any(row['source_index'] == 0 and span['start_ns'] == 2_200_000_000
                   for row in ledger for span in row['ranges'])
    analysis = outcome['analysis']
    base = [row for row in analysis['findings'] if row.get('side') == 'baseline']
    assert base and all(row['start_ns'] >= 1_800_000_000 for row in base)
    measurements = analysis['comparison_contract']['comparison_measurements']['measurements']
    assert not any(row.get('source_id') == 'target' and row.get('start_ns') == 2_200_000_000 for row in measurements)
    inventory = analysis['operation_frame_inventory']['operations']
    healthy_base = next(row for row in inventory if row['side'] == 'baseline' and row['scope']['operation_name'] == 'open')
    assert healthy_base['anomaly_frames'] == 1


def test_missing_target_is_not_proof_of_a_healthy_operation(tmp_path):
    request = scoped_request(tmp_path)
    request['manifest']['sources'][0]['status'] = 'unavailable'
    request['input_assets'] = [row for row in request['input_assets'] if row['side'] != 'target']
    outcome = native_unit.execute(request)
    assert outcome['diagnostics']['scope_plan']['operation_detail_demand']['baseline_root_scopes_skipped'] == 0
    assert any(row.get('side') == 'baseline' for row in outcome['analysis']['findings'])


def test_matched_normal_baseline_still_runs_full_analysis(tmp_path):
    outcome, analysis, matching = run_raw(tmp_path, [
        ('target', 'target', [(41, 1., .08, ('BusinessPaint',)),
                              (42, 1.4, .01, ('NormalWork',))]),
        ('baseline', 'baseline', [(901, 1., .01, ('BusinessPaint',))])], operations=True)
    assert matching['counts']['baseline_normal'] == 1
    reference, = matching['baseline_references']
    ledger = outcome['receipt']['payload']['query_request_ledger']
    assert any(row['observation_id'] == reference['observation_id'] and row['profile'] == 'all'
               and row['status'] == 'measured' for row in ledger)
    assert any(row.get('side') == 'baseline' for row in analysis['findings'])
    measured = analysis['comparison_contract']['comparison_measurements']
    assert measured['population']['baseline']['observed_frames'] == 1
    assert measured['population']['target']['observed_frames'] == 1
    assert outcome['diagnostics']['scope_plan']['operation_detail_demand']['count_only_frames'] == 1
