import pytest
from perfsage.analysis_state import AnalysisState
from perfsage.problem_impact import estimate_impact


def test_benefit_modes_boundaries_and_unknown():
    rows = [dict(frame_key=str(i), duration_ms=d, target_ms=t, baseline_ms=b, confirmed_contribution=True)
            for i, (d, t, b) in enumerate([(130,40,0), (115,20,0), (160,30,0), (100,10,0), (90,10,0), (120,40,25)])]
    result = estimate_impact([r['frame_key'] for r in rows], rows)
    assert result['affected_frames'] == 6 and result['expected_benefit_frames'] == 2
    assert estimate_impact(['5'], rows, 'optimization')['expected_benefit_frames'] == 1
    assert estimate_impact(['missing'], rows)['expected_benefit_frames'] is None
    assert estimate_impact(['0','missing'], rows)['estimate_status'] == 'partial'
    assert estimate_impact(['0','0'], rows)['affected_frames'] == 1


@pytest.mark.parametrize('value', [float('nan'), -1, True, 300, None])
def test_invalid_contributions_are_not_capped_or_counted(value):
    row = dict(frame_key='a', duration_ms=120, target_ms=value, baseline_ms=0, confirmed_contribution=True)
    assert estimate_impact(['a'], [row])['expected_benefit_frames'] is None


def test_parallel_cpu_sum_not_accepted_as_contribution():
    row = dict(frame_key='a', duration_ms=130, target_ms=40, confirmed_contribution=False)
    assert estimate_impact(['a'], [row], 'optimization')['expected_benefit_frames'] is None
    with pytest.raises(ValueError, match='duplicate'):
        estimate_impact(['a'], [row,row])


def test_catalog_has_exact_coverage_and_never_drops_failures(tmp_path):
    state = AnalysisState(tmp_path/'state.db', 'version-pair')
    entries = [dict(frame_key=str(i), scope={'case': 'one'}) for i in range(4)]
    state.register_frames(entries)
    state.mark_frame('0', 'explained', 'trace_facts')
    state.mark_frame('1', 'phenomenon', 'deterministic_check')
    state.mark_frame('2', 'failed', 'codrax')
    state.register_frames(entries)
    coverage = state.coverage()
    assert coverage['total'] == coverage['planned'] == sum(coverage['counts'].values()) == 4
    assert set(coverage['counts'].values()) == {1}
    with pytest.raises(ValueError, match='catalog changed'):
        state.register_frames(entries[:2])
    assert state.coverage() == coverage
    with pytest.raises(ValueError, match='not registered'):
        state.mark_frame('new', 'explained', 'codrax')


