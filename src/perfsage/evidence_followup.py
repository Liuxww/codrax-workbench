"""Deterministic follow-up requests justified by measured function changes."""
from .function_change import profile
from .analysis_directions import valid


WAIT_FIELDS=('runnable_time','sleep_time','interrupt_sleep_time','io_cost')


def follow_up_functions(problems, reader, data, mode):
    decisions=[]
    requested=set()
    for problem in problems:
        for item in problem.get('evidence',[]):
            signature=item.get('signature',[])
            key=item['frame_key']
            if not signature or signature[0]!='call' or key not in data['target_jank_keys']:
                continue
            match=data['matches'].get(key)
            if mode=='difference' and not match: continue
            baseline_key=match['baseline_frame_key'] if match else None
            t=profile(reader._cache.get(('target',key,'frame_call_tree')),signature)
            b=profile(reader._cache.get(('baseline',baseline_key,'frame_call_tree')),signature) if match else None
            if not t or (mode=='difference' and (not b or t['mean_ms']<=b['mean_ms'])): continue
            if t.get('wait_ms') is not None and (mode!='difference' or b.get('wait_ms') is not None):
                continue  # existing exact function totals already answer this query
            prefix='rt_' if signature[1]=='render_thread' else ''
            target=data['target_by_key'][key]
            baseline=data['baseline_by_key'].get(baseline_key,{})
            fields=[prefix+f for f in WAIT_FIELDS if valid(target.get(prefix+f)) and target[prefix+f]>0
                    and (mode!='difference' or (valid(baseline.get(prefix+f)) and target[prefix+f]>baseline[prefix+f]))]
            if not fields or key in requested: continue
            requested.add(key)
            reader._trace(reader._events,'evidence_followup','核查函数增长是否包含等待',
                '已发现单次函数耗时增加，同时该帧等待状态增加；补取原始调度片段，与函数区间求交确认。',
                next_step='按真实时序分离函数区间内执行与等待',frame_key=key,measured_fields=fields)
            entries=[('target',key)]+([('baseline',baseline_key)] if mode=='difference' else [])
            statuses={}
            for side,k in entries:
                result=reader._query(side,k,'frame_wakeup_tree',data)
                statuses[side]=dict(status=result.get('status'),complete=result.get('complete',False))
            decisions.append(dict(frame_key=key,step='function_wait_overlap',reason='per_call_growth_and_measured_wait',
                                  fields=fields,results=statuses))
    return decisions
