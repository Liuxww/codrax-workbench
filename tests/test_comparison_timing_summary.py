import importlib.util
from pathlib import Path


def test_overlapping_work_is_not_reported_as_wall_time():
    path = Path(__file__).resolve().parents[1] / 'scripts/summarize_comparison_timing.py'
    spec = importlib.util.spec_from_file_location('comparison_timing', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = module.summarize([
        '[native_phase] unit="a" phase=plan_comparisons status=completed elapsed_ms=2000\n',
        '[native_phase] unit="b" phase=plan_comparisons status=failed elapsed_ms=3000\n',
        'stage=unit_phase phase=native_execute status=running workers=4\n',
        'stage=unit_phase phase=native_execute status=completed elapsed_s=4 workers=4\n',
        'stage=execution_window wall_s=4 allocated_workers=8\n',
        'stage=native_reduce status=phase_completed phase=receipt_validation phase_elapsed_s=2\n',
        'stage=case_admission_wait status=ended reason=memory_headroom elapsed_s=1.5\n'])
    assert result['execution_windows_seconds'] == [4.]
    assert result['phases']['native.plan_comparisons'] == dict(
        calls=2, failed=1, work_seconds=5., max_call_seconds=3.)
    assert result['phases']['unit.native_execute']['calls'] == 1
    assert result['phases']['reduce.receipt_validation']['work_seconds'] == 2.
    assert result['admission_wait_seconds'] == {'memory_headroom': 1.5}
    assert result['native_phase_logs_present']
    assert not module.summarize([])['native_phase_logs_present']
