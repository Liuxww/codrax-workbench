"""Explain measured directions from database facts before requesting raw trees.

Flat function/blocker statistics remain flat: they cannot prove call order,
preemption, a wakeup edge, redundant work, or a critical-path saving.
"""
from collections import defaultdict
from copy import deepcopy

from .analysis_directions import valid
from .analysis_state import fingerprint
from .diagnosis_orchestrator import _frame_key
from .problem_impact import estimate_impact


def load_statistics(hypotheses, reader, data):
    requests=defaultdict(set)
    for hypothesis in hypotheses:
        fact=hypothesis.get('evidence_plan',{}).get('fact_type')
        if fact:
            requests[fact].update(hypothesis['impact_candidate_frame_keys'])
    for fact,keys in requests.items():
        stats=reader.function_statistics if fact=='frame_call_tree' else reader.blocking_statistics
        if stats is None: continue
        items=[]
        for key in sorted(keys & data['target_jank_keys']):
            if ('target',key) in stats.results: continue
            row=data['target_by_key'][key]
            items.append((dict(trace_path_id=str(row['trace_path_id']),function_name=str(row['function_name'])),row))
        stats.read_many('target',items)


def _covers(part, whole, tolerance):
    # Never sum inclusive nested functions or multiple, possibly overlapping waits.
    return (valid(part) and valid(whole) and whole>0 and part<=whole+tolerance
            and part>=.9*whole and whole-part<=tolerance)


def _function_explanation(frame, result, tolerance):
    main,render=frame.get('running_time'),frame.get('rt_running_time')
    if not valid(main) or not valid(render):
        return None,'frame_thread_running_incomplete'
    total=main+render
    generic={'unknown','未知','doframe','drawframe','performtraversals','measure','layout','draw'}
    candidates=[]
    for row in result.get('frame_func_info',[]):
        name=row['function_name'].strip()
        leaf=name.replace('::','.').replace('#','.').split('.')[-1].split('(')[0].lower()
        running,elapsed=row.get('running_time'),row.get('total_time')
        if leaf in generic or name==frame.get('function_name'): continue
        if (not valid(elapsed) or not valid(running) or elapsed<running
                or not _covers(running,total,tolerance)):
            continue
        # CPU-running statistics explain work, not a function dominated by waiting.
        if elapsed-running>tolerance: continue
        candidates.append(dict(name=name,kind='function_running',value_ms=running,
            scope_cost_ms=total,profile=dict(total_ms=elapsed,count=row.get('cnt'),running_ms=running)))
    if len(candidates)!=1:
        return None,'function_attribution_ambiguous' if candidates else 'function_does_not_explain_running'
    return candidates[0],'function_running_accounts_for_work'


def _blocking_explanation(frame, result, metric, tolerance):
    sleep=frame.get(metric)
    # Mixed main/render statistics do not identify which wait they describe.
    other='sleep_time' if metric=='rt_sleep_time' else 'rt_sleep_time'
    if not valid(frame.get(other)) or frame[other]>tolerance:
        return None,'waiter_thread_ambiguous'
    candidates=[]
    for row in result.get('blocking_threads',[]):
        cost=row.get('cost')
        if not _covers(cost,sleep,tolerance): continue
        states={k:row.get(k) for k in ('running_time','runnable_time','sleep_time','d_time')}
        if not all(valid(v) for v in states.values()): continue
        if abs(sum(states.values())-cost)>tolerance: continue
        for field,kind in (('running_time','blocker_running'),('io_time','blocker_io')):
            value=row.get(field)
            if not _covers(value,cost,tolerance): continue
            if field=='io_time' and (not valid(states['d_time']) or value>states['d_time']+tolerance): continue
            candidates.append(dict(name=row['thread_name'],kind=kind,value_ms=value,
                scope_cost_ms=sleep,profile=dict(total_ms=cost,count=row.get('cnt'),
                    running_ms=states['running_time'],io_ms=row.get('io_time'),
                    io_files=deepcopy(row.get('io_files',[])) if row.get('io_files_status')=='available' else [])))
    if len(candidates)!=1:
        return None,'blocker_attribution_ambiguous' if candidates else 'blocker_state_or_coverage_insufficient'
    return candidates[0],'blocker_state_accounts_for_wait'


def statistics_title(problem):
    info=problem['statistics_evidence']
    values=[m['statistic']['value_ms'] for m in problem['evidence']]
    fmt=lambda value:('%.2f' % value).rstrip('0').rstrip('.')
    span=fmt(min(values)) if min(values)==max(values) else fmt(min(values))+'～'+fmt(max(values))
    label={'function_running':'CPU执行耗时','blocker_running':'阻塞统计中的CPU执行耗时',
           'blocker_io':'阻塞统计中的IO等待耗时'}[info['kind']]
    return info['object']+' '+label+' '+span+' ms'


def assess_statistics(hypotheses, reader, data, mode, tolerance=1.0):
    details={_frame_key(r):r for r in data['target_jank']}
    findings={}; decisions=[]; pending=[]; seen_requests=set(); pending_requests=set()
    populations=defaultdict(set)
    for hypothesis in hypotheses:
        fact=hypothesis.get('evidence_plan',{}).get('fact_type')
        if not fact:
            pending.append(hypothesis); continue
        metric=(hypothesis.get('direction_evidence') or {}).get('metric')
        family='work' if metric in ('running_time','rt_running_time') else 'blocking'
        population=fingerprint([hypothesis['scope'],family])
        populations[population].update(hypothesis['impact_candidate_frame_keys'])
        stats=reader.function_statistics if fact=='frame_call_tree' else reader.blocking_statistics
        remaining=[]
        for key in hypothesis['impact_candidate_frame_keys']:
            seen_requests.add((key,fact))
            frame=dict(data['target_by_key'][key],**{k:v for k,v in details.get(key,{}).items() if v is not None})
            result=stats.results.get(('target',key),{}) if stats is not None else {}
            explanation=None
            if result.get('status')!='available':
                reason='statistics_'+result.get('status','unavailable')
            elif metric in ('running_time','rt_running_time'):
                explanation,reason=_function_explanation(frame,result,tolerance)
            elif metric in ('sleep_time','rt_sleep_time'):
                explanation,reason=_blocking_explanation(frame,result,metric,tolerance)
            else:
                # Resource co-occurrence, supply/priority, IO counts and timing
                # patterns alone cannot identify the missing causal relationship.
                reason='relationship_or_timing_evidence_required'
            decisions.append(dict(hypothesis_id=hypothesis['hypothesis_id'],frame_key=key,
                fact_type=fact,metric=metric,status='explained' if explanation else 'needs_trace',reason=reason))
            if explanation is None:
                remaining.append(key); pending_requests.add((key,fact)); continue
            scope=hypothesis['scope']
            identity=fingerprint(['statistics_explanation_v1',scope,explanation['kind'],explanation['name']])
            item=findings.setdefault(identity,dict(problem_id=identity,scope=deepcopy(scope),
                result_type='phenomenon',evidence_basis='database_statistics',root_causes=[],
                statistics_evidence=dict(kind=explanation['kind'],object=explanation['name'],
                    source='database',critical_path_confirmed=False,causal_claim=False),evidence=[],
                single_dataset_evidence=dict(kind=explanation['kind'],examples=[]),
                diagnosis_status='explained_at_statistics_scope',stop_reason='existing_statistics_sufficient',
                unknown_frame_keys=[],_population=population))
            if not any(e['frame_key']==key for e in item['evidence']):
                item['evidence'].append(dict(frame_key=key,signature=['statistic',explanation['kind'],explanation['name']],
                    value_us=explanation['value_ms']*1000,statistic=explanation,observed_profile=explanation['profile']))
        if remaining:
            item=dict(hypothesis,impact_candidate_frame_keys=remaining,
                      query_frame_keys=[k for k in hypothesis.get('query_frame_keys',[]) if k in set(remaining)])
            if item.get('direction_evidence'):
                item['direction_evidence']=dict(item['direction_evidence'],measurements=[m for m in
                    item['direction_evidence']['measurements'] if m['frame_key'] in set(remaining)])
            pending.append(item)
    for item in findings.values():
        keys=sorted(e['frame_key'] for e in item['evidence'])
        candidates=sorted(populations[item.pop('_population')])
        unknown=sorted(set(candidates)-set(keys))
        item['unknown_frame_keys']=unknown
        item['title']=statistics_title(item)
        item['impact']=estimate_impact(keys,[],mode)  # Aggregates do not prove serial savings.
        item['affected_jank_frames']=len(keys)
        item['single_dataset_evidence']['examples']=[dict(frame_key=e['frame_key'],profile=e['observed_profile']) for e in item['evidence'][:3]]
        name=item['statistics_evidence']['object']; kind=item['statistics_evidence']['kind']
        item['action']=('检查%s处理的数据量和重复输入；可复用的计算结果优先缓存，非必要工作移出绘帧路径。' % name
            if kind=='function_running' else '检查%s返回前执行的CPU任务，将不影响返回结果的计算移至返回后处理。' % name
            if kind=='blocker_running' else '检查%s等待的IO请求，优先消除重复访问，并评估缓存或异步读取。' % name)
        if kind=='blocker_io':
            files=sorted({f['file_name'] for e in item['evidence'] for f in e['observed_profile'].get('io_files',[])})
            if files:
                item['action']='核查%s对%s的访问及重复请求；文件访问记录本身不等于磁盘IO耗时。' % (name,'、'.join(files[:3]))
        item['verification']=dict(basis='per_frame_database_measurements',hit_frame_keys=keys,
            candidate_frame_keys=candidates,candidate_frame_count=len(candidates),negative_frame_keys=[],unknown_frame_keys=unknown,
            complete=not unknown,causal_claim=False)
    # A second unanswered question on the same tree prevents closing that request.
    closed=sorted(seen_requests-pending_requests)
    return dict(hypotheses=pending,findings=list(findings.values()),decisions=decisions,closed_requests=closed)
