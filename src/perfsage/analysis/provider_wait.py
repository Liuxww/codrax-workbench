"""Shared interpretation of legacy Provider dependency facts.

Keep the existing partial-evidence wording; raw Trace facts use rules.py.
"""
from collections import defaultdict
from .priority import HIGHER_PRIORITY, legacy_priority_inputs, runnable_dependency_cause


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
    from ..analysis_directions import STATE_ANALYSIS_TARGETS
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
        blocker,waiting=legacy_priority_inputs(dep_priority,main_priority)
        if runnable_dependency_cause(blocker,waiting,HIGHER_PRIORITY)=='priority_inversion':
            return dict(code='priority_inversion',title='%s等待CPU增加，疑似优先级反转' % thread,
                summary='%s调度优先级%s，低于应用关键线程%s；这支持优先级反转的怀疑，但不能单独证明调度因果。' %
                    (thread,dep_priority,main_priority),threads=[thread],competitors=[])
        return dict(code='cpu_scheduling_delay',title='%sCPU调度延迟' % thread,
            summary='Trace确认%s的Runnable等待增加，未满足优先级反转条件，按CPU调度延迟归类。' % thread,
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


