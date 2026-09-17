"""Describe verified dependency changes without inferring locks or priority inversion."""
from collections import defaultdict
from .progressive_facts import validate_wakeup_tree, SCHEDULER_STATES
from .analysis_state import fingerprint
from .problem_impact import estimate_impact


def dependency_profile(record, signature):
    if not record or not record.get('complete'):
        return None
    if record.get('status')=='empty':
        return dict(present=False, count=0, duration_ms=0, states_ms=None)
    if record.get('status')!='available' or len(record.get('raw_facts',[]))!=1:
        return None
    selected=[]
    def visit(node,parent):
        name=node['canonical_thread_name']['template']
        if (parent,name)==tuple(signature[1:]): selected.append(node)
        for child in node['children']: visit(child,name)
    for root in validate_wakeup_tree(record['raw_facts'][0])['roots']:
        visit(root,'<frame_root>')
    if not selected:
        return dict(present=False,count=0,duration_ms=0,states_ms=None)
    # Repeated representations of the same thread/time must not inflate statistics.
    intervals=defaultdict(list)
    for node in selected:
        intervals[str(node['thread_id'])].append((node['dependency_start_time_us'],node['dependency_end_time_us']))
    for items in intervals.values():
        items.sort()
        if any(b[0]<a[1] for a,b in zip(items,items[1:])):
            return None
    states={s:0.0 for s in SCHEDULER_STATES}
    complete=True
    total=0
    for node in selected:
        start,end=node['dependency_start_time_us'],node['dependency_end_time_us']
        total+=end-start
        cursor=start
        for item in node['scheduler_slices']:
            a=max(start,item['start_time_us'])
            b=min(end,item['start_time_us']+item['duration_us'])
            if b<=a: continue
            if abs(a-cursor)>1e-6: complete=False
            cursor=b
            states[item['state']]+=(b-a)/1000
        if abs(cursor-end)>1e-6: complete=False
    return dict(present=True,count=len(selected),duration_ms=total/1000,
                states_ms=states if complete else None,
                thread_names=sorted({n['canonical_thread_name']['raw'] for n in selected}),
                upstream_threads=sorted({c['canonical_thread_name']['raw'] for n in selected for c in n['children']}))


def compare_dependencies(target, baseline):
    if target is None or baseline is None:
        return dict(kind='insufficient_evidence',target=target,baseline=baseline)
    if target['present'] and not baseline['present']:
        return dict(kind='new_dependency',target=target,baseline=baseline)
    kinds=[]
    if target['count']>baseline['count']: kinds.append('more_waits')
    deltas=None
    if target['states_ms'] is not None and baseline['states_ms'] is not None:
        deltas={s:target['states_ms'][s]-baseline['states_ms'][s] for s in sorted(SCHEDULER_STATES)}
        kinds += [s+'_increase' for s,d in deltas.items() if d>1e-6]
    return dict(kind='+'.join(kinds) or 'duration_change_unexplained',target=target,baseline=baseline,
                state_delta_ms=deltas,causal_claim=False)


LABELS={'new_dependency':'新增等待依赖','more_waits':'等待次数增加',
        'running_increase':'依赖线程执行增加','runnable_increase':'依赖线程等待CPU增加',
        'sleep_increase':'依赖线程Sleep等待增加','d_increase':'依赖线程D状态增加',
        'io_increase':'依赖线程IO状态增加','insufficient_evidence':'等待增加，明细不足',
        'duration_change_unexplained':'等待增加，尚不能解释其构成'}


def enrich_wait_findings(problems,reader,data,mode):
    if mode!='difference': return problems
    output=[]
    for problem in problems:
        evidence=problem.get('evidence',[])
        if not evidence or evidence[0]['signature'][0]!='wait':
            output.append(problem); continue
        signature=evidence[0]['signature']
        grouped=defaultdict(list)
        for measurement in evidence:
            key=measurement['frame_key']
            match=data['matches'].get(key)
            target=dependency_profile(reader._cache.get(('target',key,'frame_wakeup_tree')),signature)
            baseline=dependency_profile(reader._cache.get(('baseline',match['baseline_frame_key'],'frame_wakeup_tree')),signature) if match else None
            change=compare_dependencies(target,baseline)
            grouped[change['kind']].append(dict(measurement,wait_change=change))
        for kind,members in grouped.items():
            item=dict(problem)
            keys=[m['frame_key'] for m in members]
            item.update(problem_id=fingerprint([problem['problem_id'],'wait_v1',kind]),
                title=signature[1]+'等待'+signature[2]+'：'+'、'.join(LABELS[k] for k in kind.split('+')),
                evidence=members,impact=estimate_impact(keys,[],mode),affected_jank_frames=len(keys),
                wait_change_evidence={'kind':kind,'example_pairs':[dict(frame_key=m['frame_key'],**m['wait_change']) for m in members[:3]]},
                parent_feature_id=problem['problem_id'],result_type='phenomenon',root_causes=[])
            actions=[]
            if kind=='new_dependency':
                actions.append('检查%s新增等待%s的调用位置及返回值用途，确认新增同步依赖是否必要。' % tuple(signature[1:]))
            if 'more_waits' in kind:
                actions.append('检查向%s重复提交的任务是否使用相同输入，是否能够合并重复请求。' % signature[2])
            if 'running_increase' in kind:
                actions.append('检查%s在阻塞区间处理的任务量和重复计算，将与本次返回结果无关的工作移出同步返回路径。' % signature[2])
            if 'runnable_increase' in kind:
                actions.append('检查%s等待CPU时的竞争线程和CPU亲和性配置，优先评估将同一时段的非关键任务延后执行。' % signature[2])
            if 'io_increase' in kind:
                actions.append('检查%s阻塞区间内的具体文件访问及重复读取，确认后再对可复用内容增加缓存。' % signature[2])
            if 'sleep_increase' in kind or 'd_increase' in kind:
                upstream=sorted({name for m in members for name in (m['wait_change'].get('target') or {}).get('upstream_threads',[])})
                if upstream:
                    actions.append('检查%s等待%s返回的具体任务，确认返回条件中是否包含本帧不需要的处理。' % (signature[2],'、'.join(upstream)))
            item['action']=' '.join(actions) or None
            if item.get('verification'):
                item['parent_verification']=item.pop('verification')
            output.append(item)
    return output
