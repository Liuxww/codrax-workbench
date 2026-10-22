"""Shared input or saved-result helpers; native units own analysis decisions."""

from collections import defaultdict

from html import escape
from .operation_trace_details import operation_statistics, pattern_details, plotted_frame_statistics


def _display_ordinal(value):
    """Unify canonical numeric step spellings only in display grouping."""
    if isinstance(value,str) and len(value)<=16 and value.isascii() and value.isdecimal():
        number=int(value)
        if str(number)==value:return number
    return value


def _coverage(rows,sources):
    """Separate saved observed counts from unavailable operation records."""
    known=[];limits=[]
    for row in rows:
        source=sources.get(row.get('source_id'))
        status=row.get('status')
        if not source or (source.get('side') or source.get('role'))!=row.get('side'):
            reason='操作来源尚未关联'
        elif source.get('status') not in (None,'observed','discovered','partial'):
            reason='Trace 来源解析失败或不可用'
        elif status in ('observed','truncated') and all(
                type(row.get(field)) is int and row[field]>=0 for field in ('matched','omitted')):
            known.append(row)
            continue
        else:
            reason={'source_unresolved':'操作来源尚未关联',
                    'clock_or_bounds_unavailable':'操作时间范围暂未确认',
                    'invalid_interval':'操作时间范围无效'}.get(status,'操作覆盖状态暂未确认')
        if reason not in limits:limits.append(reason)
    return known,limits


def _focus(candidates, differences=()):
    """Display saved native cross-frame candidates; never rediscover patterns."""
    titles={
        'same_effective_input_repeated_work':'相同输入在多帧重复执行相同工作',
        'explicit_predecessor_backlog':'前序任务积压跨越后续帧',
        'cross_operation_stale_work':'操作切换后旧任务仍在执行',
    }
    descriptions={
        'same_effective_input_repeated_work':'比较多帧的输入代次、工作对象与消费者，检查是否重复执行可复用的工作。',
        'explicit_predecessor_backlog':'沿已保存的前序关系检查任务积压，区分本帧工作与此前尚未完成的任务。',
        'cross_operation_stale_work':'沿请求代次和操作边界检查旧任务，核对其是否仍有有效消费者或必要副作用。',
    }
    labels={'supported_pattern':'已有证据支持该模式','needs_evidence':'模式候选，仍需补证据','refuted':'已有反证，不作成立结论'}
    text=lambda value:escape(str(value),quote=True)
    html='<section class="operation-focus"><h3>重点发现</h3>'
    if differences:html+='<ul class="operation-version-summary">'+''.join('<li>'+text(line)+'</li>' for line in differences)+'</ul>'
    if not candidates:
        return html+'<p>暂无跨帧规律结论。</p></section>'
    for candidate in candidates:
        pattern=candidate.get('pattern_id');title=titles.get(pattern,'已保存跨帧模式')
        status=labels.get(candidate.get('status'),'检查状态未记录')
        html+='<div class="operation-finding" data-problem-title="%s"><h4>%s <small>%s</small></h4><p>%s</p>'%(text(title),text(title),text(status),text(descriptions.get(pattern,'仅展示已保存的模式证据。')))
        html+='<details><summary>查看模式证据</summary>'
        for evidence in candidate.get('semantic_evidence',[]):
            fields=[(label,evidence.get(field)) for field,label in (
                ('work_kind','工作'),('target','目标对象'),('input_generation','输入代次'),
                ('task','任务'),('request_generation','请求代次'),('predecessor_task','前序任务'),('queue','队列'),('consumer','消费者'),('consumer_present','存在消费者'),('required_work','必要工作'),('current_request_generation','当前请求代次')) if evidence.get(field) not in (None,'')]
            if fields:html+='<p>'+text('；'.join('%s：%s'%item for item in fields))+'</p>'
        html+=pattern_details(candidate)
        if candidate.get('missing'):
            html+='<p>待补证据：%s</p>'%text('；'.join(str(v) for v in candidate['missing']))
        if candidate.get('counterevidence'):
            html+='<p>已保存反证：%s</p>'%text('；'.join(str(v) for v in candidate['counterevidence']))
        html+='</details></div>'
    return html+'</section>'


def _operation_candidates(summary, findings):
    """Index saved native references once; never infer across source identities."""
    output=defaultdict(list)
    if not isinstance(summary,dict) or summary.get('schema')!='cross-frame-opportunities/1':return output
    for unit in summary.get('unit_summaries',[summary]):
        if not isinstance(unit,dict) or unit.get('schema')!='cross-frame-opportunities/1':continue
        for candidate in unit.get('candidates',[]):
            keys=set()
            for ref in candidate.get('scope_refs',[]):
                finding=findings.get(ref.get('observation_id'))
                if (finding is None or ref.get('side')!='target' or finding.get('side')!='target'
                        or not ref.get('source_id') or finding.get('source_id')!=ref['source_id']):continue
                key=_finding_operation(finding)
                if all(value not in (None,'') for value in key):keys.add(key)
            for key in keys:output[key].append(candidate)
    return output


def _finding_operation(finding):
    scope=finding.get('scope') or {}
    def take(*names):return next((scope[name] for name in names if scope.get(name) not in (None,'')),None)
    return (take('application_name','application','app_name'),take('test_case_name','test_case','test_scene_name'),
            _display_ordinal(take('operation_index','operation_ordinal')),take('operation_name','operation','atom_scene_operation'))


def _operation_count(row, side):
    if not row or type(row.get(side+'_execution_count')) is not int or row[side+'_execution_count']<=0:return None
    value=row.get(side+'_anomaly_frames')
    return value if type(value) is int and value>=0 else None


def _distribution_summary(ordered, has_baseline):
    """Describe saved counts in words; no new metric, attribution or detector."""
    known=[item for item in ordered if _operation_count(item[2],'target') is not None]
    if not known:return '当前用例尚未保存可明确归属的操作丢帧统计，不能用时序图展示帧数代替。'
    label=lambda item:'第%s步“%s”'%(item[0],item[1])
    parts=[]
    if has_baseline:
        increased=[];decreased=[];unchanged=[];unresolved=[];unequal_executions=False
        for item in ordered:
            row=item[2];target=_operation_count(row,'target');baseline=_operation_count(row,'baseline')
            if (target is None or baseline is None or row.get('target_unmeasured_frames')!=0
                    or row.get('baseline_unmeasured_frames')!=0):
                unresolved.append(label(item));continue
            unequal_executions|=row['target_execution_count']!=row['baseline_execution_count']
            if target>baseline:increased.append('%s由%s帧增至%s帧'%(label(item),baseline,target))
            elif target<baseline:decreased.append('%s由%s帧降至%s帧'%(label(item),baseline,target))
            else:unchanged.append('%s（%s帧）'%(label(item),target))
        changes=[]
        if increased:changes.append('丢帧增加的操作为'+ '、'.join(increased))
        if decreased:changes.append('丢帧减少的操作为'+ '、'.join(decreased))
        if unchanged:changes.append('数量持平的操作为'+ '、'.join(unchanged))
        if changes:parts.append('与基线相比，'+'；'.join(changes)+'。')
        else:parts.append('当前没有双侧测量完整的操作，暂不能判断丢帧数量增减。')
        if unresolved:parts.append('、'.join(unresolved)+'存在未测量或状态待确认的帧，暂不判断完整数量的增减。')
        if unequal_executions:parts.append('两侧执行次数不同，以上仅为丢帧数量对照，不能直接认定性能劣化或改善。')
    maximum=_operation_count(known[0][2],'target')
    leaders=[item for item in known if _operation_count(item[2],'target')==maximum]
    if maximum==0:parts.append('当前已测量的操作尚未记录到目标丢帧。')
    elif len(leaders)==len(known) and len(known)>1:
        parts.append('已测量操作的目标丢帧量相同（各%s帧），未呈现单一集中操作。'%maximum)
    else:
        parts.append('当前问题排查应重点关注'+ '、'.join(label(item) for item in leaders)+'，其目标丢帧量最高（%s帧）；结合下方跨帧规律和时序证据进一步定位。'%maximum)
    if len(known)!=len(ordered):parts.append('部分操作未测量，问题集中范围尚不完整。')
    if any(item[2].get('target_unmeasured_frames',0) for item in known):
        parts.append('仍有目标帧状态待确认，当前分布不能视为完整丢帧总量。')
    return ''.join(parts)


def _case_distributions(comparisons, operation_groups, source_operations, has_baseline):
    """Format existing native operation totals; never count sampled timeline rows."""
    text=lambda value:escape(str(value),quote=True)
    source_operations={(sid,case,_display_ordinal(index),name):app for (sid,case,index,name),app in source_operations.items()}
    registered={(app,case,_display_ordinal(index),name) for app,case,index,name in operation_groups}
    saved={}
    for comparison in comparisons:
        identity=comparison.get('business_identity') or {}
        case=identity.get('test_case_name');index=identity.get('operation_index');name=identity.get('operation_name')
        if any(v in (None,'') for v in (case,index,name)):continue
        apps=set();unresolved=False
        for execution in comparison.get('executions',[]):
            sid=execution.get('source_id')
            if not sid and execution.get('frame_count')==0:continue
            app=source_operations.get((sid,case,_display_ordinal(index),name))
            if not app:unresolved=True;break
            apps.add(app)
        if unresolved or len(apps)!=1:continue
        key=(next(iter(apps)),case,_display_ordinal(index),name)
        if key in registered:
            # Conflicting/duplicate aggregate ownership is not resolved by addition.
            saved[key]=None if key in saved else comparison
    cases=defaultdict(list)
    for app,case,index,name in operation_groups:
        cases[(app,case)].append((index,name,saved.get((app,case,_display_ordinal(index),name))))
    count=_operation_count
    def number(value):return text(value) if value is not None else '未测量'
    output=''
    for (app,case),rows in sorted(cases.items()):
        ordered=sorted(rows,key=lambda row:(count(row[2],'target') is None,-(count(row[2],'target') or 0)))
        output+='<section hidden data-operation-case-distribution data-distribution-app="%s" data-distribution-case="%s"><h3>%s · 目标丢帧操作分布</h3>'%(text(app),text(case),text(case))
        output+='<p>仅统计目标出现丢帧的操作及对应执行，基线使用相同范围；目标丢帧为0的操作不在本表。</p>'
        output+='<div class="table-wrap"><table class="data-table"><thead><tr><th>操作序号</th><th>操作</th><th>目标丢帧</th>'
        if has_baseline:output+='<th>基线丢帧</th>'
        output+='<th>待确认帧（目标%s）</th></tr></thead><tbody>'%(' / 基线' if has_baseline else '')
        for index,name,row in ordered:
            output+='<tr><td>%s</td><td>%s</td><td>%s</td>'%(text(index),text(name),number(count(row,'target')))
            if has_baseline:output+='<td>%s</td>'%number(count(row,'baseline'))
            unknown=[number(row.get(side+'_unmeasured_frames') if count(row,side) is not None else None) for side in (('target','baseline') if has_baseline else ('target',))]
            output+='<td>%s</td></tr>'%' / '.join(unknown)
        output+='</tbody></table></div>'
        for index,name,row in ordered:
            if row:output+='<h4>第%s步 · %s</h4>'%(text(index),text(name))+operation_statistics(row,has_baseline)
        summary=_distribution_summary(ordered,has_baseline)
        output+='<p class="operation-distribution-summary">%s</p></section>'%text(summary)
    return output



def _resource_groups(result, findings):
    """Bind existing native resource measurements and comparisons to operations."""
    measurements={(row.get('side'),row.get('source_id'),row.get('observation_id')):row
                  for row in result.get('native_scope_measurements',[])}
    groups=defaultdict(list)
    for item in result.get('operation_comparisons',[]):
        comparison=item.get('comparison') or {}
        identity=item.get('target_observation_id') or comparison.get('target_observation_id')
        finding=findings.get(identity)
        if not finding or finding.get('side')!='target':continue
        key=_finding_operation(finding)
        if any(value in (None,'') for value in key):continue
        target=measurements.get(('target',finding.get('source_id'),identity))
        if not target:continue
        baselines=[];valid=True
        for reference in comparison.get('baseline_observation_ids',[]):
            baseline=findings.get(reference)
            if not baseline or baseline.get('side')!='baseline' or _finding_operation(baseline)!=key:
                valid=False;break
            value=measurements.get(('baseline',baseline.get('source_id'),reference))
            if not value:valid=False;break
            baselines.append(value)
        # A bad comparison cannot authorize use of another operation's resources.
        groups[key].append(dict(identity=identity,execution=(finding.get('scope') or {}).get('test_case_execution_id'),
            target=target,baselines=baselines if valid else [],comparison=comparison if valid else {}))
    return groups


def _resource_tables(samples):
    from .operation_resource_summary import summary_table
    return summary_table(samples)


def previews(result, *, frame_items=(), work_measurements=None):
    """Reuse existing SVG overview; each capture keeps its own time origin."""
    from ..operation_timeline import STYLE,build_trial,_overview,_detail
    payload=result.get('operation_frame_observations')
    if not payload:return None
    sources={row['source_id']:row for row in result.get('sources',[])}
    source_sides={row.get('side') or row.get('role') for row in sources.values()}
    applications={(row.get('source_id'),row.get('thread_id')):(row.get('scope') or {}).get('application')
                  for row in result.get('findings',[]) if (row.get('scope') or {}).get('application')}
    groups=defaultdict(list)
    cover_groups=defaultdict(list)
    source_apps=defaultdict(set)
    for (sid,_),app in applications.items():source_apps[sid].add(app)
    from .saved_report_inputs import source_applications
    for sid,app in source_applications(result).items():source_apps[sid].add(app)
    def group_key(row):
        scope=row.get('scope')
        if not isinstance(scope,dict) or any(scope.get(field) in (None,'') for field in
                ('test_case_name','test_case_execution_id','operation_name')):return None
        apps=source_apps.get(row.get('source_id'),set())
        return (scope.get('application_name') or scope.get('application') or
            applications.get((row.get('source_id'),row.get('thread_id'))) or (next(iter(apps)) if len(apps)==1 else '应用未确认'),
            scope['test_case_name'],_display_ordinal(scope.get('operation_index')),scope['operation_name'])
    source_operations={}
    # Full saved inventory owns aggregate membership, including sources whose
    # lightweight frames were omitted from older timeline payloads.
    for row in (result.get('operation_frame_inventory') or {}).get('operations',[]):
        key=group_key(row)
        if key is None:continue
        location=(row['source_id'],key[1],_display_ordinal(key[2]),key[3])
        source_operations[location]=None if location in source_operations and source_operations[location]!=key[0] else key[0]
    for row in payload['rows']:
        key=group_key(row)
        if key is None:continue # Keep unscoped observations in data, not an invented operation.
        groups[key].append(row)
        location=(row['source_id'],key[1],_display_ordinal(key[2]),key[3])
        source_operations[location]=None if location in source_operations and source_operations[location]!=key[0] else key[0]
    for row in payload.get('coverage',[]):
        if not (row.get('scope') or {}).get('operation_name'):continue
        key=group_key(row)
        if key is None:continue
        groups.setdefault(key,[]);cover_groups[key].append(row)
        location=(row['source_id'],key[1],_display_ordinal(key[2]),key[3])
        source_operations[location]=None if location in source_operations and source_operations[location]!=key[0] else key[0]
    # Display only operations with saved target-side faults. Coverage counts
    # remain authoritative when bounded frame details omit those observations.
    problem_executions=defaultdict(set)
    for key,members in groups.items():
        for row in members:
            if row.get('side')=='target' and row.get('is_jank') is True:
                problem_executions[key].add(str(row['scope']['test_case_execution_id']))
        for row in cover_groups[key]:
            source=sources.get(row.get('source_id')) or {}
            count=row.get('anomaly_frames')
            if (row.get('side')=='target' and (source.get('side') or source.get('role'))=='target'
                    and row.get('status') in ('observed','truncated')
                    and type(count) is int and count>0):
                problem_executions[key].add(str(row['scope']['test_case_execution_id']))
    groups={key:members for key,members in groups.items() if problem_executions[key]}
    distribution_groups=dict(groups)
    if not groups:return None
    selected_findings=[]
    for row in result.get('findings',[]):
        key=group_key(row)
        if str((row.get('scope') or {}).get('test_case_execution_id')) not in problem_executions.get(key,()):continue
        # Use the same saved source/application binding as the timeline. Native
        # operation scopes need not repeat an application already bound to source.
        selected_findings.append(dict(row,scope=dict(row['scope'],application_name=key[0])))
    selected_rows=[row for row in payload['rows'] if
        str((row.get('scope') or {}).get('test_case_execution_id')) in problem_executions.get(group_key(row),())]
    operation_result=dict(result,findings=selected_findings,
        operation_frame_observations=dict(payload,rows=selected_rows))
    findings={row['observation_id']:row for row in selected_findings if row.get('observation_id')}
    operation_candidates=_operation_candidates(result.get('cross_frame_opportunities'),findings)
    operation_resources=_resource_groups(operation_result,findings)
    from .application_trace_projection import special_jank,special_frame_table
    operation_special_frames=special_jank(operation_result,by_operation=True)
    from .application_function_projection import project as function_projection
    from .operation_saved_evidence import project as evidence_projection,markup as evidence_markup
    if work_measurements is None:
        from .paired_frame_report import project_comparison_measurements
        work_measurements=project_comparison_measurements(operation_result)
    operation_functions=function_projection(dict(comparison_work_measurements=work_measurements or {}),
        operation_result,by_operation=True,operation_executions=problem_executions)
    operation_evidence=evidence_projection(operation_result)
    text=lambda value:escape(str(value),quote=True)
    apps=sorted({key[0] for key in groups})
    body='<div class="scope-comparison"><div class="scope-filters"><label>应用 <select id="application-filter">'
    body+=''.join('<option value="%s">%s</option>'%(text(app),text(app)) for app in apps)
    body+='</select></label><label>用例 <select id="case-filter"></select></label><span id="filter-status"></span></div>'
    body+='<div class="frame-timeline scope-comparison">'
    body+='<section class="overview"><h2>操作帧耗时对比</h2><p>目标丢帧操作；目标与基线按操作起点对齐。</p>'
    body+='<details class="operation-sources"><summary>图例与样本范围</summary><p>红色：丢帧；蓝灰：正常帧；黄色：待确认。</p>'
    body+='<p>未关联帧 %d；省略帧 %d。</p></details>'%(payload['unscoped'],payload['omitted'])
    body+=_case_distributions(result.get('_report_operation_comparisons',result.get('operation_execution_comparisons',[])),distribution_groups,source_operations,result.get('analysis_mode')!='single_dataset')
    body+='</section>'
    for (app,case,ordinal,operation),members in sorted(groups.items(),key=lambda pair:str(pair[0])):
        body+='<article data-app="%s" data-case="%s" data-toc-tail="%s"><h2>%s / %s / 第%s步 %s</h2>'%tuple(text(x) for x in (app,case,operation,app,case,ordinal,operation))
        executions=defaultdict(lambda: {'target':[], 'baseline':[]})
        for row in members:executions[str(row['scope']['test_case_execution_id'])][row['side']].append(row)
        for row in cover_groups[(app,case,ordinal,operation)]:
            executions.setdefault(str(row['scope']['test_case_execution_id']),{'target':[],'baseline':[]})
        for execution,sides in sorted(executions.items()):
            if execution not in problem_executions[(app,case,ordinal,operation)]:continue
            from .frame_comparison_scope import operation_origins
            mapped={};event_rows={};event_omitted=0
            from .operation_event_report import for_execution
            for side,frames in sides.items():
                origins=operation_origins(frames,sources)
                event_rows[side],omitted=for_execution(payload.get('events',[]),frames,origins,
                    app=app,case=case,ordinal=ordinal,operation=operation,execution=execution,side=side)
                event_omitted+=omitted
                mapped[side]=[dict(frame_id=frame['source_id']+':'+str(index),
                    frame_start_time_us=frame['start_ns']/1000-origins[frame['source_id']],
                    frame_duration_ms=(frame['end_ns']-frame['start_ns'])/1e6,
                    _operation_start=0,_operation_end=frame['scope']['operation_end_us']-origins[frame['source_id']],
                    _jank=frame['is_jank'],function_name=frame['name'],trace_id=frame['source_id'])
                    for index,frame in enumerate(frames)]
            model=build_trial(mapped['target'],mapped['baseline'])
            # Markers use each side's real operation-relative time. They do not
            # alter saved frame correspondence or select different zoom windows.
            from ..operation_timeline import _prepare,event_legend
            for side in sides:model[side]['events']=_prepare(mapped[side],event_rows[side])['events']
            for window in model['windows']:
                for side in sides:window[side+'_events']=model[side]['events']
            body+='<section class="timeline-trial operation-execution" data-operation-capture="%s"><h3>执行 %s</h3>'%(text(execution),text(execution))
            covered=[row for row in cover_groups[(app,case,ordinal,operation)] if str(row['scope']['test_case_execution_id'])==execution]
            labels=[]
            for side,label in (('target','目标'),('baseline','基线')):
                values=[row for row in covered if row['side']==side]
                known,limits=_coverage(values,sources)
                if mapped[side]: message='展示 %d 帧'%len(mapped[side])
                elif values:
                    message=('已匹配但暂无可展示帧' if any(row['matched']>0 for row in known) else
                        '暂无已关联的可展示帧' if known and not limits else
                        '操作范围或来源暂不可用')
                else: message='缺少该操作记录' if side in source_sides else '未提供此侧数据'
                labels.append(label+' '+message)
            body+='<div class="operation-population">%s</div>'%escape('；'.join(labels))
            for side,label in (('target','目标'),('baseline','基线')):
                values=[row for row in covered if row['side']==side]
                if values:
                    known,limits=_coverage(values,sources)
                    if known:
                        matched=sum(row['matched'] for row in known);omitted=sum(row['omitted'] for row in known)
                        prefix='已保存匹配' if limits or any(row['status']=='truncated' for row in known) else '已匹配'
                        message='%s %d 帧，展示 %d 帧，省略 %d 帧。'%(prefix,matched,len(sides[side]),omitted)
                    else:message='展示 %d 帧。'%len(sides[side])
                    if limits:
                        message+=('部分操作记录的关联尚未完成；' if known else '')+'；'.join(limits)+(
                            '，匹配总数尚未确认。' if known else '，匹配帧数尚未确认。')
                    if not sides[side]:message+='未保留可展示帧，不能判断正常。'
                    body+='<p class="operation-coverage">%s：%s</p>'%(label,escape(message))
            body+=plotted_frame_statistics(sides)
            body+=event_legend(model)+_overview(model,execution)
            if not any(event_rows.values()):body+='<p class="timeline-empty">暂无生命周期或输入事件标记。</p>'
            if event_omitted:body+='<p class="timeline-empty">事件标记超过保存上限，省略 %d 个。</p>'%event_omitted
            body+='<details class="operation-sources"><summary>查看来源片段</summary>'
            for side,frames in sides.items():
                names=list(dict.fromkeys(sources.get(f['source_id'],{}).get('capture_name') or f['source_id'] for f in frames))
                body+='<p>%s：%s</p>'%('目标' if side=='target' else '基线',text('、'.join(names)))
            body+='</details>'
            if model['windows']:
                body+='<details class="timeline-optional-detail"><summary>放大异常区间</summary><select data-timeline-window aria-label="选择异常区间">'
                body+=''.join('<option value="%d">区间 %d</option>'%(index,index+1) for index in range(len(model['windows'])))+'</select>'
                body+=''.join(_detail(window,index) for index,window in enumerate(model['windows']))+'</details>'
            body+='</section>'
        from .operation_resource_summary import summary_table
        differences=[]
        for comparison in result.get('_report_operation_comparisons',result.get('operation_execution_comparisons',[])):
            identity=comparison.get('business_identity') or {}
            if (identity.get('application_name'),identity.get('test_case_name'),_display_ordinal(identity.get('operation_index')),identity.get('operation_name'))!=(app,case,ordinal,operation):continue
            target=_operation_count(comparison,'target');baseline=_operation_count(comparison,'baseline')
            if target is not None and baseline is not None:
                direction='增加' if target>baseline else '减少' if target<baseline else '持平'
                differences.append('丢帧由基线 %s 帧变为目标 %s 帧（%s%s）'%(baseline,target,direction,
                    ' %s 帧'%abs(target-baseline) if target!=baseline else ''))
                if comparison.get('target_unmeasured_frames') or comparison.get('baseline_unmeasured_frames'):
                    differences.append('以上为已确认丢帧数量，另有帧状态待确认。')
                if comparison.get('target_execution_count')!=comparison.get('baseline_execution_count'):
                    differences.append('两侧执行次数不同，当前仅对照丢帧数量。')
            break
        resource_html=summary_table(operation_resources.get((app,case,ordinal,operation),()),summary_out=differences)
        evidence_html=evidence_markup(operation_functions.get((app,case,ordinal,operation),{}),operation_evidence.get((app,case,ordinal,operation),{}),summary_out=differences)
        special_differences=[]
        special_html=special_frame_table(operation_special_frames.get((app,case,ordinal,operation),()),summary_out=special_differences)
        differences.extend(special_differences[:2])
        body+=_focus(operation_candidates.get((app,case,ordinal,operation),()),differences)
        for finding in payload.get('behavior_findings',[]):
            s=finding['scope']
            if s.get('test_case_name')==case and _display_ordinal(s.get('operation_index'))==ordinal and s.get('operation_name')==operation and (s.get('application_name') or s.get('application') or '应用未确认')==app and str(s.get('test_case_execution_id')) in problem_executions[(app,case,ordinal,operation)]:
                execution=s.get('test_case_execution_id')
                body+='<section class="operation-finding"><h4>%s</h4><p>执行 %s：目标 %d 帧 / 基线 %d 帧；其中接近或超过 33.3 ms 的帧：目标 %d / 基线 %d。该行为在这些帧内占用至少 1 ms 且占帧耗时至少 10%%；这是新增绘制负担的线索，不等同于已确认触发原因。</p></section>'%(
                    text(finding['title']),text(execution),finding['target_frame_count'],finding['baseline_frame_count'],finding['target_risk_count'],finding['baseline_risk_count'])
        body+=special_html
        body+=evidence_html
        body+=resource_html
        body+='</article>'
    focus_style='.operation-focus{padding:14px;background:#f8fafc;border:1px solid #dbe3ec;border-radius:8px}.operation-finding{padding:8px 0;border-top:1px solid #e2e8f0}.operation-finding small{font-weight:400;color:#64748b;margin-left:12px}'
    from ..reporting import scope_comparison_style
    return dict(styles=STYLE+focus_style+scope_comparison_style(),pages={'operation':body+'</div></div>'})
