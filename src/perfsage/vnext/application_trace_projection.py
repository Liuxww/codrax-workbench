"""Application views of saved frame resources and explicit startup-scene labels."""
from collections import defaultdict
from math import isfinite
from ..analysis.decision_kernel import project_counts

FRAME_LABELS={'cold':'冷启动期间丢帧','warm':'温启动期间丢帧','hot':'热启动期间丢帧',
              'first_frame':'首帧','click_frame':'点击帧','scroll_frame':'滑动帧','background_frame':'后台帧'}


def special_frame_table(rows, *, summary_out=None):
    from html import escape
    html='<section class="operation-special-frames"><h3>特殊帧丢帧分布</h3>'
    if not rows:return html+'<p>暂无特殊帧类型数据。</p></section>'
    html+='<div class="resource-table"><div class="table-wrap"><table class="data-table"><thead><tr><th>帧类型 / 场景</th><th>目标丢帧</th><th>基线丢帧</th><th>差值</th></tr></thead><tbody>'
    for row in rows:
        kind=row.get('frame_type') or row.get('startup_type')
        delta=row.get('delta')
        if (summary_out is not None and type(delta) in (int,float) and isfinite(delta) and delta!=0 and
                all(type(row.get(key)) in (int,float) and isfinite(row[key]) for key in ('target_count','baseline_count'))):
            summary_out.append('%s由基线 %s 帧变为目标 %s 帧（%s %s 帧）'%(
                FRAME_LABELS.get(kind,kind),row.get('baseline_count'),row.get('target_count'),
                '增加' if delta>0 else '减少',abs(delta)))
        html+='<tr><td>'+escape(FRAME_LABELS.get(kind,kind))+'</td>'
        html+=''.join('<td>'+str(row[key] if row.get(key) is not None else '未记录')+'</td>' for key in ('target_count','baseline_count','delta'))
        html+='</tr>'
    return html+'</tbody></table></div><div class="core-issue-pager"><button type="button" class="pager-btn" data-resource-page="previous">上一页</button><span data-resource-page-status></span><button type="button" class="pager-btn" data-resource-page="next">下一页</button></div></div><p>帧类型可重叠。</p></section>'


def special_jank(result, *, by_operation=False):
    groups={};identities={};records=[];sides=defaultdict(set)
    rows=(result.get('operation_frame_observations') or {}).get('rows',[])
    if result.get('operation_page_enabled') is False:
        # Saved qualified observations replace the operation-page transport;
        # report projection does not run a detector or query Trace facts.
        rows=[dict(row,is_jank=True) for row in result.get('findings',[])
              if row.get('metric_kind')=='jank' and type(row.get('count')) in (int,float) and row['count']>0]
    for row in rows:
        scope=row.get('scope') or {}
        kinds=[scope['startup_type']] if scope.get('startup_type') in ('cold','warm','hot') else []
        tags=scope.get('frame_types',[])
        if not isinstance(tags,list):tags=[]
        tags=tags+[scope.get('frame_type')]
        kinds+=list(dict.fromkeys(tag for tag in tags if isinstance(tag,str) and tag in ('first_frame','click_frame','scroll_frame','background_frame')))
        app=scope.get('application_name') or scope.get('application')
        side=row.get('side')
        if not kinds or not app or side not in ('target','baseline'):continue
        location=app
        if by_operation:
            from .operation_report import _display_ordinal
            case=scope.get('test_case_name');ordinal=_display_ordinal(scope.get('operation_index'));name=scope.get('operation_name')
            if any(value in (None,'') for value in (case,ordinal,name)):continue
            location=(app,case,ordinal,name)
        # Only explicit native frame verdicts enter observed jank counts.
        if type(row.get('is_jank')) is not bool:continue
        identity=(row.get('source_id'),row.get('thread_id'),row.get('start_ns'),row.get('end_ns'))
        if any(value is None for value in identity):continue
        ident=identities.setdefault(identity,len(identities));fault=int(row['is_jank'])
        for kind in kinds:
            key=(location,kind);group=groups.setdefault(key,len(groups));sides[key].add(side)
            records.append((group,ident,fault if side=='target' else 0,
                            fault if side=='baseline' else 0,fault if side=='target' else -fault))
    if not records:return {}
    counts=project_counts(records,len(groups),2)
    if counts is None:return {}
    output=defaultdict(list)
    for (app,kind),index in groups.items():
        present=sides[(app,kind)]
        output[app].append(dict(**({'startup_type':kind} if kind in ('cold','warm','hot') else {'frame_type':kind}),
            target_count=int(counts[index*3]) if 'target' in present else None,
            baseline_count=int(counts[index*3+1]) if 'baseline' in present else None,
            delta=int(counts[index*3+2]) if len(present)==2 else None))
    return dict(output)


def resource_previews(applications, *, show_partial=False):
    """Render already bound samples through the shared native statistics table."""
    from .operation_resource_summary import summary_table
    return {app:summary_table(samples,show_partial=show_partial).replace('系统资源对比','应用帧样本资源对比').replace('本操作','本应用')
            for app,samples in applications.items()}


def attach(report,result):
    findings={(row.get('side'),row.get('source_id'),row['observation_id']):row
              for row in result.get('findings',[]) if row.get('observation_id')}
    measurements={(row.get('side'),row.get('source_id'),row.get('observation_id')):row
                  for row in result.get('native_scope_measurements',[])}
    def application(row):
        scope=row.get('scope') or {}
        return scope.get('application_name') or scope.get('application')
    comparisons={row.get('target_observation_id'):row.get('comparison') or {}
                 for row in result.get('operation_comparisons',[])}
    baseline_keys=defaultdict(list)
    for key,row in findings.items():
        if key[0]=='baseline':baseline_keys[(key[2],application(row))].append(key)
    applications=defaultdict(list)
    for identity,finding in findings.items():
        app=application(finding)
        target=measurements.get(identity)
        if identity[0]!='target' or not app or not target:continue
        baselines=[]
        for reference in comparisons.get(identity[2],{}).get('baseline_observation_ids',[]):
            candidates=baseline_keys.get((reference,app),[])
            if len(candidates)!=1 or candidates[0] not in measurements:
                baselines=[];break
            baselines.append(measurements[candidates[0]])
        applications[app].append(dict(target=target,baselines=baselines))
    report['application_resource_previews']=resource_previews(applications,show_partial=True)
    report['application_special_jank']=special_jank(result)
    from .application_function_projection import project as function_projection
    report['application_function_distribution']=function_projection(report,result)
