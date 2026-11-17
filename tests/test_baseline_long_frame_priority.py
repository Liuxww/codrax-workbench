"""Per-target score/length preferences through the production C++ entry point."""
import pytest

from test_native_frame_matching_m02 import run_raw


@pytest.fixture(autouse=True)
def marker_history(tmp_path, monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))


@pytest.mark.parametrize('operations', [False, True])
def test_better_scoring_normal_is_not_displaced_by_anomaly_bonus(tmp_path, operations, capfd):
    _, _, matching = run_raw(tmp_path, [
        ('target', 'target', [(41, 1.01, .08, ('BusinessPaint', 'BusinessLayout'))]),
        ('baseline', 'baseline', [
            (901, 1.01, .01, ('BusinessPaint', 'BusinessLayout')),
            (902, 1.20, .04, ('BusinessPaint',))])], operations=operations)
    row, = matching['rows']
    assert row['status'] == 'baseline_normal'
    assert row['baseline_frame_ref']['start_ns'] == 1010000000
    control = tmp_path / 'normal-only'
    control.mkdir()
    _, _, normal = run_raw(control, [
        ('target', 'target', [(41, 1.01, .08, ('BusinessPaint', 'BusinessLayout'))]),
        ('baseline', 'baseline', [(901, 1.01, .01, ('BusinessPaint', 'BusinessLayout'))])],
        operations=operations)
    assert row['score'] > 0 and normal['rows'][0]['score'] > 0
    assert 0 <= row['score'] <= 1
    assert matching['matching_audit']['groups'][0]['algorithm_detail']['assignment_policy']=='maximum_cardinality_then_group_priority_score'
    logs = capfd.readouterr().err
    for phase in ('load_sources', 'plan_comparisons', 'comparison_evidence',
                  'comparison_measurements', 'investigate_scopes'):
        assert 'phase=' + phase + ' status=completed elapsed_ms=' in logs


def test_low_scoring_long_frame_does_not_displace_stronger_normal(tmp_path):
    _, _, matching = run_raw(tmp_path, [
        ('target', 'target', [(41, 1.01, .08, ('BusinessPaint',))]),
        ('baseline', 'baseline', [(901, 1.01, .01, ('BusinessPaint',)),
                                  (902, 2., .08, ('OtherBusiness',))])])
    row, = matching['rows']
    assert row['status'] == 'baseline_normal'
    assert row['baseline_frame_ref']['start_ns'] == 1010000000


def test_monotone_alignment_does_not_reuse_long_baseline(tmp_path):
    _, _, matching = run_raw(tmp_path, [
        ('target', 'target', [(41, 1.01, .08, ('BusinessPaint',)),
                              (42, 1.21, .08, ('BusinessPaint',))]),
        ('baseline', 'baseline', [(901, 1.01, .01, ('BusinessPaint',)),
                                  (902, 1.21, .04, ('BusinessPaint',))])])
    matched = [row for row in matching['rows'] if row['status'] != 'unmatched']
    assert len(matched) == 2
    assert sum(row['status'] == 'baseline_jank' for row in matched) == 1
    references={row['observation_id']:row for row in matching['baseline_references']}
    refs = [references[row['baseline_observation_id']]['start_ns'] for row in matched]
    assert refs == sorted(set(refs))
