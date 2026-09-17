"""Interpret one dataset without inventing a baseline or a regression."""
from collections import defaultdict
from .analysis_state import fingerprint
from .function_change import profile
from .wait_change import dependency_profile
from .problem_impact import estimate_impact


def enrich_single_dataset(problems, reader):
    output=[]
    for problem in problems:
        evidence=problem.get('evidence',[])
        if not evidence:
            output.append(problem); continue
        grouped=defaultdict(list)
        for measurement in evidence:
            signature=measurement['signature']; key=measurement['frame_key']
            if signature[0]=='call':
                observed=profile(reader._cache.get(('target',key,'frame_call_tree')),signature,
                                 reader._cache.get(('target',key,'frame_wakeup_tree')))
                children=(observed or {}).get('breakdown') or {}
                names=tuple(sorted(children.get('children',{})))
                subtype=('call',tuple(signature[2]),names,observed is not None)
            else:
                observed=dependency_profile(reader._cache.get(('target',key,'frame_wakeup_tree')),signature)
                states=(observed or {}).get('states_ms')
                # Preserve ties instead of arbitrarily inventing one principal state.
                dominant=tuple(sorted(s for s,v in (states or {}).items() if v>0 and v==max(states.values()))) if states else ()
                subtype=('wait',signature[1],signature[2],dominant)
            grouped[subtype].append(dict(measurement,observed_profile=observed))
        for subtype,members in grouped.items():
            item=dict(problem); signature=members[0]['signature']
            known=[m['observed_profile'] for m in members if m['observed_profile']]
            keys=[m['frame_key'] for m in members]
            item.update(problem_id=fingerprint([problem['problem_id'],'single_v1',subtype]),
                result_type='phenomenon',root_causes=[],evidence=members,
                impact=estimate_impact(keys,[],'optimization'),action=None,
                single_dataset_evidence={'examples':[dict(frame_key=m['frame_key'],profile=m['observed_profile']) for m in members[:3]]})
            if signature[0]=='call':
                name=' → '.join(signature[2])
                item['title']=name+'：帧内调用开销'
                if known:
                    repeated=all(p['count']>=2 for p in known)
                    if repeated:
                        item['action']='检查%s多次调用的输入及结果是否重复，确认可复用后合并重复请求或复用结果。' % name
                    children=subtype[2]
                    if children:
                        item['action']='检查%s内%s处理的数据是否存在重复，优先核查同帧多次处理相同输入的路径。' % (name,'、'.join(children))
            else:
                name=signature[2]
                labels={'running':'执行','runnable':'等待CPU','sleep':'Sleep等待','d':'D状态','io':'IO状态'}
                states=subtype[3]
                item['title']=signature[1]+'等待'+name+('：依赖区间以'+'、'.join(labels[s] for s in states)+'为主' if states else '：调度构成尚不完整')
                if states==('running',):
                    item['action']='检查%s在同步返回前执行的任务，确认哪些工作不影响本帧结果，可移至返回后处理。' % name
                elif states==('runnable',):
                    item['action']='检查%s等待CPU时的竞争线程及CPU亲和性，评估将同时段非关键任务错开执行。' % name
                elif states==('io',):
                    item['action']='检查%s等待区间内的具体文件访问，对重复读取且允许复用的内容评估缓存。' % name
            if item.get('verification'): item['parent_verification']=item.pop('verification')
            output.append(item)
    return output
