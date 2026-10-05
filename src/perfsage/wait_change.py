"""Describe verified dependency changes without inferring locks or priority inversion."""
from collections import defaultdict
from .progressive_facts import validate_wakeup_tree, SCHEDULER_STATES
from .analysis_state import fingerprint
from .problem_impact import estimate_impact
from .feature_verification import subtype_verification
from .analysis.provider_wait import (_thread_values, _top_values, _upstream_owner,
                                     analyze_dependency_states, _wait_explanation)


def _node_state_profile(node):
    """Return measured state totals for one dependency node, without invention."""
    start,end=node['dependency_start_time_us'],node['dependency_end_time_us']
    local=defaultdict(float); cursor=start; complete=bool(node['scheduler_slices'])
    for item in node['scheduler_slices']:
        a=max(start,item['start_time_us'])
        b=min(end,item['start_time_us']+item['duration_us'])
        if b<=a: continue
        if abs(a-cursor)>1e-6: complete=False
        cursor=b; local[item['state']]+=(b-a)/1000
    if abs(cursor-end)>1e-6: complete=False
    if not complete:
        totals=node.get('scheduler_totals_us',{})
        if sum(totals.values())<=end-start+1e-6:
            local=defaultdict(float,{state:value/1000 for state,value in totals.items()})
        else:
            local=defaultdict(float)
    return dict(thread_name=node['canonical_thread_name']['raw'],thread_id=node['thread_id'],
        start_time_us=start,end_time_us=end,
        duration_ms=(end-start)/1000,states_ms=dict(local),
        children=[_node_state_profile(child) for child in node['children']])


def _system_frame(data, side, frame_key, reader=None):
    observation={'values':[]}
    for item in data.get('system_observations',[]):
        if item.get('side')==side and item.get('frame_key')==frame_key:
            observation=dict(item,values=list(item.get('values',[])))
            break
    statistics=getattr(reader,'blocking_statistics',None)
    result=statistics.results.get((side,frame_key),{}) if statistics is not None else {}
    for row in result.get('blocking_threads',[]):
        if row.get('io_files_status') not in ('available','empty'): continue
        for file in row.get('io_files',[]):
            observation['values'].append(dict(kind='io',name=file['file_name'],value=file['access_count'],
                thread_name=row['thread_name'],thread_id=row.get('thread_id'),source='blocking_statistics'))
    return observation


def dependency_profile(record, signature):
    if not record or not record.get('complete'):
        return None
    if record.get('status')=='empty':
        return dict(present=False, count=0, duration_ms=0, states_ms=None)
    if record.get('status')!='available' or len(record.get('raw_facts',[]))!=1:
        return None
    selected=[]
    direct=[]
    def visit(node,parent,depth=0):
        name=node['canonical_thread_name']['template']
        if (parent,name)==tuple(signature[1:]):
            selected.append(node)
            direct.append(depth==1)
        for child in node['children']: visit(child,name,depth+1)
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
    known=set(SCHEDULER_STATES)
    bases=set()
    total=0
    for node in selected:
        start,end=node['dependency_start_time_us'],node['dependency_end_time_us']
        total+=end-start
        cursor=start
        local={s:0.0 for s in SCHEDULER_STATES}
        complete=True
        for item in node['scheduler_slices']:
            a=max(start,item['start_time_us'])
            b=min(end,item['start_time_us']+item['duration_us'])
            if b<=a: continue
            if abs(a-cursor)>1e-6: complete=False
            cursor=b
            local[item['state']]+=(b-a)/1000
        if abs(cursor-end)>1e-6: complete=False
        if complete:
            bases.add('scheduler_slices')
        else:
            totals=node.get('scheduler_totals_us',{})
            # Totals cover this exact dependency interval. Partial state sets are
            # usable individually; an omitted state is never inferred as zero.
            if sum(totals.values()) > end-start+1e-6:
                totals={}
            local={s:v/1000 for s,v in totals.items()}
            bases.add('interval_totals' if local else 'unavailable')
        known.intersection_update(local)
        for state,value in local.items(): states[state]+=value
    return dict(present=True,count=len(selected),duration_ms=total/1000,
                direct_frame_dependency=all(direct),
                states_ms={s:states[s] for s in sorted(known)} if known else None,
                state_basis=sorted(bases),
                node_profiles=[_node_state_profile(n) for n in selected],
                thread_names=sorted({n['canonical_thread_name']['raw'] for n in selected}),
                upstream_threads=sorted({c['canonical_thread_name']['raw'] for n in selected for c in n['children']}),
                upstream_profiles=[_node_state_profile(c) for n in selected for c in n['children']])


def compare_dependencies(target, baseline):
    if target is None or baseline is None:
        return dict(kind='insufficient_evidence',target=target,baseline=baseline)
    if target['present'] and not baseline['present']:
        return dict(kind='new_dependency',target=target,baseline=baseline)
    kinds=[]
    if target['count']>baseline['count']: kinds.append('more_waits')
    deltas=None
    if target['states_ms'] is not None and baseline['states_ms'] is not None:
        common=set(target['states_ms']) & set(baseline['states_ms'])
        deltas={s:target['states_ms'][s]-baseline['states_ms'][s] for s in sorted(common)}
        kinds += [s+'_increase' for s,d in deltas.items() if d>1e-6]
    return dict(kind='+'.join(kinds) or 'duration_change_unexplained',target=target,baseline=baseline,
                state_delta_ms=deltas,causal_claim=False)


LABELS={'new_dependency':'新增等待依赖','more_waits':'等待次数增加',
        'running_increase':'依赖线程执行增加','runnable_increase':'依赖线程等待CPU增加',
        'sleep_increase':'依赖线程Sleep等待增加','d_increase':'依赖线程D状态增加',
        'io_increase':'依赖线程IO状态增加','insufficient_evidence':'等待增加，明细不足',
        'duration_change_unexplained':'等待增加，尚不能解释其构成'}


def enrich_wait_findings(problems,reader,data,mode):
    if mode not in {'difference','target'}: return problems
    target_only=mode=='target'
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
            if target_only:
                states=(target or {}).get('states_ms') or {}
                parts=[s+'_increase' for s,v in states.items() if v>=1]
                change=dict(kind='+'.join(parts) or 'insufficient_evidence',target=target,baseline=None,
                    basis='target_dependency_interval',causal_claim=False)
            frame=data.get('target_by_key',{}).get(key,{})
            parts=change['kind'].split('+')
            # Running, Runnable and Sleep increases are different mechanisms.
            # Keeping a combined label prevents each branch from being followed
            # to its own owner, so emit one diagnosable finding per direction.
            for part in parts:
                atomic=dict(change,kind=part)
                explanation=_wait_explanation(part,change.get('target') or {},
                    _system_frame(data,'target',key,reader),str(frame.get('process_name') or frame.get('app_name') or ''),
                    signature[1])
                identity=fingerprint([explanation.get('threads',[]),
                    sorted(v['thread'] for v in explanation.get('competitors',[])),
                    explanation.get('io_files',[]),explanation.get('callers',[]),
                    [(r['path'],r['state']) for r in explanation.get('state_analysis',[])]])
                grouped[(part,explanation['code'],identity)].append(dict(measurement,wait_change=atomic,
                    wait_explanation=explanation))
        undecidable=[m['frame_key'] for (kind,_,_),ms in grouped.items() if kind=='insufficient_evidence' for m in ms]
        for (kind,_,identity),members in grouped.items():
            item=dict(problem)
            keys=[m['frame_key'] for m in members]
            contributions=[]
            for member in members:
                change=member.get('wait_change') or {}
                target_profile=change.get('target') or {}
                baseline_profile=change.get('baseline') or {}
                frame=data.get('target_by_key',{}).get(member['frame_key'],{})
                duration=frame.get('function_cost')
                target_ms=target_profile.get('duration_ms')
                baseline_ms=baseline_profile.get('duration_ms')
                # A state-specific finding cannot borrow the whole interval's
                # delta. Missing state data and nested paths remain unestimated.
                if kind.endswith('_increase'):
                    state=kind[:-len('_increase')]
                    target_ms=(target_profile.get('states_ms') or {}).get(state)
                    baseline_ms=(baseline_profile.get('states_ms') or {}).get(state)
                elif kind not in {'new_dependency','duration_change_unexplained'}:
                    target_ms=baseline_ms=None
                if not target_profile.get('direct_frame_dependency'):
                    target_ms=baseline_ms=None
                if target_only and target_ms is not None and target_ms>0:
                    contributions.append(dict(frame_key=member['frame_key'],duration_ms=duration,
                        target_ms=target_ms,confirmed_contribution=True,basis='target_direct_dependency_state'))
                    continue
                if all(isinstance(value,(int,float)) and not isinstance(value,bool)
                       for value in (duration,target_ms,baseline_ms)) and target_ms > baseline_ms:
                    contributions.append(dict(frame_key=member['frame_key'],duration_ms=duration,
                        target_ms=target_ms,baseline_ms=baseline_ms,confirmed_contribution=True,
                        basis='same_dependency_interval_measured_on_paired_frames'))
            explanation=members[0]['wait_explanation']
            if explanation['code']=='cpu_competition':
                by_name={}
                for member in members:
                    for competitor in member['wait_explanation'].get('competitors',[]):
                        name=competitor['thread']
                        if name not in by_name or competitor.get('cpu_load',0)>by_name[name].get('cpu_load',0):
                            by_name[name]=competitor
                competitors=sorted(by_name.values(),key=lambda item:-item.get('cpu_load',0))[:5]
                names='、'.join(item['thread'] for item in competitors[:3])
                more='等' if len(competitors)>3 else ''
                dependency_thread=(explanation.get('threads') or [signature[2]])[0]
                explanation=dict(explanation,competitors=competitors,
                    title='%s等待CPU增加，疑似与%s%s竞争CPU' % (dependency_thread,names,more),
                    summary='%s的Runnable时长增加；同帧%s的负载记录仅作为并发状态证据。' %
                        (dependency_thread,names))
            unresolved=explanation['code'] in {'runnable_unresolved','sleep_upstream_missing',
                'measured_wait_change','sleep_blocked_by_unknown','sleep_blocked_by_sleep'}
            suspected=explanation['code'] in {'priority_inversion','cpu_competition','dependency_running_load'}
            item.update(problem_id=fingerprint([problem['problem_id'],'wait_v3',kind,explanation['code'],identity]),
                mechanism_identity=identity,
                title=explanation.get('title') or signature[1]+'等待'+signature[2]+'：'+'、'.join(LABELS[k] for k in kind.split('+')),
                evidence=members,impact=estimate_impact(keys,contributions,'optimization' if target_only else mode),affected_jank_frames=len(keys),
                wait_change_evidence={'kind':kind,'example_pairs':[dict(frame_key=m['frame_key'],**m['wait_change']) for m in members[:3]]},
                wait_cause_evidence=dict(explanation,frame_count=len(keys),causal_claim=False),
                parent_feature_id=problem['problem_id'],result_type='phenomenon',root_causes=[],
                diagnosis_status='needs_more_evidence' if unresolved else 'suspected' if suspected else 'explained')
            actions=[]
            if kind=='new_dependency':
                actions.append('检查%s新增等待%s的调用位置及返回值用途，确认新增同步依赖是否必要。' % tuple(signature[1:]))
            if 'more_waits' in kind:
                actions.append('检查向%s重复提交的任务是否使用相同输入，是否能够合并重复请求。' % signature[2])
            if 'running_increase' in kind:
                actions.append('先核查%s在阻塞区间的运行供给，再核查Running函数、任务量和重复计算。' % signature[2])
            if 'd_increase' in kind:
                actions.append('核查%s等待的锁、持有方及内核调用；D状态本身不能证明锁阻塞，缺少锁证据时保留待确认。' % signature[2])
            if explanation['code']=='priority_inversion':
                actions.append('先缩短%s同步持有任务；若任务不可移出关键路径，再检查其调度优先级继承，避免应用关键线程等待低优先级线程。' % signature[2])
            elif explanation['code']=='cpu_competition':
                names='、'.join(v['thread'] for v in explanation.get('competitors',[])[:3])
                actions.append('优先压缩或错开%s在该帧窗口内的任务，释放CPU后复测%s的Runnable时长。' % (names,signature[2]))
            if 'io_increase' in kind:
                actions.append('检查%s阻塞区间内的具体文件访问及重复读取，确认后再对可复用内容增加缓存。' % signature[2])
            if 'sleep_increase' in kind or 'd_increase' in kind:
                upstream=sorted({name for m in members for name in (m['wait_change'].get('target') or {}).get('upstream_threads',[])})
                if upstream:
                    state=explanation.get('dominant_state')
                    owner=explanation.get('upstream',{}).get('thread_name') or '、'.join(upstream)
                    if state=='running':
                        actions.append('压缩%s在同步返回前执行的任务，优先移除重复计算或移出本帧不依赖的工作。' % owner)
                    elif state=='runnable':
                        actions.append('检查%s的优先级与同帧Top高负载线程；先错开非关键竞争任务，再复测其Runnable时长。' % owner)
                    elif state=='io':
                        files='、'.join(name for _,name in _top_values(_system_frame(data,'target',members[0]['frame_key'],reader),'io',owner=owner))
                        actions.append(('检查%s对%s的重复同步读取，确认内容可复用后再缓存。' % (owner,files)) if files else
                            '检查%s在该阻塞区间访问的文件及重复读取；当前尚未确认具体文件。' % owner)
                    elif state=='d':
                        actions.append('检查%s在阻塞区间的caller，确认其等待的内核资源及持有方。' % owner)
                    else:
                        actions.append('沿阻塞树继续检查%s等待的直接上游任务，确认返回条件中是否包含本帧不需要的处理。' % owner)
            if explanation.get('summary') and not unresolved:
                item['description']=explanation['summary']
            if unresolved:
                actions=[]
                item['stop_reason']='scheduler_state_explained_but_owner_cause_missing'
            for entry in explanation.get('state_analysis',[]):
                owner=entry['node']['thread_name']; state=entry['state']
                route={'running':'核查运行供给及Running函数执行',
                       'runnable':'核查优先级、同核调度和竞争线程',
                       'io':'核查该线程的IO文件和请求',
                       'd':'核查阻塞的锁、持有方及内核调用；锁原因尚待证据确认',
                       'sleep':'继续提取上游阻塞线程' if entry['status']=='upstream_missing' else '',
                       'unknown':'补充该阻塞线程的调度状态'}.get(state,'')
                if route: actions.append('%s：%s。' % (' → '.join(entry['path']),route))
            item['action']=' '.join(actions) or None
            if target_only:
                # The shared diagnostic branches inspect the same state facts;
                # without a paired measurement they must not claim an increase.
                def absolute(text):
                    return (text or '').replace('增加','较长').replace('新增','当前').replace('增多','较多')
                item['title']=absolute(item['title'])
                item['description']=absolute(item.get('description'))
                item['wait_cause_evidence']=dict(item['wait_cause_evidence'],
                    title=absolute(item['wait_cause_evidence'].get('title')),
                    summary=absolute(item['wait_cause_evidence'].get('summary')))
                item['target_wait_evidence']=item.pop('wait_change_evidence')
                item['target_wait_evidence']['kind']=kind.replace('_increase','_cost')
                item['evidence_basis']='target_feature'
                for member in item['evidence']:
                    member['wait_explanation']=dict(member['wait_explanation'],
                        title=absolute(member['wait_explanation'].get('title')),
                        summary=absolute(member['wait_explanation'].get('summary')))
            if item.get('verification'):
                item['parent_verification']=problem['verification']
                item['verification']=subtype_verification(problem['verification'],keys,undecidable)
            output.append(item)
    return output
