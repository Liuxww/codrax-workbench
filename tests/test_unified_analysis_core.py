import pytest
from perfsage.analysis_state import AnalysisState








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


