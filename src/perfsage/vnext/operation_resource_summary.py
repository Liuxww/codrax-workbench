"""Assemble operation-local saved samples; C++ owns medians and differences."""
from html import escape
from math import isfinite

FREQUENCY_FIELDS=('median_cpu_frequency','median_cpu_max_limit')
FREQUENCY_TO_GHZ={'Hz':1e-9,'kHz':1e-6,'MHz':1e-3,'GHz':1.0}

FIELDS=(('median_cpu_frequency','帧内 CPU 频率中位数','GHz'),
        ('median_cpu_max_limit','帧内 CPU 频率上限中位数','GHz'),
        ('competing_running_ns','同期其他线程 Running','ms'),
        ('runnable_same_cpu_running_ns','Runnable 期间同 CPU 占用','ms'),('interrupt_ns','中断占用','ms'),
        ('cpu_idle_ns','CPU空闲','ms'),('io_duration_ns','IO等待','ms'),
        ('blocked_callers','阻塞调用','次'),('binder_pair_count','IPC调用次数','次'))

RESOURCE_GROUPS=(
    ('cpu','CPU',('median_cpu_frequency','median_cpu_max_limit','cpu_idle_ns','interrupt_ns')),
    ('contention','同期其他线程',('competing_running_ns',)),
    ('runnable_contention','Runnable 期间同 CPU 占用',('runnable_same_cpu_running_ns',)),
    ('ipc','IPC 调用',('binder_pair_count',)),
    ('blocking','阻塞调用',('blocked_callers',)),
    ('io','IO',('io_duration_ns',)))


def summary_table(samples, *, summary_out=None, show_partial=False):
    from ..analysis.resource_sample_statistics import medians
    populations={'target':{},'baseline':{}}
    for sample in samples:
        for side,rows in (('target',[sample['target']]),('baseline',sample['baselines'])):
            for row in rows:
                identity=(row.get('source_id'),row.get('observation_id'))
                if not all(identity):continue
                populations[side][identity]=row
    labels={};records=[];partial_records=[];unavailable={}
    for field,label,default_unit in FIELDS:
        if field=='runnable_same_cpu_running_ns' and not any(
                field in ((row.get('resource_measurements') or {}).get('summary') or {})
                for rows in populations.values() for row in rows.values()):continue
        names=set()
        for rows in populations.values():
            for row in rows.values():
                value=((row.get('resource_measurements') or {}).get('summary') or {}).get(field)
                if isinstance(value,dict):names.update(value)
        for name in sorted(names) if names else [None]:
            group=len(labels);labels[(field,name)]=group
            for side_index,side in enumerate(('target','baseline')):
                for row in populations[side].values():
                    resource=row.get('resource_measurements') or {}
                    if resource.get('schema')!='native-resource-measurements/1':continue
                    coverage=(resource.get('coverage') or {}).get(field) or {}
                    complete=coverage.get('complete') is True
                    if not complete:
                        if coverage.get('status')=='partial':unavailable[(group,side_index)]='覆盖不完整'
                        if not show_partial or coverage.get('status')!='partial':continue
                    value=(resource.get('summary') or {}).get(field)
                    if name is not None:value=value.get(name) if isinstance(value,dict) else None
                    if field in FREQUENCY_FIELDS:
                        # Native resource schema /1 originally stored Linux CPU
                        # frequency values in kHz without a units receipt.
                        unit=(resource.get('units') or {}).get(field,'kHz')
                        scale=FREQUENCY_TO_GHZ.get(unit)
                        if scale is None:
                            unavailable[(group,side_index)]='单位未知';continue
                        if type(value) in (int,float):value*=scale
                    if type(value) in (int,float) and isfinite(value):
                        (records if complete else partial_records).append((group,side_index,value))
    html='<section class="operation-system-resources"><h3>系统资源对比</h3>'
    html+='<p>多帧样本中位数；差值为目标 − 基线。</p>'
    if not samples:return html+'<p>当前操作暂无资源样本。</p></section>'
    try:
        statistics=medians(records,len(labels))
        partial_statistics=medians(partial_records,len(labels)) if partial_records else None
    except RuntimeError as error:
        return html+'<p>'+escape(str(error))+'</p></section>'
    if partial_statistics:
        html+='<p>覆盖不完整的已记录值单列展示，不计入完整样本中位数或差值；缺失记录不补零。</p>'
    displayed=[]
    for field,_,_ in FIELDS:
        rows=[item for item in labels.items() if item[0][0]==field]
        if field in ('competing_running_ns','runnable_same_cpu_running_ns'):
            def ordering_value(item):
                value=statistics[item[1]][0]
                if not isfinite(value) and partial_statistics:value=partial_statistics[item[1]][0]
                return (not isfinite(value),-value if isfinite(value) else 0,str(item[0][1]))
            rows=sorted(rows,key=ordering_value)[:10]
        displayed.extend(rows)
    definitions={field:(label,unit) for field,label,unit in FIELDS}
    def fmt(value,field):
        return ('%g'%(value/1e6 if field.endswith('_ns') else value)) if isfinite(value) else '未测量'
    def object_label(field,name):
        if field in ('competing_running_ns','runnable_same_cpu_running_ns') and name is not None:return str(name)
        return definitions[field][0]+(' / '+str(name) if name is not None else '')
    for category,title,fields in RESOURCE_GROUPS:
        rows=[item for field in fields for item in displayed if item[0][0]==field]
        if category=='runnable_contention' and not rows:continue
        html+='<section class="operation-resource-group" data-resource-category="%s"><h4>%s</h4>'%(category,title)
        if category=='contention':html+='<p>按目标 Running 时长中位数降序展示 Top 10。</p>'
        if category=='runnable_contention':html+='<p>仅统计明显 Runnable 等待期间、最后观测 CPU 上的运行重叠，按目标中位数展示 Top 10；不证明抢占责任，重叠时长不代表可节省时间。未达阈值或覆盖不完整的帧不计入中位数。</p>'
        partial_headers='<th>目标已记录值中位数（覆盖不完整）</th><th>基线已记录值中位数（覆盖不完整）</th>' if partial_statistics else ''
        html+='<div class="resource-table"><div class="table-wrap"><table class="data-table"><thead><tr><th>资源指标 / 对象</th><th>目标中位数</th><th>基线中位数</th><th>差值</th><th>单位</th><th>有效帧样本（目标 / 基线）</th>'+partial_headers+'</tr></thead><tbody>'
        for (field,name),group in rows:
            target,baseline,difference,tc,bc=statistics[group];label,unit=definitions[field]
            target_text=fmt(target,field) if isfinite(target) else unavailable.get((group,0),'未测量')
            baseline_text=fmt(baseline,field) if isfinite(baseline) else unavailable.get((group,1),'未测量')
            html+='<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%d/%d · %d/%d</td>'%(
                escape(object_label(field,name)),target_text,baseline_text,
                fmt(difference,field) if isfinite(difference) else '不可比较',escape(unit),tc,len(populations['target']),bc,len(populations['baseline']))
            if partial_statistics:
                partial=partial_statistics[group]
                html+=''.join('<td>%s</td>'%('%s（%d 帧）'%(fmt(partial[side],field),partial[3+side])
                    if isfinite(partial[side]) else '未记录') for side in (0,1))
            html+='</tr>'
        html+='</tbody></table></div><div class="core-issue-pager"><button type="button" class="pager-btn" data-resource-page="previous">上一页</button><span data-resource-page-status></span><button type="button" class="pager-btn" data-resource-page="next">下一页</button></div></div>'
        changes=[];seen=set()
        for (field,name),group in rows:
            target,baseline,difference,tc,bc=statistics[group]
            if not isfinite(difference) or difference==0 or field in seen:continue
            label,unit=definitions[field]
            seen.add(field)
            changes.append('%s中位数由%s变为%s %s（%s%s %s）'%(
                object_label(field,name),fmt(baseline,field),fmt(target,field),unit,
                '增加' if difference>0 else '减少',fmt(abs(difference),field),unit))
            if len(changes)==3:break
        if summary_out is not None:summary_out.extend(changes)
        if changes:html+='<p class="resource-difference-summary">与基线相比，'+escape('；'.join(changes))+'。</p>'
        html+='</section>'
    return html+'</section>'
