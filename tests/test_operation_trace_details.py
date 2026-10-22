from copy import deepcopy

from perfsage.vnext.operation_trace_details import (
    operation_statistics, pattern_details, resource_coverage,
)


def test_saved_statistics_keep_native_values_units_and_unknowns():
    row=dict(target_execution_count=2,target_anomaly_rate=.125,
             target_median_duration_ns=123450000,baseline_median_duration_ns=None,
             anomaly_rate_delta=-.025,median_duration_delta_ns=None,
             executions=[dict(side='target',source_id='<script>',test_case_execution_id='01',
                              start_ns=1000000,end_ns=2000000,frame_count=0,
                              normal_frames=0,anomaly_frames=0)])
    before=deepcopy(row)
    html=operation_statistics(row,True)
    assert '12.5%' in html and '123.45 ms' in html and '-2.5 个百分点' in html
    assert '操作执行时长中位数' in html and '不是帧耗时中位数' in html
    assert '未测量' in html and '&lt;script&gt;' in html and '<script>' not in html
    assert '<td>0</td><td>0</td><td>0</td><td>未测量</td>' in html
    assert row==before
    single=operation_statistics(row,False)
    assert '<th>基线</th>' not in single and '目标 − 基线' not in single


def test_relationship_evidence_is_bounded_escaped_and_allowlisted():
    candidate=dict(work_refs=[dict(source_id='trace',source_call='<old>',secret='private')]*32,
                   relation_evidence=[dict(kind='explicit_queue_predecessor',
                       predecessor=dict(source_call='old'),successor=dict(source_call='new'))])
    html=pattern_details(candidate)
    assert html.count('&lt;old&gt;')==30
    assert '另有 2 条' in html and '前序工作：调用 ID：old' in html
    assert '后续工作：调用 ID：new' in html and 'private' not in html


def test_coverage_displays_saved_durations_without_filling_gaps():
    target=dict(coverage=dict(io_duration_ns=dict(known_ns=0,requested_ns=1000000,unknown_ns=1000000)))
    text=resource_coverage(target,[], 'io_duration_ns')
    assert '已覆盖 0 ms' in text and '未知 1 ms' in text
    assert resource_coverage({},[], 'io_duration_ns')=='未保存覆盖明细'
