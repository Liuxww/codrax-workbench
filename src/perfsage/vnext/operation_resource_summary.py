"""Assemble operation-local saved samples; C++ owns medians and differences."""
from html import escape
from math import isfinite

FIELDS=(('median_cpu_frequency','帧内 CPU 频率中位数','kHz'),
        ('median_cpu_max_limit','帧内 CPU 频率上限中位数','kHz'),
        ('competing_running_ns','CPU争用线程 Running','ms'),('interrupt_ns','中断占用','ms'),
        ('cpu_idle_ns','CPU空闲','ms'),('io_duration_ns','IO等待','ms'),
        ('blocked_callers','阻塞调用','次'),('binder_pair_count','IPC调用次数','次'))


def summary_table(samples):
    from ..analysis.resource_sample_statistics import medians
    populations={'target':{},'baseline':{}}
    for sample in samples:
        for side,rows in (('target',[sample['target']]),('baseline',sample['baselines'])):
            for row in rows:
                identity=(row.get('source_id'),row.get('observation_id'))
                if not all(identity):continue
                populations[side][identity]=row
    labels={};records=[]
    field_units={field:{(row.get('resource_measurements',{}).get('units') or {}).get(field) for rows in populations.values() for row in rows.values()} for field,_,_ in FIELDS}
    for field,label,default_unit in FIELDS:
        names=set()
        for rows in populations.values():
            for row in rows.values():
                value=(row.get('resource_measurements') or {}).get('summary',{}).get(field)
                if isinstance(value,dict):names.update(value)
        for name in sorted(names) if names else [None]:
            group=len(labels);labels[(field,name)]=group
            for side_index,side in enumerate(('target','baseline')):
                for row in populations[side].values():
                    resource=row.get('resource_measurements') or {}
                    if resource.get('schema')!='native-resource-measurements/1':continue
                    coverage=(resource.get('coverage') or {}).get(field) or {}
                    if coverage.get('complete') is not True:continue
                    if field in ('median_cpu_frequency','median_cpu_max_limit') and len(field_units[field])>1:continue
                    value=(resource.get('summary') or {}).get(field)
                    if name is not None:value=value.get(name) if isinstance(value,dict) else None
                    if type(value) in (int,float) and isfinite(value):records.append((group,side_index,value))
    html='<section class="operation-system-resources"><h3>系统资源对比</h3>'
    html+='<p>按本操作多帧样本分别取目标与基线中位数，差值为目标中位数减基线中位数。基线样本按 Trace 来源和帧观测去重；缺失、覆盖不完整的测量不参与统计，不补0。这里不是整段操作资源总量。</p>'
    if not samples:return html+'<p>当前操作未保存可明确归属的资源样本。</p></section>'
    try:statistics=medians(records,len(labels))
    except RuntimeError as error:
        return html+'<p>'+escape(str(error))+'</p></section>'
    html+='<div class="resource-table"><div class="table-wrap"><table class="data-table"><thead><tr><th>资源指标 / 对象</th><th>目标中位数</th><th>基线中位数</th><th>差值</th><th>单位</th><th>有效帧样本（目标 / 基线）</th></tr></thead><tbody>'
    definitions={field:(label,unit) for field,label,unit in FIELDS}
    def fmt(value,field):
        return ('%g'%(value/1e6 if field.endswith('_ns') else value)) if isfinite(value) else '未测量'
    for (field,name),group in labels.items():
        target,baseline,difference,tc,bc=statistics[group];label,unit=definitions[field]
        # Units must come from stored metadata; frequency has no implicit unit.
        if field in ('median_cpu_frequency','median_cpu_max_limit'):
            units=field_units[field]
            unit=next(iter(units)) if len(units)==1 and None not in units else '单位不一致，未汇总' if len(units)>1 else '采集原始单位'
        html+='<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%d/%d · %d/%d</td></tr>'%(
            escape(label+(' / '+str(name) if name is not None else '')),fmt(target,field),fmt(baseline,field),
            fmt(difference,field) if isfinite(difference) else '不可比较',escape(unit),tc,len(populations['target']),bc,len(populations['baseline']))
    html+='</tbody></table></div><div class="core-issue-pager"><button type="button" class="pager-btn" data-resource-page="previous">上一页</button><span data-resource-page-status></span><button type="button" class="pager-btn" data-resource-page="next">下一页</button></div></div>'
    return html+'<p>CPU频率为帧内频率中位数的跨帧中位数；表内差异不自动证明丢帧原因。</p></section>'
