"""Explain count/per-call changes from existing raw instances; no extra queries."""
from collections import defaultdict
import math
from .analysis_state import fingerprint
from .problem_impact import estimate_impact
from .progressive_facts import validate_call_tree, validate_wakeup_tree
from .call_breakdown import breakdown,compare_breakdowns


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
    result['breakdown']=breakdown(matched_nodes)
    if not wake or wake.get('status')!='available' or len(wake.get('raw_facts',[]))!=1: return result
    states=defaultdict(set)
    def collect(node):
        for s in node['scheduler_slices']:
            states[str(node['thread_id'])].add((s['start_time_us'],s['start_time_us']+s['duration_us'],s['state']))
        for child in node['children']: collect(child)
    for root in validate_wakeup_tree(wake['raw_facts'][0])['roots']: collect(root)
    waiting=0
    for thread_id,values in intervals.items():
        for start,end in values:
            clipped=sorted((max(start,a),min(end,b),s) for a,b,s in states[thread_id] if a<end and b>start)
            cursor=start
            for a,b,state in clipped:
                if abs(a-cursor)>1e-6: return result  # overlap or gap: do not infer full waiting
                cursor=b
                if state!='running': waiting+=b-a
            if abs(cursor-end)>1e-6: return result
    result['wait_ms']=waiting/1000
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
    return dict(kind='+'.join(kinds) or 'no_increase',target=target,baseline=baseline,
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
            groups[(explanation['kind'],increased)].append(dict(measurement,explanation=explanation))
        for (kind,increased),members in groups.items():
            item=dict(p)
            keys=[m['frame_key'] for m in members]
            item.update(problem_id=fingerprint([p['problem_id'],kind,increased]),evidence=members,
                impact=estimate_impact(keys,[],mode),affected_jank_frames=len(keys),
                change_kind=kind,parent_feature_id=p['problem_id'])
            name=' → '.join(signature[2])
            if kind=='insufficient_evidence':
                item['title']=name+'：耗时增加，暂不能区分次数与单次耗时'
                item['action']=None
            else:
                labels=[]
                if 'more_calls' in kind: labels.append('调用次数增加')
                if 'slower_calls' in kind: labels.append('单次调用耗时增加')
                if 'more_wait_per_call' in kind: labels.append('单次等待增加')
                item['title']=name+'：'+'、'.join(labels or ['耗时变化'])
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
                    item['title']+='；增加集中在'+objects
                    item['action']='检查%s内%s的调用次数、输入规模及新增处理；优先核查这些已观察到耗时增加的子调用。' % (name,objects)
            if p.get('verification'):
                item['parent_verification']=p['verification']
                item.pop('verification',None)
            item['change_evidence']=dict(frame_count=len(keys),kind=kind,
                example_pairs=[dict(frame_key=m['frame_key'],**m['explanation']) for m in members[:3]],
                subtype_membership='verified_frames_only',causal_claim=False)
            output.append(item)
    return output
