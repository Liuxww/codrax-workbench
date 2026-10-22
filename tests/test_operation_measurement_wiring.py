from copy import deepcopy
import pytest

from perfsage.vnext.operation_report import previews


@pytest.fixture
def native_operation_result(tmp_path):
    from test_native_operation_binding import source, operation, execute
    from perfsage.vnext.native_result_projection import trace_result
    from test_native_parallel_1_sources_scopes import _config
    from perfsage.vnext.legacy_report_adapter import adapt
    desc, stamp = source(tmp_path, 'measurement')
    operations = [operation(desc, stamp, source_id=desc['source_id'])]
    analysis = execute(tmp_path, [desc], operations)['analysis']
    result = trace_result(analysis, dict(run_id='operation-binding', sources=[desc], config=_config(),
                                       metrics=[], local_scopes=operations, comparison_context={}))
    return result, adapt(result)


def test_native_operation_measurements_reach_inline_tables(native_operation_result):
    result, data = native_operation_result
    before = deepcopy(result)
    page = previews(result, work_measurements=data.get('comparison_work_measurements'))['pages']['operation']
    assert '帧线程 Running' in page
    assert '<summary>Top函数排他Running</summary><p>暂无对应测量。' not in page
    assert 'measureWork' in page
    assert result == before


def test_native_operation_measurements_reach_saved_tables(tmp_path, native_operation_result):
    result, _ = native_operation_result
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.vnext.external_report import project_report
    path = tmp_path / 'analysis.json'
    write_result(path, result)
    prepare(path)
    with project_report(path) as (report, saved):
        saved_page = previews(saved, work_measurements=report.get('comparison_work_measurements'))['pages']['operation']
        assert 'measureWork' in saved_page


def test_native_lock_and_io_fields_reach_operation_tables(tmp_path):
    from test_native_startup_deep_details import branch
    from perfsage.vnext.operation_saved_evidence import project
    for name, section in [('d_lock', '锁与阻塞'), ('io_file', 'IO文件'),
                          ('sleep_lock', '锁与阻塞'), ('sleep_io', 'IO文件')]:
        outcome, _ = branch(tmp_path / name, name)
        primary = outcome['analysis']['startup_calculations']['findings'][0]['primary_conclusion']
        finding = dict(side='target', source_id=name, observation_id=name,
            scope=dict(application='app', test_case_name='case', operation_index=1, operation_name='tap'),
            hypotheses=[primary])
        rows = project(dict(findings=[finding]))[('app', 'case', 1, 'tap')][section]
        assert any(row['target_ns'] > 0 for row in rows)
