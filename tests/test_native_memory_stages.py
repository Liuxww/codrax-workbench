"""Exercise stage observations through the actual native ABI."""
from contextlib import nullcontext
from perfsage import native_unit
from perfsage.vnext.native_checkpoints import _save_outcome
from test_native_unit_error_context import request


def test_execute_reduce_and_free_emit_memory_stages(tmp_path, capfd):
    data = request(tmp_path)
    outcome = native_unit.execute(data)
    reference = _save_outcome(tmp_path / 'receipts', data, outcome, nullcontext, lambda: False)
    result = native_unit.reduce(dict(schema='native-analysis-unit-reduce/1', receipts=[reference],
        frozen_input=dict(manifest=data['manifest'], kind='trace',
            analysis_fingerprint=data['analysis_fingerprint'], implementation=data['implementation'])))
    assert result['run_id'] == data['manifest']['run_id']
    logs = capfd.readouterr().err
    for stage in ('trace_loaded', 'frames_and_scopes_planned', 'query_session_created',
                  'initial_queries_measured', 'root_causes_investigated', 'population_rounds_complete',
                  'result_composed', 'locals_released', 'receipts_reduced', 'result_serialized',
                  'request_and_locals_released', 'buffer_released'):
        assert 'stage=' + stage in logs
    assert 'scope=process' in logs
    assert 'rss_bytes=' in logs
    assert 'memory' not in outcome['diagnostics']


def test_rejected_request_still_reports_scope_exit(tmp_path, capfd):
    import pytest
    data = request(tmp_path)
    data['manifest']['config']['jank_detection'] = 7
    with pytest.raises(native_unit.NativeUnitRejected, match='stage=plan_scopes'):
        native_unit.execute(data)
    logs = capfd.readouterr().err
    assert 'stage=locals_released' in logs
    assert 'stage=request_and_locals_released' in logs
    assert 'stage=buffer_released' in logs


def test_non_object_request_keeps_native_validation():
    import pytest
    for value in (None, [], 7):
        with pytest.raises(native_unit.NativeUnitRejected):
            native_unit.execute(value)
