"""Offline startup report; individual timelines always represent real records."""
from html import escape
from pathlib import Path
from collections import defaultdict
import json
import hashlib
from .startup_segments import execution_segments
from .startup_milestones import response_observed,startup_phase_data,startup_display_end,first_frame_label
from .startup_result import feature_path_keys,startup_report_view,startup_focus_evidence,startup_pair_evidence
from .startup_flow import flow_display_name, official_flow_stages, flow_range_label
from .analysis.lock_owners import classify_java_lock_cause

LABELS = {'response': '响应', 'present': '首帧', 'content': '完成',
          'after_first_frame': '首帧后观察', 'startup_work': '启动过程（首帧未观测）',
          'first_frame': '首帧送显', 'complete': '启动完成'}
KINDS = {'cold': '冷', 'warm': '温', 'hot': '热', 'unknown': '未知'}
SUBMISSION_PROXIES={'application_QueuedBuffer_not_present_fence','application_RS_transaction_not_present_fence'}


def e(value):
    return escape(str(value), quote=True)


def fmt(value, unit=''):
    return '—' if value is None else ('%.2f' % value).rstrip('0').rstrip('.')+unit


def latency_comparison_html(label, comparison):
    """Emphasize material changes without changing analysis or its evidence."""
    entries=sorted((item for item in comparison['entries'] if abs(item['delta_ms'])>=2),
                   key=lambda item:-abs(item['delta_ms']))
    if not entries:return ''
    direction=-1 if comparison['delta_ms']<0 else 1
    changes=[item for item in entries if item['delta_ms']*direction>0]
    minimum=max(2,abs(comparison['delta_ms'])*.05)
    primary=[item for item in changes if abs(item['delta_ms'])>=minimum][:3]
    # Near-cancelling increases/decreases still need a visible main change.
    if not primary and changes:primary=changes[:1]
    offsets=[item for item in entries if item['delta_ms']*direction<0
             and abs(item['delta_ms'])>=max(2,abs(comparison['delta_ms'])*.1)]
    if offsets:primary.append(offsets[0])
    selected={id(item) for item in primary}
    remaining=[item for item in entries if id(item) not in selected]
    def render(items):
        return table(['耗时片段','阶段','本次目标','基线均值','差值'],[
            [e(item['label'])+(' · <b class="bad">目标新增</b>' if item.get('change_kind')=='target_only' else ''),
             LABELS[item['phase']],fmt(item['target_ms'],' ms'),fmt(item['baseline_ms'],' ms'),
             '<b class="bad">'+fmt(item['delta_ms'],' ms')+'</b>' if item['delta_ms']>0 else fmt(item['delta_ms'],' ms')]
            for item in items])
    return ('<h3>'+e(label)+'耗时差异 '+fmt(comparison['delta_ms'],' ms')+'</h3>'+
            '<div class="startup-latency-focus">'+render(primary)+'</div>'+
            ('<details class="startup-latency-details"><summary>其他差异明细</summary>'+render(remaining)+'</details>'
             if remaining else ''))


def supplementary_evidence(row):
    from .analysis.impact import prioritize_conclusions
    causes=prioritize_conclusions([classify_java_lock_cause(cause)
        for cause in row.get('supplementary_explanations') or []],preserve_primary=False)
    if not causes:return ''
    text = '<h3>进一步分析</h3>'+table(['解释','证据'],[
        [e(cause['root_cause']),e(cause['evidence'])] for cause in causes])
    events = [event for cause in causes for event in cause.get('lock_events') or []]
    if events:
        text += table(['锁类型','锁名称／等待位置','持锁线程'],[
            [e('ART 内部锁' if event['lock_kind']=='art_runtime_lock' else 'Java Monitor'),
             e(event['lock_name'])+('<br>'+e(event['wait_location']) if event.get('wait_location') else '')+
             ('<br>锁对象标识未提供，不能确认是否为同一对象' if event['lock_kind']=='java_monitor' else ''),
             e('TID %s' % event['owner_tid'] if event.get('owner_tid') is not None else
               '%s（记录 ID %s，线程身份待版本核实）' % (event['owner_reported_name'],event['owner_reported_id'])
               if event.get('owner_reported_name') else
               '%s（ART 线程 ID %s，Linux TID 未确认）' % (event['owner_runtime_name'],event['owner_runtime_id'])
               if event.get('owner_runtime_name') else '未提供')]
            for event in events])
    return text+''.join(_causal_detail_markup(cause) for cause in causes)


def association_label(row):
    association=row.get('desktop_association')
    status=(association or {}).get('status')
    if status=='matched':
        method=association.get('method')
        text='已关联（明确标识）' if method in ('explicit_package','explicit_bundle') else (
            '已关联（同时间轴唯一候选，兜底）' if method=='unique_temporal_candidate' else '已关联')
    else:
        text={'ambiguous':'关联待确认（多个候选）','unmatched':'未关联',
            'unresolved_bundle_identity':'关联待确认（缺少目标应用标识）'}.get(status,
                '记录未提供，无法判断是否关联成功' if not association else '关联状态待确认')
    basis=(row.get('milestone_evidence') or {}).get('response')
    boundary={'desktop_owned_swapBuffers_fallback':'桌面所属 swapBuffers 完成（兜底，不代表物理送显）',
        'desktop_receive_transaction_rs_fence_wait_end':'桌面事务关联的 Fence 等待结束（非物理送显证明）',
        'desktop_response_before_user_window':'桌面点击已关联，响应终点在所选窗口之前'}.get(basis)
    if not boundary and not response_observed(row):
        boundary='桌面点击已关联，响应终点未观测' if status=='matched' else (
            '桌面点击未关联，无法确定响应阶段' if status=='unmatched' else None)
    if association and association.get('desktop_clicks_observed') is not None:
        text+='；Trace 中桌面点击 %s 条，当前应用候选 %s 条'%(association['desktop_clicks_observed'],association.get('candidate_clicks',0))
    return '<p class="sub">桌面点击关联：'+e(text)+'</p>'+(
        '<p class="sub">响应边界：'+e(boundary)+'</p>' if boundary else '')


def analysis_diagnostic_html(row):
    diagnostic=row.get('analysis_diagnostics') or {}
    if not diagnostic:return ''
    if diagnostic.get('status')=='supported':
        unresolved=diagnostic.get('unresolved') or []
        if not unresolved:return ''
        return '<section class="startup-analysis-diagnostic"><h4>尚未定位的线索</h4>'+table(
            ['线索','内核候选值（非已确认影响）','未确认原因'],[
                [e(c['title']),'未量化' if c.get('impact_duration_ns') is None else fmt(c['impact_duration_ns']/1e6,' ms'),e(c['reason'])]
                for c in unresolved])+'</section>'
    reasons={'measured_impact_below_frame_threshold':'实测影响未达到当前准入阈值',
        'measured_impact_below_startup_threshold':'实测影响未达到启动分析的贡献门槛',
        'scheduler_facts_missing':'缺少调度状态事实',
        'source_or_scope_evidence_unavailable':'来源或分析范围证据不可用',
        'thread_identity_lifecycle_ambiguous':'线程归属存在歧义'}
    gaps={'scheduler_state_coverage_incomplete':'调度状态覆盖不完整'}
    duration=lambda value:'未量化' if value is None else '%.3f ms'%(value/1e6)
    candidates=diagnostic.get('candidates') or []
    body='<h4>根因尚未确认</h4>'
    if not candidates:return '<section class="startup-analysis-diagnostic">'+body+'</section>'
    rows=[]
    for candidate in candidates:
        reason=reasons.get(candidate.get('reason'),'现有证据未通过根因准入')
        extra=[gaps[g] for g in candidate.get('gaps') or [] if g in gaps and gaps[g]!=reason]
        if extra:reason+='；'+'；'.join(dict.fromkeys(extra))
        rows.append([e(candidate['title']),duration(candidate.get('impact_duration_ns')),
            duration(candidate.get('impact_threshold_ns')),e(reason)])
    return '<section class="startup-analysis-diagnostic">'+body+table(
        ['调查候选','实测影响','准入阈值','未确认原因'],rows)+'</section>'


def med(stat):
    return stat['median'] if stat else None


def short_label(text,units):
    used=0
    for i,char in enumerate(text):
        used+=2 if ord(char)>255 else 1
        if used>units:return text[:max(0,i-1)]+'…'
    return text


def table(headers, rows):
    return '<div class="table-wrap"><table class="data-table"><thead><tr>'+''.join('<th>'+e(x)+'</th>' for x in headers)+\
        '</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+str(x)+'</td>' for x in row)+'</tr>' for row in rows)+\
        '</tbody></table></div>'


def representative(target, baselines):
    pool = [r for r in baselines if r['application_name'] == target['application_name']]
    if not pool:
        return None
    keys = feature_path_keys(target)
    def score(row):
        other = feature_path_keys(row)
        return (int(target['startup_type'] != 'unknown' and target['startup_type'] == row['startup_type']),
                len(keys & other)/max(1, len(keys | other)))
    best = max(pool, key=score)
    return best if score(best) != (0, 0) else None


def startup_labels(rows):
    counts=defaultdict(int)
    labels={}
    for row in rows:
        key=(row['application_name'],row['side'])
        counts[key]+=1
        labels[(row['trace_id'],row['startup_id'])]=('目标' if row['side']=='target' else '基线')+'第 '+str(counts[key])+' 次'
    return labels


def population_problems(result):
    """One measured problem identity shared by all three report pages."""
    output=[]
    for index,group in enumerate(result.get('population_summaries',[])):
        for kind in ('repeated_problems','individual_problems'):
            for problem in group[kind]:
                identity=json.dumps([group['application_name'],group.get('startup_type'),
                    group.get('test_case_name'),group.get('operation_name'),[s['stage'] for s in group.get('stages',[])],
                    problem['path'],problem['thread_name'],problem['state']],ensure_ascii=False,sort_keys=True)
                output.append(dict(problem,id='startup-problem-'+hashlib.sha256(identity.encode()).hexdigest()[:16],
                    application_name=group['application_name'],group_index=index,kind=kind))
    return output


def source_label(row,synthetic):
    source=row.get('sample_provenance',{})
    kind=('原始时序截取（未改耗时）' if source.get('timestamp_modified') is False else '改造样本') if synthetic else '原始采集'
    return kind+' · '+e(Path(row['trace_path']).name)


def timeline(row, scale, affected, side, single=False):
    if row.get('trace_view'):
        return '<div class="startup-trace-view" data-startup-trace="'+e(str(row['trace_id'])+':'+str(row['startup_id']))+'"></div>'
    origin, end = row['start_us'], row['evidence_end_us']
    width = 950
    gutter = 180
    def x(ts):
        return gutter+max(0., (ts-origin)/scale*width)
    pieces = []
    tracks = row.get('execution_tracks') or execution_segments(row)
    offset = 70
    positions={}
    dependencies={d['thread_id']:d for d in row.get('critical_dependencies',[])}
    for track in tracks:
        role,tid,name = track['thread_role'],track['thread_id'],track['thread_name']
        positions[tid]=offset
        label=short_label(name,27)
        pieces.append('<text class="track-label" x="0" y="%d"><title>%s · TID %s</title>%s</text>' % (offset+14,e(name),e(tid),e(label)))
        detail='TID '+str(tid)
        pieces.append('<text class="track-label" x="0" y="%d">%s</text>' % (offset+28,e(detail)))
        if tid in dependencies:
            pieces.append('<text class="track-label" x="0" y="%d">主线程阻塞 %s ms</text>' % (offset+42,fmt(dependencies[tid]['blocking_ms'])))
        segments=[dict(s,start_us=max(origin,s['start_us']),end_us=min(end,s['end_us']))
                  for s in track['segments'] if s['end_us']>origin and s['start_us']<end]
        if len(segments)>300:
            # Preserve the longest measured work and explicit startup markers
            # without producing an unreadable multi-megabyte SVG.
            important={'bindApplication','activityStart','activityResume',
                       'performTraversals','DrawFrame'}
            segments=sorted(sorted(segments,key=lambda item:(
                item['name'] not in important,-(item['end_us']-item['start_us'])))[:300],
                key=lambda item:(item['start_us'],item['end_us']))
        for segment in segments:
            lo,hi=segment['start_us'],segment['end_us']
            matches=[]
            if side=='target' and segment['observed']:
                for f in affected:
                    if f['role']==role and list(segment['path'][:len(f['path'])])==f['path']:
                        for item in f['affected']:
                            if item['startup_id']==row['startup_id'] and item['trace_id']==row['trace_id']:
                                if any(min(hi,b)>max(lo,a) for a,b in item['intervals_us']):
                                    matches.append((f,item))
            color = '#c63d35' if matches else '#9a6518' if role=='dependency' else '#2f6fed' if side=='target' else '#a9b4c2'
            if not segment['observed']:
                color='#f7f8fa'
            title=e(segment['name'])+'\n'+fmt((lo-origin)/1000)+'～'+fmt((hi-origin)/1000)+' ms · '+fmt((hi-lo)/1000)+' ms'
            for f,item in matches:
                title+='\n'+e(f['name'])+'：'+e(f['reason'])+'；本次 '+fmt(item['duration_ms'],' ms')
                if not single:title+='，基线中位数 '+fmt(item['baseline_ms'],' ms')
            w=max(.1,x(hi)-x(lo))
            pieces.append('<rect class="execution-segment" data-observed="%s" x="%.2f" y="%d" width="%.2f" height="36" fill="%s" stroke="%s" stroke-width="1"><title>%s</title></rect>' %
                          ('true' if segment['observed'] else 'false',x(lo),offset,w,color,'white' if segment['observed'] else '#e4e9f0',title))
            if w>65:
                budget=max(3,int(w/7)-2)
                label=short_label(segment['name'],budget)
                pieces.append('<text pointer-events="none" x="%.2f" y="%d" fill="%s">%s</text>' %
                              (x(lo)+5,offset+16,'white' if segment['observed'] else '#7a8797',e(label)))
                pieces.append('<text pointer-events="none" x="%.2f" y="%d" fill="%s">%s ms</text>' %
                              (x(lo)+5,offset+29,'white' if segment['observed'] else '#7a8797',fmt((hi-lo)/1000)))
        offset+=76
    for dep in dependencies.values():
        main_y=positions.get(row['process_id'])
        dep_y=positions.get(dep['thread_id'])
        if main_y is None or dep_y is None:continue
        for lo,hi in dep['blocking_intervals_us']:
            pieces.append('<rect class="dependency-wait" x="%.2f" y="%d" width="%.2f" height="5" fill="#9a6518"><title>主线程等待 %s · %s ms</title></rect>' %
                          (x(lo),main_y+38,x(hi)-x(lo),e(dep['thread_name']),fmt((hi-lo)/1000)))
        for relation in dep['relations']:
            point=x(relation['service_end_us'])
            pieces.append('<path class="dependency-link" d="M %.2f %d L %.2f %d" stroke="#9a6518" stroke-dasharray="3 3" fill="none"><title>%s → 主线程：同步Binder返回</title></path>' %
                          (point,dep_y,point,main_y+43,e(dep['thread_name'])))
    response_evidence=(row.get('milestone_evidence') or {}).get('response')
    milestones=[('响应',row['response_us'])] if response_observed(row) else []
    if row.get('first_frame_us') is not None:
        milestones.append((first_frame_label(row),row['first_frame_us']))
    if row.get('complete_us') is not None:
        milestones.append(('观察区间结束' if (row.get('milestone_evidence') or {}).get('complete')=='external_Excel_interval_end'
                           else '内容加载完成',row['complete_us']))
    for level,(label,ts) in enumerate(milestones):
        px=x(ts)
        anchor='end' if px>gutter+width-100 else 'start'
        pieces.append('<line class="milestone-line" x1="%.2f" x2="%.2f" y1="52" y2="%d" stroke="#7a8797" stroke-dasharray="4 4"><title>%s · %s ms</title></line>' %
                      (px,px,offset-15,label,fmt((ts-origin)/1000)))
        pieces.append('<text class="milestone-label" text-anchor="%s" x="%.2f" y="%d">%s</text>' %(anchor,px,12+level*14,label))
    for index in range(6):
        pieces.append('<text x="%.2f" y="%d">%s ms</text>' % (gutter+min(width-55,index*width/5),offset+12,fmt(scale*index/5/1000)))
    return '<div class="timeline %s"><strong>%s · %s · %s启动</strong><div class="startup-timeline-scroll"><svg width="1140" height="%d" viewBox="0 0 1140 %d" role="img" aria-label="%s启动真实时间轴">%s</svg></div></div>' % (side,
        '启动过程' if single else '目标' if side=='target' else '基线参考',e(row['startup_id']),KINDS[row['startup_type']],offset+25,offset+25,e(row['startup_id']),''.join(pieces))


def _harmony_process_html(row):
    """Format saved C++ process evidence; no marker queries or phase decisions."""
    value=(row.get('startup_evidence') or {}).get('harmony_process') or {}
    if value.get('schema')!='harmony-startup-process/1':return ''
    names={'launch_dispatch':'拉起前置区间','process_initialization':'进程准备与初始化',
        'application_ability_load':'Application／Ability 加载','business_initialization':'应用业务初始化',
        'page_load_first_draw':'页面加载与首轮绘帧','before_first_frame_report':'首帧上报前后续区间',
        'unassigned':'未归属区间'}
    first=value.get('first_frame_report') or {}
    report=('自上述起点 '+fmt(first.get('elapsed_from_process_start_ns',0)/1e6,' ms') if first.get('status')=='observed'
            else '存在歧义' if first.get('status')=='ambiguous' else '未观测')
    if first.get('status')=='observed' and not first.get('inside_selected_window',True):report+='（在指定窗口外）'
    origin={'matched_click':'已关联点击抬手','application_work':'应用侧工作','explicit_window':'指定分析窗口'}.get(value.get('time_origin'),'未知')
    rows=[[e(names.get(p['id'],p['id'])),fmt(p['duration_ns']/1e6,' ms'),
           '未确认阶段归属' if p['status']=='boundary_not_observed' else '已观测边界']
          for p in value.get('phases',[])]
    early=value.get('early_initialization') or {}
    reasons={'process_incarnation_not_proven':'缺少本次进程生命周期证据','early_marker_not_observed':'未采集到对应点位'}
    return ('<h3>鸿蒙启动过程</h3><p class="sub">时间起点：'+e(origin)+'；首帧上报：'+e(report)+
        '</p>'+
        ('<p class="sub">早期初始化未确认：'+e(reasons.get(early.get('reason'),'证据不足'))+'</p>' if early.get('status')!='observed' else '')+
        ('<p class="sub">阶段证据未完整覆盖，保留已观测区间。</p>' if not value.get('complete') else '')+
        table(['过程阶段','耗时','证据状态'],rows))


def _stage_metrics(row):
    flow=row.get('flow_analysis',{})
    return [['响应',fmt(row['durations_ms'].get('response'),' ms') if response_observed(row) else '未观测'],
            [first_frame_label(row),'首帧未观测' if row.get('first_frame_us') is None else
             fmt(row['durations_ms'].get('present'),' ms') if response_observed(row) else
             fmt(row['durations_ms'].get('first_frame'),' ms')+'（自启动开始）'
             if row.get('first_frame_us') is not None else '未观测'],
            ['完成',fmt(row['durations_ms'].get('content'),' ms') if flow.get('completion_observed') else '未观测']]


def _causal_detail_markup(hypothesis,depth=0):
    """Display bounded saved native work and dependency details; never solve."""
    if not isinstance(hypothesis,dict) or depth>=16:return ''
    from .analysis.results import wait_evidence_text,_hypothesis_title
    from .analysis.result_formatting import impact_text,io_object_label
    output=[]
    function=hypothesis.get('function_detail') or {}
    work=function.get('workload_details') or []
    if work:
        output.append('<h4>调用下钻与独占负载</h4>'+table(
            ['已记录调用路径','工作边界','独占 Running','包含子调用 Running','调用次数'],[
                [e(' → '.join(item.get('path') or [item['name']])),
                 '叶子调用' if item.get('work_kind')=='recorded_leaf' else '自身负载（已扣除子调用）',
                 fmt(item['exclusive_running_ns']/1e6,' ms'),
                 fmt(item['inclusive_running_ns']/1e6,' ms'),item.get('calls','—')]
                for item in work]))
    priority_cause=hypothesis
    local=hypothesis.get('local_root_cause') or {}
    if (hypothesis.get('mechanism')=='priority_inversion' and hypothesis.get('status')=='supported'
            and local.get('mechanism')=='priority_insufficiency' and local.get('status')=='supported'
            and local.get('priority_detail')):
        priority_cause=local
    priority=priority_cause.get('priority_detail') or {}
    if priority:
        output.append('<h4>Runnable 优先级与 CPU 调度</h4>')
        if priority_cause is local:
            output.append('<p class="sub">阻塞线程自身优先级不足。</p>')
        output.append('<p>'+e(wait_evidence_text(priority_cause))+'</p>')
        competitors=priority.get('competitors') or []
        if competitors:output.append(table(['同期运行线程','TID','调度优先级','同期 Running'],[
            [e(str(item.get('thread_name') or item.get('thread_id','未记录'))),
             e(str(item.get('thread_id','未记录'))),
             e(str(item['scheduler_priority'])) if item.get('scheduler_priority') is not None else '未记录',
             fmt(item['running_ns']/1e6,' ms') if item.get('running_ns') is not None else '未量化']
            for item in competitors]))
    lock=hypothesis.get('wait_detail') or {}
    if lock:output.append('<h4>锁／D 状态证据</h4><p>'+e(wait_evidence_text(hypothesis))+'</p>')
    io=hypothesis.get('io_detail') or {}
    if io:
        output.append('<h4>IO 对象与等待</h4>'+table(['文件或设备／inode','次数','影响时长'],[
            [e(io_object_label(item) or '未记录文件路径或 dev/ino'),
             item.get('count') if item.get('count') is not None else '未记录',e(impact_text(item))]
            for item in [io]+list(io.get('other_files') or [])]))
    sleep=hypothesis.get('sleep_detail') or {}
    if sleep:
        thread=sleep.get('blocker_thread_name') or '线程'
        tid=sleep.get('blocker_thread_id')
        if tid is not None:thread+=' (TID %s)'%tid
        output.append('<h4>唤醒链与阻塞线程</h4><p>'+e(thread)+'；已观测依赖贡献 '+
            e('未量化' if sleep.get('contribution_ns') is None else '%.2f ms'%(sleep['contribution_ns']/1e6))+'</p>')
        nested=sleep.get('root_cause') or {}
        if nested:
            status='已确认' if nested.get('status')=='supported' else '待确认'
            output.append('<p>'+e(status+'：'+_hypothesis_title(nested))+'；'+e(wait_evidence_text(nested))+'</p>')
            output.append(_causal_detail_markup(nested,depth+1))
    return ''.join(output)


def _cause_panels(row):
    """Report-only projection of shared startup causes, one selectable panel per cause."""
    from .analysis.results import wait_evidence_text
    panels=[];seen=set()
    stages=[p for p in row.get('flow_analysis',{}).get('stages',[]) if p['group']!='首帧后观察']
    if 'startup_display_causes' in row:
        stages=stages+[dict(stage='整段已支持的补充结论（不与首因累加）',causes=[c for c in row['startup_display_causes'] if c.get('supplementary')],
                           start_us=row['start_us'],end_us=row['evidence_end_us'])]
    for part in stages:
        for cost in part['causes']:
            identity=cost.get('cause_id',id(cost))
            if identity in seen or not cost.get('intervals_us'):continue
            seen.add(identity)
            lo=min(a for a,b in cost['intervals_us']);hi=max(b for a,b in cost['intervals_us'])
            evidence=list(dict.fromkeys(wait_evidence_text(h) for h in cost.get('wait_root_causes',[])))
            involved=list(dict.fromkeys(p['stage'] for p in stages if any(
                b>p['start_us'] and a<p['end_us'] for a,b in cost['intervals_us'])))
            origin=(row.get('trace_view') or {}).get('start_ns',row['start_us']*1000)/1000
            display_ranges=[dict(start_ms=(a-origin)/1000,end_ms=(b-origin)/1000) for a,b in cost['intervals_us']]
            panels.append('<details data-startup-cause-title="'+e(cost['title'])+'" data-startup-cause-rank="'+str(cost.get('rank',1))+'" data-startup-cause-binding="'+e(cost.get('evidence_binding','recorded_events'))+'" data-startup-cause-thread="'+e(cost['thread_name'])+'" data-startup-cause-impact="'+str(cost.get('impact_ms',cost['duration_ms']))+'" data-startup-problem-ranges="'+e(json.dumps(display_ranges))+'" data-startup-problem-start="'+str((lo-origin)/1000)+'" data-startup-problem-end="'+str((hi-origin)/1000)+'"><summary>'+e('／'.join(involved))+' · '+e(cost['title'])+'</summary>'+
                table(['线程','具体工作','状态','整段估算影响' if cost.get('evidence_binding')=='scope_only' else '耗时','调用次数'],[[e(cost['thread_name']),e(cost['title']),e(cost['state']),fmt(cost['duration_ms'],' ms'),cost['count']]])+
                ('<h4>根因证据</h4>'+''.join('<p>'+e(t)+'</p>' for t in evidence) if evidence else '')+
                ''.join(_causal_detail_markup(h) for h in cost.get('wait_root_causes',[]))+'</details>')
    return ''.join(panels)


def _single_report(result):
    """Single-group measured startup costs, never fictitious comparison deltas."""
    overview,findings,details=[],[],[]
    for index,row in enumerate(result['startups']):
        anchor='startup-%d'%index
        flow=row['flow_analysis']
        stages=[p for p in flow['stages'] if p['group']!='首帧后观察']
        first_label=first_frame_label(row)
        metrics=_stage_metrics(row)
        if (row.get('milestone_evidence') or {}).get('start')=='application_lifecycle_start_not_input_up':
            metrics[0]=['响应','未观测']
        core=[(part,cost) for part in stages if part['group']!='首帧后观察' for cost in part['causes']]
        core=list({cost.get('cause_id',id(cost)):(part,cost) for part,cost in core}.values())
        core.sort(key=lambda item:-item[1]['duration_ms'])
        secondary=[c for c in row.get('startup_display_causes',[]) if c.get('supplementary')]
        secondary_html=('<h3>整段补充结论（不与首因累加）</h3>'+table(['结论','整段影响'],[
            [e(c['title']),('估算 ' if c.get('evidence_binding')=='scope_only' else '')+fmt(c['duration_ms'],' ms')]
            for c in secondary])) if secondary else ''
        diagnostic=analysis_diagnostic_html(row)
        overview.append('<article><h2>'+e(row['application_name'])+'</h2>'+table(['启动指标','耗时'],metrics)+association_label(row)+
            ('<h3>分析结论</h3>'+diagnostic if diagnostic else '')+
            '<h3>主要耗时</h3>'+table(['流程','具体工作','状态','耗时'],[
                [e(p['stage']),e(c['title']),e(c['state']),'<b class="bad">'+fmt(c['duration_ms'],' ms')+'</b>']
                for p,c in core[:5]])+secondary_html+'<div class="links"><a href="#'+anchor+'">查看启动过程</a></div></article>')
        affected=[]
        if not core and diagnostic:
            findings.append('<article><h2>'+e(row['application_name'])+' · 根因尚未确认</h2>'+diagnostic+
                '<div class="links"><a href="#'+anchor+'">查看启动过程</a></div></article>')
        for part,cost in core[:8]:
            affected.append(dict(role='dependency' if cost['thread_name']!='主线程' else 'main',
                path=cost['path'],name=cost['function_name'],reason=cost['title'],affected=[dict(
                    startup_id=row['startup_id'],trace_id=row['trace_id'],intervals_us=cost['intervals_us'],
                    duration_ms=cost['duration_ms'])]))
            findings.append('<article><h2>'+e(cost['title'])+'</h2><p class="sub">'+
                e(row['application_name'])+' · '+e(part['group'])+' · '+e(part['stage'])+'</p>'+table(
                ['线程','具体函数','状态','耗时','调用次数'],[[e(cost['thread_name']),e(cost['function_name']),
                e(cost['state']),'<b class="bad">'+fmt(cost['duration_ms'],' ms')+'</b>',cost['count']]])+
                '<div class="links"><a href="#'+anchor+'">查看启动过程</a></div></article>')
        for cost in secondary:
            findings.append('<article><h2>'+e(cost['title'])+'</h2><p class="sub">整段补充结论；可能与首因重叠，不累加影响。</p>'+table(
                ['线程','整段影响'],[[e(cost['thread_name']),('估算 ' if cost.get('evidence_binding')=='scope_only' else '')+fmt(cost['duration_ms'],' ms')]])+
                '<div class="links"><a href="#'+anchor+'">查看启动过程与证据</a></div></article>')
        stage_rows=[]
        costs_html=[]
        for part in stages:
            stage_rows.append([e(part['group']),e(part['stage']),
                fmt((part['start_us']-row['start_us'])/1000)+'～'+fmt((part['end_us']-row['start_us'])/1000)+' ms',
                fmt(part['duration_ms'],' ms'),'<br>'.join(e(c['title'])+' '+fmt(c['duration_ms'],' ms') for c in part['causes'][:2]) or '—'])
            render=[[e(c['thread_name']),e(c['function_name']),'调用区间',fmt(c['duration_ms'],' ms'),c['count']] for c in part['render_work']]
            if render:
                costs_html.append('<details data-startup-problem-start="'+str((part['start_us']-row['start_us'])/1000)+'" data-startup-problem-end="'+str((part['end_us']-row['start_us'])/1000)+'"><summary>'+e(part['stage'])+' · 关联渲染线程</summary>'+table(['线程','具体工作','度量','耗时','调用次数'],render)+'</details>')
        url=str(row.get('trace_url') or '')
        trace_link='<a href="'+e(url)+'" target="_blank" rel="noopener noreferrer">打开 Trace</a>' if url.startswith(('https://','http://')) else ''
        chart_end=row['complete_us'] if flow['completion_observed'] else row.get('first_frame_us') or row['evidence_end_us']
        chart_row=dict(row,evidence_end_us=chart_end)
        details.append('<article id="'+anchor+'" data-startup-instance="'+e(row['application_name'])+'"><h2>'+e(row['application_name'])+' · '+e(row['startup_id'])+'</h2>'+trace_link+
            association_label(row)+
            '<h3>启动阶段统计</h3>'+table(['启动指标','耗时'],metrics)+
            '<h3>启动流程统计</h3>'+table(['阶段','流程','启动后时间','耗时','主要耗时原因'],stage_rows)+_harmony_process_html(row)+
            timeline(chart_row,max(1,chart_end-row['start_us']),affected,'target',single=True)+
            '<div class="startup-timeline-legend"><span style="--c:#c63d35">主要耗时工作</span><span style="--c:#2f6fed">执行过程</span>'+
            '<span style="--c:#9a6518">关键依赖线程／同步等待</span><span class="milestone-key">响应／'+first_label+'／完成</span></div>'+
            '<h3>根因详情</h3>'+diagnostic+'<p data-startup-problem-status hidden aria-live="polite"></p>'+_cause_panels(row)+''.join(costs_html)+supplementary_evidence(row)+_startup_followup_html(row)+'</article>')
    return _render_page(result,overview,findings,details,single=True)


def render_startup_report(result):
    if result.get('schema_version')=='startup-agent-report/1':
        from .vnext.startup_agent import render
        return render(result)
    native = result.get('native_startup_schema')=='native-startup-calculations/1'
    if native:
        from .startup_native_report import project
        result=project(result)
    else:
        from .startup_function_load import project_startup_function_loads
        result=dict(result,startups=[project_startup_function_loads(r) for r in result['startups']])
    # Naming-only projection for saved results; do not rewrite findings or times.
    launches=[]
    for row in result['startups']:
        flow=row.get('flow_analysis')
        view=row.get('trace_view')
        stages=(flow['stages'] if native else official_flow_stages(flow['stages'],row.get('platform','aosp'))) if flow else []
        process_axis=bool(view and view.get('process_phase_model'))
        stop=view['end_ns']/1000 if process_axis else startup_display_end(row)
        stages=[dict(p,end_us=min(p['end_us'],stop),
            duration_ms=(min(p['end_us'],stop)-p['start_us'])/1000)
            for p in stages if p['start_us']<stop]
        stages=[dict(p,stage=flow_range_label(p,row['start_us'])) for p in stages]
        launches.append(dict(row,**({'flow_analysis':dict(flow,stages=stages)} if flow else {}),
            **({'trace_view':view if process_axis else dict(view,overview_stages=[dict(label=flow_range_label(p,row['start_us']),start_ms=(p['start_us']-row['start_us'])/1000,
                end_ms=(p['end_us']-row['start_us'])/1000) for p in stages if not p.get('evidence_only')])} if view and flow else {})))
    result=dict(result,startups=launches)
    targets = [r for r in result['startups'] if r['side']=='target']
    baselines = [r for r in result['startups'] if r['side']=='baseline']
    if not baselines:
        return _single_report(result)
    endpoint_labels={first_frame_label(r) for r in targets+baselines}
    first_label=next(iter(endpoint_labels)) if len(endpoint_labels)==1 else '首帧（边界见详情）'
    anchors = {(r['trace_id'],r['startup_id']): 'startup-%d' % i for i,r in enumerate(targets)}
    labels=startup_labels(result['startups'])
    problems=population_problems(result)
    overview = []
    for app in result['applications']:
        rows = []
        for key, stats in app['metrics'].items():
            t,b = med(stats['target']),med(stats['baseline'])
            rows.append([first_label if key=='first_frame' else LABELS[key],fmt(t,' ms'),fmt(b,' ms'),
                         '<b class="bad">+'+fmt(t-b,' ms')+'</b>' if b is not None and t>b else fmt(t-b if b is not None else None,' ms')])
        counts = table(['启动类型','目标次数','基线次数'],[[KINDS[k],app['types']['target'][k],app['types']['baseline'][k]] for k in KINDS])
        t = med(app['metrics'].get('first_frame',{}).get('target'))
        b = med(app['metrics'].get('first_frame',{}).get('baseline'))
        scale = max(t or 0,b or 0,1)
        bars = '<div class="summary-bars">'+''.join('<div><span>'+label+'</span><i style="width:'+fmt(value/scale*70)+'%;background:'+color+'"></i><strong>'+fmt(value,' ms')+'</strong></div>'
            for label,value,color in [('目标',t,'#2f6fed'),('基线',b,'#a9b4c2')] if value is not None)+'</div>'
        increases=defaultdict(list)
        for startup in targets:
            if startup['application_name']!=app['application_name']:continue
            first=next((c for c in startup.get('latency_comparisons',[]) if c['endpoint']=='first_frame_us'),None)
            if not first:continue
            for item in first['entries']:
                if item['located'] and item['delta_ms']>=2:
                    increases[(item['phase'],item['label'])].append(item['delta_ms'])
        top=sorted(increases.items(),key=lambda x:(-sum(x[1])/len(x[1]),-len(x[1])))[:5]
        drivers=('<h3>首帧前主要耗时差异</h3>'+table(['具体片段','阶段','涉及启动','增量范围'],[
            [e(label),LABELS[phase],str(len(values)),fmt(min(values))+'～'+fmt(max(values),' ms')]
            for (phase,label),values in top])) if top else ''
        groups=[group for group in result.get('population_summaries',[]) if group['application_name']==app['application_name']]
        population=''.join(_population_html(group,anchors,problems,labels,result.get('synthetic',False)) for group in groups)
        delta=t-b if t is not None and b is not None else None
        headline=(first_label+'耗时中位数'+('增加 '+fmt(delta,' ms') if delta is not None and delta>0 else
            '减少 '+fmt(-delta,' ms') if delta is not None and delta<0 else '持平' if delta==0 else '未观测')) if len(groups)<=1 else ''
        overview.append('<article><h2>'+e(app['application_name'])+'</h2><p class="sub">目标 '+str(app['target_count'])+' 次 · 基线 '+str(app['baseline_count'])+
            ' 次'+(' · '+first_label+'耗时中位数'+('（未观测）' if t is None else '') if len(groups)<=1 else '')+'</p>'+
            ('<h3>'+headline+'</h3>' if headline else '')+
            (bars+'<div class="two">'+table(['阶段耗时中位数','目标','基线','差值'],rows)+counts+'</div>' if len(groups)<=1 else counts)+
            (population or drivers)+'</article>')
    findings = []
    for f in ([] if result.get('population_summaries') else result['findings']):
        links = ' '.join('<a href="#'+anchors[(a['trace_id'],a['startup_id'])]+'">'+e(a['startup_id'])+'</a>' for a in f['affected'])
        evidence = '、'.join(e(k)+' +'+fmt(v,' ms') for k,v in f['state_deltas_ms'].items())
        findings.append('<article id="'+f['id']+'"><div class="headline"><h2>'+e(f['name'])+' · '+e(f['reason'])+'</h2><b class="badge">涉及 '+str(f['affected_count'])+' 次启动</b></div>'+
            '<p class="sub">'+e(f['application_name'])+' · '+LABELS[f['phase']]+' · '+e(' → '.join(f['path']))+'</p>'+
            table(['数据','目标','基线','差值'],[
                ['受影响启动增量中位数','—','—','<b class="bad">+'+fmt(f['degradation_ms'],' ms')+'</b>'],
                ['点位耗时中位数',fmt(med(f['target']),' ms'),fmt(med(f['baseline']),' ms'),'<b class="bad">'+fmt(f['delta_ms'],' ms')+'</b>'],
                ['每次启动调用次数中位数',fmt(med(f['target_count'])),fmt(med(f['baseline_count'])),fmt(med(f['target_count'])-med(f['baseline_count']) if f['baseline_count'] else None)],
                ['点位出现次数 / 已取证启动次数',str(f['target_occurrences'])+'/'+str(f['target_samples']),str(f['baseline_occurrences'])+'/'+str(f['baseline_samples']) if f['baseline_samples'] else '—','']])+
            ('<p class="evidence">调度差异：'+evidence+'</p>' if evidence else '')+'<div class="links">'+links+'</div></article>')
    for p in sorted(problems,key=lambda p:(-p['affected_count'],-p['delta_ms'])):
        links=' '.join('<a href="#'+anchors[(a['trace_id'],a['startup_id'])]+'">'+e(labels[(a['trace_id'],a['startup_id'])])+'</a>'
            for a in p['affected'] if (a['trace_id'],a['startup_id']) in anchors)
        findings.append('<article id="'+p['id']+'"><h2>'+e(p['title'])+'</h2><p class="sub">'+e(p['application_name'])+
            ' · '+e(p['thread_name'])+' · '+LABELS[p['phase']]+'</p>'+table(
                ['具体工作','增加的目标启动','增加时长中位数','增加范围','基线组均值'],[[
                e(p['path'][-1]),str(p['affected_count'])+'/'+str(p['target_samples'])+' 次',
                '<b class="bad">+'+fmt(p['delta_ms'],' ms')+'</b>',fmt(p['minimum_ms'])+'～'+fmt(p['maximum_ms'],' ms'),fmt(p['baseline_ms'],' ms')]])+
            '<details><summary>调用路径与出现次数</summary>'+e(' → '.join(p['path']))+table(['目标出现','基线出现'],[[
                str(p['target_occurrences'])+'/'+str(p['target_samples']),str(p['baseline_occurrences'])+'/'+str(p['baseline_samples'])]])+'</details>'+
            '<div class="links">'+links+'</div></article>')
    details = []
    def regression_delta(row):
        return next((c['delta_ms'] for c in row.get('latency_comparisons',[]) if c['endpoint']=='first_frame_us'),None)
    for row in sorted(targets,key=lambda r:regression_delta(r) or 0,reverse=True):
        first_label=first_frame_label(row)
        flow=row.get('android_flow') or []
        flow_table=('<h3>启动阶段与关键流程</h3>'+table(
            ['一级阶段','关键流程','耗时'],[[e(item['group']),e(item['stage']),
            fmt(item['duration_ms'],' ms')] for item in flow])) if flow else ''
        budgets = []
        for comparison in row.get('latency_comparisons', []):
            budgets.append(latency_comparison_html(first_label if comparison['endpoint']=='first_frame_us' else
                                  '观察区间' if (row.get('milestone_evidence') or {}).get('complete')=='external_Excel_interval_end'
                                  else '启动完成',comparison))
        fs = [f for f in result['findings'] if f['application_name']==row['application_name'] and any(a['startup_id']==row['startup_id'] and a['trace_id']==row['trace_id'] for a in f['affected'])]
        paired=row.get('startup_comparison')
        ref = (next((b for b in baselines if b['trace_id']==paired.get('baseline_trace_id')
                     and b['startup_id']==paired.get('baseline_startup_id')),None)
               if paired is not None else representative(row,baselines))
        scale = max(row['evidence_end_us']-row['start_us'],ref['evidence_end_us']-ref['start_us'] if ref else 0)
        local_rows = []
        def local_delta(f):
            return next(a['delta_ms'] or 0 for a in f['affected'] if a['startup_id']==row['startup_id'] and a['trace_id']==row['trace_id'])
        for f in sorted(fs,key=local_delta,reverse=True):
            a = next(a for a in f['affected'] if a['startup_id']==row['startup_id'] and a['trace_id']==row['trace_id'])
            local_rows.append(['<a href="#'+f['id']+'">'+e(f['name'])+'</a>',LABELS[f['phase']],fmt(a['duration_ms'],' ms'),
                fmt(a['baseline_ms'],' ms'),'<b class="bad">'+fmt(a['delta_ms'],' ms')+'</b>',
                '同类型基线中位数' if a['reference_scope']=='same_type' else '基线中位数'])
        conclusion_rows=[[e(c['thread_name']),e(c['title']),fmt(c['target_ms'],' ms'),fmt(c['baseline_ms'],' ms'),
                          '<b class="bad">+'+fmt(c['delta_ms'],' ms')+'</b>']
                         for c in row.get('regression_causes',[])]
        conclusions=('<h3>本次主要耗时增加</h3>'+table(
            ['线程','具体工作','本次目标','基线均值','增加时长'],conclusion_rows)) if conclusion_rows else ''
        if result.get('population_summaries'):
            matched=[]
            for p in problems:
                for a in p['affected']:
                    if (a['trace_id'],a['startup_id'])==(row['trace_id'],row['startup_id']):matched.append((p,a))
            matched.sort(key=lambda pair:-pair[1]['delta_ms'])
            local_rows=[['<a href="#'+p['id']+'">'+e(p['title'])+'</a>',e(p['thread_name']),
                fmt(p['baseline_ms']+a['delta_ms'],' ms'),fmt(p['baseline_ms'],' ms'),
                '<b class="bad">+'+fmt(a['delta_ms'],' ms')+'</b>'] for p,a in matched]
            conclusions=('<h3>本次主要耗时增加</h3>'+table(
                ['具体工作','线程','本次目标','基线组均值','增加时长'],local_rows[:3])) if local_rows else ''
        reference_key=(ref['trace_id'],ref['startup_id']) if ref else None
        cause_panels=_cause_panels(row)
        reference_label=labels.get(reference_key,'')
        reference_html=('<h3>时序对照 · '+e(reference_label)+'</h3><p class="sub">'+source_label(ref,result.get('synthetic',False))+
            '</p>') if ref else ''
        delta=regression_delta(row)
        scope=' · '.join(e(row.get(key)) for key in ('test_case_name','operation_name') if row.get(key))
        trace_url=str(row.get('trace_url') or '')
        trace_link=(' · <a href="'+e(trace_url)+'" target="_blank" rel="noopener noreferrer">打开 Trace</a>'
                    if trace_url.startswith(('https://','http://')) else '')
        details.append('<article id="'+anchors[(row['trace_id'],row['startup_id'])]+'" data-startup-instance="'+e(row['application_name'])+'"><h2>'+e(row['application_name'])+' · '+e(labels[(row['trace_id'],row['startup_id'])])+'</h2>'+
            association_label(row)+
            '<p class="sub">'+source_label(row,result.get('synthetic',False))+'</p>'+
            ('<p class="sub">'+scope+trace_link+'</p>' if scope or trace_link else '')+
            '<p class="sub">'+first_label+' '+fmt(row['durations_ms'].get('first_frame'),' ms')+
            (' · 观察区间 '+fmt(row['durations_ms']['complete'],' ms') if (row.get('milestone_evidence') or {}).get('complete')=='external_Excel_interval_end'
             else ' · 启动完成 '+fmt(row['durations_ms']['complete'],' ms') if 'complete' in row['durations_ms'] else ' · 完成时间未提供')+'</p>'+
            '<h3>'+first_label+('暂无基线统计' if delta is None else '比基线组均值'+('增加 '+fmt(delta,' ms') if delta>0 else '减少 '+fmt(-delta,' ms') if delta<0 else '持平'))+'</h3>'+
            '<h3>启动阶段统计</h3>'+table(['启动指标','耗时'],_stage_metrics(row))+
            _paired_startup_html(row)+conclusions+flow_table+_harmony_process_html(row)+''.join(budgets)+'<h3>本次目标时序</h3>'+timeline(row,scale,fs,'target')+reference_html+(timeline(ref,scale,[],'baseline') if ref else '')+
            '<div class="startup-timeline-legend"><span style="--c:#c63d35">差异片段</span><span style="--c:#2f6fed">目标执行阶段</span>'+
            '<span style="--c:#a9b4c2">基线执行阶段</span><span style="--c:#9a6518">关键依赖线程／同步等待</span><span style="--c:#e4e9f0">未定位片段</span>'+
            '<span class="milestone-key">响应／首帧／内容加载完成</span></div>'+
            '<h3>根因详情</h3><p data-startup-problem-status hidden aria-live="polite"></p>'+cause_panels+supplementary_evidence(row)+_startup_followup_html(row)+
            '<details><summary>统计基线明细</summary>'+
            ((table(['差异工作','线程','本次目标','基线组均值','增加时长'],local_rows[3:]) if len(local_rows)>3 else '')
                if result.get('population_summaries') else table(['差异工作','位置','本次目标','统计基线','差值','对照口径'],local_rows))+'</details></article>')
    details.append('<article><h2>基线启动来源</h2>'+table(['应用','启动次数','数据来源','首帧耗时'],[
        [e(r['application_name']),e(labels[(r['trace_id'],r['startup_id'])]),source_label(r,result.get('synthetic',False)),
         fmt(r['durations_ms'].get('first_frame'),' ms')] for r in baselines])+
        ''.join(_startup_followup_html(r,labels[(r['trace_id'],r['startup_id'])])
                for r in baselines if r.get('startup_agent_followup'))+'</article>')
    return _render_page(result,overview,findings,details)


def _startup_followup_html(row,label=None):
    followup=row.get('startup_agent_followup')
    if not followup:return ''
    questions=[]
    for question in followup['questions']:
        intervals='、'.join('%s–%s ns'%(start,end) for start,end in question['intervals_ns'])
        questions.append([e(question['id']),e(question['title']),e(intervals)])
    answer=('<p>调查失败 · '+e(followup['error'])+'</p>' if followup['status']=='failed' else
            '<pre style="white-space:pre-wrap;overflow-wrap:anywhere">'+e(followup['answer'])+'</pre>')
    return ('<section><h3>codrax agent 补充调查'+(' · '+e(label) if label else '')+'</h3>'+
            table(['问题编号','待确认问题','Trace 时间区间'],questions)+answer+'</section>')


def _paired_startup_html(row):
    comparison=row.get('startup_comparison')
    if not comparison:return ''
    investigation=comparison.get('investigation') or {}
    causes=investigation.get('causes') or []
    if causes:
        entries=[]
        for cause in causes:
            markers=cause.get('trace_markers') or []
            attrs=''
            if markers and row.get('start_us') is not None:
                lo=(min(m['start_ns'] for m in markers)/1000-row['start_us'])/1000
                hi=(max(m['end_ns'] for m in markers)/1000-row['start_us'])/1000
                attrs=(' data-startup-cause-title="'+e(cause['root_cause'])+
                       '" data-startup-cause-impact="'+str(cause['impact_duration_ms'])+
                       '" data-startup-problem-start="'+str(lo)+'" data-startup-problem-end="'+str(hi)+'"')
            entries.append('<details'+attrs+'><summary>'+e(cause['root_cause'])+' · '+fmt(cause['impact_duration_ms'],' ms')+
                '</summary><p>'+e(cause['evidence'])+'</p><p class="sub">涉及阶段：'+
                e('、'.join(LABELS.get(s,s) for s in cause.get('stages') or []) or '完整启动区间')+'</p></details>')
        content=''.join(entries)
        if investigation.get('status')=='partial':
            content+='<p class="sub">已解释增加 '+fmt(investigation.get('explained_ns',0)/1e6,' ms')+'；其余 '+fmt(investigation.get('unexplained_ns',0)/1e6,' ms')+' 尚未确认根因。</p>'
    else:
        reasons={'ambiguous_startup_identity':'存在多个同身份基线，保留组统计，不强行逐次配对。',
                 'incompatible_startup_boundaries':'两侧启动边界口径不一致，不能进行确定性差异调查。',
                 'raw_startup_facts_unavailable':'缺少双侧原始事实，不能进行确定性差异调查。',
                 'startup_comparison_query_budget':'本次调查预算未覆盖启动差异取证。',
                 'startup_comparison_query_failed':'双侧差异取证未完成。'}
        status=investigation.get('status')
        text=('目标启动没有耗时增加。' if status=='no_regression' else
              '耗时增量不足以形成主要差异根因。' if status=='no_material_regression' else
              reasons.get(comparison.get('reason'),'当前证据不能解释启动耗时差异。'))
        content='<p class="sub">'+e(text)+'</p>'
    return '<h3>启动差异调查</h3>'+content


def _population_html(group,anchors,problems=(),labels=None,synthetic=False):
    """Statistical stages and recurrence, visibly separate from real traces."""
    colors=['#537bb5','#6375aa','#688c97','#5f947d','#9b875e','#a06d78','#828ca0','#6e89b1']
    stages=group['stages']
    maximum=max([sum(s[side+'_ms'] or 0 for s in stages) for side in ('target','baseline')]+[1])
    ribbons=[]
    for side,label in [('baseline','基线'),('target','目标')]:
        if not group[side+'_count']:continue
        pieces=[]
        for index,s in enumerate(stages):
            value=s[side+'_ms']
            if value is None or value<=0:continue
            pieces.append('<span style="width:%.4f%%;background:%s" title="%s：%s ms">%s</span>' %
                (100*value/maximum,colors[index%len(colors)],e(s['stage']),fmt(value),
                 e(s['stage']) if value/maximum>=.12 else ''))
        ribbons.append('<div class="population-flow-row"><span>'+label+'</span><div class="population-flow">'+''.join(pieces)+'</div></div>')
    scope=' · '.join(e(group[k]) for k in ('test_case_name','operation_name') if group.get(k))
    core=group['repeated_problems'][:3]
    core_rows=[]
    for p in core:
        canonical=next((item for item in problems if item['application_name']==group['application_name'] and
            item['path']==p['path'] and item['thread_name']==p['thread_name'] and item['state']==p['state'] and item['affected']==p['affected']),None)
        title=('<a href="#'+canonical['id']+'">'+e(p['title'])+'</a>') if canonical else e(p['title'])
        core_rows.append([title,'<b class="bad">'+str(p['affected_count'])+'/'+str(p['target_samples'])+' 次</b>',
            '<b class="bad">+'+fmt(p['delta_ms'],' ms')+'</b>',fmt(p['minimum_ms'])+'～'+fmt(p['maximum_ms'],' ms')])
    html=('<h3>主要共性问题</h3>'+table(['具体工作','增加的目标启动','增加中位数（对比基线均值）','增加范围'],core_rows)) if core_rows else ''
    html+='<h3>批量启动流程 · '+KINDS[group['startup_type']]+'启动</h3>'
    if scope:html+='<p class="sub">'+scope+'</p>'
    html+='<p class="sub">各流程独立统计中位数（非单次启动时序） · 目标 '+str(group['target_count'])+' 次 · 基线 '+str(group['baseline_count'])+' 次</p>'+''.join(ribbons)
    html+=table(['流程阶段','基线中位数','目标中位数','差值','目标／基线样本数'],[
        ['<span style="color:'+colors[i%len(colors)]+'">●</span> '+e(s['stage']),fmt(s['baseline_ms'],' ms'),fmt(s['target_ms'],' ms'),
         '<b class="bad">+'+fmt(s['delta_ms'],' ms')+'</b>' if s['delta_ms'] is not None and s['delta_ms']>0 else fmt(s['delta_ms'],' ms'),
         str(s['target_samples'])+'／'+str(s['baseline_samples'])] for i,s in enumerate(stages)])
    representative=group.get('representative_target')
    if representative and (representative['trace_id'],representative['startup_id']) in anchors:
        html+='<div class="links"><a href="#'+anchors[(representative['trace_id'],representative['startup_id'])]+'">查看接近目标中位数的启动'+('样本' if synthetic else '记录')+'</a></div>'
    return html


def _render_page(result,overview,findings,details,single=False):
    from .output_branding import watermark_html
    return watermark_html(_render_page_content(result,overview,findings,details,single))


def _render_page_content(result,overview,findings,details,single=False):
    from .vnext.application_checks import application_checks
    notices=''.join('<aside role="note" data-application-check="'+e(check['status'])+'"><p>'+e(check['message'])+'</p></aside>'
        for check in application_checks(result))
    errors = result.get('errors',[])
    failures = '<article><h2>未完成分析</h2>'+table(['位置','错误'],[[e(x.get('startup_id',x.get('trace_path',''))),e(x['error'])] for x in errors])+'</article>' if errors else ''
    import sys
    source_static=Path(__file__).resolve().parents[2]/'static'
    assets=source_static if source_static.is_dir() else Path(sys.prefix)/'static'
    shared_css = (assets/'report.css').read_text(encoding='utf-8')
    viewer=(assets/'frame_trace_evidence.js').read_text(encoding='utf-8')
    views={}
    paired_baselines={}
    for target in result['startups']:
        comparison=target.get('startup_comparison') or {}
        if comparison.get('status')=='paired':
            paired_baselines[(comparison.get('baseline_trace_id'),comparison.get('baseline_startup_id'))]=comparison.get('causes') or []
    for row in result['startups']:
        if not row.get('trace_view'):continue
        view=startup_focus_evidence(row,startup_report_view(row))
        causes=((row.get('startup_comparison') or {}).get('causes') or [] if row['side']=='target' else
                paired_baselines.get((row['trace_id'],row['startup_id']),[]))
        view=startup_pair_evidence(row,view,causes,baseline=row['side']=='baseline')
        phase_data=startup_phase_data(row,view.get('end_ns',row['start_us']*1000+view['duration_ms']*1e6)/1000)
        offset=(row['start_us']*1000-view.get('start_ns',row['start_us']*1000))/1e6
        phase_data['overview_phases']=[dict(p,start_ms=p['start_ms']+offset,end_ms=p['end_ms']+offset)
                                       for p in phase_data['overview_phases']]
        views[str(row['trace_id'])+':'+str(row['startup_id'])]=dict(trace_evidence=dict(
            title='启动关键线程时序',description='',single_group=single,startup=True,
            target=dict(view,comparison_side=row['side'],**phase_data)))
    navigation=(assets/'startup_navigation.js').read_text(encoding='utf-8')
    trace_script='<script>'+viewer+'\nconst startupViews='+json.dumps(views,ensure_ascii=False).replace('<','\\u003c')+';document.querySelectorAll("[data-startup-trace]").forEach(node=>{node.innerHTML=PerfSageFrameTraceEvidence.render(startupViews[node.dataset.startupTrace]);});\n'+navigation+'</script>'
    startup_css = """
.startup-report{font-size:13px;line-height:1.6}
.startup-report a{color:var(--primary);text-decoration:none}
.startup-report article{background:var(--panel-bg);border:1px solid var(--border);border-radius:var(--radius);box-shadow:var(--shadow);padding:20px;margin-bottom:18px;scroll-margin-top:80px}
.startup-report h2{margin:0 0 8px;font-size:18px;color:var(--text-strong)}
.startup-report h3{margin:24px 0 16px;font-size:20px;color:var(--text-strong)}
.startup-report .sub{color:var(--text-muted);font-size:13px;margin:4px 0 14px}
.startup-report .two{display:grid;grid-template-columns:1.5fr 1fr;gap:18px}
.startup-report .data-table{min-width:0}
.startup-detail-layout{display:grid;grid-template-columns:220px minmax(0,1fr);gap:18px;align-items:start}
.startup-instance-nav{position:sticky;top:80px;max-height:calc(100vh - 100px);overflow:auto;background:var(--panel-bg);border:1px solid var(--border);border-radius:var(--radius);padding:12px}
.startup-instance-nav a{display:block;padding:10px;border-radius:6px;overflow-wrap:anywhere;color:var(--text-strong)}
.startup-instance-nav a[aria-current="true"]{background:var(--target-soft);color:var(--primary)}
.startup-report [hidden]{display:none!important}
.startup-report .headline{display:flex;justify-content:space-between;gap:16px}
.startup-report .badge{white-space:nowrap;background:var(--danger-soft);color:var(--danger-text);border-radius:999px;padding:5px 9px;font-size:12px}
.startup-report b.bad{color:var(--danger-text);font-size:inherit}
.startup-report .links{display:flex;flex-wrap:wrap;gap:12px;margin-top:14px}
.startup-focus-options{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0 14px}
.startup-focus-button{font:inherit;color:var(--text-strong);background:var(--panel-bg);border:1px solid var(--border);border-radius:6px;padding:6px 10px;cursor:pointer;text-align:left}
.startup-focus-button[aria-pressed="true"]{border-color:var(--primary);color:var(--primary)}
.startup-stage-picker{display:grid;grid-template-columns:max-content minmax(0,1fr);align-items:center;gap:10px;font-size:13px;margin:8px 0;white-space:nowrap;min-width:0}
.startup-stage-picker select{font:inherit;min-width:0;width:100%;box-sizing:border-box;padding:4px 8px;color:var(--text-strong);background:var(--panel-bg);border:1px solid var(--border);border-radius:4px}
.startup-stage-detail{font-size:13px;color:var(--text-strong);margin:8px 0;overflow-wrap:anywhere}
.startup-phase-status{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:12px 0}
.startup-phase-status>div{border:1px solid var(--border);border-radius:6px;padding:10px 12px;display:flex;justify-content:space-between;gap:8px;font-size:13px}
.startup-report .timeline{border:1px solid var(--border);border-radius:10px;margin:12px 0;padding:14px;background:var(--target-soft)}
.startup-report .timeline.baseline{background:var(--baseline-soft)}
.startup-report .startup-timeline-scroll{overflow-x:auto;margin-top:12px}
.startup-report .timeline svg{display:block;width:100%;min-width:1050px;height:auto;font-size:11px}
.startup-report .track-label,.startup-report .milestone-label{fill:var(--text-muted)}
.startup-report .startup-timeline-legend{display:flex;flex-wrap:wrap;align-items:center;gap:8px 18px;width:100%;height:auto;font-size:12px;line-height:20px;color:var(--text-muted);margin:14px 0 18px}
.startup-report .startup-timeline-legend>span{display:inline-flex;align-items:center;gap:6px;max-width:100%}
.startup-report .startup-timeline-legend>span:before{content:"";display:inline-block;flex-shrink:0;width:10px;height:10px;background:var(--c)}
.startup-report .startup-timeline-legend .milestone-key:before{height:0;border-top:1px dashed var(--text-muted);width:18px;background:none}
.startup-report .evidence{color:var(--danger-text)}
.startup-report .summary-bars{margin:12px 0 22px}
.startup-report .summary-bars div{display:flex;align-items:center;gap:12px;margin:8px 0}
.startup-report .summary-bars i{display:block;height:10px;border-radius:999px}
.startup-report .summary-bars span{min-width:30px}
.startup-report .summary-bars strong{font-size:13px}
.startup-report .population-flow-row{display:flex;align-items:center;gap:10px;margin:12px 0;font-size:13px}
.startup-report .population-flow-row>span{width:32px;flex-shrink:0}
.startup-report .population-flow{display:flex;flex:1;height:36px;overflow:hidden;border-radius:6px;background:var(--panel-bg)}
.startup-report .population-flow>span{display:flex;align-items:center;justify-content:center;overflow:hidden;color:white;font-size:12px;white-space:nowrap;box-shadow:inset -1px 0 0 #ffffff55}
.startup-report section{scroll-margin-top:80px}
@media(max-width:760px){.startup-report .two{grid-template-columns:1fr}.startup-report .headline{display:block}.startup-report .top-nav{flex-wrap:wrap}}
@media(max-width:760px){.startup-detail-layout{grid-template-columns:1fr}.startup-instance-nav{position:static;max-height:220px}}
"""
    platforms={r.get('platform','aosp') for r in result['startups']}
    sample = '模拟数据样例' if result.get('synthetic') else '鸿蒙应用启动分析' if platforms=={'harmony'} else 'Android / 鸿蒙应用启动分析' if 'harmony' in platforms else 'Android 启动分析'
    if not result.get('synthetic') and (result.get('selected_startup_platform')=='guest' or
            result['startups'] and all(r.get('application_environment')=='guest' for r in result['startups'])):
        sample='卓易通应用启动分析'
    elif not result.get('synthetic') and result.get('selected_startup_platform')=='auto':
        names={'harmony':'鸿蒙','guest':'卓易通','aosp':'安卓','unknown':'平台待核实'}
        detected={row.get('application_environment', row.get('platform','unknown')) for row in result['startups']}
        sample=' / '.join(label for key,label in names.items() if key in detected) or '自动识别应用平台'
        sample+='启动分析'
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>codrax workbench 分析报告</title><style>'+shared_css+startup_css+'</style></head>'
            '<body class="startup-report"><div class="app-shell"><header class="top-nav">'
            '<div class="brand"><span class="brand-mark"></span><div><div class="brand-title">codrax workbench 分析报告</div>'
            '<div class="brand-subtitle">'+sample+'</div></div></div>'
            '<nav class="tabs" aria-label="报告页面"><button type="button" class="tab active" data-page-target="overview" aria-current="page">总览</button>'
            '<button type="button" class="tab" data-page-target="issues">问题清单</button><button type="button" class="tab" data-page-target="details">启动详情</button></nav></header>'
            '<main class="page-container"><div class="page-heading"><h1>codrax workbench 分析报告</h1></div>'
            '<section id="overview" class="report-page active"><h3>总览</h3>'+notices+''.join(overview)+failures+
            '</section><section id="issues" class="report-page"><h3>问题清单</h3>'+
            (''.join(findings) or ('<article>未提取到具体耗时工作</article>' if single else '<article>未发现达到当前阈值的差异</article>'))+
            '</section><section id="details" class="report-page"><h3>每次启动详情</h3><div class="startup-detail-layout"><nav class="startup-instance-nav" aria-label="每次启动" data-startup-instance-nav></nav><div>'+''.join(details)+
            '</div></div></section></main></div>'+trace_script+'</body></html>')
