"""Describe verified dependency changes without inferring locks or priority inversion."""
from collections import defaultdict
from .progressive_facts import validate_wakeup_tree, SCHEDULER_STATES
from .analysis_state import fingerprint
from .problem_impact import estimate_impact
from .feature_verification import subtype_verification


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


def _thread_values(observation, thread_name):
    values=defaultdict(list)
    if not observation: return values
    for item in observation.get('values',[]):
        name=str(item.get('name') or '')
        if name==thread_name or name.endswith(' / '+thread_name):
            values[item.get('kind')].append(item.get('value'))
    return values


def _top_values(observation, kind, limit=3, owner=None):
    rows=[]
    for item in (observation or {}).get('values',[]):
        if item.get('kind')==kind and (owner is None or item.get('thread_name')==owner):
            rows.append((float(item.get('value') or 0),str(item.get('name') or '')))
    return sorted(rows,reverse=True)[:limit]


def _upstream_owner(profile):
    """Follow Sleep-only intermediates until a measurable active owner."""
    current=profile; chain=[]
    while current:
        chain.append(current['thread_name'])
        states=current.get('states_ms') or {}
        dominant=max(states,key=states.get) if states else None
        if dominant!='sleep' or not current.get('children'):
            return current,dominant,chain
        current=max(current['children'],key=lambda item:item.get('duration_ms',0))
    return profile,None,chain


def analyze_dependency_states(nodes, observation, main_thread_name='', path=()):
    """Follow every Sleep edge and apply the same state rules to every owner."""
    from .analysis_directions import STATE_ANALYSIS_TARGETS
    result=[]
    stack=[(node,list(path),set()) for node in reversed(nodes)]
    while stack:
        node,chain,ancestors=stack.pop()
        if id(node) in ancestors:
            continue
        current=chain+[node['thread_name']]
        states=node.get('states_ms') or {}
        if not states:
            result.append(dict(path=current,node=node,state='unknown',analysis_targets=[],status='missing_states'))
            # A measured child dependency remains valid when clipped parent
            # totals are unavailable; do not discard that concrete upstream edge.
            stack.extend((child,current,ancestors|{id(node)}) for child in reversed(node.get('children') or []))
        for state,targets in STATE_ANALYSIS_TARGETS.items():
            if states.get(state,0)<=0:
                continue
            entry=dict(path=current,node=node,state=state,duration_ms=states[state],
                analysis_targets=targets,basis='observed_dependency_state',causal_claim=False)
            if state=='sleep':
                children=node.get('children') or []
                entry['status']='follow_upstream' if children else 'upstream_missing'
                stack.extend((child,current,ancestors|{id(node)}) for child in reversed(children))
            else:
                entry['status']='requires_evidence'
                entry['explanation']=_wait_explanation(state+'_increase',dict(thread_names=[node['thread_name']],
                    node_profiles=[node],states_ms=states),observation,main_thread_name,
                    current[-2] if len(current)>1 else '应用线程')
            result.append(entry)
    return result


def _wait_explanation(kind, profile, observation, main_thread_name='', blocked_thread='应用线程'):
    """Explain scheduler states with only same-frame measured facts.

    Runnable is attributed only when priority ordering or competing load exists.
    Sleep is followed through the directed dependency tree.  An absent child is
    explicitly unresolved rather than being called a lock/Binder/IO problem.
    """
    thread=(profile.get('thread_names') or ['依赖线程'])[0]
    thread_values=_thread_values(observation,thread)
    main_values=_thread_values(observation,main_thread_name)
    loads=[]
    for item in (observation or {}).get('values',[]):
        if item.get('kind')!='load': continue
        name=str(item.get('name') or '')
        if name==thread or name.endswith(' / '+thread): continue
        loads.append((float(item['value']),name))
    loads.sort(reverse=True)
    if kind=='running_increase':
        return dict(code='dependency_running_load',
            title='%s执行耗时增加，延长%s等待' % (thread,blocked_thread),
            summary='%s阻塞%s期间的Running时长增加；仅凭执行时长不能区分工作量增加和运行供给下降。' %
                (thread,blocked_thread),threads=[thread],competitors=[])
    if kind=='io_increase':
        files=_top_values(observation,'io',owner=thread)
        names='、'.join(name for _,name in files)
        return dict(code='dependency_io_blocking',title='%s发生IO阻塞，延长%s等待' % (thread,blocked_thread),
            summary='%s阻塞%s期间的IO等待增加%s。' %
                (thread,blocked_thread,('；同帧主要访问 '+names) if names else ''),
            threads=[thread],io_files=[name for _,name in files],competitors=[])
    if kind=='d_increase':
        callers=_top_values(observation,'caller',owner=thread)
        names='、'.join(name for _,name in callers)
        return dict(code='dependency_d_blocking',title='%s发生D状态阻塞，延长%s等待' % (thread,blocked_thread),
            summary='%s阻塞%s期间的D状态时长增加%s。' %
                (thread,blocked_thread,('；同帧主要内核调用 '+names) if names else ''),
            threads=[thread],callers=[name for _,name in callers],competitors=[],
            analysis_targets=['blocking_lock','lock_owner'],lock_confirmed=False)
    if 'runnable_increase' in kind:
        dep_priority=max(thread_values.get('priority') or [-1])
        main_priority=max(main_values.get('priority') or [-1])
        if 0<=dep_priority<main_priority<=100:
            return dict(code='priority_inversion',title='%s等待CPU增加，疑似优先级反转' % thread,
                summary='%s调度优先级%s，低于应用关键线程%s；这支持优先级反转的怀疑，但不能单独证明调度因果。' %
                    (thread,dep_priority,main_priority),threads=[thread],competitors=[])
        own_load=max(thread_values['load']) if thread_values.get('load') else None
        competitors=[dict(thread=name,cpu_load=value) for value,name in loads
                     if own_load is not None and value>own_load+1e-6][:5]
        if competitors:
            names='、'.join(item['thread'] for item in competitors[:3])
            more='等' if len(competitors)>3 else ''
            return dict(code='cpu_competition',title='%s等待CPU增加，疑似与%s%s竞争CPU' % (thread,names,more),
                summary='%s的Runnable时长增加，同帧%s的负载高于该线程；尚无同核同时运行证据，不能确定为抢占。' %
                    (thread,names),threads=[thread],competitors=competitors)
        return dict(code='runnable_unresolved',title='%s等待CPU增加，竞争来源尚未确认' % thread,
            summary='Trace确认%s的Runnable时长增加，但同帧事实未提供足以解释该等待的优先级差或竞争线程。' % thread,
            threads=[thread],competitors=[])
    if 'sleep_increase' in kind:
        upstream=profile.get('upstream_profiles') or []
        if not upstream:
            return dict(code='sleep_upstream_missing',title='%s阻塞应用线程，上游依赖未提取' % thread,
                summary='Trace确认应用在等待%s，且%s自身Sleep增加；当前阻塞树没有继续给出唤醒它的线程。' % (thread,thread),
                threads=[thread],competitors=[])
        # Prefer the longest direct upstream dependency: it accounts for most
        # of the measured blocked interval and is the useful first owner.
        owner=max(upstream,key=lambda item:item.get('duration_ms',0))
        owner,dominant,chain=_upstream_owner(owner)
        states=owner.get('states_ms') or {}
        owner_name=owner['thread_name']
        labels={'running':'持续执行','runnable':'等待CPU','sleep':'继续等待上游','d':'D状态阻塞','io':'IO等待'}
        detail=''
        if dominant=='io':
            files=_top_values(observation,'io',owner=owner_name)
            if files: detail='；同帧主要IO文件为%s' % '、'.join(name for _,name in files)
        elif dominant=='d':
            callers=_top_values(observation,'caller',owner=owner_name)
            if callers: detail='；同帧主要内核调用为%s' % '、'.join(name for _,name in callers)
        mechanism={'running':'主要处于Running','runnable':'等待CPU','io':'IO阻塞','d':'D状态阻塞',
                   'sleep':'继续等待其他线程'}.get(dominant,'状态原因待确认')
        return dict(code='sleep_blocked_by_'+str(dominant or 'unknown'),
            title='%s阻塞应用线程：%s%s' % (thread,owner_name,mechanism),
            summary='%s的Sleep等待沿阻塞树指向%s；该线程在对应阻塞区间主要处于%s（%s ms）%s。' %
                (thread,owner_name,labels.get(dominant,'状态明细不足'),
                 round(states.get(dominant,0),2) if dominant else '未知',detail),
            threads=[thread]+chain,upstream=owner,dominant_state=dominant,competitors=[],
            state_analysis=analyze_dependency_states(upstream,observation,main_thread_name,[thread]))
    return dict(code='measured_wait_change',title=None,summary=None,threads=[thread],competitors=[])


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
                    summary='%s的Runnable时长增加，同帧%s的负载高于该线程；尚无同核同时运行证据，不能确定为抢占。' %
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
