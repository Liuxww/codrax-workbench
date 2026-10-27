from copy import deepcopy
from perfsage.vnext.operation_resource_summary import summary_table as _resource_tables

def test_resource_summary_uses_the_same_native_medians_and_keeps_missing_unknown():
    from perfsage.vnext.operation_resource_summary import summary_table
    def row(side,value):
        return dict(source_id=side,observation_id=side,resource_measurements=dict(
            schema='native-resource-measurements/1',summary=dict(io_duration_ns=value),
            coverage=dict(io_duration_ns=dict(complete=True))))
    summaries=[]
    html=summary_table([dict(target=row('target',4e6),baselines=[row('baseline',2e6)])],summary_out=summaries)
    assert summaries==['IO等待中位数由2变为4 ms（增加2 ms）']
    assert 'IO等待</td><td>4</td><td>2</td><td>2</td>' in html
    summaries=[]
    summary_table([dict(target=row('target',4e6),baselines=[])],summary_out=summaries)
    assert summaries==[]

def test_resource_categories_keep_tables_pagers_and_summaries_separate():
    import re
    def measured(side,scale):
        values=dict(median_cpu_frequency=1000000*scale,median_cpu_max_limit=1500000*scale,
            cpu_idle_ns=1000000*scale,interrupt_ns={'irq':2000000*scale},
            competing_running_ns={'worker':3000000*scale},binder_pair_count=4*scale,
            blocked_callers={'lock':5*scale},io_duration_ns=6000000*scale)
        return dict(source_id=side,observation_id=side,resource_measurements=dict(
            schema='native-resource-measurements/1',summary=values,
            coverage={field:dict(complete=True) for field in values}))
    samples=[dict(target=measured('target',2),baselines=[measured('baseline',1)])]
    before=deepcopy(samples);html=_resource_tables(samples)
    sections=dict(re.findall(r'data-resource-category="([^"]+)">(.*?)</section>',html))
    assert list(sections)==['cpu','contention','ipc','blocking','io']
    expected={'cpu':['帧内 CPU 频率','CPU空闲','中断占用'],
        'contention':['worker'],'ipc':['IPC调用次数'],
        'blocking':['阻塞调用 / lock'],'io':['IO等待']}
    for category,texts in expected.items():
        section=sections[category]
        assert section.count('<table ')==1 and section.count('data-resource-page-status')==1
        assert 'resource-difference-summary' in section
        assert all(text in section for text in texts)
        assert all(text not in sections[other] for text in texts for other in sections if other!=category)
    assert '<td>2</td><td>1</td><td>1</td><td>GHz</td>' in sections['cpu']
    assert 'Top 10' in sections['contention'] and 'Top 10' not in sections['io']
    assert samples==before
