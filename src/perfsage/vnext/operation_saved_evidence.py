"""Operation presentation from saved function, state, IO and lock evidence."""
from collections import defaultdict
from html import escape
from math import isfinite
from ..analysis.resource_sample_statistics import medians


def project(result):
    from .operation_report import _finding_operation
    from ..analysis.model_candidates import is_llm_candidate
    measurements={(r.get('side'),r.get('source_id'),r.get('observation_id')):r for r in result.get('native_scope_measurements',[])}
    groups={};samples={}
    def add(scope,section,label,side,source,obs,value,object_identity=None):
        key=(scope,section,(object_identity,label) if object_identity else label);groups.setdefault(key,len(groups))
        if type(value) not in (int,float) or not isfinite(value) or value<0:return
        identity=(key,side,source,obs)
        samples[identity]=None if identity in samples and samples[identity]!=value else value
    for finding in result.get('findings',[]):
        side=finding.get('side');source=finding.get('source_id');obs=finding.get('observation_id')
        if side not in ('target','baseline') or not source or not obs:continue
        scope=_finding_operation(finding)
        if any(value in (None,'') for value in scope):continue
        saved=measurements.get((side,source,obs),{}).get('measurement') or finding.get('result') or {}
        if saved.get('unknown_ns')==0:
            for key,label in (('running','帧线程 Running（实际CPU工作）'),('runnable','帧线程 Runnable（等待CPU供给）'),('sleep','帧线程 Sleep'),('io','帧线程 IO等待'),('d','帧线程不可中断等待')):
                value=(saved.get('states_ns') or {}).get(key)
                add(scope,'负载与供给',label,side,source,obs,value)
        for hypothesis in finding.get('hypotheses',[]):
            current=hypothesis
            for _ in range(4):
                if not isinstance(current,dict) or is_llm_candidate(current) or current.get('status')!='supported':break
                io=current.get('io_detail') or {}
                file=io.get('file_path') or io.get('file')
                if file:add(scope,'IO文件',str(file)+' · 已保存IO影响',side,source,obs,io.get('impact_duration_ns'),io.get('report_file_identity'))
                for row in io.get('other_files',[]):
                    file=row.get('file_path') or row.get('file')
                    if file:add(scope,'IO文件',str(file)+' · 已保存IO影响',side,source,obs,row.get('impact_duration_ns'),row.get('report_file_identity'))
                wait=current.get('wait_detail') or {}
                marker=wait.get('marker')
                mechanism=current.get('mechanism','')
                if marker and ('lock' in mechanism or 'monitor' in mechanism):
                    owner=wait.get('owner_thread_name')
                    label=str(marker)+((' · 记录持有线程 '+str(owner)) if owner else '')
                    add(scope,'锁与阻塞',label+' · 已保存等待影响',side,source,obs,current.get('impact_duration_ns'))
                    if wait.get('hold_duration_ns') is not None:add(scope,'锁与阻塞',label+' · 显式持锁时长',side,source,obs,wait['hold_duration_ns'])
                for row in (current.get('priority_detail') or {}).get('competitors',[]):
                    name=row.get('thread_name') or row.get('thread_id')
                    if name is not None:add(scope,'负载与供给',str(name)+' · Runnable区间内竞争Running',side,source,obs,row.get('running_ns'))
                current=(current.get('sleep_detail') or {}).get('root_cause')
    if not groups:return {}
    records=[(groups[key],0 if side=='target' else 1,value) for (key,side,_,_),value in samples.items() if value is not None]
    values=medians(records,len(groups));output=defaultdict(lambda:defaultdict(list))
    for (scope,section,label),index in groups.items():
        target,base,delta,tc,bc=values[index]
        if isinstance(label,tuple):label=label[1]+' [ID:'+label[0][:8]+']'
        output[scope][section].append(dict(name=label,target_ns=target,baseline_ns=base,delta_ns=delta,target_samples=int(tc),baseline_samples=int(bc)))
    return output


def _table(rows):
    def number(value):return '%g'%(value/1e6) if value is not None and isfinite(value) else '未测量'
    html='<div class="resource-table"><div class="table-wrap"><table class="data-table"><thead><tr><th>函数 / 对象 / 指标</th><th>目标中位数（ms）</th><th>基线中位数（ms）</th><th>差值（ms）</th><th>样本数（目标 / 基线）</th></tr></thead><tbody>'
    for row in rows[:20]:
        html+='<tr><td>'+escape(row['name'])+'</td>'+''.join('<td>'+number(row.get(key))+'</td>' for key in ('target_ns','baseline_ns','delta_ns'))+'<td>%d / %d</td></tr>'%(row['target_samples'],row['baseline_samples'])
    return html+'</tbody></table></div><div class="core-issue-pager"><button type="button" class="pager-btn" data-resource-page="previous">上一页</button><span data-resource-page-status></span><button type="button" class="pager-btn" data-resource-page="next">下一页</button></div></div>'


def markup(functions,evidence, *, summary_out=None):
    sections={'Top函数排他Running':[dict(row,name=row.get('thread_role','')+' / '+row['name']) for row in functions.get('rows',[])],**evidence}
    for name in ('IO文件','负载与供给','锁与阻塞'):sections.setdefault(name,[])
    html='<section class="operation-saved-comparisons"><h3>函数与资源证据对比</h3><p>多帧中位数对比，每组展示目标耗时最高的20项。</p>'
    for name,rows in sections.items():
        rows=sorted(rows,key=lambda row:(row.get('target_ns') is None or not isfinite(row.get('target_ns',float('nan'))),-(row.get('target_ns') or 0)))
        changed=next((row for row in rows if type(row.get('delta_ns')) in (int,float) and isfinite(row['delta_ns']) and row['delta_ns']!=0),None)
        if changed and summary_out is not None:
            summary_out.append('%s：%s中位数%s%g ms（目标 %g ms，基线 %g ms）'%(name,changed['name'],
                '增加' if changed['delta_ns']>0 else '减少',abs(changed['delta_ns'])/1e6,
                changed['target_ns']/1e6,changed['baseline_ns']/1e6))
        html+='<details open><summary>'+escape(name)+'</summary>'+(_table(rows) if rows else '<p>暂无对应测量。</p>')+'</details>'
    return html+'<p>Running：实际CPU执行；Runnable：等待CPU。</p></section>'
