"""No committed startup unit must retain the original cutoff failure."""
import pytest

from perfsage import native_unit
from perfsage.vnext.native_result_projection import mode_result


@pytest.mark.parametrize('reason', ['memory_pressure', 'delivery_deadline'])
def test_empty_startup_reduction_preserves_execution_status_and_source_error(reason):
    source = dict(source_id='cutoff-source', side='target', status='failed',
                  error_code=reason, retryable=True, error='Analysis stopped before commit')
    manifest = dict(run_id='empty-startup', config={}, sources=[source], metrics=[])
    calculation = native_unit.reduce(dict(schema='native-analysis-unit-reduce/1', receipts=[],
        frozen_input=dict(kind='startup', manifest=manifest, analysis_fingerprint='empty-startup',
                          implementation=native_unit.implementation_identity(), excluded_sources=[source])))
    result = mode_result(calculation, manifest, 'startup')
    assert result['status'] == 'FAIL'
    assert result['execution_status'] == 'failed'
    assert result['errors'] == [source]
    assert result['startups'] == [] and result['findings'] == []
    assert result['execution_summary']['startup_count'] == 0
