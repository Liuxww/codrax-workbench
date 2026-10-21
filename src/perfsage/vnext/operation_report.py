"""Shared input or saved-result helpers; native units own analysis decisions."""

from collections import defaultdict

from html import escape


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


def _focus(frames,findings):
    """Summarize displayed frame conclusions using local observation identities."""
    buckets={}
    for frame in frames:
        identity=frame['frame_key'];finding=findings.get(identity,{})
        supported={row.get('mechanism') for row in finding.get('hypotheses',[])
                   if row.get('status')=='supported' and row.get('source') not in ('llm','codrax')}
        for conclusion in frame.get('target',{}).get('analysis_results',[]):
            title=conclusion.get('root_cause') or '原因未明确'
            confirmed=conclusion.get('root_cause_id') in supported or conclusion.get('original_root_cause_id') in supported
            key=(conclusion.get('root_cause_id'),conclusion.get('root_cause_scope','unresolved'),title,confirmed)
            bucket=buckets.setdefault(key,dict(ids=set(),executions={},legacy_executions=set(),evidence=[]))
            bucket['ids'].add(identity)
            execution=(finding.get('scope') or {}).get('test_case_execution_id')
            physical=finding.get('physical_execution_identity')
            if physical:bucket['executions'][physical]=str(execution) if execution is not None else '未提供'
            elif execution is not None:bucket['legacy_executions'].add(str(execution))
            evidence=conclusion.get('evidence')
            if evidence and evidence not in bucket['evidence']:bucket['evidence'].append(evidence)
    html='<section class="operation-focus"><h3>重点发现</h3>'
    if not buckets:return html+'<p>当前没有已输出的目标帧结论；不能据此判断该操作正常。</p></section>'
    for (_,_,title,confirmed),bucket in buckets.items():
        label='已取证问题' if confirmed else '待确认结论 / 候选'
        execution_text=('%d 次执行'%len(bucket['executions']) if bucket['executions'] else '执行次数未确认')
        if bucket['legacy_executions']:execution_text+='（部分记录仅保存执行编号）'
        html+='<div class="operation-finding" data-problem-title="%s"><h4>%s <small>%s</small></h4><p>%d 个目标帧观测 · %s</p>'%(escape(title,quote=True),escape(title),label,len(bucket['ids']),execution_text)
        labels=set(bucket['executions'].values())|bucket['legacy_executions']
        html+='<details><summary>查看证据摘要与执行记录</summary><p>执行 ID：%s</p>'%escape('、'.join(sorted(labels)) or '未提供')
        html+=''.join('<p>%s</p>'%escape(str(evidence)) for evidence in bucket['evidence'][:3])
        html+='</details></div>'
    return html+'</section>'


def previews(result, *, frame_items=()):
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
    def group_key(row):
        scope=row.get('scope')
        if not isinstance(scope,dict) or any(scope.get(field) in (None,'') for field in
                ('test_case_name','test_case_execution_id','operation_name')):return None
        apps=source_apps.get(row['source_id'],set())
        return (scope.get('application_name') or scope.get('application') or
            applications.get((row['source_id'],row.get('thread_id'))) or (next(iter(apps)) if len(apps)==1 else '应用未确认'),
            scope['test_case_name'],_display_ordinal(scope.get('operation_index')),scope['operation_name'])
    findings={row['observation_id']:row for row in result.get('findings',[]) if row.get('observation_id')}
    frame_groups=defaultdict(dict)
    for frame in frame_items.iter_summaries() if hasattr(frame_items,'iter_summaries') else frame_items:
        key=(frame.get('app_name') or '应用未确认',frame.get('test_scene_name'),_display_ordinal(frame.get('operation_ordinal')),frame.get('atom_scene_operation'))
        frame_groups[key][frame['frame_key']]={'frame_key':frame['frame_key'],
            'target':{'analysis_results':frame.get('target',{}).get('analysis_results',[])}}
    for row in payload['rows']:
        key=group_key(row)
        if key is None:continue # Keep unscoped observations in data, not an invented operation.
        groups[key].append(row)
    for row in payload.get('coverage',[]):
        if not (row.get('scope') or {}).get('operation_name'):continue
        key=group_key(row)
        if key is None:continue
        groups.setdefault(key,[]);cover_groups[key].append(row)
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
    if not groups:return None
    text=lambda value:escape(str(value),quote=True)
    apps=sorted({key[0] for key in groups})
    body='<div class="scope-comparison"><div class="scope-filters"><label>应用 <select id="application-filter">'
    body+=''.join('<option value="%s">%s</option>'%(text(app),text(app)) for app in apps)
    body+='</select></label><label>用例 <select id="case-filter"></select></label><span id="filter-status"></span></div>'
    body+='<div class="frame-timeline scope-comparison">'
    body+='<section class="overview"><h2>操作帧耗时对比</h2><p>仅展示存在目标丢帧的操作及执行记录。同应用、用例、执行 ID 和操作的帧汇总展示。目标与基线分别按操作起点对齐，Trace 来源按需查看。</p>'
    body+='<details class="operation-sources"><summary>数据覆盖与标记说明</summary><p>图中时间对齐不代表已确认逐帧对应。红色为已关联故障，蓝灰为帧耗时规则下非故障帧，黄色为未确认；非帧耗时模式下未关联故障的帧不能判为正常。</p>'
    body+='<p>未关联帧 %d；超过展示上限省略 %d。按来源和操作分配展示名额；展示帧数不是完整影响统计。无数据不能解释为正常。</p></details></section>'%(payload['unscoped'],payload['omitted'])
    for (app,case,ordinal,operation),members in sorted(groups.items(),key=lambda pair:str(pair[0])):
        body+='<article data-app="%s" data-case="%s" data-toc-tail="%s"><h2>%s / %s / 第%s步 %s</h2>'%tuple(text(x) for x in (app,case,operation,app,case,ordinal,operation))
        body+=_focus(frame_groups.get((app,case,ordinal,operation),{}).values(),findings)
        for finding in payload.get('behavior_findings',[]):
            s=finding['scope']
            if s.get('test_case_name')==case and _display_ordinal(s.get('operation_index'))==ordinal and s.get('operation_name')==operation and (s.get('application_name') or s.get('application') or '应用未确认')==app and str(s.get('test_case_execution_id')) in problem_executions[(app,case,ordinal,operation)]:
                execution=s.get('test_case_execution_id')
                body+='<section class="operation-finding"><h4>%s</h4><p>执行 %s：目标 %d 帧 / 基线 %d 帧；其中接近或超过 33.3 ms 的帧：目标 %d / 基线 %d。该行为在这些帧内占用至少 1 ms 且占帧耗时至少 10%%；这是新增绘制负担的线索，不等同于已确认触发原因。</p></section>'%(
                    text(finding['title']),text(execution),finding['target_frame_count'],finding['baseline_frame_count'],finding['target_risk_count'],finding['baseline_risk_count'])
        executions=defaultdict(lambda: {'target':[], 'baseline':[]})
        for row in members:executions[str(row['scope']['test_case_execution_id'])][row['side']].append(row)
        for row in cover_groups[(app,case,ordinal,operation)]:
            executions.setdefault(str(row['scope']['test_case_execution_id']),{'target':[],'baseline':[]})
        for execution,sides in sorted(executions.items()):
            if execution not in problem_executions[(app,case,ordinal,operation)]:continue
            from .frame_comparison_scope import operation_origins
            mapped={}
            for side,frames in sides.items():
                origins=operation_origins(frames,sources)
                mapped[side]=[dict(frame_id=frame['source_id']+':'+str(index),
                    frame_start_time_us=frame['start_ns']/1000-origins[frame['source_id']],
                    frame_duration_ms=(frame['end_ns']-frame['start_ns'])/1e6,
                    _operation_start=0,_operation_end=frame['scope']['operation_end_us']-origins[frame['source_id']],
                    _jank=frame['is_jank'],function_name=frame['name'],trace_id=frame['source_id'])
                    for index,frame in enumerate(frames)]
            model=build_trial(mapped['target'],mapped['baseline'])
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
            body+=_overview(model,execution)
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
        body+='</article>'
    focus_style='.operation-focus{padding:14px;background:#f8fafc;border:1px solid #dbe3ec;border-radius:8px}.operation-finding{padding:8px 0;border-top:1px solid #e2e8f0}.operation-finding small{font-weight:400;color:#64748b;margin-left:12px}'
    from ..reporting import scope_comparison_style
    return dict(styles=STYLE+focus_style+scope_comparison_style(),pages={'operation':body+'</div></div>'})
