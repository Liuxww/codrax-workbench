import pytest
from perfsage.analysis_state import AnalysisState
from perfsage.frame_plan_execution import FramePlanExecutor


def make_state(tmp_path):
    state = AnalysisState(tmp_path/'state.db', 'dataset')
    rows = {str(i): {'cost': i} for i in range(3)}
    state.register_frames([{'frame_key': k, 'scope': {}} for k in rows])
    plans = [{'frame_key': k, 'route': 'deterministic_check'} for k in rows]
    return state, rows, plans


def test_success_cached_failure_retried_and_inputs_immutable(tmp_path):
    state, rows, plans = make_state(tmp_path)
    calls = []
    def handler(plan, row):
        calls.append(plan['frame_key'])
        row['cost'] = 999
        if plan['frame_key'] == '1' and calls.count('1') == 1:
            raise RuntimeError('temporary')
        return {'status': 'phenomenon', 'evidence': [{'observed': True}]}
    runner = FramePlanExecutor(state, {'deterministic_check': handler}, workers=1)
    first = runner.run(plans, rows)
    assert first['coverage']['counts']['failed'] == 1
    second = runner.run(plans, rows)
    assert second['coverage']['counts']['phenomenon'] == 3
    assert calls == ['0', '1', '2', '1']
    assert rows['0']['cost'] == 0


def test_missing_handler_not_completed(tmp_path):
    state, rows, plans = make_state(tmp_path)
    result = FramePlanExecutor(state, {}).run(plans, rows)
    assert result['coverage']['counts']['pending'] == 3


def test_explanation_without_evidence_rejected(tmp_path):
    state, rows, plans = make_state(tmp_path)
    result = FramePlanExecutor(state, {'deterministic_check': lambda *_: {
        'status': 'explained', 'evidence': [], 'root_causes': ['claimed']}}).run(plans, rows)
    assert result['coverage']['counts']['failed'] == 3


def test_exact_catalog_required(tmp_path):
    state, rows, plans = make_state(tmp_path)
    with pytest.raises(ValueError, match='exact registered'):
        FramePlanExecutor(state, {}).run(plans[:1], rows)


def test_changed_source_invalidates_cache(tmp_path):
    state, rows, plans = make_state(tmp_path)
    calls = []
    def handler(plan, row):
        calls.append(plan['frame_key'])
        return {'status': 'phenomenon', 'evidence': []}
    runner = FramePlanExecutor(state, {'deterministic_check': handler})
    runner.run(plans, rows)
    rows['1']['cost'] = 100
    runner.run(plans, rows)
    assert len(calls) == 4 and calls.count('1') == 2
