"""Compact operation frame facts and paired logical-operation timelines."""
from collections import defaultdict
from html import escape

from .jank_detection import frame_markers, excluded_jank_thread
from .local_tools import apply_scopes


def project_frames(raw_by_source, sources, scopes, metrics, mode, limit=20000, *, problem_operations=None):
    """Reuse parsed facts; never query, investigate, or infer cross-Trace pairing."""
    if not scopes:return None
    marked={(row['source_id'],int(loc['thread_id']),int(loc['start']))
            for row in metrics if row.get('metric_kind')=='jank'
            for loc in row.get('locations',[]) if loc.get('thread_id') is not None and loc.get('start') is not None}
    rows=[];omitted=0
    for source in sources:
        raw=raw_by_source.get(source['source_id']) or {}
        from ..frame_behavior_context import enrich_frames
        markers=list(frame_markers(raw))
        prepared=[]
        for tid, frame in markers:
            prepared.append(dict(thread_id=int(tid),kernel_time=frame['start_ns']/1000,
                function_name=frame['name'],function_cost=(frame['end_ns']-frame['start_ns'])/1e6,
                source_id=source['source_id'],start_ns=frame['start_ns'],end_ns=frame['end_ns'],
                _vnext_start_ns=frame['start_ns'],_vnext_end_ns=frame['end_ns'],_vnext_row_id=frame.get('id')))
        if problem_operations is not None:
            from .target_admission import operation_key
            apply_scopes(prepared,sources,scopes)
            prepared=[r for r in prepared if operation_key(r.get('scope') or {}) in problem_operations]
        enrich_frames(prepared,raw.get('functions') or {})
        behaviors={(r['thread_id'],r['_vnext_start_ns']):r['_behavior_profile'] for r in prepared}
        for tid,frame in markers:
            if excluded_jank_thread((raw.get('thread_names') or {}).get(str(tid))):continue
            start,end=int(frame['start_ns']),int(frame['end_ns'])
            if end<=start:continue
            if problem_operations is not None and (int(tid),start) not in behaviors:continue
            if len(rows)>=limit:omitted+=1;continue
            marked_jank=(source['source_id'],int(tid),start) in marked
            rows.append(dict(source_id=source['source_id'],side=source['side'],thread_id=int(tid),start_ns=start,end_ns=end,
                name=frame['name'],behavior_profile=behaviors.get((int(tid),start),{}),
                is_jank=True if marked_jank else False if mode=='frame_duration' else None))
    apply_scopes(rows,sources,scopes,include_bounds=True)
    scoped=[row for row in rows if row.get('scope',{}).get('operation_name')]
    from ..frame_behavior_context import compare_behavior
    populations=defaultdict(lambda: {'target':[], 'baseline':[]})
    scope_rows={}
    for row in scoped:
        s=row['scope']
        key=tuple(s.get(k) for k in ('application_name','application','test_case_name','test_case_execution_id','operation_index','operation_name'))
        scope_rows[key]=s
        populations[key][row['side']].append(dict(function_name=row['name'],
            function_cost=(row['end_ns']-row['start_ns'])/1e6,_behavior_profile=row.get('behavior_profile') or {}))
    behavior_findings=[dict(f,scope=scope_rows[key]) for key,sides in populations.items()
                      if sides['baseline'] for f in compare_behavior(sides['target'],sides['baseline'])]
    return dict(rows=scoped,behavior_findings=behavior_findings,omitted=omitted,
                unscoped=len(rows)-len(scoped),basis='observed_frame_markers',mode=mode)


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
            bucket=buckets.setdefault(key,dict(ids=set(),executions=set(),evidence=[]))
            bucket['ids'].add(identity)
            execution=finding.get('scope',{}).get('test_case_execution_id')
            if execution is not None:bucket['executions'].add(str(execution))
            evidence=conclusion.get('evidence')
            if evidence and evidence not in bucket['evidence']:bucket['evidence'].append(evidence)
    html='<section class="operation-focus"><h3>重点发现</h3>'
    if not buckets:return html+'<p>当前没有已输出的目标帧结论；不能据此判断该操作正常。</p></section>'
    for (_,_,title,confirmed),bucket in buckets.items():
        label='已取证问题' if confirmed else '待确认结论 / 候选'
        html+='<div class="operation-finding" data-problem-title="%s"><h4>%s <small>%s</small></h4><p>%d 个目标帧观测 · %d 次执行</p>'%(escape(title,quote=True),escape(title),label,len(bucket['ids']),len(bucket['executions']))
        html+='<details><summary>查看证据摘要与执行记录</summary><p>执行 ID：%s</p>'%escape('、'.join(sorted(bucket['executions'])) or '未提供')
        html+=''.join('<p>%s</p>'%escape(str(evidence)) for evidence in bucket['evidence'][:3])
        html+='</details></div>'
    return html+'</section>'


def previews(result, *, frame_items=()):
    """Reuse existing SVG overview; each capture keeps its own time origin."""
    from ..operation_timeline import STYLE,build_trial,_overview,_detail
    payload=result.get('operation_frame_observations')
    if not payload:return None
    sources={row['source_id']:row for row in result.get('sources',[])}
    applications={(row.get('source_id'),row.get('thread_id')):row.get('scope',{}).get('application')
                  for row in result.get('findings',[]) if row.get('scope',{}).get('application')}
    groups=defaultdict(list)
    findings={row['observation_id']:row for row in result.get('findings',[]) if row.get('observation_id')}
    frame_groups=defaultdict(dict)
    for frame in frame_items.iter_summaries() if hasattr(frame_items,'iter_summaries') else frame_items:
        key=(frame.get('app_name') or '应用未确认',frame.get('test_scene_name'),frame.get('operation_ordinal'),frame.get('atom_scene_operation'))
        frame_groups[key][frame['frame_key']]={'frame_key':frame['frame_key'],
            'target':{'analysis_results':frame.get('target',{}).get('analysis_results',[])}}
    for row in payload['rows']:
        scope=row['scope'];key=(scope.get('application_name') or scope.get('application') or applications.get((row['source_id'],row['thread_id'])) or '应用未确认',scope['test_case_name'],
                               scope.get('operation_index'),scope['operation_name'])
        groups[key].append(row)
    text=lambda value:escape(str(value),quote=True)
    apps=sorted({key[0] for key in groups})
    body='<div class="scope-comparison"><div class="scope-filters"><label>应用 <select id="application-filter">'
    body+=''.join('<option value="%s">%s</option>'%(text(app),text(app)) for app in apps)
    body+='</select></label><label>用例 <select id="case-filter"></select></label><span id="filter-status"></span></div>'
    body+='<div class="frame-timeline scope-comparison">'
    body+='<section class="overview"><h2>操作帧耗时对比</h2><p>同应用、用例、执行 ID 和操作的帧汇总展示。目标与基线分别按操作起点对齐，Trace 来源按需查看。</p>'
    body+='<details class="operation-sources"><summary>数据覆盖与标记说明</summary><p>图中时间对齐不代表已确认逐帧对应。红色为已关联故障，蓝灰为帧耗时规则下非故障帧，黄色为未确认；非帧耗时模式下未关联故障的帧不能判为正常。</p>'
    body+='<p>未关联帧 %d；超过展示上限省略 %d。无数据不能解释为正常。</p></details></section>'%(payload['unscoped'],payload['omitted'])
    for (app,case,ordinal,operation),members in sorted(groups.items(),key=lambda pair:str(pair[0])):
        body+='<article data-app="%s" data-case="%s" data-toc-tail="%s"><h2>%s / %s / 第%s步 %s</h2>'%tuple(text(x) for x in (app,case,operation,app,case,ordinal,operation))
        body+=_focus(frame_groups.get((app,case,ordinal,operation),{}).values(),findings)
        for finding in payload.get('behavior_findings',[]):
            s=finding['scope']
            if s.get('test_case_name')==case and s.get('operation_index')==ordinal and s.get('operation_name')==operation and (s.get('application_name') or s.get('application') or '应用未确认')==app:
                execution=s.get('test_case_execution_id')
                body+='<section class="operation-finding"><h4>%s</h4><p>执行 %s：目标 %d 帧 / 基线 %d 帧；其中接近或超过 33.3 ms 的帧：目标 %d / 基线 %d。该行为在这些帧内占用至少 1 ms 且占帧耗时至少 10%%；这是新增绘制负担的线索，不等同于已确认触发原因。</p></section>'%(
                    text(finding['title']),text(execution),finding['target_frame_count'],finding['baseline_frame_count'],finding['target_risk_count'],finding['baseline_risk_count'])
        executions=defaultdict(lambda: {'target':[], 'baseline':[]})
        for row in members:executions[str(row['scope']['test_case_execution_id'])][row['side']].append(row)
        for execution,sides in sorted(executions.items()):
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
            body+='<div class="operation-population"><span>目标 <strong>%d</strong> 帧</span><span>基线 <strong>%d</strong> 帧</span><span>同一操作内汇总所有 Trace 片段</span></div>'%(len(mapped['target']),len(mapped['baseline']))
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
