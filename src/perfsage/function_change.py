"""Explain count/per-call changes from existing raw instances; no extra queries."""
from collections import defaultdict
import math
from .analysis_state import fingerprint
from .problem_impact import estimate_impact
from .progressive_facts import validate_call_tree, validate_wakeup_tree
from .call_breakdown import breakdown,compare_breakdowns
from .feature_verification import subtype_verification


def change_title(path, kind, pairs=None):
    """Keep the observation in the title; full paths and decomposition are evidence."""
    name=path[-1] if path else '函数'
    from .call_states import state_change_title
    measured=state_change_title(name,pairs)
    if measured: return measured
    if pairs:
        known=[p for p in pairs if p.get('target') and p.get('baseline')]
        def increase(field, unit):
            values=[p['target'][field]-p['baseline'][field] for p in known
                    if isinstance(p['target'].get(field),(int,float)) and isinstance(p['baseline'].get(field),(int,float))]
            if not values or min(values)<=0: return ''
            def fmt(v): return ('%.2f' % v).rstrip('0').rstrip('.')
            low,high=fmt(min(values)),fmt(max(values))
            return ' '+(low if low==high else low+'～'+high)+' '+unit
        parts=[]
        if 'more_calls' in kind: parts.append('调用次数增加'+increase('count','次'))
        if 'slower_calls' in kind:
            field='mean_ms' if 'more_calls' in kind else 'total_ms'
            parts.append(('单次经过时间增加' if field=='mean_ms' else '经过时间增加')+increase(field,'ms')+'（执行/等待构成未明确）')
        if parts:
            return name+' '+'，'.join(parts)+('（已核查样本）' if len(known)<len(pairs) else '')
    if 'more_calls' in kind:
        suffix='调用次数和单次经过时间增加（执行/等待构成未明确）' if 'slower_calls' in kind else '调用次数增加'
    elif 'slower_calls' in kind:
        suffix='经过时间增加（执行/等待构成未明确）'
    elif 'more_wait_per_call' in kind:
        suffix='等待耗时增加'
    else:
        suffix='经过时间变化（执行/等待构成未明确）'
    return name+' '+suffix


def profile(record, signature, wake=None):
    if not record or record.get('status')!='available' or not record.get('complete') or len(record.get('raw_facts',[]))!=1:
        return None
    intervals=defaultdict(list)
    names=set()
    matched_nodes=[]
    def visit(node,thread,path):
        current=path+[node['canonical_name']['template']]
        if thread['thread_role']==signature[1] and current==list(signature[2]):
            intervals[str(thread['thread_id'])].append((node['start_time_us'],node['start_time_us']+node['duration_us']))
            names.add(node['event_name'])
            matched_nodes.append(node)
        for child in node['children']: visit(child,thread,current)
    for thread in validate_call_tree(record['raw_facts'][0])['threads']:
        for root in thread['roots']: visit(root,thread,[])
    if not intervals: return None
    for values in intervals.values():
        values.sort()
        if any(b[0]<a[1] for a,b in zip(values,values[1:])): return None
    count=sum(len(v) for v in intervals.values())
    duration=sum(b-a for values in intervals.values() for a,b in values)
    result=dict(count=count,total_ms=duration/1000,mean_ms=duration/count/1000,raw_names=sorted(names),wait_ms=None)
    result['interval_bounds']=dict(thread_count=len(intervals),
        start_time_us=min(a for items in intervals.values() for a,b in items),
        end_time_us=max(b for items in intervals.values() for a,b in items))
    result['breakdown']=breakdown(matched_nodes)
    fields={'running':'running_time_ms','runnable':'runnable_time_ms','sleep':'sleep_time_ms',
            'd':'uninterruptible_sleep_time_ms','io':'io_wait_time_ms'}
    result['states_ms']={state:sum(n[field] for n in matched_nodes)
                         for state,field in fields.items() if all(field in n for n in matched_nodes)}
    # Exact per-function totals take precedence over an unrelated frame's state.
    if all(state in result['states_ms'] for state in fields) and abs(sum(result['states_ms'].values())-duration/1000)<1e-6:
        result['wait_ms']=sum(result['states_ms'][s] for s in fields if s!='running')
        result['state_basis']='function_interval_totals'
        return result
    if not wake or wake.get('status')!='available' or len(wake.get('raw_facts',[]))!=1: return result
    states=defaultdict(set)
    def collect(node):
        for s in node['scheduler_slices']:
            states[str(node['thread_id'])].add((s['start_time_us'],s['start_time_us']+s['duration_us'],s['state']))
        for child in node['children']: collect(child)
    for root in validate_wakeup_tree(wake['raw_facts'][0])['roots']: collect(root)
    waiting=0
    state_totals={s:0.0 for s in fields}
    for thread_id,values in intervals.items():
        for start,end in values:
            clipped=sorted((max(start,a),min(end,b),s) for a,b,s in states[thread_id] if a<end and b>start)
            cursor=start
            for a,b,state in clipped:
                if abs(a-cursor)>1e-6: return result  # overlap or gap: do not infer full waiting
                cursor=b
                state_totals[state]+=(b-a)/1000
                if state!='running': waiting+=b-a
            if abs(cursor-end)>1e-6: return result
    result['wait_ms']=waiting/1000
    result['states_ms']=state_totals
    result['state_basis']='function_interval_scheduler_slices'
    return result


def compare_profiles(target,baseline):
    if not target or not baseline: return dict(kind='insufficient_evidence')
    n1,n0=target['count'],baseline['count']
    m1,m0=target['mean_ms'],baseline['mean_ms']
    if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0 for v in (n1,n0,m1,m0)) or min(n1,n0)<=0:
        return dict(kind='insufficient_evidence')
    kinds=[]
    if n1>n0: kinds.append('more_calls')
    if m1>m0+1e-6: kinds.append('slower_calls')
    wait=None
    if target.get('wait_ms') is not None and baseline.get('wait_ms') is not None:
        wait=target['wait_ms']/n1-baseline['wait_ms']/n0
        if wait>1e-6: kinds.append('more_wait_per_call')
    # Symmetric decomposition exactly equals the total delta; negative offsets retained.
    state_delta={s:target['states_ms'][s]-baseline['states_ms'][s]
                 for s in set(target.get('states_ms',{})) & set(baseline.get('states_ms',{}))}
    return dict(kind='+'.join(kinds) or 'no_increase',target=target,baseline=baseline,state_delta_ms=state_delta,
        count_effect_ms=(n1-n0)*(m1+m0)/2,per_call_effect_ms=(m1-m0)*(n1+n0)/2,
        wait_per_call_delta_ms=wait,causal_claim=False)


def enrich_function_findings(problems,reader,data,mode):
    output=[]
    for p in problems:
        evidence=p.get('evidence',[])
        if not evidence or evidence[0]['signature'][0]!='call' or mode!='difference':
            output.append(p); continue
        signature=evidence[0]['signature']
        groups=defaultdict(list)
        for measurement in evidence:
            key=measurement['frame_key']
            match=data['matches'].get(key)
            def read(side,k):
                return profile(reader._cache.get((side,k,'frame_call_tree')),signature,
                               reader._cache.get((side,k,'frame_wakeup_tree')))
            explanation=compare_profiles(read('target',key),read('baseline',match['baseline_frame_key']) if match else None)
            detail=compare_breakdowns((explanation.get('target') or {}).get('breakdown'),
                                      (explanation.get('baseline') or {}).get('breakdown'))
            explanation['child_breakdown']=detail
            increased=tuple(sorted(c['name'] for c in detail['children'] if c['delta_ms']>1e-6)) if detail else ()
            states=tuple(sorted(s for s,v in explanation.get('state_delta_ms',{}).items() if v>1e-6))
            groups[(explanation['kind'],increased,states)].append(dict(measurement,explanation=explanation))
        undecidable=[m['frame_key'] for (kind,_,_),ms in groups.items() if kind=='insufficient_evidence' for m in ms]
        for (kind,increased,states),members in groups.items():
            item=dict(p)
            keys=[m['frame_key'] for m in members]
            contributions=[]
            for member in members:
                explanation=member.get('explanation') or {}
                target_profile=explanation.get('target') or {}
                baseline_profile=explanation.get('baseline') or {}
                frame=data.get('target_by_key',{}).get(member['frame_key'],{})
                duration=frame.get('function_cost')
                target_ms=target_profile.get('total_ms')
                baseline_ms=baseline_profile.get('total_ms')
                if all(isinstance(value,(int,float)) and not isinstance(value,bool)
                       for value in (duration,target_ms,baseline_ms)) and target_ms > baseline_ms:
                    contributions.append(dict(frame_key=member['frame_key'],duration_ms=duration,
                        target_ms=target_ms,baseline_ms=baseline_ms,confirmed_contribution=True,
                        basis='same_call_path_measured_on_paired_frames'))
            item.update(problem_id=fingerprint([p['problem_id'],kind,increased,states]),evidence=members,
                mechanism_identity=fingerprint([increased,states]),
                impact=estimate_impact(keys,contributions,mode),affected_jank_frames=len(keys),
                change_kind=kind,parent_feature_id=p['problem_id'])
            name=' → '.join(signature[2])
            if kind=='insufficient_evidence':
                item['title']=change_title(signature[2],kind)
                item['action']=None
            else:
                item['title']=change_title(signature[2],kind)
                actions=[]
                if 'more_calls' in kind:
                    actions.append('检查%s的新增调用来自哪些调用位置、输入是否重复；仅在输入与结果可复用时合并重复请求。' % name)
                if 'more_wait_per_call' in kind:
                    actions.append('检查%s调用区间内新增等待对应的依赖线程与返回条件，先确认必须同步等待的部分。' % name)
                elif 'slower_calls' in kind:
                    actions.append('对比%s单次调用处理的数据量与子调用耗时，定位处理量增加或子调用放大的具体位置。' % name)
                item['action']=' '.join(actions) or None
                if increased:
                    objects='、'.join(increased)
                    item['action']='检查%s内%s的调用次数、输入规模及新增处理；优先核查这些已观察到耗时增加的子调用。' % (name,objects)
            if p.get('verification'):
                item['parent_verification']=p['verification']
                item['verification']=subtype_verification(p['verification'],keys,undecidable)
            item['change_evidence']=dict(frame_count=len(keys),kind=kind,
                example_pairs=[dict(frame_key=m['frame_key'],**m['explanation']) for m in members[:3]],
                subtype_membership='verified_frames_only',benefit_basis='paired_call_path_delta',causal_claim=False)
            item['title']=change_title(signature[2],kind,[m['explanation'] for m in members])
            if states and not any((m.get('explanation') or {}).get('target',{}).get('states_ms') for m in members):
                labels={'running':'Running','runnable':'等待CPU','sleep':'Sleep等待','d':'D状态','io':'IO等待'}
                item['title']+='（'+ '、'.join(labels[s] for s in states)+'增加）'
                if states==('io',):
                    item['action']='检查%s调用区间内的文件访问和重复读取，确认可复用的数据后再缓存。' % name
                elif states==('runnable',):
                    item['action']='检查%s执行区间的同核竞争任务及线程优先级，核对等待CPU增加是否集中在这些任务运行期间。' % name
            from .call_states import call_action
            changes=[{'states_ms':{state:value for state,value in m['explanation'].get('state_delta_ms',{}).items() if value>0}}
                     for m in members]
            state_action=None if kind=='insufficient_evidence' else call_action(name,changes)
            action_parts=[]
            if increased:
                objects='、'.join(increased)
                action_parts.append('优先核查%s内已确认耗时增加的子调用：%s。' % (name,objects))
            if 'more_calls' in kind:
                action_parts.append('检查新增调用的输入和结果是否重复。')
            if state_action:
                action_parts.append(state_action)
            item['action']=''.join(action_parts) or None
            output.append(item)
    return output
