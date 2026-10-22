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
    assert '操作执行时长中位数' in html and '丢帧率 = ' in html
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


def test_plotted_statistics_count_unknown_separately_and_compare_native_medians():
    from perfsage.vnext.operation_trace_details import plotted_frame_statistics
    def frame(duration,verdict):return dict(start_ns=1000000,end_ns=1000000+duration*1000000,is_jank=verdict)
    sides=dict(target=[frame(10,False),frame(40,True),frame(20,None)],
               baseline=[frame(12,False),frame(16,False)])
    before=deepcopy(sides);html=plotted_frame_statistics(sides)
    assert '绘制帧数</td><td>3</td><td>2</td><td>1</td>' in html
    assert '正常帧数</td><td>1</td><td>2</td><td>-1</td>' in html
    assert '丢帧数</td><td>1</td><td>0</td><td>1</td>' in html
    assert '待确认帧数</td><td>1</td><td>0</td><td>1</td>' in html
    assert '帧耗时中位数</td><td>20 ms</td><td>14 ms</td><td>6 ms</td>' in html
    assert sides==before


def test_plotted_statistics_missing_baseline_does_not_claim_improvement():
    from perfsage.vnext.operation_trace_details import plotted_frame_statistics
    html=plotted_frame_statistics(dict(target=[dict(start_ns=0,end_ns=40000000,is_jank=True)],baseline=[]))
    assert '绘制帧数</td><td>1</td><td>0</td><td>不可比较</td>' in html
    assert '帧耗时中位数</td><td>40 ms</td><td>未测量</td><td>不可比较</td>' in html


def test_hundred_frames_partition_is_exact_and_unknown_is_not_untested():
    from perfsage.vnext.operation_trace_details import plotted_frame_statistics
    def frames(verdicts):
        return [dict(start_ns=i*50000000,end_ns=i*50000000+10000000,is_jank=value)
                for i,value in enumerate(verdicts)]
    sides=dict(target=frames([False]*98+[True]*2),baseline=frames([False]*100))
    html=plotted_frame_statistics(sides)
    assert '绘制帧数</td><td>100</td><td>100</td><td>0</td>' in html
    assert '正常帧数</td><td>98</td><td>100</td><td>-2</td>' in html
    assert '丢帧数</td><td>2</td><td>0</td><td>2</td>' in html
    assert '待确认帧数</td><td>0</td><td>0</td><td>0</td>' in html
    sides['target']=frames([False]*75+[True]*2+[None]*23)
    html=plotted_frame_statistics(sides)
    assert '正常帧数</td><td>75</td>' in html
    assert '待确认帧数</td><td>23</td>' in html
